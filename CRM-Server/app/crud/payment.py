import hashlib
import json
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import Integer, and_, case, cast, func, inspect, or_
from sqlalchemy.orm import Query, Session, contains_eager, joinedload

from app.constants.business_types import BusinessType
from app.core.list_query import (
    FilterCondition,
    ListQueryContext,
    SortCondition,
    apply_search,
    build_optional_list_query,
    uses_unified_list_query,
    without_filter_field,
)
from app.core.list_query.catalogs import PAYMENT_PLANS_LIST_QUERY_CATALOG, PAYMENT_RECORDS_LIST_QUERY_CATALOG
from app.models.contract import Contract, PaymentStatus
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.schemas.payment import (
    PaymentPlanCreate,
    PaymentPlanUpdate,
    PaymentRecordCreate,
    PaymentRecordUpdate,
)
from app.services.business_number_generator import BusinessNumberGenerator
from app.utils.approval_delete_guard import assert_deletable_approval_resource
from app.utils.time import business_now


def _is_approved_payment_record(record: PaymentRecord) -> bool:
    return getattr(record.approval_phase, "value", record.approval_phase) == "approved"


def sum_approved_payment_amount(records: list[PaymentRecord]) -> float:
    return sum(float(r.actual_amount) for r in records if _is_approved_payment_record(r))


def _split_csv(value: str | None) -> list[str]:
    if value is None:
        return []
    return [item.strip() for item in str(value).split(",") if item.strip()]


def _parse_sort(value: str | None, order_by: str | None = None, order_dir: str | None = None) -> list[tuple[str, str]]:
    sort_specs: list[tuple[str, str]] = []

    if value:
        for item in str(value).split(","):
            raw_field, _, raw_direction = item.partition(":")
            field = raw_field.strip()
            direction = raw_direction.strip().lower()
            if field and direction in ("asc", "desc"):
                sort_specs.append((field, direction))

    if not sort_specs and order_by and order_dir and order_dir.lower() in ("asc", "desc"):
        sort_specs.append((order_by.strip(), order_dir.lower()))

    return sort_specs


TWOPLACES = Decimal("0.01")


def as_money(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(TWOPLACES)


def _contract_customer_id(db: Session, *, contract_id: int, team_id: int) -> int:
    with db.no_autoflush:
        customer_id = db.query(Contract.customer_id).filter(
            Contract.id == contract_id, Contract.team_id == team_id,
        ).scalar()
    if customer_id is None:
        raise ValueError("合同不存在")
    return int(customer_id)


def _plan_customer_id(db: Session, *, plan_id: int, team_id: int) -> int:
    with db.no_autoflush:
        contract_id = db.query(PaymentPlan.contract_id).filter(
            PaymentPlan.id == plan_id, PaymentPlan.team_id == team_id,
        ).scalar()
    if contract_id is None:
        raise ValueError("回款计划不存在")
    return _contract_customer_id(db, contract_id=int(contract_id), team_id=team_id)


class PaymentPlanCRUD:
    def get_by_id(self, db: Session, plan_id: int, team_id: int | None = None) -> PaymentPlan | None:
        query = db.query(PaymentPlan).filter(PaymentPlan.id == plan_id)
        if team_id is not None:
            query = query.filter(PaymentPlan.team_id == team_id)
        return query.first()

    def get_by_contract_id(
        self, db: Session, contract_id: int, team_id: int | None = None, status: str | None = None
    ) -> list[PaymentPlan]:
        query = db.query(PaymentPlan).filter(PaymentPlan.contract_id == contract_id)

        if team_id is not None:
            query = query.filter(PaymentPlan.team_id == team_id)

        if status:
            query = query.filter(PaymentPlan.status == status)

        return query.order_by(PaymentPlan.due_date.asc()).all()

    def get_multi(
        self, db: Session, team_id: int, skip: int = 0, limit: int = 100, status: str | None = None
    ) -> tuple[list[PaymentPlan], int]:
        query = db.query(PaymentPlan).filter(PaymentPlan.team_id == team_id)

        if status:
            query = query.filter(PaymentPlan.status == status)

        total = query.count()
        plans = query.order_by(PaymentPlan.due_date.asc()).offset(skip).limit(limit).all()

        return plans, total

    def _base_plans_query(self, db: Session, team_id: int):
        from app.models.contract import Contract
        from app.models.customer import Customer
        from app.models.opportunity import Opportunity

        return (
            db.query(PaymentPlan)
            .join(
                Contract,
                and_(PaymentPlan.contract_id == Contract.id, Contract.team_id == team_id),
            )
            .outerjoin(
                Customer,
                and_(Contract.customer_id == Customer.id, Customer.team_id == team_id),
            )
            .outerjoin(
                Opportunity,
                and_(Contract.opportunity_id == Opportunity.id, Opportunity.team_id == team_id),
            )
            .options(
                contains_eager(PaymentPlan.contract).contains_eager(Contract.customer),
                contains_eager(PaymentPlan.contract).contains_eager(Contract.opportunity),
            )
            .filter(PaymentPlan.team_id == team_id)
        )

    def build_population_query(
        self,
        db: Session,
        *,
        team_id: int,
        status: str | None = None,
        status_exclude: str | None = None,
        owner_id: str | None = None,
        keyword: str | None = None,
        search: str | None = None,
        due_date_start: date | None = None,
        due_date_end: date | None = None,
        sort: str | None = None,
        order_by: str | None = None,
        order_dir: str | None = None,
        current_user_id: str | None = None,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
    ) -> Query[PaymentPlan]:
        from app.models.contract import Contract
        from app.models.customer import Customer
        from app.models.opportunity import Opportunity

        plans_query = self._base_plans_query(db, team_id)
        context = ListQueryContext(db=db, team_id=team_id, current_user_id=current_user_id)
        if uses_unified_list_query(filters=filters, sorts=sorts):
            if status:
                plans_query = plans_query.filter(PaymentPlan.status.in_(_split_csv(status)))
            if current_user_id:
                plans_query = plans_query.filter(Contract.owner_id == current_user_id)
            _, ordered = build_optional_list_query(
                plans_query, PAYMENT_PLANS_LIST_QUERY_CATALOG,
                filters=without_filter_field(filters, "status") if status else filters,
                sorts=sorts, context=context, search=search,
            )
            return ordered.order_by(PaymentPlan.id.asc())

        if status:
            plans_query = plans_query.filter(PaymentPlan.status.in_(_split_csv(status)))
        if current_user_id:
            plans_query = plans_query.filter(Contract.owner_id == current_user_id)
        plans_query = apply_search(plans_query, PAYMENT_PLANS_LIST_QUERY_CATALOG, search, context=context)
        if status_exclude:
            plans_query = plans_query.filter(PaymentPlan.status.notin_(_split_csv(status_exclude)))
        if due_date_start:
            plans_query = plans_query.filter(PaymentPlan.due_date >= due_date_start)
        if due_date_end:
            plans_query = plans_query.filter(PaymentPlan.due_date <= due_date_end)
        if owner_id:
            plans_query = plans_query.filter(Contract.owner_id.in_(_split_csv(owner_id)))
        if keyword and keyword.strip():
            like_keyword = f"%{keyword.strip()}%"
            plans_query = plans_query.filter(or_(
                PaymentPlan.stage_name.ilike(like_keyword),
                Contract.contract_name.ilike(like_keyword),
                Customer.account_name.ilike(like_keyword),
                Opportunity.opportunity_name.ilike(like_keyword),
            ))
        status_order = case(
            (PaymentPlan.status == PaymentPlanStatus.PENDING, 0),
            (PaymentPlan.status == PaymentPlanStatus.PARTIAL, 1),
            (PaymentPlan.status == PaymentPlanStatus.COMPLETED, 2),
            (PaymentPlan.status == PaymentPlanStatus.OVERDUE, 3),
            else_=99,
        )
        allowed = {
            "plan_number": PaymentPlan.plan_number,
            "stage_name": PaymentPlan.stage_name,
            "customer_name": Customer.account_name,
            "contract_name": Contract.contract_name,
            "planned_amount": PaymentPlan.planned_amount,
            "due_date": PaymentPlan.due_date,
            "status": status_order,
            "created_time": PaymentPlan.created_time,
        }
        clauses = []
        used: set[str] = set()
        for field, direction in _parse_sort(sort, order_by, order_dir):
            if field in used or field not in allowed:
                continue
            column = allowed[field]
            clauses.append(column.desc() if direction == "desc" else column.asc())
            used.add(field)
        if clauses:
            return plans_query.order_by(*clauses, PaymentPlan.id.desc())
        return plans_query.order_by(PaymentPlan.due_date.asc(), PaymentPlan.id.desc())

    def build_list_query(
        self,
        db: Session,
        *,
        team_id: int,
        status: str | None,
        current_user_id: str | None,
        search: str | None,
        filters: list[FilterCondition],
        sorts: list[SortCondition],
    ) -> Query[PaymentPlan]:
        """Return ordered payment plans without pagination."""
        return self.build_population_query(
            db,
            team_id=team_id,
            status=status,
            current_user_id=current_user_id,
            search=search,
            filters=filters,
            sorts=sorts,
        )

    def list_plans(
        self,
        db: Session,
        team_id: int,
        skip: int = 0,
        limit: int = 100,
        status: str | None = None,
        status_exclude: str | None = None,
        owner_id: str | None = None,
        keyword: str | None = None,
        search: str | None = None,
        due_date_start: date | None = None,
        due_date_end: date | None = None,
        sort: str | None = None,
        order_by: str | None = None,
        order_dir: str | None = None,
        current_user_id: str | None = None,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
    ) -> tuple[list[PaymentPlan], int]:
        plans_query = self.build_population_query(
            db,
            team_id=team_id,
            status=status,
            status_exclude=status_exclude,
            owner_id=owner_id,
            keyword=keyword,
            search=search,
            due_date_start=due_date_start,
            due_date_end=due_date_end,
            sort=sort,
            order_by=order_by,
            order_dir=order_dir,
            current_user_id=current_user_id,
            filters=filters,
            sorts=sorts,
        )
        total = plans_query.order_by(None).count()
        return plans_query.offset(skip).limit(limit).all(), total

    
    def _lock_contract(self, db: Session, contract_id: int) -> Contract:
        contract = (
            db.query(Contract)
            .filter(Contract.id == contract_id)
            .populate_existing()
            .with_for_update()
            .first()
        )
        if contract is None:
            raise ValueError("合同不存在")
        return contract

    def _existing_planned_total(
        self,
        db: Session,
        contract_id: int,
        exclude_plan_id: int | None = None,
    ) -> Decimal:
        plans = db.query(PaymentPlan).filter(PaymentPlan.contract_id == contract_id).all()
        for plan in plans:
            state = inspect(plan, raiseerr=False)
            if state is not None and not state.modified:
                db.refresh(plan)

        total = Decimal("0.00")
        for plan in plans:
            if exclude_plan_id is not None and getattr(plan, "id", None) == exclude_plan_id:
                continue
            total += as_money(plan.planned_amount)
        return total

    def _assert_planned_total_within_contract(self, contract: Contract, new_total: Decimal) -> None:
        contract_total = as_money(contract.total_amount)
        if new_total > contract_total:
            raise ValueError(
                f"回款计划总额({new_total})不能超过合同总额({contract_total})"
            )

    def create(self, db: Session, contract_id: int, obj_in: PaymentPlanCreate, team_id: int) -> PaymentPlan:
        _customer_id = _contract_customer_id(db, contract_id=contract_id, team_id=team_id)
        contract = self._lock_contract(db, contract_id)
        new_total = self._existing_planned_total(db, contract_id) + as_money(obj_in.planned_amount)
        self._assert_planned_total_within_contract(contract, new_total)

        # 生成计划编号
        plan_number = BusinessNumberGenerator.generate('PP', db)

        db_plan = PaymentPlan(
            contract_id=contract_id,
            team_id=team_id,
            plan_number=plan_number,
            deal_journey_id=contract.deal_journey_id,
            **obj_in.model_dump()
        )
        db.add(db_plan)
        db.flush()
        from app.models.deal_journey import DealJourneyEventType, DealJourneySourceType
        from app.services.deal_journey_service import deal_journey_service
        deal_journey_service.record_event(
            db,
            deal_journey_id=db_plan.deal_journey_id,
            team_id=team_id,
            customer_id=contract.customer_id,
            event_type=DealJourneyEventType.PAYMENT_PLAN_CREATED,
            source_type=DealJourneySourceType.PAYMENT_PLAN,
            source_id=db_plan.id,
            event_time=db_plan.created_time,
            summary=f"创建回款计划\uff1a{db_plan.stage_name}",
        )
        deal_journey_service.refresh_closure_status(db, db_plan.deal_journey_id)
        db.commit()
        db.refresh(db_plan)
        return db_plan

    def batch_create(
        self, db: Session, contract_id: int, plans_data: list[PaymentPlanCreate], creator_id: str, team_id: int,
        *, commit: bool = True,
    ) -> list[PaymentPlan]:
        from app.crud.customer import customer_crud
        from app.crud.user import user_crud
        from app.models.payment import PaymentPlan
        from app.services.operation_log_service import operation_log_service

        if not plans_data:
            return []
        _customer_id = _contract_customer_id(db, contract_id=contract_id, team_id=team_id)
        contract = self._lock_contract(db, contract_id)
        requested_total = sum((as_money(plan.planned_amount) for plan in plans_data), Decimal("0.00"))
        new_total = self._existing_planned_total(db, contract_id) + requested_total
        self._assert_planned_total_within_contract(contract, new_total)
        plans = []
        for plan_data in plans_data:
            # 生成计划编号
            plan_number = BusinessNumberGenerator.generate('PP', db)

            # Money precision from the start: the command path builds the response before a commit,
            # so a float straight from the request schema would meet the Decimal arithmetic of paid amounts.
            db_plan = PaymentPlan(
                contract_id=contract_id,
                team_id=team_id,
                plan_number=plan_number,
                deal_journey_id=contract.deal_journey_id,
                **{**plan_data.model_dump(), "planned_amount": as_money(plan_data.planned_amount)},
            )
            db.add(db_plan)
            db.flush()
            plans.append(db_plan)

        operator = user_crud.get_by_id(db, int(creator_id))
        operator_name = operator.name if operator else None

        customer = customer_crud.get_by_id(db, contract.customer_id)

        from app.models.deal_journey import DealJourneyEventType, DealJourneySourceType
        from app.services.deal_journey_service import deal_journey_service
        for plan in plans:
            deal_journey_service.record_event(
                db,
                deal_journey_id=plan.deal_journey_id,
                team_id=team_id,
                customer_id=contract.customer_id,
                event_type=DealJourneyEventType.PAYMENT_PLAN_CREATED,
                source_type=DealJourneySourceType.PAYMENT_PLAN,
                source_id=plan.id,
                event_time=plan.created_time,
                actor_id=creator_id,
                summary=f"创建回款计划\uff1a{plan.stage_name}",
            )
        deal_journey_service.refresh_closure_status(db, contract.deal_journey_id)

        operation_log_service.log(
            db=db,
            event_type="PAYMENT_PLAN_CREATED",
            event_action="CREATE",
            resource_type="CUSTOMER",
            resource_id=contract.customer_id,
            secondary_resource_type="CONTRACT",
            secondary_resource_id=contract_id,
            operator_id=creator_id,
            operator_name=operator_name,
            team_id=team_id,
            content={
                "contractNumber": contract.contract_number,
                "contractName": contract.contract_name,
                "planCount": len(plans),
                "totalPlannedAmount": float(requested_total),
                "customerId": contract.customer_id,
                "customerName": customer.account_name if customer else None
            },
            commit=False,
        )

        # False lets the caller commit the plans together with their command record (CRM-306).
        if commit:
            db.commit()
            for plan in plans:
                db.refresh(plan)

        return plans

    def update(self, db: Session, db_obj: PaymentPlan, obj_in: PaymentPlanUpdate) -> PaymentPlan:
        update_data = obj_in.model_dump(exclude_unset=True)
        _customer_id = _contract_customer_id(db, contract_id=db_obj.contract_id, team_id=db_obj.team_id)
        db.refresh(db_obj)
        contract = self._lock_contract(db, db_obj.contract_id)
        old_total = self._existing_planned_total(db, db_obj.contract_id)
        if "planned_amount" in update_data:
            new_total = (
                self._existing_planned_total(db, db_obj.contract_id, exclude_plan_id=db_obj.id)
                + as_money(update_data["planned_amount"])
            )
            if new_total > old_total:
                self._assert_planned_total_within_contract(contract, new_total)

        for field, value in update_data.items():
            setattr(db_obj, field, value)

        self.update_status(db, db_obj, commit=False)
        from app.crud.payment import payment_record_crud
        from app.services.deal_journey_service import deal_journey_service
        payment_record_crud._update_contract_payment_status(db, db_obj.contract_id, commit=False)
        deal_journey_service.refresh_closure_status(db, db_obj.deal_journey_id)

        db.commit()
        db.refresh(db_obj)
        return db_obj

    def delete(self, db: Session, plan_id: int, team_id: int) -> bool:
        with db.no_autoflush:
            customer_id = db.query(Contract.customer_id).join(
                PaymentPlan, PaymentPlan.contract_id == Contract.id,
            ).filter(PaymentPlan.id == plan_id, PaymentPlan.team_id == team_id,
                     Contract.team_id == team_id).scalar()
        if customer_id is None:
            return False
        plan = db.query(PaymentPlan).filter_by(id=plan_id, team_id=team_id).populate_existing().first()
        if not plan:
            return False
        if plan.payment_records:
            raise ValueError("存在关联的回款记录\uff0c无法删除")

        contract_id = plan.contract_id
        deal_journey_id = plan.deal_journey_id
        db.delete(plan)
        db.flush()
        from app.crud.payment import payment_record_crud
        from app.services.deal_journey_service import deal_journey_service
        payment_record_crud._update_contract_payment_status(db, contract_id, commit=False)
        deal_journey_service.refresh_closure_status(db, deal_journey_id)
        db.commit()
        return True
    
    def update_status(self, db: Session, plan: PaymentPlan, commit: bool = True) -> PaymentPlan:
        from app.models.payment import PaymentRecord
        
        _customer_id = _plan_customer_id(db, plan_id=int(plan.id), team_id=int(plan.team_id))
        if not inspect(plan).modified:
            db.refresh(plan)
        if plan.status == PaymentPlanStatus.INVALIDATED:
            return plan
        payment_records = db.query(PaymentRecord).filter(
            PaymentRecord.payment_plan_id == plan.id
        ).all()
        for record in payment_records:
            if not inspect(record).modified:
                db.refresh(record)

        total_paid = sum_approved_payment_amount(payment_records)
        planned = float(plan.planned_amount)
        if total_paid >= planned:
            new_status = PaymentPlanStatus.COMPLETED
        elif total_paid > 0:
            new_status = PaymentPlanStatus.PARTIAL
        elif plan.due_date < date.today():
            new_status = PaymentPlanStatus.OVERDUE
        else:
            new_status = PaymentPlanStatus.PENDING
        if plan.status != new_status:
            plan.status = new_status
        
        if commit:
            db.commit()
            db.refresh(plan)
        return plan
    
    def get_overdue_payments(self, db: Session, team_id: int) -> list[PaymentPlan]:
        from app.models.contract import Contract
        from app.models.customer import Customer
        from app.models.opportunity import Opportunity

        plans = db.query(PaymentPlan).filter(
            and_(
                PaymentPlan.team_id == team_id,
                PaymentPlan.due_date < date.today(),
                PaymentPlan.status.notin_([PaymentPlanStatus.COMPLETED, PaymentPlanStatus.INVALIDATED])
            )
        ).order_by(PaymentPlan.due_date.asc()).all()
        
        for plan in plans:
            contract = db.query(Contract).filter(Contract.id == plan.contract_id).first()
            if contract:
                plan.contract = contract
                if contract.customer_id:
                    customer = db.query(Customer).filter(Customer.id == contract.customer_id).first()
                    if customer:
                        contract.customer = customer
                if contract.opportunity_id:
                    opportunity = db.query(Opportunity).filter(Opportunity.id == contract.opportunity_id).first()
                    if opportunity:
                        contract.opportunity = opportunity
        
        return plans


class PaymentRecordIdempotencyConflict(ValueError):
    """同一幂等键被用于不同的回款登记请求。"""


class PaymentRecordIdempotentReplay(ValueError):
    """并发请求已完成同一回款登记\uff0c调用方应直接返回已有记录。"""

    def __init__(self, record: PaymentRecord):
        super().__init__("回款登记已完成")
        self.record = record


def payment_record_request_body(obj_in: PaymentRecordCreate) -> dict:
    """Serialize a create body without treating an absent composition as a new field.

    Older retries do not contain composition. Keeping a null value out of the
    fingerprint preserves those retries across this deploy.
    """
    payload = obj_in.model_dump(mode="json")
    if payload.get("composition") is None:
        payload.pop("composition", None)
    return payload


def payment_record_request_fingerprint(plan_id: int, obj_in: PaymentRecordCreate) -> str:
    """生成稳定的回款登记请求指纹\uff0c避免重试时重复写入或错用幂等键。"""
    payload = {"plan_id": plan_id, **payment_record_request_body(obj_in)}
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class PaymentRecordCRUD:
    def get_by_idempotency_key(
        self, db: Session, team_id: int, idempotency_key: str
    ) -> PaymentRecord | None:
        return (
            db.query(PaymentRecord)
            .filter(
                PaymentRecord.team_id == team_id,
                PaymentRecord.idempotency_key == idempotency_key,
            )
            .first()
        )

    def get_by_id(self, db: Session, record_id: int, team_id: int | None = None) -> PaymentRecord | None:
        query = db.query(PaymentRecord).filter(PaymentRecord.id == record_id)
        if team_id is not None:
            query = query.filter(PaymentRecord.team_id == team_id)
        return query.first()

    def get_by_plan_id(self, db: Session, plan_id: int, team_id: int | None = None) -> list[PaymentRecord]:
        query = db.query(PaymentRecord).filter(
            PaymentRecord.payment_plan_id == plan_id
        )
        if team_id is not None:
            query = query.filter(PaymentRecord.team_id == team_id)
        return query.order_by(PaymentRecord.payment_date.desc()).all()

    def _base_records_query(self, db: Session, team_id: int):
        from app.models.contract import Contract
        from app.models.customer import Customer
        from app.models.opportunity import Opportunity

        return (
            db.query(PaymentRecord)
            .join(PaymentPlan, PaymentRecord.payment_plan_id == PaymentPlan.id)
            .join(Contract, PaymentPlan.contract_id == Contract.id)
            .outerjoin(Customer, Contract.customer_id == Customer.id)
            .outerjoin(Opportunity, Contract.opportunity_id == Opportunity.id)
            .options(
                contains_eager(PaymentRecord.payment_plan).contains_eager(
                    PaymentPlan.contract
                ).contains_eager(
                    Contract.customer
                ),
                contains_eager(PaymentRecord.payment_plan).contains_eager(
                    PaymentPlan.contract
                ).contains_eager(
                    Contract.opportunity
                ),
                joinedload(PaymentRecord.approval),
            )
            .filter(PaymentRecord.team_id == team_id)
        )

    def _apply_record_scope(self, query, *, approval_status: str | None, current_user_id: str | None):
        from app.models.contract import Contract
        from app.services.payment_approval_status import (
            PaymentApprovalReadStatus,
            payment_approval_status_expression,
        )

        approval_expression = payment_approval_status_expression(ListQueryContext())
        approval_values = _split_csv(approval_status)
        if approval_values:
            predicates = []
            for value in approval_values:
                if value == PaymentApprovalReadStatus.UNCLASSIFIED:
                    predicates.append(approval_expression.is_(None))
                elif value in {
                    PaymentApprovalReadStatus.PENDING_SUBMIT,
                    PaymentApprovalReadStatus.PENDING_APPROVAL,
                    PaymentApprovalReadStatus.REJECTED,
                    PaymentApprovalReadStatus.APPROVED,
                }:
                    predicates.append(approval_expression == value)
            if predicates:
                query = query.filter(or_(*predicates))
        if current_user_id:
            query = query.filter(Contract.creator_id == current_user_id)
        return query

    def build_population_query(
        self,
        db: Session,
        *,
        team_id: int,
        contract_id: int | None = None,
        payment_plan_id: int | None = None,
        payment_date_start: date | None = None,
        payment_date_end: date | None = None,
        min_amount: float | None = None,
        actual_amount: float | None = None,
        creator_id: str | None = None,
        keyword: str | None = None,
        search: str | None = None,
        record_number: str | None = None,
        record_number_exclude: str | None = None,
        customer_name: str | None = None,
        customer_name_exclude: str | None = None,
        actual_payer_name: str | None = None,
        actual_payer_name_exclude: str | None = None,
        invoice_title_text: str | None = None,
        invoice_title_text_exclude: str | None = None,
        contract_name: str | None = None,
        contract_name_exclude: str | None = None,
        owner_name: str | None = None,
        owner_name_exclude: str | None = None,
        commission_member_name: str | None = None,
        commission_member_name_exclude: str | None = None,
        confirmation_status: str | None = None,
        confirmation_status_exclude: str | None = None,
        created_time_start: date | None = None,
        created_time_end: date | None = None,
        current_user_id: str | None = None,
        approval_status: str | None = None,
        approval_status_exclude: str | None = None,
        sort: str | None = None,
        order_by: str | None = None,
        order_dir: str | None = None,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
    ) -> Query[PaymentRecord]:
        from sqlalchemy.sql.elements import ColumnElement

        from app.models.contract import Contract
        from app.models.customer import Customer
        from app.models.invoice import InvoiceApplication
        from app.models.opportunity import Opportunity
        from app.models.user import User
        from app.services.payment_approval_status import (
            PaymentApprovalReadStatus,
            payment_approval_status_expression,
        )

        records_query = self._base_records_query(db, team_id)
        context = ListQueryContext(db=db, team_id=team_id, current_user_id=current_user_id)
        if uses_unified_list_query(filters=filters, sorts=sorts):
            records_query = self._apply_record_scope(
                records_query, approval_status=approval_status, current_user_id=current_user_id,
            )
            _, ordered = build_optional_list_query(
                records_query, PAYMENT_RECORDS_LIST_QUERY_CATALOG,
                filters=without_filter_field(filters, "approval_status") if approval_status else filters,
                sorts=sorts, context=context, search=search,
            )
            return ordered.order_by(PaymentRecord.id.asc())

        owner_id_expr = func.coalesce(Opportunity.owner_id, Contract.owner_id)
        has_invoice_table = inspect(db.bind).has_table(InvoiceApplication.__tablename__) if db.bind else True
        latest_invoice_title_expr = None
        if has_invoice_table:
            explicit_link = InvoiceApplication.payment_record_id == PaymentRecord.id
            latest_invoice_title_expr = db.query(InvoiceApplication.invoice_title_text).filter(
                InvoiceApplication.team_id == team_id,
                or_(
                    explicit_link,
                    and_(
                        InvoiceApplication.payment_record_id.is_(None),
                        InvoiceApplication.payment_plan_id == PaymentRecord.payment_plan_id,
                    ),
                ),
            ).order_by(
                case((explicit_link, 0), else_=1),
                InvoiceApplication.created_time.desc(),
                InvoiceApplication.id.desc(),
            ).limit(1).correlate(PaymentRecord).scalar_subquery()
        owner_name_expr = db.query(User.name).filter(
            User.id == cast(owner_id_expr, Integer),
        ).limit(1).correlate(Contract, Opportunity).scalar_subquery()

        approval_expression = payment_approval_status_expression(context)
        known_statuses = {
            PaymentApprovalReadStatus.PENDING_SUBMIT,
            PaymentApprovalReadStatus.PENDING_APPROVAL,
            PaymentApprovalReadStatus.REJECTED,
            PaymentApprovalReadStatus.APPROVED,
        }
        approval_values = _split_csv(approval_status)
        if approval_values:
            predicates = []
            for value in approval_values:
                if value == PaymentApprovalReadStatus.UNCLASSIFIED:
                    predicates.append(approval_expression.is_(None))
                elif value in known_statuses:
                    predicates.append(approval_expression == value)
            if predicates:
                records_query = records_query.filter(or_(*predicates))
        if current_user_id:
            records_query = records_query.filter(Contract.creator_id == current_user_id)
        records_query = apply_search(records_query, PAYMENT_RECORDS_LIST_QUERY_CATALOG, search, context=context)
        excluded_values = _split_csv(approval_status_exclude)
        if excluded_values:
            excluded = []
            for value in excluded_values:
                if value == PaymentApprovalReadStatus.UNCLASSIFIED:
                    excluded.append(approval_expression.is_not(None))
                elif value in known_statuses:
                    excluded.append(or_(
                        approval_expression.is_(None),
                        approval_expression != value,
                    ))
            if excluded:
                records_query = records_query.filter(and_(*excluded))
        if contract_id:
            records_query = records_query.filter(PaymentPlan.contract_id == contract_id)
        if payment_plan_id:
            records_query = records_query.filter(PaymentRecord.payment_plan_id == payment_plan_id)
        if payment_date_start:
            records_query = records_query.filter(PaymentRecord.payment_date >= payment_date_start)
        if payment_date_end:
            records_query = records_query.filter(PaymentRecord.payment_date <= payment_date_end)
        if min_amount:
            records_query = records_query.filter(PaymentRecord.actual_amount >= Decimal(str(min_amount)))
        if actual_amount is not None:
            records_query = records_query.filter(PaymentRecord.actual_amount == Decimal(str(actual_amount)))
        if creator_id:
            records_query = records_query.filter(PaymentRecord.creator_id == creator_id)
        if keyword and keyword.strip():
            like_keyword = f"%{keyword.strip()}%"
            predicates = [
                PaymentRecord.record_number.ilike(like_keyword),
                PaymentPlan.stage_name.ilike(like_keyword),
                Contract.contract_name.ilike(like_keyword),
                Customer.account_name.ilike(like_keyword),
                PaymentRecord.actual_payer_name.ilike(like_keyword),
                owner_name_expr.ilike(like_keyword),
                PaymentRecord.commission_member_name.ilike(like_keyword),
            ]
            if latest_invoice_title_expr is not None:
                predicates.append(latest_invoice_title_expr.ilike(like_keyword))
            records_query = records_query.filter(or_(*predicates))

        def apply_text(
            query: Query, expression: ColumnElement, include_value: str | None, exclude_value: str | None
        ) -> Query:
            if include_value and include_value.strip():
                query = query.filter(expression.ilike(f"%{include_value.strip()}%"))
            if exclude_value and exclude_value.strip():
                query = query.filter(or_(expression.is_(None), ~expression.ilike(f"%{exclude_value.strip()}%")))
            return query

        records_query = apply_text(records_query, PaymentRecord.record_number, record_number, record_number_exclude)
        records_query = apply_text(records_query, Customer.account_name, customer_name, customer_name_exclude)
        records_query = apply_text(
            records_query, PaymentRecord.actual_payer_name, actual_payer_name, actual_payer_name_exclude
        )
        if latest_invoice_title_expr is not None:
            records_query = apply_text(
                records_query, latest_invoice_title_expr, invoice_title_text, invoice_title_text_exclude
            )
        records_query = apply_text(records_query, Contract.contract_name, contract_name, contract_name_exclude)
        records_query = apply_text(records_query, owner_name_expr, owner_name, owner_name_exclude)
        records_query = apply_text(
            records_query, PaymentRecord.commission_member_name, commission_member_name, commission_member_name_exclude
        )
        confirmation_values = _split_csv(confirmation_status)
        if confirmation_values:
            records_query = records_query.filter(PaymentRecord.confirmation_status.in_(confirmation_values))
        confirmation_excluded = _split_csv(confirmation_status_exclude)
        if confirmation_excluded:
            records_query = records_query.filter(PaymentRecord.confirmation_status.notin_(confirmation_excluded))
        if created_time_start:
            records_query = records_query.filter(
                PaymentRecord.created_time >= datetime.combine(created_time_start, time.min)
            )
        if created_time_end:
            records_query = records_query.filter(
                PaymentRecord.created_time <= datetime.combine(created_time_end, time.max)
            )
        confirmation_order = case(
            (PaymentRecord.confirmation_status == PaymentConfirmationStatus.PENDING, 0),
            (PaymentRecord.confirmation_status == PaymentConfirmationStatus.CONFIRMED, 1),
            (PaymentRecord.confirmation_status == PaymentConfirmationStatus.DISPUTED, 2),
            else_=99,
        )
        allowed = {
            "record_number": PaymentRecord.record_number,
            "contract_name": Contract.contract_name,
            "customer_name": Customer.account_name,
            "actual_payer_name": PaymentRecord.actual_payer_name,
            "stage_name": PaymentPlan.stage_name,
            "actual_amount": PaymentRecord.actual_amount,
            "owner_name": owner_name_expr,
            "commission_member_name": PaymentRecord.commission_member_name,
            "payment_date": PaymentRecord.payment_date,
            "confirmation_status": confirmation_order,
            "created_time": PaymentRecord.created_time,
        }
        if latest_invoice_title_expr is not None:
            allowed["invoice_title_text"] = latest_invoice_title_expr
        clauses = []
        used: set[str] = set()
        for field, direction in _parse_sort(sort, order_by, order_dir):
            if field in used or field not in allowed:
                continue
            column = allowed[field]
            clauses.append(column.desc() if direction == "desc" else column.asc())
            used.add(field)
        if clauses:
            return records_query.order_by(*clauses, PaymentRecord.id.desc())
        return records_query.order_by(PaymentRecord.payment_date.desc(), PaymentRecord.id.desc())

    def build_list_query(
        self,
        db: Session,
        *,
        team_id: int,
        approval_status: str | None,
        current_user_id: str | None,
        search: str | None,
        filters: list[FilterCondition],
        sorts: list[SortCondition],
    ) -> Query[PaymentRecord]:
        """Return ordered payment records without pagination."""
        return self.build_population_query(
            db,
            team_id=team_id,
            approval_status=approval_status,
            current_user_id=current_user_id,
            search=search,
            filters=filters,
            sorts=sorts,
        )

    def list_records(
        self,
        db: Session,
        team_id: int,
        skip: int = 0,
        limit: int = 100,
        contract_id: int | None = None,
        payment_plan_id: int | None = None,
        payment_date_start: date | None = None,
        payment_date_end: date | None = None,
        min_amount: float | None = None,
        actual_amount: float | None = None,
        creator_id: str | None = None,
        keyword: str | None = None,
        search: str | None = None,
        record_number: str | None = None,
        record_number_exclude: str | None = None,
        customer_name: str | None = None,
        customer_name_exclude: str | None = None,
        actual_payer_name: str | None = None,
        actual_payer_name_exclude: str | None = None,
        invoice_title_text: str | None = None,
        invoice_title_text_exclude: str | None = None,
        contract_name: str | None = None,
        contract_name_exclude: str | None = None,
        owner_name: str | None = None,
        owner_name_exclude: str | None = None,
        commission_member_name: str | None = None,
        commission_member_name_exclude: str | None = None,
        confirmation_status: str | None = None,
        confirmation_status_exclude: str | None = None,
        created_time_start: date | None = None,
        created_time_end: date | None = None,
        current_user_id: str | None = None,
        approval_status: str | None = None,
        approval_status_exclude: str | None = None,
        sort: str | None = None,
        order_by: str | None = None,
        order_dir: str | None = None,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
    ) -> tuple[list[PaymentRecord], int]:
        records_query = self.build_population_query(
            db,
            team_id=team_id,
            contract_id=contract_id,
            payment_plan_id=payment_plan_id,
            payment_date_start=payment_date_start,
            payment_date_end=payment_date_end,
            min_amount=min_amount,
            actual_amount=actual_amount,
            creator_id=creator_id,
            keyword=keyword,
            search=search,
            record_number=record_number,
            record_number_exclude=record_number_exclude,
            customer_name=customer_name,
            customer_name_exclude=customer_name_exclude,
            actual_payer_name=actual_payer_name,
            actual_payer_name_exclude=actual_payer_name_exclude,
            invoice_title_text=invoice_title_text,
            invoice_title_text_exclude=invoice_title_text_exclude,
            contract_name=contract_name,
            contract_name_exclude=contract_name_exclude,
            owner_name=owner_name,
            owner_name_exclude=owner_name_exclude,
            commission_member_name=commission_member_name,
            commission_member_name_exclude=commission_member_name_exclude,
            confirmation_status=confirmation_status,
            confirmation_status_exclude=confirmation_status_exclude,
            created_time_start=created_time_start,
            created_time_end=created_time_end,
            current_user_id=current_user_id,
            approval_status=approval_status,
            approval_status_exclude=approval_status_exclude,
            sort=sort,
            order_by=order_by,
            order_dir=order_dir,
            filters=filters,
            sorts=sorts,
        )
        total = records_query.order_by(None).count()
        return records_query.offset(skip).limit(limit).all(), total
    
    def create(
        self,
        db: Session,
        plan_id: int,
        obj_in: PaymentRecordCreate,
        creator_id: str,
        creator_name: str,
        team_id: int,
        idempotency_key: str | None = None,
        commit: bool = True,
    ) -> PaymentRecord:
        from app.crud.customer import customer_crud
        from app.crud.user import user_crud
        from app.services.operation_log_service import operation_log_service

        fingerprint = payment_record_request_fingerprint(plan_id, obj_in)
        if idempotency_key:
            existing = self.get_by_idempotency_key(db, team_id, idempotency_key)
            if existing:
                if existing.idempotency_fingerprint != fingerprint:
                    raise PaymentRecordIdempotencyConflict("幂等键已用于其他回款登记请求")
                return existing

        _customer_id = _plan_customer_id(db, plan_id=plan_id, team_id=team_id)
        # 锁住计划及其已有记录,保证并发登记不能同时通过金额校验。
        plan = (
            db.query(PaymentPlan)
            .filter(PaymentPlan.id == plan_id, PaymentPlan.team_id == team_id)
            .with_for_update()
            .populate_existing()
            .first()
        )
        if not plan:
            raise ValueError("回款计划不存在")

        # 计划行锁释放前再次检查幂等键。并发请求可能在第一次查询时看不到
        # 已提交结果,但等待计划锁后必须复用第一笔记录,不能因金额已占满而误报超额。
        if idempotency_key:
            existing = self.get_by_idempotency_key(db, team_id, idempotency_key)
            if existing:
                if existing.idempotency_fingerprint != fingerprint:
                    raise PaymentRecordIdempotencyConflict("幂等键已用于其他回款登记请求")
                raise PaymentRecordIdempotentReplay(existing)

        records = (
            db.query(PaymentRecord.actual_amount)
            .filter(PaymentRecord.payment_plan_id == plan_id, PaymentRecord.team_id == team_id)
            .with_for_update()
            .all()
        )
        total_paid = sum((Decimal(str(amount)) for (amount,) in records), Decimal("0.00"))
        planned = Decimal(str(plan.planned_amount))
        requested_amount = Decimal(str(obj_in.actual_amount))

        if total_paid + requested_amount > planned:
            raise ValueError(
                f"回款金额超出计划\uff0c计划金额: {planned}\uff0c已登记: {total_paid}\uff0c本次: {requested_amount}"
            )
        # 生成记录编号
        record_number = BusinessNumberGenerator.generate('PAY', db)
        record_data = obj_in.model_dump()
        composition = record_data.pop("composition", None)
        if composition is None:
            record_data.update({
                "renewal_headcount": None,
                "renewal_amount": None,
                "expansion_headcount": None,
                "expansion_amount": None,
            })
        else:
            record_data.update({
                "renewal_headcount": composition["renewal"]["headcount"],
                "renewal_amount": composition["renewal"]["amount"],
                "expansion_headcount": composition["expansion"]["headcount"],
                "expansion_amount": composition["expansion"]["amount"],
            })
        if not record_data.get("actual_payer_name"):
            # 实际付款方默认取交易主体名称; 未指定主体时就是合同客户。
            from app.services.trade_party import effective_trade_party_id

            payer_customer_id = effective_trade_party_id(plan.contract) if plan.contract else None
            customer = customer_crud.get_by_id(db, payer_customer_id, team_id) if payer_customer_id else None
            record_data["actual_payer_name"] = customer.account_name if customer else None
        commission_member_id = str(record_data.pop("commission_member_id"))
        commission_member = user_crud.get_by_id(db, int(commission_member_id))

        db_record = PaymentRecord(
            payment_plan_id=plan_id,
            team_id=team_id,
            record_number=record_number,
            idempotency_key=idempotency_key,
            idempotency_fingerprint=fingerprint if idempotency_key else None,
            deal_journey_id=plan.deal_journey_id,
            **record_data,
            commission_member_id=commission_member_id,
            commission_member_name=commission_member.name if commission_member else None,
            creator_id=creator_id,
            creator_name=creator_name
        )
        db.add(db_record)
        db.flush()
        
        from app.crud.payment import payment_plan_crud
        payment_plan_crud.update_status(db, plan, commit=False)
        self._update_contract_payment_status(db, plan.contract_id, commit=False)

        # 审批创建成功时统一提交回款记录、计划/合同状态和审批实例;
        # 审批创建失败时由 API 层 rollback,避免留下无审批的半成功回款记录。
        self._auto_submit_approval(db, db_record, creator_id, creator_name)
        db.refresh(db_record)

        # 填充关联对象,避免 DetachedInstanceError
        db_record.payment_plan = plan
        if plan.contract:
            db_record.payment_plan.contract = plan.contract
        # 重新获取 contract 以确保所有属性可用
        contract = db.query(Contract).filter(Contract.id == plan.contract_id).first()
        if contract:
            db_record.payment_plan.contract = contract

            from app.models.deal_journey import DealJourneyEventType, DealJourneySourceType
            from app.services.deal_journey_service import deal_journey_service
            deal_journey_service.record_event(
                db,
                deal_journey_id=db_record.deal_journey_id,
                team_id=team_id,
                customer_id=contract.customer_id,
                event_type=DealJourneyEventType.PAYMENT_RECEIVED,
                source_type=DealJourneySourceType.PAYMENT_RECORD,
                source_id=db_record.id,
                event_time=db_record.created_time,
                actor_id=creator_id,
                summary=f"登记回款\uff1a{db_record.actual_amount}",
                metadata={
                    "confirmation_status": db_record.confirmation_status,
                    "payment_date": db_record.payment_date.isoformat() if db_record.payment_date else None,
                },
            )

            operator = user_crud.get_by_id(db, int(creator_id))
            operator_name_display = operator.name if operator else creator_name

            customer = customer_crud.get_by_id(db, contract.customer_id)

            operation_log_service.log(
                db=db,
                event_type="PAYMENT_RECEIVED",
                event_action="CREATE",
                resource_type="CUSTOMER",
                resource_id=contract.customer_id,
                secondary_resource_type="CONTRACT",
                secondary_resource_id=contract.id,
                operator_id=creator_id,
                operator_name=operator_name_display,
                team_id=team_id,
                content={
                    "contractNumber": contract.contract_number,
                    "contractName": contract.contract_name,
                    "actualAmount": float(db_record.actual_amount),
                    "paymentDate": db_record.payment_date.isoformat() if db_record.payment_date else None,
                    "commissionMemberId": db_record.commission_member_id,
                    "commissionMemberName": db_record.commission_member_name,
                    "customerId": contract.customer_id,
                    "customerName": customer.account_name if customer else None
                },
                commit=False,
            )

        # 回款记录、审批实例、计划/合同状态、旅程事件和操作日志在同一
        # 业务事务中提交;任一主流程失败都由调用方 rollback。
        if commit:
            db.commit()
        db.refresh(db_record)
        return db_record
    
    def update(self, db: Session, db_obj: PaymentRecord, obj_in: PaymentRecordUpdate) -> PaymentRecord:
        from app.crud.user import user_crud
        _customer_id = _plan_customer_id(
            db, plan_id=int(db_obj.payment_plan_id), team_id=int(db_obj.team_id),
        )
        db.refresh(db_obj)

        update_data = obj_in.model_dump(exclude_unset=True)
        composition_set = "composition" in update_data
        composition = update_data.pop("composition", None)
        commission_member_id = update_data.pop("commission_member_id", None)
        plan = None

        if "actual_amount" in update_data:
            # 锁住计划,串行化“修改金额 -> 重算累计金额”的关键区段。
            plan = (
                db.query(PaymentPlan)
                .filter(
                    PaymentPlan.id == db_obj.payment_plan_id,
                    PaymentPlan.team_id == db_obj.team_id,
                )
                .populate_existing()
                .with_for_update()
                .first()
            )
            if not plan:
                raise ValueError("回款计划不存在")
            records = (
                db.query(PaymentRecord.actual_amount)
                .filter(
                    PaymentRecord.payment_plan_id == db_obj.payment_plan_id,
                    PaymentRecord.team_id == db_obj.team_id,
                    PaymentRecord.id != db_obj.id,
                )
                .with_for_update()
                .all()
            )
            other_amount = sum((Decimal(str(amount)) for (amount,) in records), Decimal("0.00"))
            new_amount = Decimal(str(update_data["actual_amount"]))
            if other_amount + new_amount > Decimal(str(plan.planned_amount)):
                raise ValueError(
                    f"回款金额超出计划\uff0c计划金额: {plan.planned_amount}\uff0c其他已登记: {other_amount}\uff0c本次: {new_amount}"
                )
        for field, value in update_data.items():
            setattr(db_obj, field, value)

        if composition_set:
            if composition is None:
                db_obj.renewal_headcount = None
                db_obj.renewal_amount = None
                db_obj.expansion_headcount = None
                db_obj.expansion_amount = None
            else:
                db_obj.renewal_headcount = composition["renewal"]["headcount"]
                db_obj.renewal_amount = composition["renewal"]["amount"]
                db_obj.expansion_headcount = composition["expansion"]["headcount"]
                db_obj.expansion_amount = composition["expansion"]["amount"]
        from app.schemas.payment_composition import assert_record_composition_matches
        assert_record_composition_matches(db_obj)

        if commission_member_id is not None:
            commission_member_id = str(commission_member_id)
            commission_member = user_crud.get_by_id(db, int(commission_member_id))
            db_obj.commission_member_id = commission_member_id
            db_obj.commission_member_name = commission_member.name if commission_member else None

        from app.crud.payment import payment_plan_crud
        if plan is None:
            plan = db.query(PaymentPlan).filter(
                PaymentPlan.id == db_obj.payment_plan_id,
                PaymentPlan.team_id == db_obj.team_id,
            ).first()
        if plan:
            # 回款记录、计划状态、合同状态和成交旅程状态在一个事务中落库。
            payment_plan_crud.update_status(db, plan, commit=False)
            self._update_contract_payment_status(db, plan.contract_id, commit=False)
            # 测试数据/历史记录可能没有成交旅程;没有旅程时无需刷新,
            # 也不能让与回款更新无关的投影查询阻断主事务。
            if plan.deal_journey_id is not None:
                from app.services.deal_journey_service import deal_journey_service
                deal_journey_service.refresh_closure_status(db, plan.deal_journey_id)

        db.commit()
        db.refresh(db_obj)
        return db_obj
    
    def delete(self, db: Session, record_id: int, team_id: int) -> bool:
        with db.no_autoflush:
            plan_id = db.query(PaymentRecord.payment_plan_id).filter_by(
                id=record_id, team_id=team_id,
            ).scalar()
        if plan_id is None:
            return False
        _customer_id = _plan_customer_id(db, plan_id=int(plan_id), team_id=team_id)
        record = db.query(PaymentRecord).filter_by(id=record_id, team_id=team_id).populate_existing().first()
        if not record:
            return False


        assert_deletable_approval_resource(
            db,
            resource=record,
            business_type=BusinessType.PAYMENT,
            business_id=record_id,
            team_id=team_id,
            resource_name="回款登记",
            locked_business_statuses=(PaymentConfirmationStatus.CONFIRMED,),
        )
        plan_id = record.payment_plan_id
        db.delete(record)
        db.flush()

        from app.crud.payment import payment_plan_crud
        plan = db.query(PaymentPlan).filter(PaymentPlan.id == plan_id).first()
        if plan:
            payment_plan_crud.update_status(db, plan, commit=False)
            self._update_contract_payment_status(db, plan.contract_id, commit=False)
            # 历史回款记录可能没有成交旅程;删除回款本身不应依赖
            # 不存在的可选关联对象。
            if plan.deal_journey_id is not None:
                from app.services.deal_journey_service import deal_journey_service
                deal_journey_service.refresh_closure_status(db, plan.deal_journey_id)

        db.commit()
        return True
    
    def confirm_payment(
        self,
        db: Session,
        record_id: int,
        confirmer_id: str,
        confirmer_name: str,
        action: str,
        notes: str | None = None,
        invoice_application_ids: list[int] | None = None
    ) -> PaymentRecord | None:
        """
        [已废弃] 财务直接确认回款入账

        所有回款统一走审批流程\uff0c审批通过后自动确认入账\uff08adapter.on_approved\uff09。
        此方法已废弃\uff0c保留仅用于适配器内部调用\uff08PaymentRecordAdapter.on_approved\uff09。
        请勿直接调用此方法\uff0c使用审批中心进行审批操作。
        """
        from app.models.invoice import InvoiceApplication
        from app.models.payment import PaymentConfirmationStatus

        with db.no_autoflush:
            owner = db.query(PaymentRecord.team_id, PaymentRecord.payment_plan_id).filter(
                PaymentRecord.id == record_id,
            ).first()
        if not owner:
            return None

        team_id, plan_id = map(int, owner)
        _customer_id = _plan_customer_id(db, plan_id=plan_id, team_id=team_id)
        record = db.query(PaymentRecord).filter_by(id=record_id, team_id=team_id).populate_existing().first()
        if not record:
            return None
        if record.confirmation_status != PaymentConfirmationStatus.PENDING:
            raise ValueError("只能确认待确认状态的回款记录")

        if action not in ("confirm", "dispute"):
            raise ValueError("无效的确认操作")
        # action=dispute 已废弃(无实际业务使用)
        if action == "confirm":
            record.confirmation_status = PaymentConfirmationStatus.CONFIRMED
        elif action == "dispute":
            # DISPUTED 状态已废弃,此处仅保留向后兼容
            record.confirmation_status = PaymentConfirmationStatus.DISPUTED
        else:
            raise ValueError("无效的确认操作")

        record.confirmed_by = confirmer_id
        record.confirmed_by_name = confirmer_name
        record.confirmed_time = business_now()
        record.confirmation_notes = notes

        if invoice_application_ids:
            invoice_applications = db.query(InvoiceApplication).filter(
                InvoiceApplication.id.in_(invoice_application_ids)
            ).all()

            for inv_app in invoice_applications:
                if inv_app.payment_record_id is not None:
                    raise ValueError(f"发票申请 {inv_app.application_number} 已经关联了回款记录")

            for inv_app in invoice_applications:
                inv_app.payment_record_id = record_id

        from app.crud.payment import payment_plan_crud
        from app.services.deal_journey_service import deal_journey_service
        plan = db.query(PaymentPlan).filter(PaymentPlan.id == record.payment_plan_id).first()
        if plan:
            payment_plan_crud.update_status(db, plan, commit=False)
            self._update_contract_payment_status(db, plan.contract_id, commit=False)
            deal_journey_service.refresh_closure_status(db, plan.deal_journey_id)

        db.commit()
        db.refresh(record)
        return record
    
    def _update_contract_payment_status(self, db: Session, contract_id: int, commit: bool = True):
        from app.models.contract import Contract
        from app.models.payment import PaymentPlanStatus
        
        with db.no_autoflush:
            owner = db.query(Contract.team_id, Contract.customer_id).filter(Contract.id == contract_id).first()
        if not owner:
            return
        _team_id, _customer_id = map(int, owner)
        with db.no_autoflush:
            contract = db.query(Contract).filter(Contract.id == contract_id).first()
            plans = db.query(PaymentPlan).filter(PaymentPlan.contract_id == contract_id).all()
        if not inspect(contract).modified:
            db.refresh(contract, attribute_names=["payment_status", "total_paid_amount"])

        for plan in plans:
            if not inspect(plan).modified:
                db.refresh(plan)
            db.expire(plan, ["payment_records"])
        if not plans:
            payment_status = PaymentStatus.UNPAID
            total_paid = 0
        else:
            total_paid = sum(sum_approved_payment_amount(p.payment_records) for p in plans)
            total_planned = sum(float(p.planned_amount) for p in plans)
            has_overdue = any(p.status == PaymentPlanStatus.OVERDUE for p in plans)
            _all_completed = all(p.status == PaymentPlanStatus.COMPLETED for p in plans)

            if has_overdue:
                payment_status = PaymentStatus.OVERDUE
            elif total_paid >= total_planned:
                payment_status = PaymentStatus.COMPLETED
            elif total_paid > 0:
                payment_status = PaymentStatus.PARTIAL
            else:
                payment_status = PaymentStatus.UNPAID

        if contract.payment_status != payment_status or contract.total_paid_amount != total_paid:
            contract.payment_status = payment_status
            contract.total_paid_amount = total_paid
        if commit:
            db.commit()

    def _auto_submit_approval(self, db: Session, record: PaymentRecord, creator_id: str, creator_name: str):
        """
        登记回款后自动提交审批\uff08重构\uff1a统一走审批流程\uff09

        流程\uff1a
        1. 调用 match_flow_generic 匹配 PAYMENT 审批流程
        2. 未匹配 -> 报错\uff08强制走审批流程\uff09
        3. 匹配 -> create_approval_only 创建审批实例
        4. 由调用方在同一事务中完成提交\uff0c通知在 API 层异步发送

        注意\uff1a所有回款必须走审批流程\uff0c审批通过后自动确认入账。
        """
        from app.crud.approval import approval_crud, approval_flow_crud
        from app.models.approval import BusinessType

        # 匹配 PAYMENT 审批流程(金额=回款金额)
        flow, error_msg = approval_flow_crud.match_flow_generic(
            db,
            business_type=BusinessType.PAYMENT,
            team_id=record.team_id,
            amount=record.actual_amount,
            license_type=None
        )

        # 未匹配审批流时统一报错
        if flow is None:
            raise ValueError(error_msg or "未找到匹配的回款审批流程\uff0c请联系管理员配置完整的审批流程覆盖范围")

        # 与回款记录、计划/合同状态放在同一事务提交,避免出现“回款已写入但审批未创建”。
        approval = approval_crud.create_approval_only(
            db,
            business_type=BusinessType.PAYMENT,
            business_id=record.id,
            team_id=record.team_id,
            flow=flow,
            submitter_id=creator_id,
            submitter_name=creator_name,
        )
        from app.constants.approval_phase import ApprovalPhase
        from app.services.approval_adapter import get_adapter
        record.approval_phase = ApprovalPhase.PENDING_REVIEW.value
        get_adapter(BusinessType.PAYMENT).on_submit(db, record)
        db.flush()
        db.refresh(approval)

        # 注意:通知发送移至 API 层(异步上下文)
        # CRUD 层不再包含异步通知逻辑,避免 "no running event loop" 错误

        return approval


def query_pending_approval_me(db: Session, team_id: int, user_id: int | str) -> int:
    """查询当前用户可处理的待审批回款记录数量。"""
    from app.constants.business_types import BusinessType
    from app.models.approval import Approval, ApprovalStatus
    from app.services.approval_routing import current_approver_ids

    try:
        target_user_id = int(user_id)
    except (TypeError, ValueError):
        return 0

    approvals = (
        db.query(Approval)
        .join(PaymentRecord, Approval.business_id == PaymentRecord.id)
        .join(PaymentPlan, PaymentRecord.payment_plan_id == PaymentPlan.id)
        .filter(
            Approval.business_type == BusinessType.PAYMENT,
            Approval.team_id == team_id,
            Approval.status == ApprovalStatus.PENDING,
            PaymentRecord.team_id == team_id,
            PaymentPlan.team_id == team_id,
        )
        .all()
    )
    return sum(
        target_user_id in current_approver_ids(db, approval)
        for approval in approvals
    )


payment_plan_crud = PaymentPlanCRUD()
payment_record_crud = PaymentRecordCRUD()
