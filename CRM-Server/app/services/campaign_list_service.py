# ruff: noqa: RUF001 -- Chinese UI template copy and user-facing error messages.
"""Domain service for Campaign Lists ("专题作战清单") (CRM-320)."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.core.list_export import (
    ListExportCatalog,
    ListExportField,
    create_list_export_file,
)
from app.crud.campaign_list import CampaignColumnSpec, campaign_list_crud
from app.crud.customer_member import ACCESS_LEVEL_RANK
from app.crud.industry import industry_crud
from app.crud.permission import permission_crud
from app.models.campaign_list import (
    CAMPAIGN_LIST_MAX_COLUMNS,
    CampaignList,
    CampaignListColumn,
    CampaignListColumnType,
    CampaignListEntityType,
    CampaignListItem,
    CampaignListOptionTone,
    CampaignListScope,
    CampaignListStatus,
    CampaignListTemplateKey,
)
from app.models.customer import Customer, CustomerMember
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.lead import Lead, LeadStatus
from app.models.opportunity import Opportunity
from app.models.team import UserTeam
from app.models.user import User, UserStatus
from app.schemas.campaign_list import (
    CampaignBacklinkTag,
    CampaignCandidateEntitiesResponse,
    CampaignCandidateEntityItem,
    CampaignColumnInput,
    CampaignColumnOptionCount,
    CampaignColumnOptionSchema,
    CampaignColumnResponse,
    CampaignColumnSummaryResponse,
    CampaignColumnValueDisplay,
    CampaignEntitySnapshot,
    CampaignListBatchAddItemResult,
    CampaignListBatchAddResponse,
    CampaignListCellPatchRequest,
    CampaignListCellPatchResponse,
    CampaignListCollectionResponse,
    CampaignListCreateRequest,
    CampaignListCreateResponse,
    CampaignListExportRequest,
    CampaignListItemRowResponse,
    CampaignListItemsResponse,
    CampaignListResponse,
    CampaignListSummaryResponse,
    CampaignListUpdateRequest,
    CampaignMemberBrief,
    CampaignTemplateResponse,
    EntityCampaignBacklinkItem,
    EntityCampaignBacklinksResponse,
)
from app.services.business_journey_query_service import (
    JOURNEY_VIEW_PERMISSIONS,
    journey_visibility_clause,
)
from app.services.customer_analysis_rollup import load_customer_analysis_rollups
from app.services.deal_journey_progress import load_cumulative_progress_percentages
from app.services.deal_journey_stage import (
    BOARD_STAGE_LABELS,
    BusinessJourneyInvoiceSummary,
    infer_board_stage,
    load_invoice_summaries,
)
from app.services.journey_metric_rules import empty_journey_metrics, load_journey_metrics
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable
    from datetime import date

    from sqlalchemy.orm import Session

    from app.services.list_export_service import GeneratedListExport


class CampaignListError(Exception):
    """Base domain error for campaign lists."""


class CampaignListNotFoundError(CampaignListError):
    """Resource not found within team."""


class CampaignListPermissionError(CampaignListError):
    """Caller lacks required permission."""


class CampaignListValidationError(CampaignListError):
    """Invalid input or business rule violation."""


class CampaignListReadOnlyError(CampaignListError):
    """Attempted mutation on an archived campaign list."""


_VIEW_ACCESS_LEVELS = tuple(
    level for level, rank in ACCESS_LEVEL_RANK.items() if rank >= ACCESS_LEVEL_RANK["VIEW"]
)

ENTITY_TYPE_LABELS: dict[str, str] = {
    CampaignListEntityType.LEAD: "线索",
    CampaignListEntityType.CUSTOMER: "客户",
    CampaignListEntityType.DEAL_JOURNEY: "业务旅程",
}

ENTITY_TYPE_UNITS: dict[str, str] = {
    CampaignListEntityType.LEAD: "条",
    CampaignListEntityType.CUSTOMER: "家",
    CampaignListEntityType.DEAL_JOURNEY: "个",
}

SCOPE_LABELS: dict[str, str] = {
    CampaignListScope.PERSONAL: "仅自己可见",
    CampaignListScope.TEAM: "团队共享",
}

# 专属列筛选里「未填写 / 未指派」的约定值, 与前端一致
_EMPTY_FILTER_VALUE = "__EMPTY__"

LEAD_STATUS_LABELS: dict[int, tuple[str, str]] = {
    0: ("新建", "info"),
    1: ("跟进中", "warning"),
    2: ("已转化", "success"),
    3: ("无效", "neutral"),
}

CUSTOMER_STATUS_LABELS: dict[int, tuple[str, str]] = {
    0: ("跟进中", "info"),
    1: ("已成交", "success"),
    2: ("已输单", "danger"),
    3: ("已失效", "neutral"),
}

_DEAL_JOURNEY_NON_ACTIVE_STAGES: frozenset[str] = frozenset(
    {"completed", "lost", "approval_rejected"}
)
_CONTRACT_VIEW_PERMISSIONS: frozenset[str] = frozenset({"contract:view:all", "contract:view:own"})
_PAYMENT_VIEW_PERMISSIONS: frozenset[str] = frozenset({"payment:view:all", "payment:view:own"})

EXPORT_PERMISSIONS_BY_ENTITY: dict[str, frozenset[str]] = {
    CampaignListEntityType.LEAD: frozenset({"lead:export"}),
    CampaignListEntityType.CUSTOMER: frozenset({"customer:export"}),
    CampaignListEntityType.DEAL_JOURNEY: frozenset({"customer:export", "opportunity:export"}),
}

CAMPAIGN_LIST_TEMPLATES: dict[str, dict[str, Any]] = {
    CampaignListTemplateKey.EXHIBITION_FOLLOWUP: {
        "template_key": CampaignListTemplateKey.EXHIBITION_FOLLOWUP,
        "name": "展会回访",
        "entity_type": CampaignListEntityType.LEAD,
        "description": "展会或市场活动线索集中回访、分层跟进与协助推进，不强迫先转客户",
        "columns": [
            {
                "column_key": "invite_status",
                "name": "邀约状态",
                "field_type": CampaignListColumnType.SINGLE_SELECT,
                "summary_mode": "OPTION_RATIO",
                "options": [
                    {"value": "未触达", "label": "未触达", "tone": "warning"},
                    {"value": "已联系", "label": "已联系", "tone": "info"},
                    {"value": "已约演示", "label": "已约演示", "tone": "info"},
                    {"value": "已转化", "label": "已转化", "tone": "success"},
                    {"value": "暂缓", "label": "暂缓", "tone": "neutral"},
                ],
            },
            {
                "column_key": "activity_note",
                "name": "回访卡点",
                "field_type": CampaignListColumnType.SHORT_TEXT,
                "summary_mode": "EMPTY_COUNT",
                "options": None,
            },
            {
                "column_key": "assistant_member",
                "name": "协助人",
                "field_type": CampaignListColumnType.TEAM_MEMBER,
                "summary_mode": "ASSIGNED_COUNT",
                "options": None,
            },
        ],
    },
    CampaignListTemplateKey.RENEWAL_BLITZ: {
        "template_key": CampaignListTemplateKey.RENEWAL_BLITZ,
        "name": "续费攻坚",
        "entity_type": CampaignListEntityType.CUSTOMER,
        "description": "聚焦即将到期老客户，同步跟进攻坚进度、本周卡点与高管介入情况",
        "columns": [
            {
                "column_key": "progress",
                "name": "攻坚进度",
                "field_type": CampaignListColumnType.SINGLE_SELECT,
                "summary_mode": "OPTION_RATIO",
                "options": [
                    {"value": "未触达", "label": "未触达", "tone": "warning"},
                    {"value": "已约见", "label": "已约见", "tone": "neutral"},
                    {"value": "报价中", "label": "报价中", "tone": "info"},
                    {"value": "已锁单", "label": "已锁单", "tone": "success"},
                    {"value": "高风险流失", "label": "高风险流失", "tone": "danger"},
                ],
            },
            {
                "column_key": "weekly_blocker",
                "name": "本周卡点",
                "field_type": CampaignListColumnType.SHORT_TEXT,
                "summary_mode": "EMPTY_COUNT",
                "options": None,
            },
            {
                "column_key": "exec_support",
                "name": "高管介入",
                "field_type": CampaignListColumnType.SINGLE_SELECT,
                "summary_mode": "NON_DEFAULT_COUNT",
                "options": [
                    {"value": "无需介入", "label": "无需介入", "tone": "neutral"},
                    {"value": "需总监介入", "label": "需总监介入", "tone": "warning"},
                    {"value": "需VP介入", "label": "需VP介入", "tone": "danger"},
                    {"value": "高管已拜访", "label": "高管已拜访", "tone": "success"},
                ],
            },
        ],
    },
    CampaignListTemplateKey.BIG_DEAL_SPRINT: {
        "template_key": CampaignListTemplateKey.BIG_DEAL_SPRINT,
        "name": "大单冲刺",
        "entity_type": CampaignListEntityType.DEAL_JOURNEY,
        "description": "季度重点大单冲刺、签约推进、回款卡点跟踪与高层协同支持",
        "columns": [
            {
                "column_key": "sprint_status",
                "name": "冲刺进度",
                "field_type": CampaignListColumnType.SINGLE_SELECT,
                "summary_mode": "OPTION_RATIO",
                "options": [
                    {"value": "方案确认中", "label": "方案确认中", "tone": "neutral"},
                    {"value": "商务谈判中", "label": "商务谈判中", "tone": "info"},
                    {"value": "已锁单", "label": "已锁单", "tone": "success"},
                    {"value": "有延期风险", "label": "有延期风险", "tone": "danger"},
                ],
            },
            {
                "column_key": "weekly_blocker",
                "name": "本周卡点",
                "field_type": CampaignListColumnType.SHORT_TEXT,
                "summary_mode": "EMPTY_COUNT",
                "options": None,
            },
            {
                "column_key": "exec_sponsor",
                "name": "介入高管",
                "field_type": CampaignListColumnType.TEAM_MEMBER,
                "summary_mode": "ASSIGNED_COUNT",
                "options": None,
            },
        ],
    },
}


def _enum_int_value(value: object) -> int | None:
    if value is None:
        return None
    raw = getattr(value, "value", value)
    if isinstance(raw, bool):
        return int(raw)
    if isinstance(raw, (int, str)):
        try:
            return int(raw)
        except ValueError:
            return None
    return None


def _can_manage_team_lists(permission_codes: Collection[str]) -> bool:
    return bool(set(permission_codes) & {"view:team:manage", "system:config"})


def _allowed_entity_types(
    permission_codes: Collection[str],
    *,
    has_customer_membership: bool = False,
) -> list[str]:
    codes = set(permission_codes)
    allowed: list[str] = []
    if codes & {"lead:view:all", "lead:view:own"}:
        allowed.append(CampaignListEntityType.LEAD)
    if codes & {"customer:view:all", "customer:view:own"}:
        allowed.append(CampaignListEntityType.CUSTOMER)
    if (codes & JOURNEY_VIEW_PERMISSIONS) or has_customer_membership:
        allowed.append(CampaignListEntityType.DEAL_JOURNEY)
    return allowed


def _can_view_entity_type(
    entity_type: str,
    permission_codes: Collection[str],
    *,
    has_customer_membership: bool = False,
) -> bool:
    return entity_type in _allowed_entity_types(
        permission_codes, has_customer_membership=has_customer_membership
    )


def _can_export_entity_type(entity_type: str, permission_codes: Collection[str]) -> bool:
    required = EXPORT_PERMISSIONS_BY_ENTITY.get(entity_type)
    return bool(required and (set(permission_codes) & required))


def _can_manage_list(campaign_list: CampaignList, user_id: int, permission_codes: Collection[str]) -> bool:
    if campaign_list.scope == CampaignListScope.TEAM:
        return _can_manage_team_lists(permission_codes)
    return int(campaign_list.owner_user_id) == int(user_id)


def _can_view_list(
    campaign_list: CampaignList,
    user_id: int,
    permission_codes: Collection[str],
    *,
    has_customer_membership: bool = False,
) -> bool:
    if not _can_view_entity_type(
        str(campaign_list.entity_type),
        permission_codes,
        has_customer_membership=has_customer_membership,
    ):
        return False
    if campaign_list.scope == CampaignListScope.TEAM:
        return True
    return int(campaign_list.owner_user_id) == int(user_id)

def _normalize_column_specs(
    raw_columns: list[CampaignColumnInput],
    existing_keys: set[str] | None = None,
    existing_field_types: dict[str, str] | None = None,
) -> list[CampaignColumnSpec]:
    if len(raw_columns) > CAMPAIGN_LIST_MAX_COLUMNS:
        raise CampaignListValidationError(f"每张专题清单最多配置 {CAMPAIGN_LIST_MAX_COLUMNS} 个专属列")
    used_keys: set[str] = set()
    used_names: set[str] = set()
    result: list[CampaignColumnSpec] = []
    reserved = set(existing_keys or set())
    prior_types = existing_field_types or {}

    for col in raw_columns:
        name = col.name.strip()
        if name in used_names:
            raise CampaignListValidationError(f"专属列名称「{name}」重复")
        used_names.add(name)

        key = col.column_key
        if key and key in prior_types and prior_types[key] != col.field_type:
            # Field type changed: allocate a fresh column_key so incompatible legacy values are not inherited.
            reserved.add(key)
            key = None
        if not key:
            slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
            if slug and re.match(r"^[a-z]", slug) and slug not in used_keys and slug not in reserved:
                key = slug[:36]
            else:
                candidate = f"col_{uuid4().hex[:8]}"
                while candidate in used_keys or candidate in reserved:
                    candidate = f"col_{uuid4().hex[:8]}"
                key = candidate
        if key in used_keys:
            raise CampaignListValidationError(f"专属列键「{key}」重复")
        used_keys.add(key)
        options_json = (
            [opt.model_dump() for opt in col.options]
            if col.field_type == CampaignListColumnType.SINGLE_SELECT and col.options
            else None
        )
        default_summary_mode = {
            CampaignListColumnType.SINGLE_SELECT: "OPTION_RATIO",
            CampaignListColumnType.SHORT_TEXT: "EMPTY_COUNT",
            CampaignListColumnType.TEAM_MEMBER: "ASSIGNED_COUNT",
        }.get(col.field_type)
        result.append(
            {
                "column_key": key,
                "name": name,
                "field_type": col.field_type,
                "options_json": options_json,
                "summary_mode": col.summary_mode or default_summary_mode,
            }
        )
    return result


def _serialize_column(col: CampaignListColumn) -> CampaignColumnResponse:
    raw_opts: list[dict[str, Any]] = col.options_json if isinstance(col.options_json, list) else []
    options: list[CampaignColumnOptionSchema] = []
    for opt in raw_opts:
        if isinstance(opt, dict) and opt.get("value") and opt.get("label"):
            options.append(
                CampaignColumnOptionSchema(
                    value=str(opt["value"]),
                    label=str(opt["label"]),
                    tone=str(opt.get("tone") or CampaignListOptionTone.NEUTRAL),
                )
            )
    return CampaignColumnResponse(
        id=str(col.public_id),
        column_key=str(col.column_key),
        name=str(col.name),
        field_type=str(col.field_type),
        sort_order=int(col.sort_order or 0),
        options=options,
        summary_mode=col.summary_mode,
    )


def _format_license_expiry(
    *,
    license_expiry_date: date | None,
    license_is_permanent: bool,
    days_until_expiry: int | None,
) -> tuple[str, str]:
    if license_is_permanent:
        return "永久授权", "success"
    if license_expiry_date is None and days_until_expiry is None:
        return "未授权", "neutral"
    days = days_until_expiry
    if days is None and license_expiry_date is not None:
        days = (license_expiry_date - business_now().date()).days
    if days is None:
        return "未授权", "neutral"
    if days < 0:
        return f"已过期 {abs(days)} 天", "danger"
    if days == 0:
        return "今日到期", "danger"
    if days <= 7:
        return f"剩 {days} 天", "danger"
    if days <= 30:
        return f"剩 {days} 天", "warning"
    return f"剩 {days} 天", "neutral"


class CampaignListService:
    """Orchestrates campaign lists, entity permission pruning, real-time rollups, summaries, backlinks & export."""

    def list_templates(self) -> list[CampaignTemplateResponse]:
        templates: list[CampaignTemplateResponse] = []
        for tpl in CAMPAIGN_LIST_TEMPLATES.values():
            templates.append(
                CampaignTemplateResponse(
                    template_key=tpl["template_key"],
                    name=tpl["name"],
                    entity_type=tpl["entity_type"],
                    entity_type_label=ENTITY_TYPE_LABELS[tpl["entity_type"]],
                    description=tpl["description"],
                    columns=[CampaignColumnInput.model_validate(c) for c in tpl["columns"]],
                )
            )
        return templates

    def _get_user_permissions(self, db: Session, *, team_id: int, user_id: int) -> set[str]:
        return {p.code for p in permission_crud.get_user_permissions(db, user_id, team_id)}

    def _get_collaborator_customer_ids(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        customer_ids: Iterable[int] | None = None,
    ) -> set[int]:
        query = db.query(CustomerMember.customer_id).filter(
            CustomerMember.team_id == team_id,
            CustomerMember.user_id == str(user_id),
            CustomerMember.is_active.is_(True),
            CustomerMember.access_level.in_(_VIEW_ACCESS_LEVELS),
        )
        if customer_ids is not None:
            ids = list(dict.fromkeys(int(i) for i in customer_ids))
            if not ids:
                return set()
            query = query.filter(CustomerMember.customer_id.in_(ids))
        return {int(row[0]) for row in query.all()}

    def _has_active_customer_membership(self, db: Session, *, team_id: int, user_id: int) -> bool:
        row = (
            db.query(CustomerMember.id)
            .filter(
                CustomerMember.team_id == team_id,
                CustomerMember.user_id == str(user_id),
                CustomerMember.is_active.is_(True),
                CustomerMember.access_level.in_(_VIEW_ACCESS_LEVELS),
            )
            .first()
        )
        return row is not None

    def _load_users_map(self, db: Session, user_ids: Iterable[int | str | None]) -> dict[str, User]:
        ids: list[int] = []
        seen: set[int] = set()
        for raw in user_ids:
            if raw is None:
                continue
            text = str(raw).strip()
            if text.isdigit():
                val = int(text)
                if val not in seen:
                    seen.add(val)
                    ids.append(val)
        if not ids:
            return {}
        rows = db.query(User).filter(User.id.in_(ids)).all()
        return {str(u.id): u for u in rows}

    def _load_active_team_members(self, db: Session, *, team_id: int) -> list[CampaignMemberBrief]:
        rows = (
            db.query(User)
            .join(UserTeam, (UserTeam.user_id == User.id) & (UserTeam.team_id == team_id))
            .filter(User.status == UserStatus.ACTIVE)
            .order_by(User.name.asc(), User.id.asc())
            .all()
        )
        return [
            CampaignMemberBrief(
                id=str(u.id),
                name=str(u.name or ""),
                avatar_url=u.avatar_url,
                is_active=True,
            )
            for u in rows
        ]

    def _filter_visible_entity_ids(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        entity_type: str,
        entity_ids: Collection[int],
        permission_codes: set[str],
    ) -> tuple[set[int], set[int]]:
        """Return (visible_entity_ids, missing_entity_ids) for batch entity visibility pruning."""
        ids = list(dict.fromkeys(int(i) for i in entity_ids))
        if not ids:
            return set(), set()
        uid = str(user_id)

        if entity_type == CampaignListEntityType.LEAD:
            rows = (
                db.query(Lead.id, Lead.owner_id)
                .filter(Lead.team_id == team_id, Lead.id.in_(ids))
                .all()
            )
            existing = {int(r[0]): (str(r[1]) if r[1] is not None else None) for r in rows}
            missing = set(ids) - set(existing.keys())
            has_all = "lead:view:all" in permission_codes
            has_own = "lead:view:own" in permission_codes
            visible = {
                eid
                for eid, owner_id in existing.items()
                if has_all or (has_own and owner_id == uid)
            }
            return visible, missing

        if entity_type == CampaignListEntityType.CUSTOMER:
            cust_rows = (
                db.query(Customer.id, Customer.owner_id)
                .filter(Customer.team_id == team_id, Customer.id.in_(ids))
                .all()
            )
            cust_existing = {int(r[0]): (str(r[1]) if r[1] is not None else None) for r in cust_rows}
            cust_missing = set(ids) - set(cust_existing.keys())
            has_all = "customer:view:all" in permission_codes
            if has_all:
                return set(cust_existing.keys()), cust_missing
            has_own = "customer:view:own" in permission_codes
            collab_ids = self._get_collaborator_customer_ids(
                db, team_id=team_id, user_id=user_id, customer_ids=cust_existing.keys()
            )
            cust_visible = {
                eid
                for eid, owner_id in cust_existing.items()
                if eid in collab_ids or (has_own and owner_id == uid)
            }
            return cust_visible, cust_missing

        if entity_type == CampaignListEntityType.DEAL_JOURNEY:
            journey_rows = (
                db.query(CustomerDealJourney.id, CustomerDealJourney.status)
                .filter(CustomerDealJourney.team_id == team_id, CustomerDealJourney.id.in_(ids))
                .all()
            )
            existing_ids = {int(r[0]) for r in journey_rows}
            journey_missing = set(ids) - existing_ids
            non_archived_ids = [
                int(r[0]) for r in journey_rows if r[1] != DealJourneyStatus.ARCHIVED
            ]
            if not non_archived_ids:
                return set(), journey_missing
            clause = journey_visibility_clause(
                team_id=team_id,
                user_id=user_id,
                permission_codes=frozenset(permission_codes),
            )
            if clause is None:
                return set(non_archived_ids), journey_missing
            vis_rows = (
                db.query(CustomerDealJourney.id)
                .filter(
                    CustomerDealJourney.team_id == team_id,
                    CustomerDealJourney.id.in_(non_archived_ids),
                    clause,
                )
                .all()
            )
            return {int(r[0]) for r in vis_rows}, journey_missing
        return set(), set(ids)

    def _serialize_campaign_list(
        self,
        campaign_list: CampaignList,
        *,
        user_id: int,
        permission_codes: set[str],
        visible_item_count: int,
        users_map: dict[str, User],
    ) -> CampaignListResponse:
        owner = users_map.get(str(campaign_list.owner_user_id))
        can_manage = _can_manage_list(campaign_list, user_id, permission_codes)
        is_active = campaign_list.status == CampaignListStatus.ACTIVE
        return CampaignListResponse(
            id=str(campaign_list.public_id),
            public_id=str(campaign_list.public_id),
            name=str(campaign_list.name),
            description=campaign_list.description,
            entity_type=str(campaign_list.entity_type),
            entity_type_label=ENTITY_TYPE_LABELS.get(str(campaign_list.entity_type), "对象"),
            scope=str(campaign_list.scope),
            scope_label=SCOPE_LABELS.get(str(campaign_list.scope), "仅自己可见"),
            status=str(campaign_list.status),
            template_key=campaign_list.template_key,
            owner_user_id=str(campaign_list.owner_user_id),
            owner_name=str(owner.name) if owner and owner.name else None,
            visible_item_count=visible_item_count,
            columns=[_serialize_column(col) for col in campaign_list.columns],
            can_manage=can_manage,
            can_add_items=can_manage and is_active,
            can_edit_cells=is_active,  # Q1=A: any viewer of visible rows can inline-edit custom cells while ACTIVE
            can_export=_can_export_entity_type(str(campaign_list.entity_type), permission_codes),
            archived_at=campaign_list.archived_at,
            created_time=campaign_list.created_time,
            updated_time=campaign_list.updated_time,
        )

    def _require_visible_list(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        list_public_id: str,
        permission_codes: set[str] | None = None,
    ) -> tuple[CampaignList, set[str]]:
        codes = (
            permission_codes
            if permission_codes is not None
            else self._get_user_permissions(db, team_id=team_id, user_id=user_id)
        )
        campaign_list = campaign_list_crud.get_by_public_id(db, team_id=team_id, public_id=list_public_id)
        if campaign_list is None:
            raise CampaignListNotFoundError("专题清单不存在")
        has_membership = (
            str(campaign_list.entity_type) == CampaignListEntityType.DEAL_JOURNEY
            and not (codes & JOURNEY_VIEW_PERMISSIONS)
            and self._has_active_customer_membership(db, team_id=team_id, user_id=user_id)
        )
        if not _can_view_list(
            campaign_list, user_id, codes, has_customer_membership=has_membership
        ):
            raise CampaignListPermissionError("无权查看该专题清单")
        return campaign_list, codes

    def list_campaign_lists(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        status: str | None = None,
        entity_type: str | None = None,
    ) -> CampaignListCollectionResponse:
        codes = self._get_user_permissions(db, team_id=team_id, user_id=user_id)
        has_membership = not (codes & JOURNEY_VIEW_PERMISSIONS) and self._has_active_customer_membership(
            db, team_id=team_id, user_id=user_id
        )
        allowed_types = _allowed_entity_types(codes, has_customer_membership=has_membership)
        if entity_type is not None:
            et = entity_type.strip().upper()
            if et not in CampaignListEntityType.ALL:
                raise CampaignListValidationError("未知业务对象类型")
            entity_type = et
        if status is not None:
            st = status.strip().upper()
            if st not in CampaignListStatus.ALL:
                raise CampaignListValidationError("未知清单状态")
            status = st

        all_visible_lists = campaign_list_crud.list_visible_for_user(
            db,
            team_id=team_id,
            user_id=user_id,
            allowed_entity_types=allowed_types,
            status=None,
            entity_type=entity_type,
        )
        active_count = sum(1 for item in all_visible_lists if item.status == CampaignListStatus.ACTIVE)
        archived_count = sum(1 for item in all_visible_lists if item.status == CampaignListStatus.ARCHIVED)

        selected_lists = [
            item for item in all_visible_lists if status is None or item.status == status
        ]
        if not selected_lists:
            return CampaignListCollectionResponse(
                items=[],
                active_count=active_count,
                archived_count=archived_count,
                can_manage_team_lists=_can_manage_team_lists(codes),
                allowed_entity_types=allowed_types,
            )

        all_items = campaign_list_crud.list_items_for_lists(
            db,
            team_id=team_id,
            campaign_list_ids=[int(c.id) for c in selected_lists],
        )
        entity_ids_by_type: dict[str, set[int]] = {}
        items_by_list: dict[int, list[CampaignListItem]] = {}
        for item in all_items:
            items_by_list.setdefault(int(item.campaign_list_id), []).append(item)
            entity_ids_by_type.setdefault(str(item.entity_type), set()).add(int(item.entity_id))

        visible_by_type: dict[str, set[int]] = {}
        orphan_item_ids: list[int] = []
        for et, eids in entity_ids_by_type.items():
            vis_ids, missing_ids = self._filter_visible_entity_ids(
                db,
                team_id=team_id,
                user_id=user_id,
                entity_type=et,
                entity_ids=eids,
                permission_codes=codes,
            )
            visible_by_type[et] = vis_ids
            if missing_ids:
                for item in all_items:
                    if str(item.entity_type) == et and int(item.entity_id) in missing_ids:
                        orphan_item_ids.append(int(item.id))

        counts_by_list_id: dict[int, int] = {}
        for clist in selected_lists:
            vis_set = visible_by_type.get(str(clist.entity_type), set())
            counts_by_list_id[int(clist.id)] = sum(
                1 for it in items_by_list.get(int(clist.id), []) if int(it.entity_id) in vis_set
            )

        if orphan_item_ids:
            campaign_list_crud.delete_items_by_ids(db, team_id=team_id, item_ids=orphan_item_ids)
            db.commit()

        users_map = self._load_users_map(db, [c.owner_user_id for c in selected_lists])
        serialized: list[CampaignListResponse] = []
        for clist in selected_lists:
            count = counts_by_list_id.get(int(clist.id), 0)
            serialized.append(
                self._serialize_campaign_list(
                    clist,
                    user_id=user_id,
                    permission_codes=codes,
                    visible_item_count=count,
                    users_map=users_map,
                )
            )

        return CampaignListCollectionResponse(
            items=serialized,
            active_count=active_count,
            archived_count=archived_count,
            can_manage_team_lists=_can_manage_team_lists(codes),
            allowed_entity_types=allowed_types,
        )

    def create_campaign_list(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        payload: CampaignListCreateRequest,
    ) -> CampaignListCreateResponse:
        codes = self._get_user_permissions(db, team_id=team_id, user_id=user_id)
        has_membership = (
            payload.entity_type == CampaignListEntityType.DEAL_JOURNEY
            and not (codes & JOURNEY_VIEW_PERMISSIONS)
            and self._has_active_customer_membership(db, team_id=team_id, user_id=user_id)
        )
        if not _can_view_entity_type(
            payload.entity_type, codes, has_customer_membership=has_membership
        ):
            label = ENTITY_TYPE_LABELS[payload.entity_type]
            raise CampaignListPermissionError(f"无权查看{label}，无法创建该对象专题清单")
        if payload.scope == CampaignListScope.TEAM and not _can_manage_team_lists(codes):
            raise CampaignListPermissionError("创建团队共享专题清单需要团队视图管理权限")

        columns_input: list[CampaignColumnInput] = []
        if payload.columns is not None:
            columns_input = payload.columns
        elif payload.template_key is not None:
            tpl = CAMPAIGN_LIST_TEMPLATES.get(payload.template_key)
            if tpl is None:
                raise CampaignListValidationError("未知专题清单模板")
            if tpl["entity_type"] != payload.entity_type:
                raise CampaignListValidationError("所选模板与专题清单对象类型不匹配")
            columns_input = [CampaignColumnInput.model_validate(c) for c in tpl["columns"]]

        column_specs = _normalize_column_specs(columns_input)
        now = business_now()
        campaign_list = CampaignList(
            team_id=team_id,
            name=payload.name.strip(),
            description=payload.description.strip() if payload.description and payload.description.strip() else None,
            entity_type=payload.entity_type,
            scope=payload.scope,
            owner_user_id=user_id,
            status=CampaignListStatus.ACTIVE,
            template_key=payload.template_key,
            created_by=user_id,
            updated_by=user_id,
            created_time=now,
            updated_time=now,
        )
        db.add(campaign_list)
        db.flush()

        for idx, spec in enumerate(column_specs):
            db.add(
                CampaignListColumn(
                    team_id=team_id,
                    campaign_list_id=campaign_list.id,
                    column_key=spec["column_key"],
                    name=spec["name"],
                    field_type=spec["field_type"],
                    sort_order=idx,
                    options_json=spec.get("options_json"),
                    summary_mode=spec.get("summary_mode"),
                    created_time=now,
                    updated_time=now,
                )
            )
        db.flush()

        initial_add_result: CampaignListBatchAddResponse | None = None
        if payload.initial_entity_ids:
            initial_add_result = self._batch_add_items_internal(
                db,
                team_id=team_id,
                user_id=user_id,
                campaign_list=campaign_list,
                entity_public_ids=payload.initial_entity_ids,
                permission_codes=codes,
            )

        db.commit()
        refreshed = campaign_list_crud.get_by_public_id(db, team_id=team_id, public_id=str(campaign_list.public_id))
        assert refreshed is not None
        users_map = self._load_users_map(db, [refreshed.owner_user_id])
        base_resp = self._serialize_campaign_list(
            refreshed,
            user_id=user_id,
            permission_codes=codes,
            visible_item_count=initial_add_result.visible_item_count if initial_add_result else 0,
            users_map=users_map,
        )
        return CampaignListCreateResponse(
            **base_resp.model_dump(),
            initial_add_result=initial_add_result,
        )

    def update_campaign_list(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        list_public_id: str,
        payload: CampaignListUpdateRequest,
    ) -> CampaignListResponse:
        campaign_list, codes = self._require_visible_list(
            db, team_id=team_id, user_id=user_id, list_public_id=list_public_id
        )
        if not _can_manage_list(campaign_list, user_id, codes):
            raise CampaignListPermissionError("无权修改该专题清单配置")
        if campaign_list.status == CampaignListStatus.ARCHIVED:
            raise CampaignListReadOnlyError("已归档的专题清单为只读状态，请先恢复为进行中后再修改")

        if payload.scope is not None and payload.scope != campaign_list.scope:
            if payload.scope == CampaignListScope.TEAM and not _can_manage_team_lists(codes):
                raise CampaignListPermissionError("切换为团队共享需要团队视图管理权限")
            if (
                campaign_list.scope == CampaignListScope.TEAM
                and payload.scope == CampaignListScope.PERSONAL
                and int(campaign_list.owner_user_id) != int(user_id)
            ):
                campaign_list.owner_user_id = user_id
            campaign_list.scope = payload.scope

        if payload.name is not None:
            campaign_list.name = payload.name.strip()
        if payload.description is not None:
            cleaned_desc = payload.description.strip()
            campaign_list.description = cleaned_desc or None
        if payload.columns is not None:
            existing_keys = {str(col.column_key) for col in campaign_list.columns}
            historical_keys = campaign_list_crud.list_historical_column_keys(
                db, team_id=team_id, campaign_list_id=int(campaign_list.id)
            )
            existing_field_types = {str(col.column_key): str(col.field_type) for col in campaign_list.columns}
            specs = _normalize_column_specs(
                payload.columns,
                existing_keys=existing_keys | historical_keys,
                existing_field_types=existing_field_types,
            )
            campaign_list_crud.replace_columns(db, campaign_list=campaign_list, column_specs=specs)
        campaign_list.updated_by = user_id
        campaign_list.updated_time = business_now()
        db.commit()

        refreshed = campaign_list_crud.get_by_public_id(db, team_id=team_id, public_id=list_public_id)
        assert refreshed is not None
        vis_count = self._count_visible_items(
            db, team_id=team_id, user_id=user_id, campaign_list=refreshed, permission_codes=codes
        )
        users_map = self._load_users_map(db, [refreshed.owner_user_id])
        return self._serialize_campaign_list(
            refreshed,
            user_id=user_id,
            permission_codes=codes,
            visible_item_count=vis_count,
            users_map=users_map,
        )

    def archive_campaign_list(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        list_public_id: str,
    ) -> CampaignListResponse:
        campaign_list, codes = self._require_visible_list(
            db, team_id=team_id, user_id=user_id, list_public_id=list_public_id
        )
        if not _can_manage_list(campaign_list, user_id, codes):
            raise CampaignListPermissionError("无权归档该专题清单")
        now = business_now()
        campaign_list.status = CampaignListStatus.ARCHIVED
        campaign_list.archived_at = now
        campaign_list.archived_by = user_id
        campaign_list.updated_by = user_id
        campaign_list.updated_time = now
        db.commit()

        vis_count = self._count_visible_items(
            db, team_id=team_id, user_id=user_id, campaign_list=campaign_list, permission_codes=codes
        )
        users_map = self._load_users_map(db, [campaign_list.owner_user_id])
        return self._serialize_campaign_list(
            campaign_list,
            user_id=user_id,
            permission_codes=codes,
            visible_item_count=vis_count,
            users_map=users_map,
        )

    def restore_campaign_list(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        list_public_id: str,
    ) -> CampaignListResponse:
        campaign_list, codes = self._require_visible_list(
            db, team_id=team_id, user_id=user_id, list_public_id=list_public_id
        )
        if not _can_manage_list(campaign_list, user_id, codes):
            raise CampaignListPermissionError("无权恢复该专题清单")
        now = business_now()
        campaign_list.status = CampaignListStatus.ACTIVE
        campaign_list.archived_at = None
        campaign_list.archived_by = None
        campaign_list.updated_by = user_id
        campaign_list.updated_time = now
        db.commit()

        vis_count = self._count_visible_items(
            db, team_id=team_id, user_id=user_id, campaign_list=campaign_list, permission_codes=codes
        )
        users_map = self._load_users_map(db, [campaign_list.owner_user_id])
        return self._serialize_campaign_list(
            campaign_list,
            user_id=user_id,
            permission_codes=codes,
            visible_item_count=vis_count,
            users_map=users_map,
        )

    def delete_campaign_list(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        list_public_id: str,
    ) -> None:
        campaign_list, codes = self._require_visible_list(
            db, team_id=team_id, user_id=user_id, list_public_id=list_public_id
        )
        if not _can_manage_list(campaign_list, user_id, codes):
            raise CampaignListPermissionError("无权删除该专题清单")
        db.delete(campaign_list)
        db.commit()

    def _count_visible_items(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        campaign_list: CampaignList,
        permission_codes: set[str],
    ) -> int:
        items = campaign_list_crud.list_items(db, team_id=team_id, campaign_list_id=int(campaign_list.id))
        if not items:
            return 0
        vis_ids, _ = self._filter_visible_entity_ids(
            db,
            team_id=team_id,
            user_id=user_id,
            entity_type=str(campaign_list.entity_type),
            entity_ids=[int(it.entity_id) for it in items],
            permission_codes=permission_codes,
        )
        return sum(1 for it in items if int(it.entity_id) in vis_ids)

    def _resolve_entities_by_public_ids(
        self,
        db: Session,
        *,
        team_id: int,
        entity_type: str,
        public_ids: list[str],
    ) -> dict[str, int]:
        cleaned = list(dict.fromkeys(pid.strip() for pid in public_ids if pid and pid.strip()))
        if not cleaned:
            return {}
        if entity_type == CampaignListEntityType.LEAD:
            rows = db.query(Lead.public_id, Lead.id).filter(Lead.team_id == team_id, Lead.public_id.in_(cleaned)).all()
            return {str(r[0]): int(r[1]) for r in rows}
        if entity_type == CampaignListEntityType.CUSTOMER:
            rows = (
                db.query(Customer.public_id, Customer.id)
                .filter(Customer.team_id == team_id, Customer.public_id.in_(cleaned))
                .all()
            )
            return {str(r[0]): int(r[1]) for r in rows}
        if entity_type == CampaignListEntityType.DEAL_JOURNEY:
            rows = (
                db.query(CustomerDealJourney.public_id, CustomerDealJourney.id)
                .filter(
                    CustomerDealJourney.team_id == team_id,
                    CustomerDealJourney.public_id.in_(cleaned),
                    CustomerDealJourney.status != DealJourneyStatus.ARCHIVED,
                )
                .all()
            )
            return {str(r[0]): int(r[1]) for r in rows}
        return {}

    def _batch_add_items_internal(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        campaign_list: CampaignList,
        entity_public_ids: list[str],
        permission_codes: set[str],
    ) -> CampaignListBatchAddResponse:
        ordered_pids = list(dict.fromkeys(pid.strip() for pid in entity_public_ids if pid and pid.strip()))
        entity_type = str(campaign_list.entity_type)
        pid_to_id = self._resolve_entities_by_public_ids(
            db, team_id=team_id, entity_type=entity_type, public_ids=ordered_pids
        )
        visible_ids, _ = self._filter_visible_entity_ids(
            db,
            team_id=team_id,
            user_id=user_id,
            entity_type=entity_type,
            entity_ids=pid_to_id.values(),
            permission_codes=permission_codes,
        )
        # Lock parent list row to serialize concurrent batch adds on the same list
        db.query(CampaignList.id).filter(
            CampaignList.team_id == team_id,
            CampaignList.id == int(campaign_list.id),
        ).with_for_update().first()
        existing_items = campaign_list_crud.list_items(db, team_id=team_id, campaign_list_id=int(campaign_list.id))
        existing_entity_ids = {int(it.entity_id) for it in existing_items}

        now = business_now()
        added_count = 0
        skipped_count = 0
        rejected_count = 0
        results: list[CampaignListBatchAddItemResult] = []

        for pid in ordered_pids:
            eid = pid_to_id.get(pid)
            if eid is None:
                rejected_count += 1
                results.append(
                    CampaignListBatchAddItemResult(entity_id=pid, status="rejected", reason="记录不存在或类型不匹配")
                )
                continue
            if eid not in visible_ids:
                rejected_count += 1
                results.append(
                    CampaignListBatchAddItemResult(entity_id=pid, status="rejected", reason="无权查看该记录")
                )
                continue
            if eid in existing_entity_ids:
                skipped_count += 1
                results.append(CampaignListBatchAddItemResult(entity_id=pid, status="skipped", reason="已在当前清单中"))
                continue

            try:
                with db.begin_nested():
                    db.add(
                        CampaignListItem(
                            team_id=team_id,
                            campaign_list_id=int(campaign_list.id),
                            entity_type=entity_type,
                            entity_id=eid,
                            custom_values_json={},
                            added_by=user_id,
                            updated_by=user_id,
                            created_time=now,
                            updated_time=now,
                        )
                    )
                    db.flush()
            except IntegrityError:
                existing_entity_ids.add(eid)
                skipped_count += 1
                results.append(CampaignListBatchAddItemResult(entity_id=pid, status="skipped", reason="已在当前清单中"))
                continue
            existing_entity_ids.add(eid)
            added_count += 1
            results.append(CampaignListBatchAddItemResult(entity_id=pid, status="added"))
        if added_count > 0:
            campaign_list.updated_by = user_id
            campaign_list.updated_time = now
            db.flush()

        visible_count = self._count_visible_items(
            db, team_id=team_id, user_id=user_id, campaign_list=campaign_list, permission_codes=permission_codes
        )
        return CampaignListBatchAddResponse(
            campaign_list_id=str(campaign_list.public_id),
            campaign_list_name=str(campaign_list.name),
            entity_type=entity_type,
            total_requested=len(ordered_pids),
            added_count=added_count,
            skipped_count=skipped_count,
            rejected_count=rejected_count,
            visible_item_count=visible_count,
            results=results,
        )

    def batch_add_items(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        list_public_id: str,
        entity_public_ids: list[str],
    ) -> CampaignListBatchAddResponse:
        campaign_list, codes = self._require_visible_list(
            db, team_id=team_id, user_id=user_id, list_public_id=list_public_id
        )
        if not _can_manage_list(campaign_list, user_id, codes):
            raise CampaignListPermissionError("无权向该专题清单添加记录")
        if campaign_list.status == CampaignListStatus.ARCHIVED:
            raise CampaignListReadOnlyError("已归档的专题清单不可添加记录，请先恢复为进行中")

        result = self._batch_add_items_internal(
            db,
            team_id=team_id,
            user_id=user_id,
            campaign_list=campaign_list,
            entity_public_ids=entity_public_ids,
            permission_codes=codes,
        )
        db.commit()
        return result

    def remove_item(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        list_public_id: str,
        item_public_id: str,
    ) -> None:
        campaign_list, codes = self._require_visible_list(
            db, team_id=team_id, user_id=user_id, list_public_id=list_public_id
        )
        if not _can_manage_list(campaign_list, user_id, codes):
            raise CampaignListPermissionError("无权从该专题清单移出记录")
        if campaign_list.status == CampaignListStatus.ARCHIVED:
            raise CampaignListReadOnlyError("已归档的专题清单不可移出记录，请先恢复为进行中")
        item = campaign_list_crud.get_item_by_public_id(
            db,
            team_id=team_id,
            campaign_list_id=int(campaign_list.id),
            item_public_id=item_public_id,
        )
        if item is None:
            raise CampaignListNotFoundError("清单成员不存在")
        db.delete(item)
        campaign_list.updated_by = user_id
        campaign_list.updated_time = business_now()
        db.commit()

    def _build_entity_snapshots(
        self,
        db: Session,
        *,
        team_id: int,
        entity_type: str,
        entity_ids: list[int],
        permission_codes: set[str],
    ) -> dict[int, CampaignEntitySnapshot]:
        if not entity_ids:
            return {}

        if entity_type == CampaignListEntityType.LEAD:
            leads = (
                db.query(Lead)
                .options(selectinload(Lead.acquisition_source))
                .filter(Lead.team_id == team_id, Lead.id.in_(entity_ids))
                .all()
            )
            users_map = self._load_users_map(db, [str(lead.owner_id) if lead.owner_id else None for lead in leads])
            snapshots: dict[int, CampaignEntitySnapshot] = {}
            for lead in leads:
                owner = users_map.get(str(lead.owner_id)) if lead.owner_id else None
                st_val = _enum_int_value(lead.status)
                st_label, st_tone = LEAD_STATUS_LABELS.get(st_val if st_val is not None else 0, ("新建", "info"))
                scale_text = (
                    str(lead.company_scale.value)
                    if hasattr(lead.company_scale, "value")
                    else (str(lead.company_scale) if lead.company_scale else "")
                )
                subtitle_parts = [str(p) for p in [lead.city, scale_text] if p]
                source_name = (
                    str(lead.acquisition_source.name)
                    if lead.acquisition_source is not None and getattr(lead.acquisition_source, "name", None)
                    else str(lead.source or "")
                )
                snapshots[int(lead.id)] = CampaignEntitySnapshot(
                    public_id=str(lead.public_id),
                    entity_type=entity_type,
                    name=str(lead.lead_name or ""),
                    subtitle=" · ".join(subtitle_parts) or None,
                    status=st_val,
                    status_label=st_label,
                    status_tone=st_tone,
                    owner_id=str(lead.owner_id) if lead.owner_id else None,
                    owner_name=str(owner.name) if owner and owner.name else None,
                    owner_avatar_url=owner.avatar_url if owner else None,
                    contact_name=str(lead.contact_name or "") or None,
                    contact_phone=str(lead.contact_phone or "") or None,
                    source=source_name or None,
                    is_converted=(st_val == LeadStatus.CONVERTED.value),
                )
            return snapshots

        if entity_type == CampaignListEntityType.CUSTOMER:
            customers = (
                db.query(Customer)
                .filter(Customer.team_id == team_id, Customer.id.in_(entity_ids))
                .all()
            )
            users_map = self._load_users_map(db, [c.owner_id for c in customers])
            industry_codes = [str(c.industry) for c in customers if c.industry]
            industry_map = industry_crud.get_by_codes_with_parent(db, industry_codes) if industry_codes else {}
            rollups = load_customer_analysis_rollups(db, team_id=team_id, customer_ids=[int(c.id) for c in customers])
            can_view_opps = bool(permission_codes & {"opportunity:view:all", "opportunity:view:own"})

            snapshots = {}
            for cust in customers:
                cid = int(cust.id)
                owner = users_map.get(str(cust.owner_id)) if cust.owner_id else None
                ind_obj = industry_map.get(str(cust.industry)) if cust.industry else None
                industry_name = (
                    str(ind_obj.name)
                    if ind_obj is not None
                    else (str(cust.industry) if cust.industry else None)
                )
                subtitle_parts = [str(p) for p in [industry_name, cust.city] if p]
                rollup = rollups.get(cid)
                days_until_expiry = rollup.days_until_license_expiry if rollup is not None else None
                if days_until_expiry is None and cust.license_expiry_date is not None and not cust.license_is_permanent:
                    days_until_expiry = (cust.license_expiry_date - business_now().date()).days
                expiry_label, expiry_tone = _format_license_expiry(
                    license_expiry_date=cust.license_expiry_date,
                    license_is_permanent=bool(cust.license_is_permanent),
                    days_until_expiry=days_until_expiry,
                )
                open_opp_amount: float | None = None
                if can_view_opps:
                    raw_amt = rollup.open_opportunity_amount if rollup is not None else Decimal("0")
                    open_opp_amount = float(raw_amt or 0)
                st_val = _enum_int_value(cust.status)
                st_label, st_tone = CUSTOMER_STATUS_LABELS.get(st_val if st_val is not None else 0, ("跟进中", "info"))
                snapshots[cid] = CampaignEntitySnapshot(
                    public_id=str(cust.public_id),
                    entity_type=entity_type,
                    name=str(cust.account_name or ""),
                    subtitle=" · ".join(subtitle_parts) or None,
                    status=st_val,
                    status_label=st_label,
                    status_tone=st_tone,
                    owner_id=str(cust.owner_id) if cust.owner_id else None,
                    owner_name=str(owner.name) if owner and owner.name else None,
                    owner_avatar_url=owner.avatar_url if owner else None,
                    city=str(cust.city or "") or None,
                    industry_name=industry_name,
                    license_expiry_date=cust.license_expiry_date,
                    license_is_permanent=bool(cust.license_is_permanent),
                    days_until_license_expiry=days_until_expiry,
                    license_expiry_label=expiry_label,
                    license_expiry_tone=expiry_tone,
                    open_opportunity_amount=open_opp_amount,
                    open_opportunity_amount_masked=not can_view_opps,
                )
            return snapshots

        if entity_type == CampaignListEntityType.DEAL_JOURNEY:
            journey_rows = (
                db.query(CustomerDealJourney, Customer, Opportunity)
                .join(
                    Customer,
                    and_(
                        Customer.id == CustomerDealJourney.customer_id,
                        Customer.team_id == CustomerDealJourney.team_id,
                    ),
                )
                .outerjoin(
                    Opportunity,
                    and_(
                        Opportunity.id == CustomerDealJourney.primary_opportunity_id,
                        Opportunity.team_id == CustomerDealJourney.team_id,
                    ),
                )
                .filter(
                    CustomerDealJourney.team_id == team_id,
                    CustomerDealJourney.id.in_(entity_ids),
                    CustomerDealJourney.status != DealJourneyStatus.ARCHIVED,
                )
                .all()
            )
            jids = [int(j.id) for j, _, _ in journey_rows]
            metrics_map = load_journey_metrics(db, team_id, jids)
            invoice_map = load_invoice_summaries(db, team_id, jids)
            progress_map = load_cumulative_progress_percentages(
                db,
                team_id,
                [j for j, _, _ in journey_rows],
                primary_opportunity_by_journey={
                    int(j.id): opp for j, _, opp in journey_rows
                },
            )
            owner_ids = [
                opp.owner_id if (opp is not None and opp.owner_id) else cust.owner_id
                for _, cust, opp in journey_rows
            ]
            users_map = self._load_users_map(db, owner_ids)
            can_view_contract = bool(permission_codes & _CONTRACT_VIEW_PERMISSIONS)
            can_view_payment = bool(permission_codes & _PAYMENT_VIEW_PERMISSIONS)
            empty_invoice = BusinessJourneyInvoiceSummary(
                application_count=0,
                issued_count=0,
                applied_amount=0,
                issued_amount=0,
            )

            snapshots = {}
            for journey, cust, opp in journey_rows:
                jid = int(journey.id)
                resolved_owner_id = (
                    str(opp.owner_id)
                    if (opp is not None and opp.owner_id)
                    else (str(cust.owner_id) if cust.owner_id else None)
                )
                owner = users_map.get(resolved_owner_id) if resolved_owner_id else None
                metrics = metrics_map.get(jid) or empty_journey_metrics()
                inv_summary = invoice_map.get(jid, empty_invoice)
                board_stage = infer_board_stage(
                    journey,
                    opp,
                    metrics.contract_summary,
                    metrics.payment_summary,
                    inv_summary,
                )
                board_stage_label = BOARD_STAGE_LABELS.get(board_stage, board_stage)
                stage_tone = (
                    "success"
                    if board_stage == "completed"
                    else ("danger" if board_stage in ("lost", "approval_rejected") else "neutral")
                )
                progress_pct = int(progress_map.get(jid, 0))
                opp_amount = float(opp.total_amount or 0) if opp is not None else 0.0

                contract_count = metrics.contract_summary.count if can_view_contract else None
                contract_amount = (
                    float(metrics.contract_amount)
                    if can_view_contract and metrics.contract_amount is not None
                    else None
                )
                payment_plan_count = metrics.payment_summary.plan_count if can_view_payment else None
                payment_remaining_amount = (
                    float(metrics.payment_remaining_amount)
                    if can_view_payment and metrics.payment_remaining_amount is not None
                    else None
                )

                snapshots[jid] = CampaignEntitySnapshot(
                    public_id=str(journey.public_id),
                    entity_type=entity_type,
                    name=str(journey.name or ""),
                    subtitle=str(cust.account_name) if cust.account_name else None,
                    status=None,
                    status_label=board_stage_label,
                    status_tone=stage_tone,
                    owner_id=resolved_owner_id,
                    owner_name=str(owner.name) if owner and owner.name else None,
                    owner_avatar_url=owner.avatar_url if owner else None,
                    customer_public_id=str(cust.public_id),
                    customer_name=str(cust.account_name or "") or None,
                    board_stage=board_stage,
                    board_stage_label=board_stage_label,
                    cumulative_progress_percent=progress_pct,
                    opportunity_amount=opp_amount,
                    contract_count=contract_count,
                    contract_amount=contract_amount,
                    contract_amount_masked=not can_view_contract,
                    payment_plan_count=payment_plan_count,
                    payment_remaining_amount=payment_remaining_amount,
                    payment_remaining_masked=not can_view_payment,
                    is_active_journey=board_stage not in _DEAL_JOURNEY_NON_ACTIVE_STAGES,
                )
            return snapshots

        return {}

    def _build_custom_displays(
        self,
        *,
        columns: list[CampaignListColumn],
        custom_values: dict[str, Any],
        users_map: dict[str, User],
    ) -> tuple[dict[str, str | None], dict[str, CampaignColumnValueDisplay]]:
        normalized_values: dict[str, str | None] = {}
        displays: dict[str, CampaignColumnValueDisplay] = {}

        for col in columns:
            key = str(col.column_key)
            raw = custom_values.get(key)
            raw_str = str(raw).strip() if raw is not None and str(raw).strip() != "" else None
            normalized_values[key] = raw_str

            if col.field_type == CampaignListColumnType.SINGLE_SELECT:
                opt_map: dict[str, dict[str, str]] = {}
                for opt in (col.options_json or []):
                    if isinstance(opt, dict) and opt.get("value"):
                        opt_map[str(opt["value"])] = {
                            "label": str(opt.get("label") or opt["value"]),
                            "tone": str(opt.get("tone") or CampaignListOptionTone.NEUTRAL),
                        }
                if raw_str is None:
                    displays[key] = CampaignColumnValueDisplay(raw_value=None, label=None, tone="neutral")
                elif raw_str in opt_map:
                    matched = opt_map[raw_str]
                    displays[key] = CampaignColumnValueDisplay(
                        raw_value=raw_str,
                        label=matched["label"],
                        tone=matched["tone"],
                        is_legacy_option=False,
                    )
                else:
                    # Edge case #2: retain historical deleted/renamed option text instead of silently losing it
                    displays[key] = CampaignColumnValueDisplay(
                        raw_value=raw_str,
                        label=raw_str,
                        tone="neutral",
                        is_legacy_option=True,
                    )
            elif col.field_type == CampaignListColumnType.TEAM_MEMBER:
                if raw_str is None:
                    displays[key] = CampaignColumnValueDisplay(raw_value=None, label=None, tone="neutral")
                else:
                    member = users_map.get(raw_str)
                    if member is not None:
                        is_active = member.status == UserStatus.ACTIVE
                        displays[key] = CampaignColumnValueDisplay(
                            raw_value=raw_str,
                            label=str(member.name or raw_str),
                            tone="info" if is_active else "neutral",
                            member=CampaignMemberBrief(
                                id=str(member.id),
                                name=str(member.name or raw_str),
                                avatar_url=member.avatar_url,
                                is_active=is_active,
                            ),
                        )
                    else:
                        displays[key] = CampaignColumnValueDisplay(raw_value=raw_str, label=raw_str, tone="neutral")
            else:
                displays[key] = CampaignColumnValueDisplay(raw_value=raw_str, label=raw_str, tone="neutral")

        return normalized_values, displays

    @staticmethod
    def _build_status_chips(
        *,
        column_key: str,
        configured_opts: list[dict[str, Any]],
        rows: list[CampaignListItemRowResponse],
    ) -> list[CampaignColumnOptionCount]:
        """状态快筛胶囊: 按配置顺序给出全部选项(含 0 条), 历史值和「未填写」只在有记录时追加。"""
        value_counts: dict[str, int] = {}
        empty_count = 0
        for row in rows:
            value = row.custom_values.get(column_key)
            if value is None or value == "":
                empty_count += 1
            else:
                value_counts[value] = value_counts.get(value, 0) + 1

        configured_values = {str(opt["value"]) for opt in configured_opts}
        chips = [
            CampaignColumnOptionCount(
                value=str(opt["value"]),
                label=str(opt.get("label") or opt["value"]),
                tone=str(opt.get("tone") or "neutral"),
                count=value_counts.get(str(opt["value"]), 0),
            )
            for opt in configured_opts
        ]
        chips.extend(
            CampaignColumnOptionCount(value=value, label=value, tone="neutral", count=count)
            for value, count in value_counts.items()
            if value not in configured_values
        )
        if empty_count > 0:
            chips.append(
                CampaignColumnOptionCount(
                    value=_EMPTY_FILTER_VALUE, label="未填写", tone="neutral", count=empty_count
                )
            )
        return chips

    def _compute_full_summary(
        self,
        *,
        campaign_list: CampaignList,
        rows: list[CampaignListItemRowResponse],
        chip_rows: list[CampaignListItemRowResponse] | None = None,
        total_raw_count: int,
        permission_codes: set[str],
    ) -> CampaignListSummaryResponse:
        entity_type = str(campaign_list.entity_type)
        unit = ENTITY_TYPE_UNITS.get(entity_type, "条")
        total = len(rows)

        expiring_30d_count: int | None = None
        open_opp_total: float | None = None
        open_opp_masked = False
        converted_count: int | None = None
        active_lead_count: int | None = None
        active_journey_count: int | None = None
        owner_count: int | None = None
        average_progress_percent: int | None = None
        total_opp_amount: float | None = None
        total_contract_amount: float | None = None
        contract_amount_masked = False
        total_payment_remaining_amount: float | None = None
        payment_remaining_masked = False

        if entity_type == CampaignListEntityType.CUSTOMER:
            can_view_opps = bool(permission_codes & {"opportunity:view:all", "opportunity:view:own"})
            open_opp_masked = not can_view_opps
            expiring_30d_count = sum(
                1
                for r in rows
                if not r.entity.license_is_permanent
                and r.entity.days_until_license_expiry is not None
                and r.entity.days_until_license_expiry <= 30
            )
            if can_view_opps:
                open_opp_total = round(sum(float(r.entity.open_opportunity_amount or 0) for r in rows), 2)
        elif entity_type == CampaignListEntityType.LEAD:
            converted_count = sum(1 for r in rows if r.entity.is_converted)
            active_lead_count = sum(1 for r in rows if r.entity.status in (0, 1))
        elif entity_type == CampaignListEntityType.DEAL_JOURNEY:
            can_view_contract = bool(permission_codes & _CONTRACT_VIEW_PERMISSIONS)
            can_view_payment = bool(permission_codes & _PAYMENT_VIEW_PERMISSIONS)
            contract_amount_masked = not can_view_contract
            payment_remaining_masked = not can_view_payment
            active_journey_count = sum(1 for r in rows if r.entity.is_active_journey)
            owner_count = len({r.entity.owner_id for r in rows if r.entity.owner_id})
            average_progress_percent = (
                round(sum(int(r.entity.cumulative_progress_percent or 0) for r in rows) / total)
                if total > 0
                else None
            )
            total_opp_amount = round(sum(float(r.entity.opportunity_amount or 0) for r in rows), 2)
            if can_view_contract:
                total_contract_amount = round(
                    sum(float(r.entity.contract_amount or 0) for r in rows), 2
                )
            if can_view_payment:
                total_payment_remaining_amount = round(
                    sum(float(r.entity.payment_remaining_amount or 0) for r in rows), 2
                )
        col_summaries: list[CampaignColumnSummaryResponse] = []
        status_chips: list[CampaignColumnOptionCount] = []

        for col in campaign_list.columns:
            key = str(col.column_key)
            filled_count = 0
            empty_count = 0
            value_counts: dict[str, int] = {}

            for r in rows:
                val = r.custom_values.get(key)
                if val is not None and val != "":
                    filled_count += 1
                    value_counts[val] = value_counts.get(val, 0) + 1
                else:
                    empty_count += 1

            counts_by_value: list[CampaignColumnOptionCount] = []
            highlight_label = ""
            highlight_tone = "neutral"

            if col.field_type == CampaignListColumnType.SINGLE_SELECT:
                configured_opts = [
                    opt for opt in (col.options_json or []) if isinstance(opt, dict) and opt.get("value")
                ]
                configured_vals: set[str] = set()
                for opt in configured_opts:
                    v = str(opt["value"])
                    configured_vals.add(v)
                    counts_by_value.append(
                        CampaignColumnOptionCount(
                            value=v,
                            label=str(opt.get("label") or v),
                            tone=str(opt.get("tone") or "neutral"),
                            count=value_counts.get(v, 0),
                        )
                    )
                for extra_v, extra_c in value_counts.items():
                    if extra_v not in configured_vals:
                        counts_by_value.append(
                            CampaignColumnOptionCount(
                                value=extra_v,
                                label=extra_v,
                                tone="neutral",
                                count=extra_c,
                            )
                        )

                if not status_chips and counts_by_value:
                    status_chips = self._build_status_chips(
                        column_key=key,
                        configured_opts=configured_opts,
                        rows=rows if chip_rows is None else chip_rows,
                    )

                if col.summary_mode == "NON_DEFAULT_COUNT" and configured_opts:
                    default_val = str(configured_opts[0]["value"])
                    non_default_count = sum(
                        c.count for c in counts_by_value if c.value != default_val
                    )
                    highlight_label = (
                        f"需介入 {non_default_count} {unit}"
                        if "介入" in str(col.name)
                        else f"非默认 {non_default_count} {unit}"
                    )
                    highlight_tone = "warning" if non_default_count > 0 else "neutral"
                else:
                    success_opt = next((c for c in counts_by_value if c.tone == "success"), None)
                    if success_opt is not None:
                        highlight_label = f"{success_opt.label} {success_opt.count}/{total}"
                        highlight_tone = "success" if success_opt.count > 0 else "neutral"
                    elif counts_by_value:
                        top_opt = max(counts_by_value, key=lambda c: c.count)
                        highlight_label = f"{top_opt.label} {top_opt.count}/{total}"
                        highlight_tone = top_opt.tone if top_opt.count > 0 else "neutral"
            elif col.field_type == CampaignListColumnType.SHORT_TEXT:
                if total > 0 and empty_count == 0:
                    highlight_label = "已全部填写"
                    highlight_tone = "success"
                else:
                    short_name = str(col.name).replace("本周", "")
                    highlight_label = f"未填{short_name} {empty_count} {unit}"
                    highlight_tone = "neutral"
            elif col.field_type == CampaignListColumnType.TEAM_MEMBER:
                highlight_label = f"已指派 {filled_count}/{total}"
                highlight_tone = "info" if filled_count > 0 else "neutral"

            col_summaries.append(
                CampaignColumnSummaryResponse(
                    column_key=key,
                    name=str(col.name),
                    field_type=str(col.field_type),
                    filled_count=filled_count,
                    empty_count=empty_count,
                    highlight_label=highlight_label,
                    highlight_tone=highlight_tone,
                    counts_by_value=counts_by_value,
                )
            )

        return CampaignListSummaryResponse(
            total_visible_count=total,
            total_raw_count=total_raw_count,
            unit_label=unit,
            expiring_30d_count=expiring_30d_count,
            open_opportunity_amount_total=open_opp_total,
            open_opportunity_amount_masked=open_opp_masked,
            converted_count=converted_count,
            active_lead_count=active_lead_count,
            active_journey_count=active_journey_count,
            owner_count=owner_count,
            average_progress_percent=average_progress_percent,
            total_opportunity_amount=total_opp_amount,
            total_contract_amount=total_contract_amount,
            contract_amount_masked=contract_amount_masked,
            total_payment_remaining_amount=total_payment_remaining_amount,
            payment_remaining_masked=payment_remaining_masked,
            columns=col_summaries,
            status_chips=status_chips,
        )

    def _build_export_catalog(
        self,
        *,
        campaign_list: CampaignList,
        permission_codes: set[str],
    ) -> ListExportCatalog:
        entity_type = str(campaign_list.entity_type)
        fields: list[ListExportField] = []
        if entity_type == CampaignListEntityType.CUSTOMER:
            fields.extend(
                [
                    ListExportField("entity_name", "客户名称", "text"),
                    ListExportField("entity_subtitle", "行业与城市", "text"),
                    ListExportField("owner_name", "负责人", "text"),
                    ListExportField("license_expiry_label", "授权到期", "text"),
                ]
            )
            if permission_codes & {"opportunity:view:all", "opportunity:view:own"}:
                fields.append(ListExportField("open_opportunity_amount", "在跟商机额", "currency"))
        elif entity_type == CampaignListEntityType.LEAD:
            fields.extend(
                [
                    ListExportField("entity_name", "线索名称", "text"),
                    ListExportField("contact_name", "联系人", "text"),
                    ListExportField("contact_phone", "联系电话", "text"),
                    ListExportField("source", "获客来源", "text"),
                    ListExportField("status_label", "线索状态", "text"),
                    ListExportField("owner_name", "负责人", "text"),
                ]
            )
        elif entity_type == CampaignListEntityType.DEAL_JOURNEY:
            fields.extend(
                [
                    ListExportField("entity_name", "旅程名称", "text"),
                    ListExportField("customer_name", "客户名称", "text"),
                    ListExportField("owner_name", "负责人", "text"),
                    ListExportField("board_stage_label", "当前阶段", "text"),
                    ListExportField("cumulative_progress_percent", "累计进度(%)", "number"),
                    ListExportField("opportunity_amount", "商机金额", "currency"),
                ]
            )
            if permission_codes & _CONTRACT_VIEW_PERMISSIONS:
                fields.append(ListExportField("contract_amount", "合同金额", "currency"))
            if permission_codes & _PAYMENT_VIEW_PERMISSIONS:
                fields.append(ListExportField("payment_remaining_amount", "待回款金额", "currency"))

        for col in campaign_list.columns:
            # Safe key suffix prevents accidental *_id collision with ListExportCatalog safety guard
            fields.append(ListExportField(f"custom__{col.column_key}__val", str(col.name), "text"))

        return ListExportCatalog(
            resource=f"campaign_list_{campaign_list.public_id}",
            sheet_name=str(campaign_list.name),
            fields=fields,
        )

    def _load_visible_rows_for_list(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        campaign_list: CampaignList,
        permission_codes: set[str],
        search: str | None = None,
        column_filters: dict[str, str] | None = None,
    ) -> tuple[list[CampaignListItemRowResponse], int]:
        raw_items = campaign_list_crud.list_items(db, team_id=team_id, campaign_list_id=int(campaign_list.id))
        if not raw_items:
            return [], 0

        entity_type = str(campaign_list.entity_type)
        visible_entity_ids, missing_entity_ids = self._filter_visible_entity_ids(
            db,
            team_id=team_id,
            user_id=user_id,
            entity_type=entity_type,
            entity_ids=[int(it.entity_id) for it in raw_items],
            permission_codes=permission_codes,
        )
        if missing_entity_ids:
            orphan_ids = [int(it.id) for it in raw_items if int(it.entity_id) in missing_entity_ids]
            raw_items = [it for it in raw_items if int(it.entity_id) not in missing_entity_ids]
            campaign_list_crud.delete_items_by_ids(db, team_id=team_id, item_ids=orphan_ids)
            db.commit()

        visible_items = [it for it in raw_items if int(it.entity_id) in visible_entity_ids]
        if not visible_items:
            return [], len(raw_items)

        snapshots = self._build_entity_snapshots(
            db,
            team_id=team_id,
            entity_type=entity_type,
            entity_ids=[int(it.entity_id) for it in visible_items],
            permission_codes=permission_codes,
        )

        # Collect user IDs referenced in added_by + TEAM_MEMBER custom columns
        member_col_keys = [
            str(col.column_key)
            for col in campaign_list.columns
            if col.field_type == CampaignListColumnType.TEAM_MEMBER
        ]
        user_ids_to_load: list[int | str | None] = [it.added_by for it in visible_items]
        for it in visible_items:
            cvals: dict[str, Any] = it.custom_values_json if isinstance(it.custom_values_json, dict) else {}
            for key in member_col_keys:
                if cvals.get(key):
                    user_ids_to_load.append(cvals.get(key))
        users_map = self._load_users_map(db, user_ids_to_load)

        rows: list[CampaignListItemRowResponse] = []
        for it in visible_items:
            snap = snapshots.get(int(it.entity_id))
            if snap is None:
                continue
            raw_custom: dict[str, Any] = it.custom_values_json if isinstance(it.custom_values_json, dict) else {}
            norm_values, custom_displays = self._build_custom_displays(
                columns=list(campaign_list.columns),
                custom_values=raw_custom,
                users_map=users_map,
            )
            added_by_user = users_map.get(str(it.added_by))
            rows.append(
                CampaignListItemRowResponse(
                    id=str(it.public_id),
                    public_id=str(it.public_id),
                    entity_type=entity_type,
                    entity_public_id=snap.public_id,
                    entity=snap,
                    custom_values=norm_values,
                    custom_displays=custom_displays,
                    added_by=str(it.added_by),
                    added_by_name=str(added_by_user.name) if added_by_user and added_by_user.name else None,
                    created_time=it.created_time,
                    updated_time=it.updated_time,
                )
            )

        return self._filter_visible_rows(rows, search=search, column_filters=column_filters), len(raw_items)

    @staticmethod
    def _filter_visible_rows(
        rows: list[CampaignListItemRowResponse],
        *,
        search: str | None = None,
        column_filters: dict[str, str] | None = None,
    ) -> list[CampaignListItemRowResponse]:
        keyword = (search or "").strip().lower()
        active_col_filters = {
            k.strip().lower(): v.strip()
            for k, v in (column_filters or {}).items()
            if k and v is not None and str(v).strip() != ""
        }
        if not keyword and not active_col_filters:
            return rows
        filtered: list[CampaignListItemRowResponse] = []
        for row in rows:
            if keyword:
                haystack = " ".join(
                    filter(
                        None,
                        [
                            row.entity.name,
                            row.entity.subtitle,
                            row.entity.owner_name,
                            row.entity.contact_name,
                            row.entity.contact_phone,
                            row.entity.customer_name,
                            row.entity.board_stage_label,
                            *(d.label for d in row.custom_displays.values() if d.label),
                        ],
                    )
                ).lower()
                if keyword not in haystack:
                    continue
            matched = True
            for fkey, fval in active_col_filters.items():
                actual = row.custom_values.get(fkey)
                if fval == _EMPTY_FILTER_VALUE:
                    if actual is not None and actual != "":
                        matched = False
                        break
                elif actual != fval:
                    matched = False
                    break
            if matched:
                filtered.append(row)
        return filtered

    def _split_rows_for_summary(
        self,
        *,
        campaign_list: CampaignList,
        unfiltered_rows: list[CampaignListItemRowResponse],
        search: str | None = None,
        column_filters: dict[str, str] | None = None,
    ) -> tuple[list[CampaignListItemRowResponse], list[CampaignListItemRowResponse]]:
        primary_select_key = next(
            (
                str(col.column_key).strip().lower()
                for col in campaign_list.columns
                if col.field_type == CampaignListColumnType.SINGLE_SELECT
            ),
            None,
        )
        if primary_select_key is None or not column_filters:
            filtered = self._filter_visible_rows(unfiltered_rows, search=search, column_filters=column_filters)
            return filtered, filtered

        other_filters: dict[str, str] = {}
        primary_filter: dict[str, str] = {}
        for k, v in column_filters.items():
            if k.strip().lower() == primary_select_key:
                primary_filter[k] = v
            else:
                other_filters[k] = v
        chip_rows = self._filter_visible_rows(unfiltered_rows, search=search, column_filters=other_filters)
        filtered_rows = self._filter_visible_rows(chip_rows, search=None, column_filters=primary_filter)
        return filtered_rows, chip_rows

    def list_items(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        list_public_id: str,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        column_filters: dict[str, str] | None = None,
        focus_entity_id: str | None = None,
        auto_locate_focus: bool = True,
    ) -> CampaignListItemsResponse:
        campaign_list, codes = self._require_visible_list(
            db, team_id=team_id, user_id=user_id, list_public_id=list_public_id
        )
        unfiltered_rows, total_raw_count = self._load_visible_rows_for_list(
            db,
            team_id=team_id,
            user_id=user_id,
            campaign_list=campaign_list,
            permission_codes=codes,
        )
        all_rows, chip_rows = self._split_rows_for_summary(
            campaign_list=campaign_list,
            unfiltered_rows=unfiltered_rows,
            search=search,
            column_filters=column_filters,
        )
        # Summary is computed on ALL visible filtered rows so pagination never alters totals
        summary = self._compute_full_summary(
            campaign_list=campaign_list,
            rows=all_rows,
            chip_rows=chip_rows,
            total_raw_count=total_raw_count,
            permission_codes=codes,
        )

        total = len(all_rows)
        effective_page = max(1, page)
        effective_size = max(1, min(100, page_size))
        focus_found = False
        focus_page: int | None = None
        focus_item_id: str | None = None

        if focus_entity_id and focus_entity_id.strip():
            target = focus_entity_id.strip()
            for idx, r in enumerate(all_rows):
                if r.entity_public_id == target or r.public_id == target:
                    focus_found = True
                    focus_page = (idx // effective_size) + 1
                    focus_item_id = r.public_id
                    if auto_locate_focus:
                        effective_page = focus_page
                    break

        if total == 0:
            effective_page = 1
        else:
            max_page = (total + effective_size - 1) // effective_size
            if effective_page > max_page:
                effective_page = max_page

        start = (effective_page - 1) * effective_size
        page_rows = all_rows[start : start + effective_size]
        users_map = self._load_users_map(db, [campaign_list.owner_user_id])
        list_resp = self._serialize_campaign_list(
            campaign_list,
            user_id=user_id,
            permission_codes=codes,
            visible_item_count=summary.total_visible_count,
            users_map=users_map,
        )
        export_catalog = self._build_export_catalog(campaign_list=campaign_list, permission_codes=codes)
        export_fields = [
            {"key": f.key, "label": f.label, "cell_type": f.cell_type}
            for f in export_catalog.fields
        ]
        team_members = self._load_active_team_members(db, team_id=team_id)

        return CampaignListItemsResponse(
            campaign_list=list_resp,
            items=page_rows,
            total=total,
            page=effective_page,
            page_size=effective_size,
            focus_found=focus_found,
            focus_page=focus_page,
            focus_item_id=focus_item_id,
            summary=summary,
            team_members=team_members,
            export_fields=export_fields,
        )

    def patch_item_cell(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        list_public_id: str,
        item_public_id: str,
        payload: CampaignListCellPatchRequest,
    ) -> CampaignListCellPatchResponse:
        campaign_list, codes = self._require_visible_list(
            db, team_id=team_id, user_id=user_id, list_public_id=list_public_id
        )
        if campaign_list.status == CampaignListStatus.ARCHIVED:
            raise CampaignListReadOnlyError("已归档的专题清单为只读状态，不可修改专属列")

        item = campaign_list_crud.get_item_by_public_id(
            db,
            team_id=team_id,
            campaign_list_id=int(campaign_list.id),
            item_public_id=item_public_id,
            for_update=True,
        )
        if item is None:
            raise CampaignListNotFoundError("清单成员不存在")

        # Verify caller has view access to this entity row (Q1=A: only editable on rows visible to caller)
        visible_ids, _ = self._filter_visible_entity_ids(
            db,
            team_id=team_id,
            user_id=user_id,
            entity_type=str(campaign_list.entity_type),
            entity_ids=[int(item.entity_id)],
            permission_codes=codes,
        )
        if int(item.entity_id) not in visible_ids:
            raise CampaignListPermissionError("无权编辑该记录的专题列")

        column = next((c for c in campaign_list.columns if str(c.column_key) == payload.column_key), None)
        if column is None:
            raise CampaignListValidationError("指定的专属列不存在")

        cleaned_val = payload.value.strip() if payload.value is not None else ""
        stored_val: str | None = None
        if cleaned_val != "":
            if column.field_type == CampaignListColumnType.SINGLE_SELECT:
                allowed_vals = {
                    str(opt["value"])
                    for opt in (column.options_json or [])
                    if isinstance(opt, dict) and opt.get("value")
                }
                if cleaned_val not in allowed_vals:
                    raise CampaignListValidationError(f"「{cleaned_val}」不是「{column.name}」的有效选项")
                stored_val = cleaned_val
            elif column.field_type == CampaignListColumnType.SHORT_TEXT:
                if len(cleaned_val) > 200:
                    raise CampaignListValidationError("短文本内容不能超过 200 个字符")
                stored_val = cleaned_val
            elif column.field_type == CampaignListColumnType.TEAM_MEMBER:
                if not cleaned_val.isdigit():
                    raise CampaignListValidationError("请选择有效的团队成员")
                member = (
                    db.query(User)
                    .join(UserTeam, (UserTeam.user_id == User.id) & (UserTeam.team_id == team_id))
                    .filter(User.id == int(cleaned_val), User.status == UserStatus.ACTIVE)
                    .first()
                )
                if member is None:
                    raise CampaignListValidationError("所选成员不是当前团队活跃成员")
                stored_val = str(member.id)

        # Partial per-column merge to avoid overwriting concurrent edits on sibling columns
        next_values = dict(item.custom_values_json or {})
        if stored_val is None:
            next_values.pop(payload.column_key, None)
        else:
            next_values[payload.column_key] = stored_val

        now = business_now()
        item.custom_values_json = next_values
        item.updated_by = user_id
        item.updated_time = now
        campaign_list.updated_by = user_id
        campaign_list.updated_time = now
        db.commit()

        unfiltered_rows, total_raw_count = self._load_visible_rows_for_list(
            db,
            team_id=team_id,
            user_id=user_id,
            campaign_list=campaign_list,
            permission_codes=codes,
        )
        filtered_rows, chip_rows = self._split_rows_for_summary(
            campaign_list=campaign_list,
            unfiltered_rows=unfiltered_rows,
            search=payload.search,
            column_filters=payload.column_filters,
        )
        summary = self._compute_full_summary(
            campaign_list=campaign_list,
            rows=filtered_rows,
            chip_rows=chip_rows,
            total_raw_count=total_raw_count,
            permission_codes=codes,
        )
        updated_row = next((r for r in filtered_rows if r.public_id == str(item.public_id)), None)
        if updated_row is None:
            updated_row = next((r for r in unfiltered_rows if r.public_id == str(item.public_id)), None)
        if updated_row is None:
            raise CampaignListNotFoundError("清单成员不存在")

        return CampaignListCellPatchResponse(item=updated_row, summary=summary)
    def get_entity_backlinks(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        entity_type: str,
        entity_public_id: str,
    ) -> EntityCampaignBacklinksResponse:
        et = entity_type.strip().upper()
        if et not in CampaignListEntityType.ALL:
            raise CampaignListValidationError("未知业务对象类型")
        codes = self._get_user_permissions(db, team_id=team_id, user_id=user_id)
        pid_map = self._resolve_entities_by_public_ids(
            db, team_id=team_id, entity_type=et, public_ids=[entity_public_id.strip()]
        )
        entity_id = pid_map.get(entity_public_id.strip())
        if entity_id is None:
            raise CampaignListNotFoundError("关联业务记录不存在")

        visible_ids, _ = self._filter_visible_entity_ids(
            db,
            team_id=team_id,
            user_id=user_id,
            entity_type=et,
            entity_ids=[entity_id],
            permission_codes=codes,
        )
        if entity_id not in visible_ids:
            raise CampaignListPermissionError("无权查看该业务记录")

        raw_memberships = campaign_list_crud.list_entity_memberships(
            db,
            team_id=team_id,
            user_id=user_id,
            entity_type=et,
            entity_id=entity_id,
        )
        has_membership = (
            et == CampaignListEntityType.DEAL_JOURNEY
            and not (codes & JOURNEY_VIEW_PERMISSIONS)
            and self._has_active_customer_membership(db, team_id=team_id, user_id=user_id)
        )
        memberships = [
            (item, clist)
            for item, clist in raw_memberships
            if _can_view_list(clist, user_id, codes, has_customer_membership=has_membership)
        ]
        # Preload member users for any TEAM_MEMBER column values
        user_ids_to_load: list[str] = []
        for item, clist in memberships:
            cvals: dict[str, Any] = item.custom_values_json if isinstance(item.custom_values_json, dict) else {}
            for col in clist.columns:
                if col.field_type == CampaignListColumnType.TEAM_MEMBER and cvals.get(col.column_key):
                    user_ids_to_load.append(str(cvals[col.column_key]))
        users_map = self._load_users_map(db, user_ids_to_load)

        active_lists: list[EntityCampaignBacklinkItem] = []
        archived_count = 0

        for item, clist in memberships:
            if clist.status == CampaignListStatus.ARCHIVED:
                archived_count += 1
                continue

            raw_custom: dict[str, Any] = item.custom_values_json if isinstance(item.custom_values_json, dict) else {}
            _, displays = self._build_custom_displays(
                columns=list(clist.columns),
                custom_values=raw_custom,
                users_map=users_map,
            )
            primary_status_label: str | None = None
            primary_status_tone = "neutral"
            secondary_tag_label: str | None = None
            secondary_tag_tone = "neutral"
            blocker_text: str | None = None
            blocker_column_name: str | None = None
            tags: list[CampaignBacklinkTag] = []

            for col in clist.columns:
                disp = displays.get(str(col.column_key))
                if disp is None or not disp.label:
                    continue
                if col.field_type == CampaignListColumnType.SINGLE_SELECT:
                    tags.append(
                        CampaignBacklinkTag(
                            column_key=str(col.column_key),
                            column_name=str(col.name),
                            label=disp.label,
                            tone=disp.tone,
                        )
                    )
                    if primary_status_label is None:
                        primary_status_label = disp.label
                        primary_status_tone = disp.tone
                    elif secondary_tag_label is None:
                        # Skip neutral default option like "无需介入" when picking secondary badge
                        opts = col.options_json
                        default_opt_val = (
                            str(opts[0]["value"])
                            if isinstance(opts, list) and opts and isinstance(opts[0], dict)
                            else None
                        )
                        if disp.tone != "neutral" or disp.raw_value != default_opt_val:
                            secondary_tag_label = disp.label
                            secondary_tag_tone = disp.tone
                elif col.field_type == CampaignListColumnType.TEAM_MEMBER:
                    tags.append(
                        CampaignBacklinkTag(
                            column_key=str(col.column_key),
                            column_name=str(col.name),
                            label=f"{col.name}: {disp.label}",
                            tone=disp.tone,
                        )
                    )
                    if secondary_tag_label is None:
                        secondary_tag_label = f"{col.name} {disp.label}"
                        secondary_tag_tone = "info"
                elif col.field_type == CampaignListColumnType.SHORT_TEXT and blocker_text is None:
                    blocker_text = disp.label
                    blocker_column_name = str(col.name)

            active_lists.append(
                EntityCampaignBacklinkItem(
                    campaign_list_id=str(clist.public_id),
                    campaign_list_name=str(clist.name),
                    entity_type=et,
                    scope=str(clist.scope),
                    item_id=str(item.public_id),
                    entity_public_id=entity_public_id.strip(),
                    primary_status_label=primary_status_label,
                    primary_status_tone=primary_status_tone,
                    secondary_tag_label=secondary_tag_label,
                    secondary_tag_tone=secondary_tag_tone,
                    blocker_text=blocker_text,
                    blocker_column_name=blocker_column_name,
                    tags=tags,
                    updated_time=item.updated_time,
                )
            )

        return EntityCampaignBacklinksResponse(
            entity_type=et,
            entity_public_id=entity_public_id.strip(),
            active_lists=active_lists,
            archived_count=archived_count,
        )

    def search_candidate_entities(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        list_public_id: str,
        search: str | None = None,
        limit: int = 30,
    ) -> CampaignCandidateEntitiesResponse:
        campaign_list, codes = self._require_visible_list(
            db, team_id=team_id, user_id=user_id, list_public_id=list_public_id
        )
        if not _can_manage_list(campaign_list, user_id, codes):
            raise CampaignListPermissionError("无权向该专题清单添加记录")

        existing_items = campaign_list_crud.list_items(db, team_id=team_id, campaign_list_id=int(campaign_list.id))
        existing_entity_ids = {int(it.entity_id) for it in existing_items}
        entity_type = str(campaign_list.entity_type)
        uid = str(user_id)
        keyword = (search or "").strip()
        effective_limit = max(1, min(50, limit))
        items: list[CampaignCandidateEntityItem] = []

        if entity_type == CampaignListEntityType.LEAD:
            lead_q = db.query(Lead).filter(Lead.team_id == team_id)
            if "lead:view:all" not in codes:
                if "lead:view:own" in codes:
                    lead_q = lead_q.filter(Lead.owner_id == uid)
                else:
                    return CampaignCandidateEntitiesResponse(items=[], total=0)
            if keyword:
                like = f"%{keyword}%"
                lead_q = lead_q.filter(
                    or_(
                        Lead.lead_name.ilike(like),
                        Lead.contact_name.ilike(like),
                        Lead.contact_phone.ilike(like),
                        Lead.city.ilike(like),
                    )
                )
            total = lead_q.count()
            lead_rows = lead_q.order_by(Lead.last_modified_time.desc(), Lead.id.desc()).limit(effective_limit).all()
            users_map = self._load_users_map(db, [str(r.owner_id) if r.owner_id else None for r in lead_rows])
            for r in lead_rows:
                owner = users_map.get(str(r.owner_id)) if r.owner_id else None
                st_val = _enum_int_value(r.status)
                st_label = LEAD_STATUS_LABELS.get(st_val if st_val is not None else 0, ("新建", "info"))[0]
                subtitle_parts = [str(p) for p in (r.contact_name, r.city) if p]
                items.append(
                    CampaignCandidateEntityItem(
                        public_id=str(r.public_id),
                        name=str(r.lead_name or ""),
                        subtitle=" · ".join(subtitle_parts) or None,
                        owner_name=str(owner.name) if owner and owner.name else None,
                        status_label=st_label,
                        already_in_list=int(r.id) in existing_entity_ids,
                    )
                )
            return CampaignCandidateEntitiesResponse(items=items, total=int(total))

        if entity_type == CampaignListEntityType.CUSTOMER:
            cust_q = db.query(Customer).filter(Customer.team_id == team_id)
            if "customer:view:all" not in codes:
                collab_ids = self._get_collaborator_customer_ids(db, team_id=team_id, user_id=user_id)
                cust_conds = []
                if "customer:view:own" in codes:
                    cust_conds.append(Customer.owner_id == uid)
                if collab_ids:
                    cust_conds.append(Customer.id.in_(collab_ids))
                if not cust_conds:
                    return CampaignCandidateEntitiesResponse(items=[], total=0)
                cust_q = cust_q.filter(or_(*cust_conds))
            if keyword:
                like = f"%{keyword}%"
                cust_q = cust_q.filter(or_(Customer.account_name.ilike(like), Customer.city.ilike(like)))
            total = cust_q.count()
            cust_rows = (
                cust_q.order_by(Customer.last_modified_time.desc(), Customer.id.desc()).limit(effective_limit).all()
            )
            users_map = self._load_users_map(db, [str(r.owner_id) if r.owner_id else None for r in cust_rows])
            for cust_row in cust_rows:
                owner = users_map.get(str(cust_row.owner_id)) if cust_row.owner_id else None
                st_val = _enum_int_value(cust_row.status)
                st_label = CUSTOMER_STATUS_LABELS.get(st_val if st_val is not None else 0, ("跟进中", "info"))[0]
                items.append(
                    CampaignCandidateEntityItem(
                        public_id=str(cust_row.public_id),
                        name=str(cust_row.account_name or ""),
                        subtitle=str(cust_row.city or "") or None,
                        owner_name=str(owner.name) if owner and owner.name else None,
                        status_label=st_label,
                        already_in_list=int(cust_row.id) in existing_entity_ids,
                    )
                )
            return CampaignCandidateEntitiesResponse(items=items, total=int(total))

        if entity_type == CampaignListEntityType.DEAL_JOURNEY:
            journey_q = (
                db.query(CustomerDealJourney, Customer, Opportunity)
                .join(
                    Customer,
                    and_(
                        Customer.id == CustomerDealJourney.customer_id,
                        Customer.team_id == CustomerDealJourney.team_id,
                    ),
                )
                .outerjoin(
                    Opportunity,
                    and_(
                        Opportunity.id == CustomerDealJourney.primary_opportunity_id,
                        Opportunity.team_id == CustomerDealJourney.team_id,
                    ),
                )
                .filter(
                    CustomerDealJourney.team_id == team_id,
                    CustomerDealJourney.status != DealJourneyStatus.ARCHIVED,
                )
            )
            clause = journey_visibility_clause(
                team_id=team_id,
                user_id=user_id,
                permission_codes=frozenset(codes),
            )
            if clause is not None:
                journey_q = journey_q.filter(clause)
            if keyword:
                like = f"%{keyword}%"
                journey_q = journey_q.filter(
                    or_(
                        CustomerDealJourney.name.ilike(like),
                        Customer.account_name.ilike(like),
                        Opportunity.opportunity_name.ilike(like),
                        Opportunity.opportunity_number.ilike(like),
                    )
                )
            total = journey_q.count()
            journey_rows = (
                journey_q.order_by(
                    CustomerDealJourney.last_event_at.desc(),
                    CustomerDealJourney.id.desc(),
                )
                .limit(effective_limit)
                .all()
            )
            jids = [int(j.id) for j, _, _ in journey_rows]
            metrics_map = load_journey_metrics(db, team_id, jids)
            invoice_map = load_invoice_summaries(db, team_id, jids)
            owner_ids = [
                opp.owner_id if (opp is not None and opp.owner_id) else cust.owner_id
                for _, cust, opp in journey_rows
            ]
            users_map = self._load_users_map(db, owner_ids)
            empty_invoice = BusinessJourneyInvoiceSummary(
                application_count=0,
                issued_count=0,
                applied_amount=0,
                issued_amount=0,
            )
            for journey, cust, opp in journey_rows:
                jid = int(journey.id)
                resolved_owner_id = (
                    str(opp.owner_id)
                    if (opp is not None and opp.owner_id)
                    else (str(cust.owner_id) if cust.owner_id else None)
                )
                owner = users_map.get(resolved_owner_id) if resolved_owner_id else None
                metrics = metrics_map.get(jid) or empty_journey_metrics()
                inv_summary = invoice_map.get(jid, empty_invoice)
                stage = infer_board_stage(
                    journey,
                    opp,
                    metrics.contract_summary,
                    metrics.payment_summary,
                    inv_summary,
                )
                items.append(
                    CampaignCandidateEntityItem(
                        public_id=str(journey.public_id),
                        name=str(journey.name or ""),
                        subtitle=str(cust.account_name or "") or None,
                        owner_name=str(owner.name) if owner and owner.name else None,
                        status_label=BOARD_STAGE_LABELS.get(stage, stage),
                        already_in_list=jid in existing_entity_ids,
                    )
                )
            return CampaignCandidateEntitiesResponse(items=items, total=int(total))

        return CampaignCandidateEntitiesResponse(items=[], total=0)

    def export_items(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        list_public_id: str,
        payload: CampaignListExportRequest,
    ) -> GeneratedListExport:
        campaign_list, codes = self._require_visible_list(
            db, team_id=team_id, user_id=user_id, list_public_id=list_public_id
        )
        entity_type = str(campaign_list.entity_type)
        if not _can_export_entity_type(entity_type, codes):
            required_set = EXPORT_PERMISSIONS_BY_ENTITY.get(entity_type)
            required_text = " / ".join(sorted(required_set)) if required_set else "export"
            raise CampaignListPermissionError(f"缺少导出权限: {required_text}")

        all_rows, _ = self._load_visible_rows_for_list(
            db,
            team_id=team_id,
            user_id=user_id,
            campaign_list=campaign_list,
            permission_codes=codes,
            search=payload.search,
            column_filters=payload.column_filters,
        )
        catalog = self._build_export_catalog(campaign_list=campaign_list, permission_codes=codes)
        selected_keys = payload.fields if payload.fields else [f.key for f in catalog.fields]

        export_rows: list[dict[str, object]] = []
        for row in all_rows:
            item_map: dict[str, object] = {
                "entity_name": row.entity.name,
                "entity_subtitle": row.entity.subtitle,
                "owner_name": row.entity.owner_name,
                "license_expiry_label": row.entity.license_expiry_label,
                "open_opportunity_amount": row.entity.open_opportunity_amount,
                "contact_name": row.entity.contact_name,
                "contact_phone": row.entity.contact_phone,
                "source": row.entity.source,
                "status_label": row.entity.status_label,
                "customer_name": row.entity.customer_name,
                "board_stage_label": row.entity.board_stage_label,
                "cumulative_progress_percent": row.entity.cumulative_progress_percent,
                "opportunity_amount": row.entity.opportunity_amount,
                "contract_amount": row.entity.contract_amount,
                "payment_remaining_amount": row.entity.payment_remaining_amount,
            }
            for col in campaign_list.columns:
                disp = row.custom_displays.get(str(col.column_key))
                item_map[f"custom__{col.column_key}__val"] = disp.label if disp and disp.label else ""
            export_rows.append(item_map)

        return create_list_export_file(
            catalog=catalog,
            selected_keys=selected_keys,
            rows=export_rows,
            file_stem=f"专题清单-{campaign_list.name}",
        )


campaign_list_service = CampaignListService()
