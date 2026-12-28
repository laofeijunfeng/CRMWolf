from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import case, exists, func, literal, or_, select

from app.core.list_query.catalog import ListQueryCatalog, ListQueryField
from app.core.list_query.catalogs.common import (
    collaborators_name_expression,
    collaborators_predicate,
    customer_license_status_expression,
    person_field,
    source_field,
    text_search_predicate,
    user_name_expression,
)
from app.core.list_query.days import days_between
from app.core.list_query.types import NUMBER_OPS_WITH_BETWEEN, JoinSpec, ListQueryContext, SortCondition
from app.models.contract import Contract
from app.models.customer import Contact, Customer, CustomerProduct
from app.models.customer_activity import CustomerActivity
from app.models.deployment import DeploymentInfo
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.models.procurement import ProcurementMethod
from app.models.product import Product
from app.models.sales_commitment import FollowUpTask, FollowUpTaskKind, FollowUpTaskStatus
from app.services.customer_analysis_rules import (
    APPROVED_PHASE,
    LOST_OPPORTUNITY,
    NO,
    OPEN_OPPORTUNITY,
    WON_OPPORTUNITY,
    YES,
    PaymentHealth,
    touchpoint_window_start,
    valid_contract_clause,
)
from app.services.customer_derived_status import (
    CustomerDerivedStatus,
    derived_status_expression,
    derived_status_predicate,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import InstrumentedAttribute
    from sqlalchemy.sql.elements import ColumnElement


# 客户跨模块分析列权限门禁（Q3=A，与 business_journeys.JOURNEY_METRIC_FIELD_PERMISSIONS 对称）：
# 无对应模块查看权限时，隐藏列、格值置空、拦截筛选/排序/导出，且不在列底汇总返回数值。
CUSTOMER_METRIC_FIELD_PERMISSIONS: dict[str, tuple[str, tuple[str, str]]] = {
    "open_opportunity_count": ("商机", ("opportunity:view:own", "opportunity:view:all")),
    "open_opportunity_amount": ("商机", ("opportunity:view:own", "opportunity:view:all")),
    "highest_opportunity_stage": ("商机", ("opportunity:view:own", "opportunity:view:all")),
    "won_opportunity_count": ("商机", ("opportunity:view:own", "opportunity:view:all")),
    "lost_opportunity_count": ("商机", ("opportunity:view:own", "opportunity:view:all")),
    "total_contract_amount": ("合同", ("contract:view:own", "contract:view:all")),
    "contract_count": ("合同", ("contract:view:own", "contract:view:all")),
    "last_contract_signed_date": ("合同", ("contract:view:own", "contract:view:all")),
    "total_paid_amount": ("回款", ("payment:view:own", "payment:view:all")),
    "pending_payment_amount": ("回款", ("payment:view:own", "payment:view:all")),
    "overdue_payment_amount": ("回款", ("payment:view:own", "payment:view:all")),
    "payment_health_status": ("回款", ("payment:view:own", "payment:view:all")),
}


def _customer_product_name_expression() -> ColumnElement[Any]:
    return (
        select(Product.name)
        .join(CustomerProduct, CustomerProduct.product_id == Product.id)
        .where(CustomerProduct.customer_id == Customer.id, CustomerProduct.team_id == Customer.team_id)
        .order_by(CustomerProduct.product_id)
        .limit(1)
        .scalar_subquery()
    )

def _primary_contact_expression(column: InstrumentedAttribute[Any]) -> ColumnElement[Any]:
    return (
        select(column)
        .where(
            Contact.customer_id == Customer.id,
            Contact.team_id == Customer.team_id,
            Contact.is_primary == 1,
        )
        .order_by(Contact.id.asc())
        .limit(1)
        .scalar_subquery()
    )


def _last_touchpoint_at_expression() -> ColumnElement[Any]:
    return (
        select(func.max(CustomerActivity.occurred_at))
        .where(
            CustomerActivity.team_id == Customer.team_id,
            CustomerActivity.customer_id == Customer.id,
        )
        .scalar_subquery()
    )


def _days_since_last_touchpoint_expression(context: ListQueryContext) -> ColumnElement[Any]:
    return days_between(_last_touchpoint_at_expression(), literal(context.business_now()))


def _last_touchpoint_kind_expression() -> ColumnElement[Any]:
    return (
        select(CustomerActivity.activity_kind)
        .where(
            CustomerActivity.team_id == Customer.team_id,
            CustomerActivity.customer_id == Customer.id,
        )
        .order_by(CustomerActivity.occurred_at.desc(), CustomerActivity.id.desc())
        .limit(1)
        .scalar_subquery()
    )


def _touchpoint_count_30d_expression(context: ListQueryContext) -> ColumnElement[Any]:
    return (
        select(func.count(CustomerActivity.id))
        .where(
            CustomerActivity.team_id == Customer.team_id,
            CustomerActivity.customer_id == Customer.id,
            CustomerActivity.occurred_at >= touchpoint_window_start(context.business_now()),
        )
        .scalar_subquery()
    )


def _avg_activity_score_30d_expression(context: ListQueryContext) -> ColumnElement[Any]:
    return (
        select(func.avg(CustomerActivity.effectiveness_score))
        .where(
            CustomerActivity.team_id == Customer.team_id,
            CustomerActivity.customer_id == Customer.id,
            CustomerActivity.occurred_at >= touchpoint_window_start(context.business_now()),
            CustomerActivity.effectiveness_score.isnot(None),
        )
        .scalar_subquery()
    )


def _has_overdue_followup_expression(context: ListQueryContext) -> ColumnElement[Any]:
    now = context.business_now()
    overdue_task = exists().where(
        FollowUpTask.team_id == Customer.team_id,
        FollowUpTask.customer_id == Customer.id,
        FollowUpTask.task_kind == FollowUpTaskKind.FOLLOW_UP,
        FollowUpTask.status == FollowUpTaskStatus.OPEN,
        FollowUpTask.due_at < now,
    )
    latest_next_follow = (
        select(CustomerActivity.next_follow_time)
        .where(
            CustomerActivity.team_id == Customer.team_id,
            CustomerActivity.customer_id == Customer.id,
        )
        .order_by(CustomerActivity.occurred_at.desc(), CustomerActivity.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    return case(
        (or_(overdue_task, latest_next_follow < now), literal(YES)),
        else_=literal(NO),
    )


def _days_until_license_expiry_expression(context: ListQueryContext) -> ColumnElement[Any]:
    return case(
        (or_(Customer.license_is_permanent.is_(True), Customer.license_expiry_date.is_(None)), None),
        else_=days_between(literal(context.business_today()), Customer.license_expiry_date),
    )


def _deployment_count_expression() -> ColumnElement[Any]:
    return (
        select(func.count(DeploymentInfo.id))
        .where(
            DeploymentInfo.team_id == Customer.team_id,
            DeploymentInfo.customer_id == Customer.id,
        )
        .scalar_subquery()
    )


def _opportunity_count_expression(status_value: int) -> ColumnElement[Any]:
    return (
        select(func.count(Opportunity.id))
        .where(
            Opportunity.team_id == Customer.team_id,
            Opportunity.customer_id == Customer.id,
            Opportunity.status == status_value,
        )
        .scalar_subquery()
    )


def _open_opportunity_amount_expression() -> ColumnElement[Any]:
    return (
        select(func.coalesce(func.sum(Opportunity.total_amount), 0))
        .where(
            Opportunity.team_id == Customer.team_id,
            Opportunity.customer_id == Customer.id,
            Opportunity.status == OPEN_OPPORTUNITY,
        )
        .scalar_subquery()
    )


def _highest_opportunity_stage_expression() -> ColumnElement[Any]:
    return (
        select(Opportunity.current_stage_name)
        .where(
            Opportunity.team_id == Customer.team_id,
            Opportunity.customer_id == Customer.id,
            Opportunity.status == OPEN_OPPORTUNITY,
        )
        .order_by(
            func.coalesce(Opportunity.current_win_probability, Opportunity.win_probability).desc(),
            Opportunity.id.desc(),
        )
        .limit(1)
        .scalar_subquery()
    )


def _contract_count_expression() -> ColumnElement[Any]:
    return (
        select(func.count(Contract.id))
        .where(
            Contract.team_id == Customer.team_id,
            Contract.customer_id == Customer.id,
            valid_contract_clause(),
        )
        .scalar_subquery()
    )


def _total_contract_amount_expression() -> ColumnElement[Any]:
    return (
        select(func.coalesce(func.sum(Contract.total_amount), 0))
        .where(
            Contract.team_id == Customer.team_id,
            Contract.customer_id == Customer.id,
            valid_contract_clause(),
        )
        .scalar_subquery()
    )


def _last_contract_signed_date_expression() -> ColumnElement[Any]:
    return (
        select(func.max(Contract.signing_date))
        .where(
            Contract.team_id == Customer.team_id,
            Contract.customer_id == Customer.id,
            valid_contract_clause(),
        )
        .scalar_subquery()
    )


def _total_paid_amount_expression() -> ColumnElement[Any]:
    return (
        select(func.coalesce(func.sum(Contract.total_paid_amount), 0))
        .where(
            Contract.team_id == Customer.team_id,
            Contract.customer_id == Customer.id,
            valid_contract_clause(),
        )
        .scalar_subquery()
    )


def _pending_payment_amount_expression() -> ColumnElement[Any]:
    return (
        select(
            func.coalesce(
                func.sum(
                    func.coalesce(Contract.total_amount, 0) - func.coalesce(Contract.total_paid_amount, 0)
                ),
                0,
            )
        )
        .where(
            Contract.team_id == Customer.team_id,
            Contract.customer_id == Customer.id,
            valid_contract_clause(),
        )
        .scalar_subquery()
    )


def _overdue_payment_amount_expression() -> ColumnElement[Any]:
    approved_paid = (
        select(func.coalesce(func.sum(PaymentRecord.actual_amount), 0))
        .where(
            PaymentRecord.team_id == PaymentPlan.team_id,
            PaymentRecord.payment_plan_id == PaymentPlan.id,
            PaymentRecord.approval_phase == APPROVED_PHASE,
        )
        .scalar_subquery()
    )
    return (
        select(func.coalesce(func.sum(PaymentPlan.planned_amount - approved_paid), 0))
        .select_from(PaymentPlan)
        .join(Contract, Contract.id == PaymentPlan.contract_id)
        .where(
            Contract.team_id == Customer.team_id,
            Contract.customer_id == Customer.id,
            valid_contract_clause(),
            PaymentPlan.team_id == Customer.team_id,
            PaymentPlan.status == PaymentPlanStatus.OVERDUE,
        )
        .scalar_subquery()
    )


def _payment_health_status_expression() -> ColumnElement[Any]:
    return case(
        (_overdue_payment_amount_expression() > 0, literal(PaymentHealth.OVERDUE)),
        (_pending_payment_amount_expression() > 0, literal(PaymentHealth.PENDING)),
        (_contract_count_expression() > 0, literal(PaymentHealth.COMPLETED)),
        else_=literal(PaymentHealth.NONE),
    )


def _contact_count_expression() -> ColumnElement[Any]:
    return (
        select(func.count(Contact.id))
        .where(
            Contact.team_id == Customer.team_id,
            Contact.customer_id == Customer.id,
        )
        .scalar_subquery()
    )


def _has_decision_maker_expression() -> ColumnElement[Any]:
    return case(
        (
            exists().where(
                Contact.team_id == Customer.team_id,
                Contact.customer_id == Customer.id,
                Contact.is_decision_maker == 1,
            ),
            literal(YES),
        ),
        else_=literal(NO),
    )


CUSTOMERS_LIST_QUERY_CATALOG = ListQueryCatalog(
    name="customers",
    fields=[
        ListQueryField(key="account_name", type="text", expression=Customer.account_name),
        ListQueryField(key="primary_contact_name", type="text", expression=_primary_contact_expression(Contact.name)),
        ListQueryField(
            key="primary_contact_mobile", type="text", expression=_primary_contact_expression(Contact.mobile)
        ),
        person_field("owner_id", Customer.owner_id),
        ListQueryField(
            key="collaborators",
            type="text",
            expression_builder=lambda _ctx: collaborators_name_expression(),
            predicate_builder=collaborators_predicate,
        ),
        ListQueryField(
            key="city",
            type="text",
            expression=Customer.city,
            allowed_ops=["eq", "neq", "contains", "not_contains", "in", "is_empty", "is_not_empty"],
        ),
        ListQueryField(key="company_scale", type="enum", expression=Customer.company_scale),
        ListQueryField(
            key="status",
            type="enum",
            enum_type=CustomerDerivedStatus,
            enum_persist="value",
            expression_builder=lambda _ctx: derived_status_expression(),
            predicate_builder=derived_status_predicate,
            allowed_ops=["eq", "neq", "in", "not_in"],
        ),
        ListQueryField(
            key="license_status",
            type="enum",
            expression_builder=customer_license_status_expression,
        ),
        ListQueryField(
            key="license_authorized_users",
            type="number",
            expression=Customer.license_authorized_users,
        ),
        ListQueryField(
            key="license_expiry_date",
            type="date",
            expression=Customer.license_expiry_date,
            date_kind="date",
            null_present_expression_builder=lambda _ctx: Customer.license_is_permanent,
        ),
        ListQueryField(
            key="default_procurement_method",
            type="text",
            expression=ProcurementMethod.name,
            joins=[
                JoinSpec(
                    key="default_procurement_method",
                    target=ProcurementMethod,
                    onclause=Customer.default_procurement_method_id == ProcurementMethod.id,
                    isouter=True,
                )
            ],
        ),
        ListQueryField(key="industry", type="enum", expression=Customer.industry),
        ListQueryField(key="product_name", type="text", expression=_customer_product_name_expression()),
        source_field(filter_column=Customer.source_id, sort_column=Customer.source),
        ListQueryField(
            key="creator",
            type="text",
            expression=user_name_expression(Customer.creator_id),
        ),
        ListQueryField(key="created_time", type="date", expression=Customer.created_time),
        ListQueryField(
            key="last_modified_time",
            type="date",
            expression=Customer.last_modified_time,
        ),
        ListQueryField(key="returned_time", type="date", expression=Customer.returned_time),
        # 触达热度 (6)
        ListQueryField(
            key="last_touchpoint_at",
            type="date",
            date_kind="datetime",
            expression=_last_touchpoint_at_expression(),
            nulls_last=True,
        ),
        ListQueryField(
            key="days_since_last_touchpoint",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression_builder=_days_since_last_touchpoint_expression,
            nulls_last=True,
        ),
        ListQueryField(
            key="last_touchpoint_kind",
            type="enum",
            expression=_last_touchpoint_kind_expression(),
        ),
        ListQueryField(
            key="touchpoint_count_30d",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression_builder=_touchpoint_count_30d_expression,
        ),
        ListQueryField(
            key="avg_activity_score_30d",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression_builder=_avg_activity_score_30d_expression,
        ),
        ListQueryField(
            key="has_overdue_followup",
            type="enum",
            expression_builder=_has_overdue_followup_expression,
        ),
        # 授权与续费 (2)
        ListQueryField(
            key="days_until_license_expiry",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression_builder=_days_until_license_expiry_expression,
            null_present_expression_builder=lambda _ctx: Customer.license_is_permanent,
        ),
        ListQueryField(
            key="deployment_count",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression=_deployment_count_expression(),
        ),
        # 商机转化 (5)
        ListQueryField(
            key="open_opportunity_count",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression=_opportunity_count_expression(OPEN_OPPORTUNITY),
        ),
        ListQueryField(
            key="open_opportunity_amount",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression=_open_opportunity_amount_expression(),
        ),
        ListQueryField(
            key="highest_opportunity_stage",
            type="text",
            expression=_highest_opportunity_stage_expression(),
        ),
        ListQueryField(
            key="won_opportunity_count",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression=_opportunity_count_expression(WON_OPPORTUNITY),
        ),
        ListQueryField(
            key="lost_opportunity_count",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression=_opportunity_count_expression(LOST_OPPORTUNITY),
        ),
        # 合同与回款 (7)
        ListQueryField(
            key="total_contract_amount",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression=_total_contract_amount_expression(),
        ),
        ListQueryField(
            key="contract_count",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression=_contract_count_expression(),
        ),
        ListQueryField(
            key="last_contract_signed_date",
            type="date",
            date_kind="date",
            expression=_last_contract_signed_date_expression(),
        ),
        ListQueryField(
            key="total_paid_amount",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression=_total_paid_amount_expression(),
        ),
        ListQueryField(
            key="pending_payment_amount",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression=_pending_payment_amount_expression(),
        ),
        ListQueryField(
            key="overdue_payment_amount",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression=_overdue_payment_amount_expression(),
        ),
        ListQueryField(
            key="payment_health_status",
            type="enum",
            expression=_payment_health_status_expression(),
        ),
        # 关系覆盖 (2)
        ListQueryField(
            key="contact_count",
            type="number",
            allowed_ops=NUMBER_OPS_WITH_BETWEEN,
            expression=_contact_count_expression(),
        ),
        ListQueryField(
            key="has_decision_maker",
            type="enum",
            expression=_has_decision_maker_expression(),
        ),
    ],
    default_sorts=[SortCondition(field="created_time", direction="desc")],
    search_predicate=text_search_predicate(
        _customer_product_name_expression(),
        include_customer_identity_terms=True,
    ),
)
