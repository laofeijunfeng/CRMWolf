from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

from app.core.list_query import FilterCondition, ListQueryContext, SortCondition, apply_search
from app.core.list_query.catalogs import FOLLOW_UP_TASKS_LIST_QUERY_CATALOG
from app.crud.customer_member import ACCESS_LEVEL_RANK
from app.crud.permission import permission_crud
from app.crud.product_intent import product_intent_payloads_by_owner
from app.crud.sales_commitment import follow_up_task_confirmation_case_crud, follow_up_task_crud
from app.models.customer import Customer, CustomerMember, CustomerProduct
from app.models.customer_activity import CustomerActivity
from app.models.internal_discussion import InternalDiscussion
from app.models.sales_commitment import (
    FollowUpTask,
    FollowUpTaskBusinessType,
    FollowUpTaskKind,
    FollowUpTaskLinkedEntityType,
    FollowUpTaskSourceType,
    FollowUpTaskStatus,
)
from app.models.user import User
from app.services.collaboration_todo_service import can_user_operate_task
from app.services.entity_access_service import entity_access_service
from app.services.follow_up_task_query_intent import (
    extract_follow_up_task_semantic_query_text,
    normalize_follow_up_task_retrieval_mode,
)
from app.services.follow_up_task_semantic_evidence_service import (
    FollowUpTaskSemanticEvidenceService,
    follow_up_task_semantic_evidence_service,
)
from app.services.work_summary_service import work_summary_service
from app.services.write_policy import WRITE_PERMISSIONS

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.sales_commitment import FollowUpTaskConfirmationCase


from app.utils.time import (
    FOLLOW_UP_TASK_DUE_WINDOW_OVERDUE,
    business_now,
    calculate_follow_up_task_due_window,
)

FOLLOW_UP_TASK_QUERY_STATUSES = {
    "open": [FollowUpTaskStatus.OPEN],
    "needs_confirm": [FollowUpTaskStatus.OPEN],
    "assigned_by_me": [FollowUpTaskStatus.OPEN],
    "completed": [FollowUpTaskStatus.COMPLETED],
    "cancelled": [FollowUpTaskStatus.CANCELLED],
    "all": None,
}
FOLLOW_UP_TASK_QUERY_KINDS = {
    "all": None,
    "follow_up": FollowUpTaskKind.FOLLOW_UP,
    "collaboration": FollowUpTaskKind.COLLABORATION,
}
FOLLOW_UP_TASK_BUSINESS_TYPES = set(FollowUpTaskBusinessType.ALL)
FOLLOW_UP_TASK_OWNER_SCOPES = {"mine", "customer"}
_COLLAB_SOURCE_PREFIX = {
    FollowUpTaskLinkedEntityType.LEAD: "线索抽屉",
    FollowUpTaskLinkedEntityType.CUSTOMER: "客户抽屉",
    FollowUpTaskLinkedEntityType.OPPORTUNITY: "商机抽屉",
    FollowUpTaskLinkedEntityType.CONTRACT: "合同抽屉",
    FollowUpTaskLinkedEntityType.PAYMENT_PLAN: "回款计划",
    FollowUpTaskLinkedEntityType.INVOICE: "发票抽屉",
    FollowUpTaskLinkedEntityType.DEAL_JOURNEY: "业务旅程",
}

class FollowUpTaskConfirmationReadRepository(Protocol):
    def list_pending_for_tasks(
        self,
        db: Session,
        *,
        team_id: int,
        owner_id: str,
        task_ids: list[int],
    ) -> list[FollowUpTaskConfirmationCase]: ...


class FollowUpTaskQueryService:
    def __init__(
        self,
        *,
        semantic_evidence_service: FollowUpTaskSemanticEvidenceService | None = None,
        confirmation_read_repository: FollowUpTaskConfirmationReadRepository = (
            follow_up_task_confirmation_case_crud
        ),
    ) -> None:
        self.semantic_evidence_service = semantic_evidence_service or follow_up_task_semantic_evidence_service
        self.confirmation_read_repository = confirmation_read_repository

    def list_tasks(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        status: str = "open",
        due_window: str | None = None,
        customer_public_id: str | None = None,
        owner_scope: str = "mine",
        task_kind: str = "all",
        business_type: str | None = None,
        linked_entity_type: str | None = None,
        linked_entity_id: str | None = None,
        journey_chain_id: str | None = None,
        query_text: str | None = None,
        retrieval_mode: str | None = None,
        search: str | None = None,
        skip: int = 0,
        limit: int = 50,
        filters: list[FilterCondition] | None = None,
        sorts: list[SortCondition] | None = None,
    ) -> dict[str, Any]:
        statuses = self._normalize_status(status)
        normalized_task_kind = self._normalize_task_kind(task_kind)
        normalized_business_type = self._normalize_business_type(business_type)
        normalized_entity_type: str | None = None
        resolved_entity_id: int | None = None
        resolved_journey_chain = None

        if journey_chain_id is not None and str(journey_chain_id).strip():
            journey_context = entity_access_service.resolve_entity(
                db,
                team_id=team_id,
                entity_type=FollowUpTaskLinkedEntityType.DEAL_JOURNEY,
                entity_identifier=journey_chain_id,
            )
            if journey_context is None:
                raise ValueError("业务旅程不存在")
            if not entity_access_service.user_can_view_context(
                db,
                team_id=team_id,
                user_id=user_id,
                context=journey_context,
            ):
                raise PermissionError("无权查看该业务旅程")
            resolved_journey_chain = entity_access_service.resolve_journey_chain_entity_ids(
                db,
                team_id=team_id,
                journey_identifier=journey_context.entity_id,
            )
        elif linked_entity_type is not None or linked_entity_id is not None:
            if not linked_entity_type or not linked_entity_id:
                raise ValueError("linked_entity_type 和 linked_entity_id 必须同时提供")
            entity_context = entity_access_service.resolve_entity(
                db,
                team_id=team_id,
                entity_type=linked_entity_type,
                entity_identifier=linked_entity_id,
            )
            if entity_context is None:
                raise ValueError("关联单据不存在")
            if not entity_access_service.user_can_view_context(
                db,
                team_id=team_id,
                user_id=user_id,
                context=entity_context,
            ):
                raise PermissionError("无权查看该关联单据")
            normalized_entity_type = entity_context.entity_type
            resolved_entity_id = entity_context.entity_id

        customer = self._resolve_visible_customer(db, team_id=team_id, user_id=user_id, public_id=customer_public_id)
        if owner_scope not in FOLLOW_UP_TASK_OWNER_SCOPES:
            raise ValueError("未知任务归属范围")
        if (
            owner_scope == "customer"
            and customer is None
            and resolved_entity_id is None
            and resolved_journey_chain is None
        ):
            raise ValueError("customer 范围查询必须提供 customer_id")

        semantic_evidence_by_task_id: dict[str, list[dict[str, Any]]] = {}
        semantic_retrieval = self._semantic_retrieval_not_attempted()
        semantic_task_public_ids: list[str] | None = None
        clean_query_text = query_text.strip() if isinstance(query_text, str) else ""
        semantic_query_text = extract_follow_up_task_semantic_query_text(clean_query_text)
        normalized_retrieval_mode = normalize_follow_up_task_retrieval_mode(retrieval_mode, clean_query_text)
        query_text_ignored_reason = None
        if normalized_retrieval_mode == "structured" and clean_query_text:
            query_text_ignored_reason = "structured_retrieval_mode"
        if (
            resolved_entity_id is None
            and resolved_journey_chain is None
            and normalized_retrieval_mode == "semantic_filter"
            and semantic_query_text
        ):
            semantic_result = self.semantic_evidence_service.recall(
                db,
                team_id=team_id,
                query_text=semantic_query_text,
                limit=limit,
            )
            semantic_retrieval = semantic_result.retrieval_event
            semantic_evidence_by_task_id = semantic_result.evidence_by_task_public_id
            semantic_task_public_ids = semantic_result.task_public_ids

        if resolved_journey_chain is not None:
            rows, total = follow_up_task_crud.list_for_journey_chain(
                db,
                team_id=team_id,
                journey_chain_ids=resolved_journey_chain,
                statuses=statuses,
                business_type=normalized_business_type,
                current_user_id=str(user_id),
                skip=skip,
                limit=limit,
                filters=filters,
                sorts=sorts,
                search=search,
            )
        elif normalized_entity_type is not None and resolved_entity_id is not None:
            rows, total = follow_up_task_crud.list_for_entity(
                db,
                team_id=team_id,
                linked_entity_type=normalized_entity_type,
                linked_entity_id=resolved_entity_id,
                statuses=statuses,
                business_type=normalized_business_type,
                current_user_id=str(user_id),
                skip=skip,
                limit=limit,
                filters=filters,
                sorts=sorts,
                search=search,
            )
        else:
            rows, total = self._list_filtered_tasks(
                db,
                team_id=team_id,
                user_id=user_id,
                status_tab=status,
                statuses=statuses,
                due_window=due_window,
                customer_id=customer.id if customer is not None else None,
                owner_scope=owner_scope,
                task_kind=normalized_task_kind,
                business_type=normalized_business_type,
                skip=skip,
                limit=limit,
                filters=filters,
                sorts=sorts,
                search=search,
                semantic_task_public_ids=semantic_task_public_ids,
            )

        overdue_count: int | None = None
        due_today_count: int | None = None
        if statuses == [FollowUpTaskStatus.OPEN]:
            due_bucket_query = None
            if resolved_journey_chain is not None:
                due_bucket_query = follow_up_task_crud.build_for_journey_chain_query(
                    db,
                    team_id=team_id,
                    journey_chain_ids=resolved_journey_chain,
                    statuses=statuses,
                    business_type=normalized_business_type,
                    current_user_id=str(user_id),
                    filters=filters,
                    search=search,
                )
            elif (
                owner_scope == "customer"
                and customer is not None
                and resolved_entity_id is None
                and semantic_task_public_ids is None
            ):
                due_bucket_query = follow_up_task_crud.build_for_customer_query(
                    db,
                    team_id=team_id,
                    customer_id=customer.id,
                    statuses=statuses,
                    due_window=due_window,
                    task_kind=normalized_task_kind,
                    business_type=normalized_business_type,
                    filters=filters,
                    search=search,
                )
            if due_bucket_query is not None:
                overdue_count, due_today_count = follow_up_task_crud.count_due_buckets(db, due_bucket_query)

        items = self.build_task_payloads(
            db,
            rows,
            team_id,
            user_id,
            semantic_evidence_by_task_id=semantic_evidence_by_task_id,
        )
        return {
            "items": items,
            "total": total,
            "overdue_count": overdue_count,
            "due_today_count": due_today_count,
            "filters": {
                "status": status,
                "due_window": due_window,
                "customer_id": customer.public_id if customer else None,
                "owner_scope": owner_scope,
                "retrieval_mode": normalized_retrieval_mode,
                "query_text": semantic_query_text if normalized_retrieval_mode == "semantic_filter" else None,
                "query_text_ignored_reason": query_text_ignored_reason,
                "task_kind": task_kind,
                "business_type": normalized_business_type,
                "linked_entity_type": normalized_entity_type,
                "linked_entity_id": str(linked_entity_id) if linked_entity_id is not None else None,
                "journey_chain_id": str(journey_chain_id) if journey_chain_id is not None else None,
            },
            "customer_summary": self._customer_summary(items),
            "semantic_retrieval": semantic_retrieval,
            "usage_policy": {
                "task_state_source": "mysql",
                "semantic_evidence_source": "qdrant",
                "rule": "任务状态、归属和权限以结构化任务表为准;向量库只提供语义候选和解释证据。",
            },
        }

    def get_urgent_summary(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
    ) -> dict[str, int]:
        return follow_up_task_crud.get_urgent_summary(
            db,
            team_id=team_id,
            owner_id=str(user_id),
        )

    def get_task_detail(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        task_public_id: str,
    ) -> dict[str, Any]:
        task = follow_up_task_crud.get_by_public_id(db, task_public_id, team_id)
        if task is None:
            raise ValueError("任务不存在")
        customer = (
            db.query(Customer).filter(Customer.team_id == team_id, Customer.id == task.customer_id).first()
            if task.customer_id is not None
            else None
        )
        permission_codes = self._safe_permission_codes(db, user_id=user_id, team_id=team_id)
        uid = str(user_id)
        can_view_task = (
            task.owner_id == uid
            or task.creator_id == uid
            or "follow_up_task:view:all" in permission_codes
            or self._can_view_customer(db, team_id=team_id, user_id=user_id, customer=customer)
        )
        if not can_view_task and task.linked_entity_type and task.linked_entity_id is not None:
            can_view_task = entity_access_service.user_can_view_entity(
                db,
                team_id=team_id,
                user_id=user_id,
                entity_type=task.linked_entity_type,
                entity_identifier=task.linked_entity_id,
            )
        if not can_view_task:
            raise PermissionError("无权查看该任务")
        activity = None
        if task.source_activity_id is not None:
            activity = (
                db.query(CustomerActivity)
                .filter(CustomerActivity.team_id == team_id, CustomerActivity.id == task.source_activity_id)
                .first()
            )
        users_by_id = self._users_by_id(
            db,
            user_ids=[
                task.owner_id,
                task.creator_id,
                activity.owner_id if activity is not None else None,
            ],
        )
        pending_confirmations_by_task_id = self._pending_confirmations_by_task_id(
            db,
            team_id=team_id,
            user_id=user_id,
            tasks=[task],
        )
        customers_by_id = {customer.id: customer} if customer is not None else {}
        linked_entities = entity_access_service.project_linked_entities_for_tasks(
            db,
            team_id=team_id,
            user_id=user_id,
            tasks=[task],
            customers_by_id=customers_by_id,
        )
        can_operate = can_user_operate_task(
            db,
            team_id=team_id,
            user_id=user_id,
            task=task,
            permission_codes=permission_codes,
        )
        can_create_activity_map = self._can_create_activity_by_customer(
            db,
            team_id=team_id,
            user_id=user_id,
            customers_by_id=customers_by_id,
            permission_codes=permission_codes,
        )
        source_discussion_public_ids = self._source_discussion_public_ids(
            db,
            team_id=team_id,
            discussion_ids=[task.source_discussion_id],
        )
        payload = self._task_payload(
            task,
            customer,
            product_name=(
                product_intent_payloads_by_owner(
                    db,
                    link_model=CustomerProduct,
                    owner_fk="customer_id",
                    owner_ids=[customer.id],
                )
                .get(customer.id, {})
                .get("product_name")
                if customer is not None
                else None
            ),
            users_by_id=users_by_id,
            pending_confirmations=pending_confirmations_by_task_id.get(task.id, []),
            linked_entity=linked_entities.get(int(task.id)),
            can_operate=can_operate,
            can_create_activity_on_customer=(
                can_create_activity_map.get(int(customer.id), False) if customer is not None else False
            ),
            source_discussion_public_id=(
                source_discussion_public_ids.get(int(task.source_discussion_id))
                if task.source_discussion_id is not None
                else None
            ),
        )
        payload["source_activity"] = self._activity_payload(activity, users_by_id=users_by_id)
        return payload
    def list_completed_work(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        window: str = "this_week",
        customer_public_id: str | None = None,
        start_at: str | None = None,
        end_at: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        return work_summary_service.list_completed_work(
            db,
            team_id=team_id,
            user_id=user_id,
            window=window,
            customer_public_id=customer_public_id,
            include_tasks=True,
            include_activities=True,
            include_business_events=False,
            start_at=start_at,
            end_at=end_at,
            cursor=cursor,
            limit=limit,
        )

    def _normalize_status(self, status: str) -> list[str] | None:
        if status not in FOLLOW_UP_TASK_QUERY_STATUSES:
            raise ValueError("未知任务状态过滤")
        return FOLLOW_UP_TASK_QUERY_STATUSES[status]

    @staticmethod
    def _normalize_task_kind(task_kind: str | None) -> str | None:
        key = (task_kind or "all").strip().lower()
        if key not in FOLLOW_UP_TASK_QUERY_KINDS:
            raise ValueError("未知任务类型过滤")
        return FOLLOW_UP_TASK_QUERY_KINDS[key]

    @staticmethod
    def _normalize_business_type(business_type: str | None) -> str | None:
        if business_type is None:
            return None
        key = business_type.strip().upper()
        if not key or key == "ALL":
            return None
        if key not in FOLLOW_UP_TASK_BUSINESS_TYPES:
            raise ValueError("未知业务类型过滤")
        return key

    @staticmethod
    def _source_label(task: FollowUpTask) -> str:
        if task.source_discussion_id is not None:
            return "讨论转待办"
        if task.source_activity_id is not None and task.source_type == FollowUpTaskSourceType.MANUAL:
            return "跟进派发"
        if task.task_kind == FollowUpTaskKind.COLLABORATION:
            prefix = _COLLAB_SOURCE_PREFIX.get(task.linked_entity_type or "", "待办中心")
            suffix = "自建" if task.owner_id == task.creator_id else "派发"
            return f"{prefix}{suffix}"
        if task.source_type == FollowUpTaskSourceType.AUTOMATION:
            return "自动化提醒"
        if task.source_type == FollowUpTaskSourceType.HISTORICAL_BACKFILL:
            return "历史跟进同步"
        return "跟进记录提炼"

    def build_task_payloads(
        self,
        projection_db: Session,
        tasks: list[FollowUpTask],
        team_id: int,
        user_id: int,
        *,
        semantic_evidence_by_task_id: dict[str, list[dict[str, Any]]] | None = None,
    ) -> list[dict[str, Any]]:
        evidence = semantic_evidence_by_task_id or {}
        customers_by_id = self._customers_by_id(
            projection_db,
            team_id=team_id,
            customer_ids=[task.customer_id for task in tasks],
        )
        products_by_customer_id = product_intent_payloads_by_owner(
            projection_db,
            link_model=CustomerProduct,
            owner_fk="customer_id",
            owner_ids=[customer.id for customer in customers_by_id.values()],
        )
        users_by_id = self._users_by_id(
            projection_db,
            user_ids=[task.owner_id for task in tasks] + [task.creator_id for task in tasks],
        )
        pending_confirmations_by_task_id = self._pending_confirmations_by_task_id(
            projection_db,
            team_id=team_id,
            user_id=user_id,
            tasks=tasks,
        )
        linked_entities_by_task_id = entity_access_service.project_linked_entities_for_tasks(
            projection_db,
            team_id=team_id,
            user_id=user_id,
            tasks=tasks,
            customers_by_id=customers_by_id,
        )
        permission_codes = self._safe_permission_codes(projection_db, user_id=user_id, team_id=team_id)
        can_create_activity_map = self._can_create_activity_by_customer(
            projection_db,
            team_id=team_id,
            user_id=user_id,
            customers_by_id=customers_by_id,
            permission_codes=permission_codes,
        )
        source_discussion_public_ids = self._source_discussion_public_ids(
            projection_db,
            team_id=team_id,
            discussion_ids=[task.source_discussion_id for task in tasks],
        )
        no_product: dict[str, Any] = {}
        return [
            self._task_payload(
                task,
                customers_by_id.get(task.customer_id) if task.customer_id is not None else None,
                product_name=(
                    products_by_customer_id.get(task.customer_id, no_product).get("product_name")
                    if task.customer_id is not None
                    else None
                ),
                users_by_id=users_by_id,
                semantic_evidence=evidence.get(str(task.public_id)),
                pending_confirmations=pending_confirmations_by_task_id.get(task.id, []),
                linked_entity=linked_entities_by_task_id.get(int(task.id)),
                can_operate=can_user_operate_task(
                    projection_db,
                    team_id=team_id,
                    user_id=user_id,
                    task=task,
                    permission_codes=permission_codes,
                ),
                can_create_activity_on_customer=(
                    can_create_activity_map.get(int(task.customer_id), False)
                    if task.customer_id is not None
                    else False
                ),
                source_discussion_public_id=(
                    source_discussion_public_ids.get(int(task.source_discussion_id))
                    if task.source_discussion_id is not None
                    else None
                ),
            )
            for task in tasks
        ]

    def _list_filtered_tasks(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        status_tab: str,
        statuses: list[str] | None,
        due_window: str | None,
        customer_id: int | None,
        owner_scope: str,
        task_kind: str | None,
        business_type: str | None = None,
        skip: int,
        limit: int,
        filters: list[FilterCondition] | None,
        sorts: list[SortCondition] | None,
        search: str | None,
        semantic_task_public_ids: list[str] | None,
    ) -> tuple[list[FollowUpTask], int]:
        if semantic_task_public_ids == []:
            return [], 0

        if semantic_task_public_ids is None:
            if owner_scope == "customer":
                return follow_up_task_crud.list_for_customer(
                    db,
                    team_id=team_id,
                    customer_id=customer_id,
                    statuses=statuses,
                    due_window=due_window,
                    task_kind=task_kind,
                    business_type=business_type,
                    skip=skip,
                    limit=limit,
                    filters=filters,
                    sorts=sorts,
                    search=search,
                )
            return follow_up_task_crud.list_for_owner(
                db,
                team_id=team_id,
                owner_id=str(user_id),
                statuses=statuses,
                due_window=due_window,
                customer_id=customer_id,
                task_kind=task_kind,
                business_type=business_type,
                needs_confirm=(status_tab == "needs_confirm"),
                assigned_by_me=(status_tab == "assigned_by_me"),
                include_assigned_by_me_in_terminal=(status_tab in {"completed", "cancelled"}),
                skip=skip,
                limit=limit,
                filters=filters,
                sorts=sorts,
                search=search,
            )

        query = db.query(FollowUpTask).filter(
            FollowUpTask.team_id == team_id,
            FollowUpTask.public_id.in_(semantic_task_public_ids),
        )
        if statuses is not None:
            query = query.filter(FollowUpTask.status.in_(statuses))
        if owner_scope == "customer":
            query = query.filter(FollowUpTask.customer_id == customer_id)
        else:
            query = query.filter(FollowUpTask.owner_id == str(user_id))
            if customer_id is not None:
                query = query.filter(FollowUpTask.customer_id == customer_id)
        query = apply_search(
            query,
            FOLLOW_UP_TASKS_LIST_QUERY_CATALOG,
            search,
            context=ListQueryContext(db=db, team_id=team_id, current_user_id=str(user_id)),
        )
        query = follow_up_task_crud._apply_task_filters(
            query,
            statuses=None,
            due_window=due_window,
            task_kind=task_kind,
            business_type=business_type,
        )
        rows = query.all()
        rank_by_public_id = {task_public_id: index for index, task_public_id in enumerate(semantic_task_public_ids)}
        sorted_rows = sorted(
            rows,
            key=lambda task: (rank_by_public_id.get(str(task.public_id), len(rank_by_public_id)), task.due_at, task.id),
        )
        return sorted_rows[:limit], len(sorted_rows)
    @staticmethod
    def _semantic_retrieval_not_attempted() -> dict[str, Any]:
        return {
            "event": "follow_up_task_semantic_evidence",
            "status": "not_attempted",
            "candidate_task_count": 0,
        }

    def _resolve_visible_customer(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        public_id: str | None,
    ) -> Customer | None:
        if public_id is None:
            return None
        customer = db.query(Customer).filter(Customer.team_id == team_id, Customer.public_id == public_id).first()
        if customer is None:
            raise ValueError("客户不存在")
        if not self._can_view_customer(db, team_id=team_id, user_id=user_id, customer=customer):
            raise PermissionError("无权查看该客户")
        return customer

    def _can_view_customer(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        customer: Customer | None,
    ) -> bool:
        if customer is None:
            return False
        permission_codes = {permission.code for permission in permission_crud.get_user_permissions(
            db, user_id, team_id)}
        user_id_text = str(user_id)
        if "customer:view:all" in permission_codes:
            return True
        if "customer:view:own" in permission_codes and customer.owner_id == user_id_text:
            return True
        return db.query(CustomerMember.id).filter(
            CustomerMember.team_id == team_id,
            CustomerMember.customer_id == customer.id,
            CustomerMember.user_id == user_id_text,
            CustomerMember.is_active.is_(True),
        ).first() is not None

    def _customers_by_id(self, db: Session, *, team_id: int, customer_ids: list[int]) -> dict[int, Customer]:
        ids = list(dict.fromkeys(customer_id for customer_id in customer_ids if customer_id))
        if not ids:
            return {}
        rows = db.query(Customer).filter(Customer.team_id == team_id, Customer.id.in_(ids)).all()
        return {customer.id: customer for customer in rows}

    @staticmethod
    def _users_by_id(db: Session, *, user_ids: list[str | None]) -> dict[str, dict[str, Any]]:
        ids = [
            int(user_id)
            for user_id in dict.fromkeys(str(user_id) for user_id in user_ids if user_id)
            if user_id.isdigit()
        ]
        if not ids:
            return {}
        rows = db.query(User).filter(User.id.in_(ids)).all()
        return {
            str(user.id): {
                "id": str(user.id),
                "name": user.name,
                "avatar_url": user.avatar_url,
            }
            for user in rows
        }

    @staticmethod
    def _source_discussion_public_ids(
        db: Session,
        *,
        team_id: int,
        discussion_ids: list[int | None],
    ) -> dict[int, str]:
        ids = list(dict.fromkeys(int(did) for did in discussion_ids if did is not None))
        if not ids:
            return {}
        from sqlalchemy import inspect as sa_inspect

        if not sa_inspect(db.connection()).has_table("crm_internal_discussions"):
            return {}
        rows = (
            db.query(InternalDiscussion.id, InternalDiscussion.public_id)
            .filter(InternalDiscussion.team_id == team_id, InternalDiscussion.id.in_(ids))
            .all()
        )
        return {int(row.id): str(row.public_id) for row in rows}

    @staticmethod
    def _safe_permission_codes(db: Session, *, user_id: int, team_id: int) -> set[str]:
        from sqlalchemy import inspect as sa_inspect

        if not sa_inspect(db.connection()).has_table("permissions"):
            return set()
        return {p.code for p in permission_crud.get_user_permissions(db, user_id, team_id)}

    @staticmethod
    def _can_create_activity_by_customer(
        db: Session,
        *,
        team_id: int,
        user_id: int,
        customers_by_id: dict[int, Customer],
        permission_codes: set[str],
    ) -> dict[int, bool]:
        if not customers_by_id:
            return {}
        own_code, all_code = WRITE_PERMISSIONS["customer_activity"]
        if all_code in permission_codes:
            return {int(cid): True for cid in customers_by_id}
        uid_str = str(user_id)
        from sqlalchemy import inspect as sa_inspect

        follow_up_rank = ACCESS_LEVEL_RANK.get("FOLLOW_UP", 2)
        member_allowed: set[int] = set()
        if sa_inspect(db.connection()).has_table("crm_customer_members"):
            member_rows = (
                db.query(CustomerMember.customer_id, CustomerMember.access_level)
                .filter(
                    CustomerMember.team_id == team_id,
                    CustomerMember.user_id == uid_str,
                    CustomerMember.customer_id.in_(list(customers_by_id.keys())),
                    CustomerMember.is_active.is_(True),
                )
                .all()
            )
            member_allowed = {
                int(row.customer_id)
                for row in member_rows
                if ACCESS_LEVEL_RANK.get(str(row.access_level), 0) >= follow_up_rank
            }
        return {
            int(cid): (
                int(cid) in member_allowed
                or (own_code in permission_codes and customer.owner_id == uid_str)
            )
            for cid, customer in customers_by_id.items()
        }

    def _task_payload(
        self,
        task: FollowUpTask,
        customer: Customer | None,
        *,
        product_name: str | None = None,
        users_by_id: dict[str, dict[str, Any]] | None = None,
        semantic_evidence: list[dict[str, Any]] | None = None,
        pending_confirmations: list[FollowUpTaskConfirmationCase] | None = None,
        linked_entity: dict[str, Any] | None = None,
        can_operate: bool = False,
        can_create_activity_on_customer: bool = False,
        source_discussion_public_id: str | None = None,
    ) -> dict[str, Any]:
        users = users_by_id or {}
        biz_type = task.business_type or FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP
        is_masked = isinstance(linked_entity, dict) and not linked_entity.get("can_view", True)
        visible_product_name = None if is_masked else product_name
        return {
            "id": task.public_id,
            "public_id": task.public_id,
            "customer": self._customer_payload(customer, visible_product_name),
            "owner_id": task.owner_id,
            "owner_info": users.get(task.owner_id),
            "creator_id": task.creator_id,
            "creator_info": users.get(task.creator_id),
            "title": task.title,
            "description": task.description,
            "status": task.status,
            "due_at": task.due_at.isoformat() if task.due_at else None,
            "due_at_text": task.due_at_text,
            "due_at_granularity": task.due_at_granularity,
            "due_at_timezone": task.due_at_timezone,
            "overdue_days": self._overdue_days(task),
            "source_type": task.source_type,
            "source_public_id": task.source_public_id,
            "confidence": task.confidence,
            "completed_at": task.completed_at.isoformat() if task.completed_at else None,
            "cancelled_at": task.cancelled_at.isoformat() if task.cancelled_at else None,
            "created_time": task.created_time.isoformat() if task.created_time else None,
            "updated_time": task.updated_time.isoformat() if task.updated_time else None,
            "semantic_evidence": semantic_evidence or [],
            "task_kind": task.task_kind or FollowUpTaskKind.FOLLOW_UP,
            "business_type": biz_type,
            "business_type_label": FollowUpTaskBusinessType.LABELS.get(biz_type, "其他协作"),
            "is_external_business_type": biz_type in FollowUpTaskBusinessType.EXTERNAL_TYPES,
            "can_create_activity_on_customer": can_create_activity_on_customer,
            "source_discussion_public_id": source_discussion_public_id,
            "completion_mode": task.completion_mode,
            "completion_note": task.completion_note,
            "completed_by": task.completed_by,
            "completed_activity_id": (
                int(task.completed_activity_id) if task.completed_activity_id is not None else None
            ),
            "source_label": self._source_label(task),
            "linked_entity": linked_entity,
            "can_operate": can_operate,
            "reminder_suppressed_reason": task.reminder_suppressed_reason,
            "overdue_reminded_at": task.overdue_reminded_at.isoformat() if task.overdue_reminded_at else None,
            "pending_confirmations": [
                self._pending_confirmation_payload(case)
                for case in pending_confirmations or []
            ],
        }
    def _pending_confirmations_by_task_id(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        tasks: list[FollowUpTask],
    ) -> dict[int, list[FollowUpTaskConfirmationCase]]:
        cases = self.confirmation_read_repository.list_pending_for_tasks(
            db,
            team_id=team_id,
            owner_id=str(user_id),
            task_ids=[task.id for task in tasks],
        )
        result: dict[int, list[FollowUpTaskConfirmationCase]] = {}
        for case in cases:
            result.setdefault(case.task_id, []).append(case)
        return result

    @staticmethod
    def _pending_confirmation_payload(case: FollowUpTaskConfirmationCase) -> dict[str, Any]:
        return {
            "public_id": case.public_id,
            "question_text": case.question_text,
            "suggested_action": case.suggested_action,
            "created_time": case.created_time.isoformat() if case.created_time else None,
        }

    def _activity_payload(
        self,
        activity: CustomerActivity | None,
        customer: Customer | None = None,
        *,
        users_by_id: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        if activity is None:
            return None
        users = users_by_id or {}
        return {
            "customer": self._customer_payload(customer),
            "activity_kind": activity.activity_kind,
            "title": activity.title,
            "summary": activity.summary,
            "next_action": activity.next_action,
            "next_follow_time": activity.next_follow_time.isoformat() if activity.next_follow_time else None,
            "occurred_at": activity.occurred_at.isoformat() if activity.occurred_at else None,
            "owner_id": activity.owner_id,
            "owner_info": users.get(activity.owner_id),
        }

    @staticmethod
    def _customer_payload(customer: Customer | None, product_name: str | None = None) -> dict[str, Any] | None:
        if customer is None:
            return None
        return {
            "id": customer.public_id,
            "public_id": customer.public_id,
            "name": customer.account_name,
            "account_name": customer.account_name,
            "product_name": product_name,
        }

    @staticmethod
    def _customer_summary(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        summary_by_customer: dict[str, dict[str, Any]] = {}
        for item in items:
            customer = item.get("customer")
            if not isinstance(customer, dict):
                continue
            customer_id = str(customer.get("id") or "")
            if not customer_id:
                continue
            summary = summary_by_customer.setdefault(
                customer_id,
                {
                    "customer": customer,
                    "open_task_count": 0,
                    "overdue_task_count": 0,
                    "nearest_due_at": None,
                },
            )
            if item.get("status") == FollowUpTaskStatus.OPEN:
                summary["open_task_count"] += 1
            if int(item.get("overdue_days") or 0) > 0:
                summary["overdue_task_count"] += 1
            due_at = item.get("due_at")
            if due_at and (summary["nearest_due_at"] is None or str(due_at) < str(summary["nearest_due_at"])):
                summary["nearest_due_at"] = due_at
        return list(summary_by_customer.values())

    @staticmethod
    def _overdue_days(task: FollowUpTask) -> int:
        if task.status != FollowUpTaskStatus.OPEN or task.due_at is None:
            return 0
        now = business_now()
        overdue_window = calculate_follow_up_task_due_window(FOLLOW_UP_TASK_DUE_WINDOW_OVERDUE, now=now)
        if task.due_at >= overdue_window.ends_at and task.due_at >= now:
            return 0
        return max(0, (now.date() - task.due_at.date()).days)


follow_up_task_query_service = FollowUpTaskQueryService()
