from __future__ import annotations

from app.core.list_query.catalog import ListQueryCatalog, ListQueryField
from app.core.list_query.catalogs.common import (
    follow_up_content_expression,
    follow_up_customer_name_expression,
    follow_up_linked_entity_type_expression,
    follow_up_product_name_expression,
    follow_up_status_label_expression,
    person_field,
    text_search_predicate,
    user_name_expression,
)
from app.core.list_query.types import SortCondition
from app.models.sales_commitment import FollowUpTask

FOLLOW_UP_TASKS_LIST_QUERY_CATALOG = ListQueryCatalog(
    name="follow_up_tasks",
    fields=[
        ListQueryField(
            key="task_kind",
            type="enum",
            expression=FollowUpTask.task_kind,
        ),
        ListQueryField(
            key="business_type",
            type="enum",
            expression=FollowUpTask.business_type,
        ),
        ListQueryField(
            key="customer_name",
            type="text",
            expression=follow_up_customer_name_expression(),
        ),
        ListQueryField(
            key="linked_entity_type",
            type="enum",
            expression=follow_up_linked_entity_type_expression(),
        ),
        ListQueryField(
            key="product_name",
            type="text",
            expression=follow_up_product_name_expression(),
        ),
        ListQueryField(
            key="tracking_content",
            type="text",
            expression=follow_up_content_expression(),
        ),
        person_field(
            "owner_id",
            FollowUpTask.owner_id,
            sort_expression=user_name_expression(FollowUpTask.owner_id),
        ),
        person_field(
            "creator_id",
            FollowUpTask.creator_id,
            sort_expression=user_name_expression(FollowUpTask.creator_id),
        ),
        ListQueryField(
            key="status_label",
            type="enum",
            expression=follow_up_status_label_expression(),
        ),
        ListQueryField(
            key="tracking_time",
            type="date",
            expression=FollowUpTask.due_at,
        ),
    ],
    default_sorts=[SortCondition(field="tracking_time", direction="asc")],
    search_predicate=text_search_predicate(
        follow_up_customer_name_expression(),
        follow_up_content_expression(),
    ),
)
