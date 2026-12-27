from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import func

from app.core.list_query.catalog import ListQueryCatalog, ListQueryField
from app.core.list_query.catalogs.common import person_field, text_search_predicate
from app.core.list_query.errors import ListQueryError
from app.core.list_query.types import NUMBER_OPS_WITH_BETWEEN
from app.models.customer import Customer
from app.models.deal_journey import CustomerDealJourney
from app.models.opportunity import Opportunity
from app.models.product import Product
from app.services.journey_metric_rules import MetricColumn, journey_metric_expression

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.sql.elements import ColumnElement

    from app.core.list_query.types import ListQueryContext

# 旅程三个派生指标的筛排字段与它们依赖的查看权限：没有对应权限时，按该字段筛选或排序会被拒绝，
# 否则筛选结果本身就会泄露看不到的金额。
JOURNEY_METRIC_FIELD_PERMISSIONS: dict[str, tuple[str, tuple[str, str]]] = {
    "contract_amount": ("合同金额", ("contract:view:own", "contract:view:all")),
    "payment_remaining_amount": ("待回款金额", ("payment:view:own", "payment:view:all")),
    "payment_progress": ("回款进度", ("payment:view:own", "payment:view:all")),
}


def _derived_stage_predicate(
    _condition: object, _field: object, _context: object, _parsed_value: object
) -> None:
    """Advertise derived-stage operators; the query service applies them in Python."""
    return None


def _derived_progress_predicate(
    _condition: object, _field: object, _context: object, _parsed_value: object
) -> None:
    """Advertise derived-progress operators; the query service applies them in Python."""
    return None


def _journey_metric_builder(column: MetricColumn) -> Callable[[ListQueryContext], ColumnElement[Any]]:
    """The same caliber SQL the page and the assistant read, scoped to the request's team."""

    def build(context: ListQueryContext) -> ColumnElement[Any]:
        if context.team_id is None:
            raise ListQueryError("业务旅程的金额筛选需要团队上下文")
        return journey_metric_expression(column, context.team_id)

    return build


def _metric_field(key: str, *, ops: tuple[str, ...] | None = None) -> ListQueryField:
    return ListQueryField(
        key=key,
        type="number",
        allowed_ops=ops,
        expression_builder=_journey_metric_builder(cast("MetricColumn", key)),
        nulls_last=True,
    )


BUSINESS_JOURNEYS_LIST_QUERY_CATALOG = ListQueryCatalog(
    name="business_journeys",
    fields=[
        ListQueryField(
            key="journey_name",
            type="text",
            expression=CustomerDealJourney.name,
        ),
        ListQueryField(
            key="customer_name",
            type="text",
            expression=Customer.account_name,
        ),
        ListQueryField(
            key="stage",
            type="enum",
            allowed_ops=("eq", "neq", "in", "not_in"),
            predicate_builder=_derived_stage_predicate,
        ),
        ListQueryField(
            key="cumulative_progress_percent",
            type="number",
            allowed_ops=("between",),
            predicate_builder=_derived_progress_predicate,
        ),
        person_field(
            "owner_id",
            func.coalesce(Opportunity.owner_id, Customer.owner_id),
        ),
        ListQueryField(
            key="amount",
            type="number",
            expression=func.coalesce(
                Opportunity.total_amount,
                0,
            ),
        ),
        _metric_field("contract_amount"),
        _metric_field("payment_remaining_amount"),
        _metric_field("payment_progress", ops=NUMBER_OPS_WITH_BETWEEN),
        ListQueryField(
            key="purchase_type",
            type="enum",
            expression=Opportunity.purchase_type,
        ),
        ListQueryField(
            key="product_name",
            type="text",
            expression=Product.name,
        ),
        ListQueryField(
            key="last_event_at",
            type="date",
            expression=CustomerDealJourney.last_event_at,
        ),
        ListQueryField(
            key="started_at",
            type="date",
            expression=CustomerDealJourney.started_at,
        ),
        ListQueryField(
            key="created_time",
            type="date",
            expression=Opportunity.created_time,
        ),
        ListQueryField(
            key="expected_closing_date",
            type="date",
            expression=Opportunity.expected_closing_date,
            date_kind="date",
        ),
        ListQueryField(
            key="status",
            type="enum",
            expression=CustomerDealJourney.status,
        ),
    ],
    search_predicate=text_search_predicate(
        CustomerDealJourney.name,
        Opportunity.opportunity_name,
        Product.name,
        include_customer_identity_terms=True,
    ),
)


__all__ = ["BUSINESS_JOURNEYS_LIST_QUERY_CATALOG", "JOURNEY_METRIC_FIELD_PERMISSIONS"]
