from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.crud.permission import permission_crud
from app.crud.product import product_crud
from app.models.contract import Contract
from app.models.customer import Customer
from app.models.lead import Lead
from app.models.opportunity import Opportunity
from app.models.user import User
from app.schemas.customer import OwnerListResponse, OwnerOption
from app.schemas.product import ProductFilterOption

router = APIRouter(prefix="/v1/filter-options", tags=["筛选选项"])


@router.get(
    "/owners",
    response_model=OwnerListResponse,
    summary="获取可筛选的负责人列表",
    description="获取当前登录用户有权限查看的负责人列表",
)
def get_filter_owners(
    resource: str = Query("customer", description="资源类型：customer、lead、opportunity、contract 或 sales_dashboard"),
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    resource_config = {
        "customer": (Customer, Customer.owner_id, "customer:view:all"),
        "lead": (Lead, Lead.owner_id, "lead:view:all"),
        "opportunity": (Opportunity, Opportunity.owner_id, "opportunity:view:all"),
        "contract": (Contract, Contract.owner_id, "contract:view:all"),
    }

    if resource != "sales_dashboard" and resource not in resource_config:
        raise HTTPException(status_code=400, detail="不支持的负责人筛选资源")

    permission_codes = {
        permission.code
        for permission in permission_crud.get_user_permissions(db, current_user.id, team_id)
    }

    if resource == "sales_dashboard":
        has_view_all = (
            "sales_dashboard:view:team" in permission_codes
            or "sales_dashboard:view:all" in permission_codes
        )
        owners = permission_crud.get_team_users_with_permission(db, team_id, "opportunity:create")
        if not has_view_all:
            owners = [user for user in owners if user.id == current_user.id]

        owner_options = []
        for user in owners:
            owner_id_str = str(user.id)
            is_me = user.id == current_user.id
            display_name = f"{user.name}（我）" if is_me else user.name
            owner_options.append(OwnerOption(id=owner_id_str, name=display_name, is_me=is_me))

        owner_options.sort(key=lambda x: not x.is_me)
        return OwnerListResponse(data=owner_options)

    owner_model, owner_column, view_all_permission = resource_config[resource]
    has_view_all = view_all_permission in permission_codes

    owners_query = db.query(owner_column).filter(
        owner_model.team_id == team_id,
        owner_column.isnot(None)
    )
    if not has_view_all:
        owners_query = owners_query.filter(owner_column == str(current_user.id))

    owners = owners_query.distinct().all()
    owner_ids = {owner_id[0] for owner_id in owners if owner_id[0]}
    if not has_view_all:
        owner_ids.add(str(current_user.id))

    # Get user names separately
    owner_options = []
    for owner_id_str in owner_ids:
        user = db.query(User).filter(User.id == int(owner_id_str)).first()
        owner_name = user.name if user else None

        is_me = owner_id_str == str(current_user.id)
        display_name = f"{owner_name}（我）" if is_me else (owner_name or owner_id_str)
        owner_options.append(OwnerOption(id=owner_id_str, name=display_name, is_me=is_me))

    owner_options.sort(key=lambda x: not x.is_me)

    return OwnerListResponse(data=owner_options)



_products_team_dependency = Depends(get_current_user_team)
_products_db_dependency = Depends(get_db)
_products_user_dependency = Depends(get_current_active_user)


@router.get(
    "/products",
    response_model=list[ProductFilterOption],
    summary="获取可筛选的产品选项",
    description="返回当前团队启用中的产品 (value 为产品对外 ID, label 为产品名称), 供列表筛选面板使用; 团队隔离。",
)
def get_filter_products(
    team_id: int = _products_team_dependency,
    db: Session = _products_db_dependency,
    current_user: User = _products_user_dependency,
) -> list[ProductFilterOption]:
    del current_user
    return [
        ProductFilterOption(value=public_id, label=name)
        for public_id, name in product_crud.filter_option_rows(db, team_id)
    ]