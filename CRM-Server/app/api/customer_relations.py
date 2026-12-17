from __future__ import annotations

from typing import cast

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import (
    check_customer_right,
    check_customer_view_permission,
    get_current_active_user,
    get_current_user_team,
    user_can_view_customer,
)
from app.core.list_query.license_status import classify_license_status
from app.crud.customer import customer_crud
from app.crud.customer_relation import (
    DuplicateCustomerRelationError,
    SelfCustomerRelationError,
    customer_relation_crud,
    resolve_perspective,
)
from app.models.customer import Customer
from app.models.customer_relation import CustomerRelation, CustomerRelationType
from app.models.user import User
from app.schemas.customer_relation import (
    CustomerRelationCreate,
    CustomerRelationResponse,
    CustomerRelationUpdate,
    RelatedCustomerSummary,
)
from app.schemas.procurement import MessageResponse
from app.services.customer_derived_status import (
    CUSTOMER_DERIVED_STATUS_LABELS,
    CustomerDerivedStatus,
    CustomerLike,
    derive_customer_statuses_for_list,
)
from app.services.customer_license import load_customer_license_cards
from app.utils.time import business_now

router = APIRouter(
    prefix="/v1/customers",
    tags=["客户管理"],
)

_team_dependency = Depends(get_current_user_team)

def _get_viewable_customer_ids(db: Session, team_id: int, user_id: int) -> set[int] | None:
    """返回当前用户可见客户 ID；None 表示可查看全部客户。"""
    from app.crud.customer_member import ACCESS_LEVEL_RANK
    from app.crud.permission import permission_crud
    from app.models.customer import CustomerMember

    user_permissions = permission_crud.get_user_permissions(db, user_id, team_id)
    permission_codes = {p.code for p in user_permissions}
    if "customer:view:all" in permission_codes:
        return None

    customer_ids: set[int] = set()
    if "customer:view:own" in permission_codes:
        owned_ids = db.query(Customer.id).filter(
            Customer.team_id == team_id,
            Customer.owner_id == str(user_id),
        ).all()
        customer_ids.update(row[0] for row in owned_ids)

    member_rows = db.query(CustomerMember.customer_id, CustomerMember.access_level).filter(
        CustomerMember.team_id == team_id,
        CustomerMember.user_id == str(user_id),
        CustomerMember.is_active.is_(True),
    ).all()
    view_rank = ACCESS_LEVEL_RANK.get("VIEW", 1)
    for customer_id, access_level in member_rows:
        if ACCESS_LEVEL_RANK.get(access_level, 0) >= view_rank:
            customer_ids.add(customer_id)
    return customer_ids


def _build_customer_summaries(
    db: Session,
    team_id: int,
    customers: list[Customer],
) -> dict[int, RelatedCustomerSummary]:
    if not customers:
        return {}

    today = business_now().date()
    derived_map = derive_customer_statuses_for_list(db, team_id, cast("list[CustomerLike]", customers))
    license_cards = load_customer_license_cards(db, team_id, [int(c.id) for c in customers], today=today)
    summaries: dict[int, RelatedCustomerSummary] = {}

    for customer in customers:
        cid = int(customer.id)
        derived = derived_map.get(cid)
        derived_enum = derived.status if derived else CustomerDerivedStatus.NOT_STARTED
        derived_status = derived_enum.value
        derived_status_label = CUSTOMER_DERIVED_STATUS_LABELS[derived_enum]
        license_status = classify_license_status(
            customer.license_expiry_date,
            customer.license_type,
            today,
            is_permanent=bool(customer.license_is_permanent),
        )
        summaries[cid] = RelatedCustomerSummary(
            id=customer.public_id,
            public_id=customer.public_id,
            account_name=customer.account_name,
            city=customer.city or "",
            derived_status=derived_status,
            derived_status_label=derived_status_label,
            license_type=customer.license_type,
            license_expiry_date=customer.license_expiry_date,
            license_is_permanent=bool(customer.license_is_permanent),
            license_status=license_status,
            license_product_count=(
                len(license_cards[cid].product_names) if cid in license_cards else 0
            ),
        )
    return summaries


def _hydrate_relations(
    db: Session,
    team_id: int,
    current_customer_id: int,
    relations: list[CustomerRelation],
    *,
    viewable_customer_ids: set[int] | None,
) -> list[CustomerRelationResponse]:
    if not relations:
        return []

    resolved: list[tuple[CustomerRelation, int, object]] = []
    other_ids: set[int] = set()
    for relation in relations:
        other_id, direction = resolve_perspective(relation, current_customer_id)
        if viewable_customer_ids is not None and other_id not in viewable_customer_ids:
            continue
        resolved.append((relation, other_id, direction))
        other_ids.add(other_id)

    if not resolved:
        return []

    related_customers = (
        db.query(Customer)
        .filter(Customer.team_id == team_id, Customer.id.in_(other_ids))
        .all()
    )
    summaries = _build_customer_summaries(db, team_id, related_customers)

    responses: list[CustomerRelationResponse] = []
    for relation, other_id, direction in resolved:
        summary = summaries.get(other_id)
        if summary is None:
            continue
        responses.append(
            CustomerRelationResponse(
                id=int(relation.id),
                relation_type=CustomerRelationType(relation.relation_type),
                direction=direction,  # type: ignore[arg-type]
                remark=relation.remark,
                created_time=relation.created_time,
                updated_time=relation.updated_time,
                related_customer=summary,
            )
        )
    return responses


@router.get(
    "/{customer_id}/relations",
    response_model=list[CustomerRelationResponse],
    summary="查询客户关联列表（双向视角+可见性过滤）",
)
def list_customer_relations(
    customer_id: str,
    team_id: int = _team_dependency,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> list[CustomerRelationResponse]:
    customer = check_customer_view_permission(customer_id, team_id, current_user, db)
    relations = customer_relation_crud.list_for_customer(db, team_id, int(customer.id))
    viewable_ids = _get_viewable_customer_ids(db, team_id, current_user.id)
    return _hydrate_relations(
        db,
        team_id,
        int(customer.id),
        relations,
        viewable_customer_ids=viewable_ids,
    )


@router.get(
    "/{customer_id}/relation-candidates",
    response_model=list[RelatedCustomerSummary],
    summary="搜索可关联的客户候选（仅返回当前用户可见客户且排除自身）",
)
def search_relation_candidates(
    customer_id: str,
    q: str | None = Query(default=None, max_length=100, description="客户名称或城市关键词"),
    limit: int = Query(default=20, ge=1, le=50, description="返回数量上限"),
    team_id: int = _team_dependency,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> list[RelatedCustomerSummary]:
    customer = check_customer_right(customer_id, team_id, current_user, db, "profile")
    viewable_ids = _get_viewable_customer_ids(db, team_id, current_user.id)
    candidates = customer_relation_crud.search_candidates(
        db,
        team_id=team_id,
        exclude_customer_id=int(customer.id),
        viewable_customer_ids=viewable_ids,
        query=q,
        limit=limit,
    )
    summaries = _build_customer_summaries(db, team_id, candidates)
    return [summaries[int(item.id)] for item in candidates if int(item.id) in summaries]


@router.post(
    "/{customer_id}/relations",
    response_model=CustomerRelationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="新增客户双向关联",
)
def create_customer_relation(
    customer_id: str,
    payload: CustomerRelationCreate,
    team_id: int = _team_dependency,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> CustomerRelationResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "profile")

    related_customer = customer_crud.get_by_public_id(db, payload.related_customer_id, team_id)
    if related_customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="关联客户不存在",
        )

    if int(related_customer.id) == int(customer.id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="不能关联客户自身",
        )

    if not user_can_view_customer(db, team_id, int(related_customer.id), current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅支持关联自己有权限查看的客户",
        )

    try:
        relation = customer_relation_crud.create(
            db,
            team_id=team_id,
            current_customer_id=int(customer.id),
            related_customer_id=int(related_customer.id),
            direction=payload.direction,
            remark=payload.remark,
            operator_id=str(current_user.id),
        )
    except SelfCustomerRelationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except DuplicateCustomerRelationError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    hydrated = _hydrate_relations(
        db,
        team_id,
        int(customer.id),
        [relation],
        viewable_customer_ids=None,
    )
    return hydrated[0]


def _get_accessible_relation_or_404(
    db: Session,
    *,
    team_id: int,
    customer: Customer,
    relation_id: int,
    user_id: int,
) -> CustomerRelation:
    relation = customer_relation_crud.get_by_id(db, team_id, relation_id)
    if relation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="关联关系不存在",
        )
    cid = int(customer.id)
    if cid not in (int(relation.source_customer_id), int(relation.target_customer_id)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="关联关系不存在",
        )
    other_id, _ = resolve_perspective(relation, cid)
    if not user_can_view_customer(db, team_id, other_id, user_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="关联关系不存在",
        )
    return relation


@router.put(
    "/{customer_id}/relations/{relation_id}",
    response_model=CustomerRelationResponse,
    summary="更新客户关联备注（双方同步）",
)
def update_customer_relation(
    customer_id: str,
    relation_id: int,
    payload: CustomerRelationUpdate,
    team_id: int = _team_dependency,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> CustomerRelationResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "profile")
    relation = _get_accessible_relation_or_404(
        db,
        team_id=team_id,
        customer=customer,
        relation_id=relation_id,
        user_id=current_user.id,
    )
    updated = customer_relation_crud.update_remark(
        db,
        relation,
        remark=payload.remark,
        operator_id=str(current_user.id),
    )
    hydrated = _hydrate_relations(
        db,
        team_id,
        int(customer.id),
        [updated],
        viewable_customer_ids=None,
    )
    return hydrated[0]


@router.delete(
    "/{customer_id}/relations/{relation_id}",
    response_model=MessageResponse,
    summary="解除客户关联（双方同步移除）",
)
def delete_customer_relation(
    customer_id: str,
    relation_id: int,
    team_id: int = _team_dependency,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> MessageResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "profile")
    relation = _get_accessible_relation_or_404(
        db,
        team_id=team_id,
        customer=customer,
        relation_id=relation_id,
        user_id=current_user.id,
    )
    customer_relation_crud.delete(db, relation)
    return MessageResponse(message="已解除关联")
