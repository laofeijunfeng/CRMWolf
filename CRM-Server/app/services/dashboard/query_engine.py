# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.
"""Unified read-only Dashboard Query, Summary Table, Drilldown, and CSV Export engine (CRM-313).

Single source of truth guarantees:
- All 9 objects come from ``DATA_SEMANTIC_REGISTRY`` + ``rule_registry`` + ``customer_analysis_rules``
  + ``journey_metric_rules``.
- Tenant isolation (``team_id``) and viewer RBAC (``scope_guard``) are enforced on EVERY query and
  drilldown under the current viewer's permissions, never the dashboard owner's.
- All SELECT queries execute inside ``readonly_connection`` with MySQL ``MAX_EXECUTION_TIME(5000)``.
- Numeric aggregation uses SQL + ``Decimal`` arithmetic (zero float drift before JSON display).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal, cast

from sqlalchemy import Date, DateTime, and_, case, desc, exists, func, literal, or_, select

from app.constants.approval_phase import ApprovalPhase
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerProduct
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import CustomerDealJourney
from app.models.invoice import InvoiceApplication
from app.models.lead import Lead, LeadProduct, LeadStatus
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentPlan, PaymentRecord
from app.models.product import Product
from app.models.team import UserTeam
from app.models.user import User
from app.schemas.dashboard import (
    CURRENT_USER_SENTINEL,
    DashboardDrilldownColumn,
    DashboardDrilldownKpiCell,
    DashboardDrilldownRequest,
    DashboardDrilldownResponse,
    DashboardDrilldownRow,
    DashboardFieldMeta,
    DashboardFilterCondition,
    DashboardGlobalFilters,
    DashboardKpiSummary,
    DashboardObjectKey,
    DashboardObjectMeta,
    DashboardOptionItem,
    DashboardQueryResponse,
    DashboardSeries,
    DashboardSeriesPoint,
    DashboardStandardMetricMeta,
    DashboardSummaryTableColumn,
    DashboardSummaryTableRow,
    DashboardTimeGrain,
    DashboardValueFormat,
    DashboardWidgetConfig,
)
from app.services.agent.bi.compiler import _iter_time_buckets, bucket_key
from app.services.agent.bi.executor import DEFAULT_QUERY_BUDGET_MS, readonly_connection, run_readonly_statement
from app.services.agent.bi.formatting import format_display, format_point_display
from app.services.agent.bi.relative_period import BIPeriod, resolve_period
from app.services.agent.bi.rule_registry import rule_clause
from app.services.agent.bi.scope_guard import apply_theme_scope, resolve_scope, theme_visible
from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.agent.tools.base import AgentToolContext
from app.services.customer_activity_kinds import ACTIVITY_KIND_META
from app.services.customer_analysis_rules import (
    AMOUNT_BAND_SEGMENTS,
    AMOUNT_BAND_UPPER_BOUNDS,
    LICENSE_TYPE_SEGMENTS,
)
from app.utils.time import business_today

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.engine import Connection
    from sqlalchemy.orm import Session
    from sqlalchemy.sql import ColumnElement

    from app.services.agent.bi.semantic_registry import ThemeDefinition

EMPTY_BUCKET_KEY = "__empty__"
EMPTY_BUCKET_LABEL = "未填写"
OTHER_BUCKET_KEY = "__other__"
OTHER_BUCKET_LABEL = "其他"
MAX_CATEGORY_BUCKETS = 8
MAX_SECONDARY_SERIES = 8
MAX_DRILLDOWN_EXPORT_ROWS = 5000

ALL_OBJECT_KEYS: tuple[DashboardObjectKey, ...] = (
    "lead",
    "customer",
    "business_journey",
    "opportunity",
    "contract",
    "payment_plan",
    "payment",
    "invoice",
    "customer_activity",
)

# 6 transaction objects with a clean 1:1 product_id path via Opportunity (Q3=A).
PRODUCT_SPLIT_OBJECTS: frozenset[str] = frozenset(
    {"opportunity", "contract", "payment_plan", "payment", "invoice", "business_journey"}
)

DATE_PRESET_OPTIONS: tuple[tuple[str, str], ...] = (
    ("this_month", "本月"),
    ("last_month", "上月"),
    ("this_quarter", "本季度"),
    ("last_quarter", "上季度"),
    ("this_year", "今年"),
    ("last_year", "去年"),
    ("last_7_days", "近 7 天"),
    ("last_30_days", "近 30 天"),
    ("last_90_days", "近 90 天"),
    ("last_6_months", "近 6 个月"),
    ("last_12_months", "近 12 个月"),
)

_RELATIVE_PERIOD_MAP: dict[str, BIPeriod] = {
    "this_month": BIPeriod(unit="month", offset=0, length=1),
    "last_month": BIPeriod(unit="month", offset=-1, length=1),
    "this_quarter": BIPeriod(unit="quarter", offset=0, length=1),
    "last_quarter": BIPeriod(unit="quarter", offset=-1, length=1),
    "this_year": BIPeriod(unit="year", offset=0, length=1),
    "last_year": BIPeriod(unit="year", offset=-1, length=1),
    "last_7_days": BIPeriod(unit="day", offset=0, length=7),
    "last_30_days": BIPeriod(unit="day", offset=0, length=30),
    "last_90_days": BIPeriod(unit="day", offset=0, length=90),
    "last_6_months": BIPeriod(unit="month", offset=0, length=6),
    "last_12_months": BIPeriod(unit="month", offset=0, length=12),
}

_ACTIVITY_KIND_OPTIONS: tuple[tuple[str, str], ...] = tuple(
    (key, str(meta["label"])) for key, meta in ACTIVITY_KIND_META.items()
)

# Standard Chinese labels aligned with CRM-Client/src/utils/statusPresentation.ts & CRM-305.
ENUM_VALUE_LABELS: dict[tuple[str, str], dict[str, str]] = {
    ("lead", "status"): {
        "NEW": "新建",
        "0": "新建",
        "FOLLOWING": "跟进中",
        "1": "跟进中",
        "CONVERTED": "已转化",
        "2": "已转化",
        "INVALID": "无效",
        "3": "无效",
    },
    ("customer", "status"): {"0": "跟进中", "1": "已赢单", "2": "已输单", "3": "已失效"},
    ("business_journey", "status"): {
        "ACTIVE": "进行中",
        "WON": "已赢单",
        "COMPLETED": "已完成",
        "LOST": "已输单",
        "ARCHIVED": "已归档",
    },
    ("opportunity", "status"): {"0": "跟进中", "1": "已赢单", "2": "已输单"},
    ("opportunity", "purchase_type"): {"NEW": "新购", "RENEWAL": "续购", "EXPANSION": "增购"},
    ("opportunity", "license_type"): dict(LICENSE_TYPE_SEGMENTS),
    ("opportunity", "approval_phase"): {
        "draft": "待提交",
        "pending_review": "审批中",
        "approved": "审批通过",
        "rejected": "已驳回",
    },
    ("contract", "status"): {
        "DRAFT": "草稿",
        "PENDING_REVIEW": "审批中",
        "SIGNED": "已签署",
        "EFFECTIVE": "已签署",
        "EXPIRED": "已到期",
        "TERMINATED": "已终止",
        "REVOKED": "已撤销",
    },
    ("contract", "payment_status"): {
        "UNPAID": "未回款",
        "PARTIAL": "部分回款",
        "COMPLETED": "已回款",
        "OVERDUE": "已逾期",
    },
    ("contract", "license_type"): dict(LICENSE_TYPE_SEGMENTS),
    ("contract", "approval_phase"): {
        "draft": "待提交",
        "pending_review": "审批中",
        "approved": "审批通过",
        "rejected": "已驳回",
    },
    ("payment_plan", "status"): {
        "PENDING": "待登记",
        "PARTIAL": "部分回款",
        "COMPLETED": "已登记",
        "OVERDUE": "已逾期",
        "INVALIDATED": "已作废",
    },
    ("payment", "confirmation_status"): {
        "PENDING": "待确认",
        "CONFIRMED": "已确认",
        "DISPUTED": "有争议",
    },
    ("payment", "approval_phase"): {
        "draft": "待提交",
        "pending_review": "审批中",
        "approved": "审批通过",
        "rejected": "已驳回",
    },
    ("invoice", "status"): {
        "DRAFT": "草稿",
        "PENDING_REVIEW": "待审批",
        "APPROVED": "已批准",
        "REJECTED": "已驳回",
        "ISSUED": "已开票",
    },
    ("invoice", "invoice_type"): {
        "VAT_SPECIAL": "增值税专用发票",
        "VAT_NORMAL": "普通发票",
    },
    ("invoice", "approval_phase"): {
        "draft": "待提交",
        "pending_review": "审批中",
        "approved": "审批通过",
        "rejected": "已驳回",
    },
    ("customer_activity", "activity_kind"): dict(_ACTIVITY_KIND_OPTIONS),
    ("customer_activity", "submission_source"): {
        "ASSISTANT_2": "销售助手",
        "FORM": "页面录入",
        "AGENT": "旧助手",
        "AUTOMATION": "自动化",
        "CUTOVER_MIGRATION": "历史迁移",
    },
}

# Clean dropdown options exposed in the chart filter builder (avoid duplicate codes for lead status).
FILTER_ENUM_OPTIONS: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {
    ("lead", "status"): (("NEW", "新建"), ("FOLLOWING", "跟进中"), ("CONVERTED", "已转化"), ("INVALID", "无效")),
    ("customer", "status"): (("0", "跟进中"), ("1", "已赢单"), ("2", "已输单"), ("3", "已失效")),
    ("business_journey", "status"): (
        ("ACTIVE", "进行中"),
        ("WON", "已赢单"),
        ("COMPLETED", "已完成"),
        ("LOST", "已输单"),
        ("ARCHIVED", "已归档"),
    ),
    ("opportunity", "status"): (("0", "跟进中"), ("1", "已赢单"), ("2", "已输单")),
    ("opportunity", "purchase_type"): (("NEW", "新购"), ("RENEWAL", "续购"), ("EXPANSION", "增购")),
    ("opportunity", "license_type"): LICENSE_TYPE_SEGMENTS,
    ("contract", "status"): (
        ("SIGNED", "已签署"),
        ("EFFECTIVE", "生效中（已签署）"),
        ("DRAFT", "草稿"),
        ("PENDING_REVIEW", "审批中"),
        ("EXPIRED", "已到期"),
        ("TERMINATED", "已终止"),
        ("REVOKED", "已撤销"),
    ),
    ("contract", "payment_status"): (
        ("UNPAID", "未回款"),
        ("PARTIAL", "部分回款"),
        ("COMPLETED", "已回款"),
        ("OVERDUE", "已逾期"),
    ),
    ("contract", "license_type"): LICENSE_TYPE_SEGMENTS,
    ("payment_plan", "status"): (
        ("PENDING", "待登记"),
        ("PARTIAL", "部分回款"),
        ("COMPLETED", "已登记"),
        ("OVERDUE", "已逾期"),
        ("INVALIDATED", "已作废"),
    ),
    ("payment", "confirmation_status"): (
        ("CONFIRMED", "已确认"),
        ("PENDING", "待确认"),
        ("DISPUTED", "有争议"),
    ),
    ("invoice", "status"): (
        ("ISSUED", "已开票"),
        ("APPROVED", "已批准"),
        ("PENDING_REVIEW", "待审批"),
        ("DRAFT", "草稿"),
        ("REJECTED", "已驳回"),
    ),
    ("invoice", "invoice_type"): (("VAT_SPECIAL", "增值税专用发票"), ("VAT_NORMAL", "普通发票")),
    ("customer_activity", "activity_kind"): _ACTIVITY_KIND_OPTIONS,
    ("customer_activity", "submission_source"): (
        ("ASSISTANT_2", "销售助手"),
        ("FORM", "页面录入"),
        ("AUTOMATION", "自动化"),
    ),
}

# Extra derived ratio standard metrics in addition to every ThemeDefinition.metrics entry.
EXTRA_STANDARD_METRICS: dict[DashboardObjectKey, tuple[DashboardStandardMetricMeta, ...]] = {
    "opportunity": (
        DashboardStandardMetricMeta(
            key="opportunity_win_rate",
            label="商机总赢单率",
            definition="赢单商机数 / 全部可见商机数",
            value_format="ratio",
        ),
    ),
    "lead": (
        DashboardStandardMetricMeta(
            key="lead_conversion_rate",
            label="线索转化率",
            definition="已转化线索数 / 全部可见线索数",
            value_format="ratio",
        ),
    ),
}


def resolve_date_preset(preset: str, today: date | None = None) -> tuple[date, date] | None:
    period = _RELATIVE_PERIOD_MAP.get(preset)
    if period is None:
        return None
    return resolve_period(period, today=today or business_today())


def _compact_money_display(value: Decimal) -> str:
    sign = "-" if value < 0 else ""
    abs_v = abs(value)
    if abs_v >= Decimal(10_000):
        wan = (abs_v / Decimal(10_000)).quantize(Decimal("0.1"))
        text = f"{wan:,.1f}".rstrip("0").rstrip(".")
        return f"{sign}¥{text}万"
    return f"{sign}¥{abs_v:,.0f}"


def format_dashboard_value(value: Decimal | None, value_format: DashboardValueFormat) -> str:
    if value is None:
        return "—"
    if value_format == "money":
        return _compact_money_display(value)
    return format_display(value, value_format)


def _format_summary_value(value: Decimal | None, value_format: DashboardValueFormat) -> str:
    if value is None:
        return "—"
    if value_format == "money":
        return _compact_money_display(value)
    return format_display(value, value_format)


def _normalize_target_value(
    target_value: float | None, value_format: DashboardValueFormat
) -> Decimal | None:
    if target_value is None or target_value <= 0:
        return None
    dec = Decimal(str(target_value))
    if value_format == "ratio" and dec > Decimal(1):
        dec = dec / Decimal(100)
    return dec

def _parse_date_val(raw: object) -> date | None:
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def _parse_dt_start(raw: object) -> datetime | None:
    d = _parse_date_val(raw)
    if d is None:
        return None
    return datetime.combine(d, time.min)


def _parse_dt_end_exclusive(raw: object) -> datetime | None:
    d = _parse_date_val(raw)
    if d is None:
        return None
    return datetime.combine(d + timedelta(days=1), time.min)


def _coerce_value(object_key: str, field_key: str, raw: object) -> object:
    if raw is None:
        return None
    if object_key == "opportunity" and field_key == "status":
        if isinstance(raw, int):
            return raw
        mapping = {"0": 0, "1": 1, "2": 2, "FOLLOWING": 0, "WON": 1, "LOST": 2}
        return mapping.get(str(raw).upper(), raw)
    if object_key == "customer" and field_key == "status":
        if isinstance(raw, int):
            return raw
        try:
            return int(str(raw))
        except ValueError:
            return raw
    if object_key == "lead" and field_key == "status":
        text = str(raw).upper()
        by_name = {
            "NEW": LeadStatus.NEW,
            "0": LeadStatus.NEW,
            "FOLLOWING": LeadStatus.FOLLOWING,
            "1": LeadStatus.FOLLOWING,
            "CONVERTED": LeadStatus.CONVERTED,
            "2": LeadStatus.CONVERTED,
            "INVALID": LeadStatus.INVALID,
            "3": LeadStatus.INVALID,
        }
        return by_name.get(text, raw)
    if object_key == "customer_activity" and field_key == "effectiveness_is_valid":
        if isinstance(raw, bool):
            return raw
        return str(raw).lower() in ("true", "1", "yes")
    return raw


def _is_date_only_column(col: object) -> bool:
    col_type = getattr(col, "type", None)
    return isinstance(col_type, Date) and not isinstance(col_type, DateTime)


def _sanitize_csv_cell(value: str) -> str:
    if value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{value}"
    return value


@dataclass
class _QueryEnv:
    theme: ThemeDefinition
    from_clause: Any
    joined: set[str]
    derived_tables: dict[str, Any]
    paid_subq: Any | None
    base_where: list[ColumnElement[bool]]
    scope_label: str
    scope_clipped: bool
    scope_clip_reason: str | None


class DashboardQueryEngine:
    """Deterministic read-only dashboard query, metadata, drilldown, and CSV export engine."""
    def build_object_metadata(
        self,
        db: Session,
        team_id: int,
        user_id: int,
        permission_codes: frozenset[str],
    ) -> list[DashboardObjectMeta]:
        from app.services.dashboard.snapshot_service import (
            SNAPSHOT_SUPPORTED_OBJECTS,
            get_snapshot_start_date,
        )
        from app.services.dashboard.stage_analytics import (
            STAGE_CAPABLE_OBJECTS,
            build_stage_tracks_for_object,
            supported_analysis_modes_for_object,
        )

        ctx = AgentToolContext(
            user_id=user_id,
            team_id=team_id,
            permission_codes=permission_codes,
            session_id=0,
            authorization="",
            db=db,
        )
        stages = self._load_stage_options(db, team_id)
        snap_start_by_obj: dict[str, str | None] = {}
        with readonly_connection(db) as conn:
            for snap_obj in SNAPSHOT_SUPPORTED_OBJECTS:
                sd = get_snapshot_start_date(conn, team_id, snap_obj)
                snap_start_by_obj[snap_obj] = sd.isoformat() if sd is not None else None
        results: list[DashboardObjectMeta] = []
        for obj_key in ALL_OBJECT_KEYS:
            theme = DATA_SEMANTIC_REGISTRY.get(obj_key)
            assert theme is not None
            can_view = theme_visible(ctx, theme)
            if not can_view:
                scope_kind = "none"
            elif theme.has_team(permission_codes):
                scope_kind = "all"
            else:
                scope_kind = "own"

            fields_meta: list[DashboardFieldMeta] = []
            dims_meta: list[DashboardFieldMeta] = []
            seen_dims: set[str] = set()

            for item in theme.fields:
                if item.view_codes and not (item.view_codes & permission_codes):
                    continue
                opts = self._field_options(obj_key, item.key, stages)
                is_owner = item.kind == "owner"
                is_temporal = item.temporal
                ops = list(self._filter_ops_for_kind(item.kind))
                if (
                    (obj_key == "opportunity" and item.key == "current_stage_name")
                    or (obj_key in ("lead", "contract", "payment_plan", "invoice") and item.key == "status")
                ) and "ever_entered" not in ops:
                    ops.append("ever_entered")
                fields_meta.append(
                    DashboardFieldMeta(
                        key=item.key,
                        label=item.label,
                        kind=item.kind,
                        aggregable=item.aggregable,
                        groupable=False,
                        temporal=is_temporal,
                        filterable=bool(ops),
                        supports_current_user=is_owner,
                        filter_ops=ops,
                        options=opts,
                    )
                )

            for dim in theme.dimensions:
                if dim.kind == "entity":
                    continue
                if dim.key in seen_dims:
                    continue
                seen_dims.add(dim.key)
                dim_kind = "datetime" if dim.kind == "temporal" else ("owner" if dim.person else "category")
                if dim.key == "product_id":
                    dim_kind = "product"
                opts = self._field_options(obj_key, dim.key, stages)
                dims_meta.append(
                    DashboardFieldMeta(
                        key=dim.key,
                        label=dim.label,
                        kind=dim_kind,
                        aggregable=False,
                        groupable=True,
                        temporal=dim.kind == "temporal",
                        filterable=True,
                        supports_current_user=dim.person,
                        filter_ops=self._filter_ops_for_kind(dim_kind),
                        options=opts,
                    )
                )

            # Expose virtual `product_id` dimension on all 6 transaction objects (Q3=A).
            if obj_key in PRODUCT_SPLIT_OBJECTS and "product_id" not in seen_dims:
                seen_dims.add("product_id")
                dims_meta.append(
                    DashboardFieldMeta(
                        key="product_id",
                        label="所属产品",
                        kind="product",
                        aggregable=False,
                        groupable=True,
                        temporal=False,
                        filterable=True,
                        supports_current_user=False,
                        filter_ops=["eq", "in", "not_in"],
                        options=[],
                    )
                )
            if obj_key in PRODUCT_SPLIT_OBJECTS and not any(f.key == "product_id" for f in fields_meta):
                fields_meta.append(
                    DashboardFieldMeta(
                        key="product_id",
                        label="所属产品",
                        kind="product",
                        aggregable=False,
                        groupable=True,
                        temporal=False,
                        filterable=True,
                        supports_current_user=False,
                        filter_ops=["eq", "in", "not_in"],
                        options=[],
                    )
                )

            stage_tracks = (
                build_stage_tracks_for_object(db, team_id, obj_key) if obj_key in STAGE_CAPABLE_OBJECTS else []
            )
            if obj_key in ("opportunity", "business_journey") and stage_tracks:
                primary_track = stage_tracks[0]
                board_opts = [
                    DashboardOptionItem(value=s.key, label=s.label)
                    for s in [*primary_track.stages, *primary_track.terminals]
                ]
                if not any(f.key == "board_stage" for f in fields_meta):
                    fields_meta.append(
                        DashboardFieldMeta(
                            key="board_stage",
                            label="统一阶段",
                            kind="category",
                            aggregable=False,
                            groupable=False,
                            temporal=False,
                            filterable=True,
                            supports_current_user=False,
                            filter_ops=["ever_entered", "eq", "in", "not_in"],
                            options=board_opts,
                        )
                    )

            # Mark matching fields as groupable
            for f in fields_meta:
                if f.key in seen_dims:
                    f.groupable = True
            # Standard metrics (theme.metrics + extra ratio metrics, filtered by field permissions)
            std_metrics: list[DashboardStandardMetricMeta] = []
            for m in theme.metrics:
                if m.field:
                    fld = theme.field(m.field)
                    if fld is not None and fld.view_codes and not (fld.view_codes & permission_codes):
                        continue
                std_metrics.append(
                    DashboardStandardMetricMeta(
                        key=m.key,
                        label=m.label,
                        definition=m.definition,
                        value_format=m.value_format,
                        default_rule=m.base_rule,
                    )
                )
            for extra in EXTRA_STANDARD_METRICS.get(obj_key, ()):
                std_metrics.append(extra)

            results.append(
                DashboardObjectMeta(
                    key=obj_key,
                    label=theme.label,
                    business_date=theme.business_date or "created_time",
                    can_view=can_view,
                    scope=cast("Any", scope_kind),
                    supports_product_split=obj_key in PRODUCT_SPLIT_OBJECTS,
                    supports_product_filter=True,
                    fields=fields_meta,
                    dimensions=dims_meta,
                    standard_metrics=std_metrics,
                    supported_analysis_modes=supported_analysis_modes_for_object(obj_key),
                    stage_tracks=stage_tracks,
                    supports_historical_snapshot=obj_key in SNAPSHOT_SUPPORTED_OBJECTS,
                    snapshot_start_date=snap_start_by_obj.get(obj_key),
                )
            )
        return results

    def _load_stage_options(self, db: Session, team_id: int) -> list[DashboardOptionItem]:
        rows = (
            db.query(Opportunity.current_stage_name)
            .filter(Opportunity.team_id == team_id, Opportunity.current_stage_name.isnot(None))
            .distinct()
            .all()
        )
        seen: list[str] = []
        for default_name in ("初期交流", "持续推进", "即将签约", "签约中"):
            seen.append(default_name)
        for (stage_name,) in rows:
            text = str(stage_name or "").strip()
            if text and text not in seen:
                seen.append(text)
        return [DashboardOptionItem(value=item, label=item) for item in seen]

    def _field_options(
        self, obj_key: str, field_key: str, stage_options: list[DashboardOptionItem]
    ) -> list[DashboardOptionItem]:
        if obj_key == "opportunity" and field_key == "current_stage_name":
            return stage_options
        if field_key == "amount_band":
            return [DashboardOptionItem(value=k, label=lbl) for k, lbl in AMOUNT_BAND_SEGMENTS]
        raw = FILTER_ENUM_OPTIONS.get((obj_key, field_key))
        if raw:
            return [DashboardOptionItem(value=k, label=lbl) for k, lbl in raw]
        return []

    @staticmethod
    def _filter_ops_for_kind(kind: str) -> list[str]:
        if kind in ("date", "datetime"):
            return ["relative_period", "between", "gte", "lte", "is_null", "is_not_null"]
        if kind in ("amount", "count"):
            return ["eq", "gte", "lte", "between"]
        if kind in ("owner", "product", "status", "category", "relation"):
            return ["eq", "neq", "in", "not_in", "is_null", "is_not_null"]
        if kind == "boolean":
            return ["eq"]
        return ["eq", "contains", "is_null", "is_not_null"]

    # ------------------------------------------------------------------ Query execution

    def execute_query(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        permission_codes: frozenset[str],
        config: DashboardWidgetConfig,
        global_filters: DashboardGlobalFilters,
        today: date | None = None,
    ) -> DashboardQueryResponse:
        anchor_today = today or business_today()
        theme = DATA_SEMANTIC_REGISTRY.get(config.object_key)
        assert theme is not None

        permission_err = self._check_permissions(db, team_id, user_id, permission_codes, theme, config)
        if permission_err is not None:
            return DashboardQueryResponse(
                status="permission_denied",
                object_key=config.object_key,
                object_label=theme.label,
                chart_type=config.chart_type,
                analysis_mode=config.analysis_mode,
                value_format=self._resolve_value_format(theme, config),
                metric_label=self._resolve_metric_label(theme, config),
                permission_message=permission_err,
            )

        if config.object_key == "customer_activity" and (
            config.standard_metric in {"activity_valid_rate", "activity_avg_score"}
            or config.metric_field == "effectiveness_score"
            or config.primary_dimension in {"effectiveness_is_valid", "effectiveness_score"}
        ):
            return DashboardQueryResponse(
                status="empty",
                object_key=config.object_key,
                object_label=theme.label,
                chart_type=config.chart_type,
                analysis_mode=config.analysis_mode,
                value_format="number",
                metric_label="跟进数",
                deprecated_notice="跟进评分指标已下线，请编辑替换为跟进数",
            )

        if config.object_key == "customer_activity" and config.secondary_dimension in {
            "effectiveness_is_valid",
            "effectiveness_score",
        }:
            config = config.model_copy(update={"secondary_dimension": None})

        value_format = self._resolve_value_format(theme, config)
        metric_label = self._resolve_metric_label(theme, config)
        primary_dim = config.primary_dimension if config.chart_type != "kpi" else None
        secondary_dim = config.secondary_dimension if (primary_dim and config.chart_type != "kpi") else None
        is_primary_temporal = bool(primary_dim and self._is_temporal_field(theme, primary_dim))
        effective_grain: DashboardTimeGrain | None = (
            (config.time_grain or "month") if is_primary_temporal else None
        )

        with readonly_connection(db) as conn:
            product_map = self._resolve_team_products(conn, team_id)
            member_map = self._resolve_team_members(conn, team_id)

            if config.analysis_mode == "conversion_funnel":
                from app.services.dashboard.stage_analytics import execute_conversion_funnel_query

                return execute_conversion_funnel_query(
                    self,
                    db,
                    conn,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=permission_codes,
                    config=config,
                    global_filters=global_filters,
                    product_map=product_map,
                    anchor_today=anchor_today,
                )
            if config.analysis_mode == "stage_duration":
                from app.services.dashboard.stage_analytics import execute_stage_duration_query

                return execute_stage_duration_query(
                    self,
                    db,
                    conn,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=permission_codes,
                    config=config,
                    global_filters=global_filters,
                    member_map=member_map,
                    product_map=product_map,
                    anchor_today=anchor_today,
                )
            if config.analysis_mode == "stage_advancement":
                from app.services.dashboard.stage_analytics import execute_stage_advancement_query

                return execute_stage_advancement_query(
                    self,
                    db,
                    conn,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=permission_codes,
                    config=config,
                    global_filters=global_filters,
                    member_map=member_map,
                    product_map=product_map,
                    anchor_today=anchor_today,
                )
            if config.analysis_mode == "historical_snapshot":
                from app.services.dashboard.snapshot_service import execute_historical_snapshot_query

                return execute_historical_snapshot_query(
                    self,
                    db,
                    conn,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=permission_codes,
                    config=config,
                    global_filters=global_filters,
                    product_map=product_map,
                    anchor_today=anchor_today,
                )
            active_time_field: str = (
                primary_dim
                if (is_primary_temporal and primary_dim is not None)
                else (theme.business_date or "created_time")
            )
            resolved_window = self._resolve_active_window(
                config, global_filters, active_time_field, anchor_today
            )

            env = self._build_env(
                db=db,
                team_id=team_id,
                user_id=user_id,
                permission_codes=permission_codes,
                theme=theme,
                config=config,
                global_filters=global_filters,
                product_map=product_map,
                override_time_window=None,
                anchor_today=anchor_today,
            )

            # Count matching records to distinguish empty vs filtered_empty
            total_records = self._count_rows(conn, env)
            has_any_filter = bool(
                config.filters.conditions
                or global_filters.date_preset
                or global_filters.start_date
                or global_filters.end_date
                or global_filters.owner_ids
                or global_filters.product_ids
            )
            product_note = (
                "已按关联产品过滤"
                if (global_filters.product_ids and config.object_key not in PRODUCT_SPLIT_OBJECTS)
                else None
            )

            if config.chart_type == "kpi" or not primary_dim:
                kpi, total_dec = self._execute_kpi(
                    conn=conn,
                    db=db,
                    env=env,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=permission_codes,
                    theme=theme,
                    config=config,
                    global_filters=global_filters,
                    product_map=product_map,
                    value_format=value_format,
                    resolved_window=resolved_window,
                    active_time_field=active_time_field,
                    anchor_today=anchor_today,
                    total_records=total_records,
                )
                fingerprint = self._compute_fingerprint(total_records, total_dec)
                status: Literal["ok", "empty", "filtered_empty", "permission_denied", "error"] = "ok"
                if total_records == 0 and (total_dec is None or total_dec == 0):
                    status = "filtered_empty" if has_any_filter else "empty"
                norm_target = _normalize_target_value(config.target_value, value_format)
                return DashboardQueryResponse(
                    status=status,
                    object_key=config.object_key,
                    object_label=theme.label,
                    chart_type=config.chart_type,
                    value_format=value_format,
                    metric_label=metric_label,
                    kpi=kpi,
                    target_value=float(norm_target) if norm_target is not None else None,
                    target_display=(
                        format_dashboard_value(norm_target, value_format)
                        if norm_target is not None
                        else None
                    ),
                    scope_label=env.scope_label,
                    scope_clipped=env.scope_clipped,
                    scope_clip_reason=env.scope_clip_reason,
                    product_filter_note=product_note,
                    total_records=total_records,
                    fingerprint=fingerprint,
                )

            # Grouped chart query (primary dimension + optional secondary breakdown)
            raw_data = self._execute_grouped(
                conn=conn,
                env=env,
                theme=theme,
                config=config,
                primary_dim=primary_dim,
                secondary_dim=secondary_dim,
                is_primary_temporal=is_primary_temporal,
                time_grain=effective_grain,
            )

            # Previous period comparison for temporal single-series charts
            prev_by_index: dict[int, Decimal | None] = {}
            if config.compare_previous and is_primary_temporal and resolved_window is not None and not secondary_dim:
                prev_win = self._shift_date_window(resolved_window[0], resolved_window[1])
                prev_env = self._build_env(
                    db=db,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=permission_codes,
                    theme=theme,
                    config=config,
                    global_filters=global_filters,
                    product_map=product_map,
                    override_time_window=(active_time_field, prev_win[0], prev_win[1]),
                    anchor_today=anchor_today,
                )
                prev_raw = self._execute_grouped(
                    conn=conn,
                    env=prev_env,
                    theme=theme,
                    config=config,
                    primary_dim=primary_dim,
                    secondary_dim=None,
                    is_primary_temporal=True,
                    time_grain=effective_grain,
                )
                prev_buckets = _iter_time_buckets(prev_win[0], prev_win[1], effective_grain or "month")
                for idx, (pk, _) in enumerate(prev_buckets):
                    prev_by_index[idx] = prev_raw.get((pk, "__single__"))

            built = self._assemble_chart_payload(
                raw_data=raw_data,
                prev_by_index=prev_by_index,
                theme=theme,
                config=config,
                primary_dim=primary_dim,
                secondary_dim=secondary_dim,
                is_primary_temporal=is_primary_temporal,
                time_grain=effective_grain,
                resolved_window=resolved_window,
                value_format=value_format,
                metric_label=metric_label,
                member_map=member_map,
                product_map=product_map,
                total_records=total_records,
                has_any_filter=has_any_filter,
                env=env,
                product_note=product_note,
            )
            return built

    def execute_drilldown(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        permission_codes: frozenset[str],
        req: DashboardDrilldownRequest,
        today: date | None = None,
    ) -> DashboardDrilldownResponse:
        anchor_today = today or business_today()
        config = req.config
        theme = DATA_SEMANTIC_REGISTRY.get(config.object_key)
        assert theme is not None

        permission_err = self._check_permissions(db, team_id, user_id, permission_codes, theme, config)
        if permission_err is not None:
            raise PermissionError(permission_err)

        with readonly_connection(db) as conn:
            product_map = self._resolve_team_products(conn, team_id)
            member_map = self._resolve_team_members(conn, team_id)

            if config.analysis_mode == "conversion_funnel":
                from app.services.dashboard.stage_analytics import execute_conversion_funnel_drilldown

                return execute_conversion_funnel_drilldown(
                    self,
                    db,
                    conn,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=permission_codes,
                    req=req,
                    member_map=member_map,
                    product_map=product_map,
                    anchor_today=anchor_today,
                )
            if config.analysis_mode == "stage_duration":
                from app.services.dashboard.stage_analytics import execute_stage_duration_drilldown

                return execute_stage_duration_drilldown(
                    self,
                    db,
                    conn,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=permission_codes,
                    req=req,
                    member_map=member_map,
                    product_map=product_map,
                    anchor_today=anchor_today,
                )
            if config.analysis_mode == "stage_advancement":
                from app.services.dashboard.stage_analytics import execute_stage_advancement_drilldown

                return execute_stage_advancement_drilldown(
                    self,
                    db,
                    conn,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=permission_codes,
                    req=req,
                    member_map=member_map,
                    product_map=product_map,
                    anchor_today=anchor_today,
                )
            if config.analysis_mode == "historical_snapshot":
                from app.services.dashboard.snapshot_service import execute_historical_snapshot_drilldown

                return execute_historical_snapshot_drilldown(
                    self,
                    db,
                    conn,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=permission_codes,
                    req=req,
                    member_map=member_map,
                    product_map=product_map,
                    anchor_today=anchor_today,
                )

            env = self._build_env(
                db=db,
                team_id=team_id,
                user_id=user_id,
                permission_codes=permission_codes,
                theme=theme,
                config=config,
                global_filters=req.global_filters,
                product_map=product_map,
                override_time_window=None,
                anchor_today=anchor_today,
            )

            bucket_clauses = self._build_drilldown_bucket_clauses(
                conn=conn,
                env=env,
                theme=theme,
                config=config,
                bucket_key_val=req.bucket_key,
                series_key_val=req.series_key,
            )
            where_clauses = [*env.base_where, *bucket_clauses]

            total = self._count_where(conn, env.from_clause, where_clauses)
            summary_cells = self._build_drilldown_summary(
                conn=conn,
                env=env,
                where_clauses=where_clauses,
                theme=theme,
                total=total,
            )
            columns, sort_label, items = self._fetch_drilldown_rows(
                conn=conn,
                env=env,
                where_clauses=where_clauses,
                theme=theme,
                skip=req.skip,
                limit=req.limit,
                member_map=member_map,
                product_map=product_map,
            )

            title_parts = [config.subtitle or self._resolve_metric_label(theme, config)]
            if req.bucket_label:
                title_parts = [f"{req.bucket_label} · {theme.label}明细"]
            elif not title_parts[0].endswith("明细"):
                title_parts = [f"{title_parts[0]}明细"]
            badge = req.series_label or (f"共 {total} 条" if total > 0 else None)

            return DashboardDrilldownResponse(
                title=title_parts[0],
                badge=badge,
                object_key=config.object_key,
                object_label=theme.label,
                total=total,
                skip=req.skip,
                limit=req.limit,
                sort_label=sort_label,
                summary_cells=summary_cells,
                columns=columns,
                items=items,
                scope_clipped=env.scope_clipped,
                scope_clip_reason=env.scope_clip_reason,
            )

    def export_drilldown_csv(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        permission_codes: frozenset[str],
        req: DashboardDrilldownRequest,
    ) -> tuple[str, bytes]:
        export_req = req.model_copy(update={"skip": 0, "limit": MAX_DRILLDOWN_EXPORT_ROWS})
        result = self.execute_drilldown(
            db,
            team_id=team_id,
            user_id=user_id,
            permission_codes=permission_codes,
            req=export_req,
        )
        buf = io.StringIO()
        writer = csv.writer(buf)
        headers = [col.label for col in result.columns if col.key != "_action"]
        col_keys = [col.key for col in result.columns if col.key != "_action"]
        writer.writerow(headers)
        for row in result.items:
            writer.writerow(
                [
                    _sanitize_csv_cell(row.title if k == "title" else str(row.cells.get(k, "")))
                    for k in col_keys
                ]
            )
        filename = f"{result.object_label}明细-{business_today().isoformat()}.csv"
        return filename, ("\ufeff" + buf.getvalue()).encode("utf-8")

    # ------------------------------------------------------------------ Internals: permissions & env

    def _check_permissions(
        self,
        db: Session,
        team_id: int,
        user_id: int,
        permission_codes: frozenset[str],
        theme: ThemeDefinition,
        config: DashboardWidgetConfig,
    ) -> str | None:
        ctx = AgentToolContext(
            user_id=user_id,
            team_id=team_id,
            permission_codes=permission_codes,
            session_id=0,
            authorization="",
            db=db,
        )
        if not theme_visible(ctx, theme):
            return f"暂无「{theme.label}」查看权限，数据已受保护"

        # Check field-level view permissions (CRM-305: business_journey contract/payment fields)
        touched_fields: list[str] = []
        if config.metric_field:
            touched_fields.append(config.metric_field)
        if config.standard_metric:
            m = theme.metric(config.standard_metric)
            if m and m.field:
                touched_fields.append(m.field)
        for cond in config.filters.conditions:
            touched_fields.append(cond.field)
        for fld_key in touched_fields:
            fld = theme.field(fld_key)
            if fld is not None and fld.view_codes and not (fld.view_codes & permission_codes):
                return f"暂无查看「{fld.label}」字段的权限，数据已受保护"
        return None

    def _build_env(
        self,
        *,
        db: Session,
        team_id: int,
        user_id: int,
        permission_codes: frozenset[str],
        theme: ThemeDefinition,
        config: DashboardWidgetConfig,
        global_filters: DashboardGlobalFilters,
        product_map: dict[int, tuple[str, str]],
        override_time_window: tuple[str, date, date] | None,
        anchor_today: date,
    ) -> _QueryEnv:
        ctx = AgentToolContext(
            user_id=user_id,
            team_id=team_id,
            permission_codes=permission_codes,
            session_id=0,
            authorization="",
            db=db,
        )
        scope = resolve_scope(ctx, theme, [], "accessible")

        from_clause: Any = theme.model.__table__
        joined: set[str] = {theme.key}
        derived_tables: dict[str, Any] = {}
        paid_subq: Any | None = None
        where_clauses: list[ColumnElement[bool]] = [apply_theme_scope(theme, scope)]

        if theme.key == "contract":
            where_clauses.append(Contract.deleted_at.is_(None))

        def ensure_join(target: str) -> None:
            nonlocal from_clause
            if target in joined:
                return
            if theme.key == "payment_plan":
                if target == "contract":
                    from_clause = from_clause.outerjoin(
                        Contract.__table__,
                        and_(
                            PaymentPlan.contract_id == Contract.id,
                            Contract.team_id == team_id,
                            Contract.deleted_at.is_(None),
                        ),
                    )
                    joined.add("contract")
                elif target == "opportunity":
                    ensure_join("contract")
                    from_clause = from_clause.outerjoin(
                        Opportunity.__table__,
                        and_(Contract.opportunity_id == Opportunity.id, Opportunity.team_id == team_id),
                    )
                    joined.add("opportunity")
                elif target == "customer":
                    ensure_join("contract")
                    from_clause = from_clause.outerjoin(
                        Customer.__table__,
                        and_(Contract.customer_id == Customer.id, Customer.team_id == team_id),
                    )
                    joined.add("customer")
            elif theme.key == "payment":
                if target == "payment_plan":
                    from_clause = from_clause.outerjoin(
                        PaymentPlan.__table__,
                        and_(PaymentRecord.payment_plan_id == PaymentPlan.id, PaymentPlan.team_id == team_id),
                    )
                    joined.add("payment_plan")
                elif target == "contract":
                    ensure_join("payment_plan")
                    from_clause = from_clause.outerjoin(
                        Contract.__table__,
                        and_(
                            PaymentPlan.contract_id == Contract.id,
                            Contract.team_id == team_id,
                            Contract.deleted_at.is_(None),
                        ),
                    )
                    joined.add("contract")
                elif target == "opportunity":
                    ensure_join("contract")
                    from_clause = from_clause.outerjoin(
                        Opportunity.__table__,
                        and_(Contract.opportunity_id == Opportunity.id, Opportunity.team_id == team_id),
                    )
                    joined.add("opportunity")
                elif target == "customer":
                    ensure_join("contract")
                    from_clause = from_clause.outerjoin(
                        Customer.__table__,
                        and_(Contract.customer_id == Customer.id, Customer.team_id == team_id),
                    )
                    joined.add("customer")
            elif theme.key == "contract":
                if target == "opportunity":
                    from_clause = from_clause.outerjoin(
                        Opportunity.__table__,
                        and_(Contract.opportunity_id == Opportunity.id, Opportunity.team_id == team_id),
                    )
                    joined.add("opportunity")
                elif target == "customer":
                    from_clause = from_clause.outerjoin(
                        Customer.__table__,
                        and_(Contract.customer_id == Customer.id, Customer.team_id == team_id),
                    )
                    joined.add("customer")
            elif theme.key == "invoice":
                if target == "opportunity":
                    from_clause = from_clause.outerjoin(
                        Opportunity.__table__,
                        and_(InvoiceApplication.opportunity_id == Opportunity.id, Opportunity.team_id == team_id),
                    )
                    joined.add("opportunity")
                elif target == "customer":
                    from_clause = from_clause.outerjoin(
                        Customer.__table__,
                        and_(InvoiceApplication.customer_id == Customer.id, Customer.team_id == team_id),
                    )
                    joined.add("customer")
                elif target == "contract":
                    from_clause = from_clause.outerjoin(
                        Contract.__table__,
                        and_(
                            InvoiceApplication.contract_id == Contract.id,
                            Contract.team_id == team_id,
                            Contract.deleted_at.is_(None),
                        ),
                    )
                    joined.add("contract")
            elif theme.key == "business_journey":
                if target == "opportunity":
                    from_clause = from_clause.outerjoin(
                        Opportunity.__table__,
                        and_(
                            CustomerDealJourney.primary_opportunity_id == Opportunity.id,
                            Opportunity.team_id == team_id,
                        ),
                    )
                    joined.add("opportunity")
                elif target == "customer":
                    from_clause = from_clause.outerjoin(
                        Customer.__table__,
                        and_(CustomerDealJourney.customer_id == Customer.id, Customer.team_id == team_id),
                    )
                    joined.add("customer")
            elif theme.key in ("opportunity", "customer_activity") and target == "customer":
                from_clause = from_clause.outerjoin(
                    Customer.__table__,
                    and_(theme.model.customer_id == Customer.id, Customer.team_id == team_id),
                )
                joined.add("customer")

        # Joins needed for scope predicates
        if scope.mode_for(theme.key) == "own" and theme.own_predicate in ("contract_owner", "contract_creator"):
            ensure_join("contract")

        # Joins needed for base_rule / standard metric
        std_metric_def = (
            theme.metric(config.standard_metric)
            if (config.metric_op == "standard" and config.standard_metric)
            else None
        )
        effective_rule = config.base_rule or (std_metric_def.base_rule if std_metric_def else None)
        if effective_rule in ("unpaid_plan", "overdue_plan"):
            ensure_join("contract")
        if effective_rule:
            where_clauses.append(rule_clause(effective_rule))

        # Join approved_unpaid subquery when standard metric needs it
        if std_metric_def is not None and std_metric_def.measure == "approved_unpaid":
            paid_subq = (
                select(
                    PaymentRecord.payment_plan_id.label("plan_id"),
                    func.coalesce(func.sum(PaymentRecord.actual_amount), 0).label("paid"),
                )
                .where(
                    PaymentRecord.team_id == team_id,
                    PaymentRecord.approval_phase == ApprovalPhase.APPROVED.value,
                )
                .group_by(PaymentRecord.payment_plan_id)
                .subquery()
            )
            from_clause = from_clause.outerjoin(paid_subq, PaymentPlan.id == paid_subq.c.plan_id)

        # Join derived tables when needed (e.g. business_journey amount / contract_amount / payment_remaining_amount)
        needed_sources: set[str] = set()
        metric_fld_key = config.metric_field or (std_metric_def.field if std_metric_def else None)
        for fk in [metric_fld_key, *(c.field for c in config.filters.conditions)]:
            if not fk:
                continue
            fld = theme.field(fk)
            if fld is not None and fld.source is not None:
                needed_sources.add(fld.source)
        for src_key in sorted(needed_sources):
            src_def = theme.source(src_key)
            if src_def is not None:
                subq = src_def.build(team_id).subquery(f"dash_derived_{theme.key}_{src_key}")
                from_clause = from_clause.outerjoin(
                    subq, getattr(theme.model, src_def.join_local) == subq.c[src_def.join_remote]
                )
                derived_tables[src_key] = subq

        # Join Opportunity when product_id is referenced in dims/filters (6 transaction objects)
        uses_product = (
            config.primary_dimension == "product_id"
            or config.secondary_dimension == "product_id"
            or any(c.field == "product_id" for c in config.filters.conditions)
            or bool(global_filters.product_ids)
        )
        if uses_product and theme.key in PRODUCT_SPLIT_OBJECTS and theme.key != "opportunity":
            ensure_join("opportunity")

        # Join Contract / Customer for owner filtering on payment_plan / business_journey
        if global_filters.owner_ids:
            if theme.key == "payment_plan":
                ensure_join("contract")
            elif theme.key == "business_journey":
                ensure_join("opportunity")
                ensure_join("customer")

        # Determine whether global time filter or override replaces widget time filter on the active time field
        active_time_field = (
            config.primary_dimension
            if (config.primary_dimension and self._is_temporal_field(theme, config.primary_dimension))
            else (theme.business_date or "created_time")
        )
        global_window = self._resolve_global_window(global_filters, anchor_today)
        replace_time_field = override_time_window[0] if override_time_window else (
            active_time_field if global_window is not None else None
        )

        # Widget filters (AND / OR)
        widget_clauses: list[ColumnElement[bool]] = []
        for cond in config.filters.conditions:
            if replace_time_field and cond.field == replace_time_field:
                continue
            if theme.key == "customer_activity" and cond.field in {"effectiveness_is_valid", "effectiveness_score"}:
                continue
            clause = self._compile_filter(
                db=db,
                theme=theme,
                cond=cond,
                team_id=team_id,
                user_id=user_id,
                derived_tables=derived_tables,
                product_map=product_map,
                anchor_today=anchor_today,
            )
            if clause is not None:
                widget_clauses.append(clause)

        if widget_clauses:
            if config.filters.logic == "or":
                where_clauses.append(or_(*widget_clauses))
            else:
                where_clauses.append(and_(*widget_clauses))

        # Apply override or global time window
        if override_time_window is not None:
            t_field, t_start, t_end = override_time_window
            t_col = self._resolve_column(theme, t_field, derived_tables)
            if t_col is not None:
                where_clauses.extend(self._date_range_clauses(t_col, t_start, t_end))
        elif global_window is not None:
            t_col = self._resolve_column(theme, active_time_field, derived_tables)
            if t_col is not None:
                where_clauses.extend(self._date_range_clauses(t_col, global_window[0], global_window[1]))

        # Global owner filter
        if global_filters.owner_ids:
            resolved_owners = [
                str(user_id) if oid == CURRENT_USER_SENTINEL else str(oid)
                for oid in global_filters.owner_ids
                if str(oid).strip()
            ]
            if resolved_owners:
                owner_clause = self._global_owner_clause(theme, resolved_owners)
                if owner_clause is not None:
                    where_clauses.append(owner_clause)

        # Global product filter (Q3=A)
        if global_filters.product_ids:
            prod_ids = self._resolve_product_ids(global_filters.product_ids, product_map)
            if prod_ids:
                where_clauses.append(self._product_filter_clause(theme, team_id, prod_ids))
            else:
                where_clauses.append(literal(False))

        return _QueryEnv(
            theme=theme,
            from_clause=from_clause,
            joined=joined,
            derived_tables=derived_tables,
            paid_subq=paid_subq,
            base_where=where_clauses,
            scope_label=scope.effective_scope_label,
            scope_clipped=scope.scope_clipped,
            scope_clip_reason=scope.clip_reason,
        )

    def _compile_filter(
        self,
        *,
        db: Session,
        theme: ThemeDefinition,
        cond: DashboardFilterCondition,
        team_id: int,
        user_id: int,
        derived_tables: dict[str, Any],
        product_map: dict[int, tuple[str, str]],
        anchor_today: date,
    ) -> ColumnElement[bool] | None:
        if cond.operator == "ever_entered":
            from app.services.dashboard.stage_analytics import resolve_ever_entered_record_ids

            with readonly_connection(db) as filter_conn:
                matched_ids = resolve_ever_entered_record_ids(
                    filter_conn,
                    team_id=team_id,
                    object_key=cast("DashboardObjectKey", theme.key),
                    field=cond.field,
                    raw_value=cond.value,
                )
            if not matched_ids:
                return literal(False)
            return cast("ColumnElement[bool]", theme.model.id.in_(sorted(matched_ids)))

        if cond.field == "board_stage" and theme.key == "opportunity":
            return self._compile_opportunity_board_stage_filter(cond)

        if cond.field == "product_id":
            raw_vals = cond.value if isinstance(cond.value, list) else ([] if cond.value is None else [cond.value])
            if cond.operator == "is_null":
                return self._product_null_clause(theme, team_id, is_null=True)
            if cond.operator == "is_not_null":
                return self._product_null_clause(theme, team_id, is_null=False)
            prod_ids = self._resolve_product_ids([str(v) for v in raw_vals], product_map)
            if cond.operator in ("eq", "in"):
                if not prod_ids:
                    return literal(False)
                return self._product_filter_clause(theme, team_id, prod_ids)
            if cond.operator in ("neq", "not_in"):
                if not prod_ids:
                    return literal(True)
                return ~self._product_filter_clause(theme, team_id, prod_ids)
            return None

        col = self._resolve_column(theme, cond.field, derived_tables)
        if col is None:
            return None

        # Resolve CURRENT_USER_SENTINEL
        val = cond.value
        if val == CURRENT_USER_SENTINEL:
            val = str(user_id)
        elif isinstance(val, list):
            val = [str(user_id) if item == CURRENT_USER_SENTINEL else item for item in val]

        op = cond.operator
        if op == "is_null":
            return col.is_(None)
        if op == "is_not_null":
            return col.is_not(None)
        if op == "relative_period":
            rng = resolve_date_preset(str(val or ""), today=anchor_today)
            if rng is None:
                return None
            return and_(*self._date_range_clauses(col, rng[0], rng[1]))
        if op == "between":
            if not isinstance(val, list) or len(val) != 2:
                return None
            if self._is_temporal_field(theme, cond.field):
                d0, d1 = _parse_date_val(val[0]), _parse_date_val(val[1])
                if d0 is None or d1 is None:
                    return None
                return and_(*self._date_range_clauses(col, d0, d1))
            return and_(col >= val[0], col <= val[1])
        if op == "gte":
            if self._is_temporal_field(theme, cond.field):
                d0 = _parse_date_val(val)
                if d0 is None:
                    return None
                return col >= (d0 if _is_date_only_column(col) else datetime.combine(d0, time.min))
            return col >= val
        if op == "lte":
            if self._is_temporal_field(theme, cond.field):
                d1 = _parse_date_val(val)
                if d1 is None:
                    return None
                if _is_date_only_column(col):
                    return col <= d1
                return col < datetime.combine(d1 + timedelta(days=1), time.min)
            return col <= val
        if op == "gt":
            return col > val
        if op == "lt":
            return col < val
        if op == "contains":
            return col.ilike(f"%{val or ''!s}%")

        # Special handling: Contract status "SIGNED" also includes "EFFECTIVE" when filtered as eq SIGNED
        if theme.key == "contract" and cond.field == "status":
            if op == "eq" and str(val) == ContractStatus.SIGNED:
                return col.in_([ContractStatus.SIGNED, ContractStatus.EFFECTIVE])
            if op == "neq" and str(val) == ContractStatus.SIGNED:
                return col.notin_([ContractStatus.SIGNED, ContractStatus.EFFECTIVE])

        if cond.field in ("customer_id", "opportunity_id", "contract_id") and op in ("eq", "neq", "in", "not_in"):
            resolved_ids = self._resolve_relation_ids(db, team_id, cond.field, val)
            if op == "eq":
                return col == resolved_ids[0] if resolved_ids else literal(False)
            if op == "neq":
                return col != resolved_ids[0] if resolved_ids else literal(True)
            if op == "in":
                return col.in_(resolved_ids) if resolved_ids else literal(False)
            return col.notin_(resolved_ids) if resolved_ids else literal(True)

        if op == "eq":
            return col == _coerce_value(theme.key, cond.field, val)
        if op == "neq":
            return col != _coerce_value(theme.key, cond.field, val)
        if op == "in":
            items = val if isinstance(val, list) else [val]
            coerced = [_coerce_value(theme.key, cond.field, item) for item in items if item is not None]
            return col.in_(coerced) if coerced else literal(False)
        if op == "not_in":
            items = val if isinstance(val, list) else [val]
            coerced = [_coerce_value(theme.key, cond.field, item) for item in items if item is not None]
            return col.notin_(coerced) if coerced else literal(True)
        return None

    @staticmethod
    def _resolve_relation_ids(
        db: Session,
        team_id: int,
        field_key: str,
        raw_val: object,
    ) -> list[int]:
        items = raw_val if isinstance(raw_val, list) else ([] if raw_val is None else [raw_val])
        model_map: dict[str, Any] = {
            "customer_id": Customer,
            "opportunity_id": Opportunity,
            "contract_id": Contract,
        }
        model = model_map.get(field_key)
        if model is None:
            return []
        int_ids: list[int] = []
        pub_ids: list[str] = []
        for item in items:
            if isinstance(item, bool) or item is None:
                continue
            if isinstance(item, int):
                int_ids.append(item)
                continue
            text = str(item).strip()
            if not text:
                continue
            if text.isdigit():
                int_ids.append(int(text))
            else:
                pub_ids.append(text)
        if pub_ids:
            key_col = getattr(model, "public_id", None) or getattr(model, "contract_number", None)
            if key_col is not None:
                rows = (
                    db.query(model.id)
                    .filter(model.team_id == team_id, key_col.in_(pub_ids))
                    .all()
                )
                int_ids.extend(int(r[0]) for r in rows)
        return list(dict.fromkeys(int_ids))

    @staticmethod
    def _compile_opportunity_board_stage_filter(
        cond: DashboardFilterCondition,
    ) -> ColumnElement[bool] | None:
        eff_wp = func.coalesce(Opportunity.current_win_probability, Opportunity.win_probability, 0)
        label_to_key = {
            "初期交流": "early_communication",
            "持续推进": "active_progress",
            "即将签约": "closing_soon",
            "已赢单": "won",
            "已输单": "lost",
        }

        def clause_for_key(raw: object) -> ColumnElement[bool] | None:
            k = label_to_key.get(str(raw).strip(), str(raw).strip())
            if k == "early_communication":
                return and_(Opportunity.status == OpportunityStatus.FOLLOWING.value, eff_wp < 50)
            if k == "active_progress":
                return and_(Opportunity.status == OpportunityStatus.FOLLOWING.value, eff_wp >= 50, eff_wp < 80)
            if k == "closing_soon":
                return and_(Opportunity.status == OpportunityStatus.FOLLOWING.value, eff_wp >= 80)
            if k == "won":
                return Opportunity.status == OpportunityStatus.WON.value
            if k == "lost":
                return Opportunity.status == OpportunityStatus.LOST.value
            return None

        items = cond.value if isinstance(cond.value, list) else ([] if cond.value is None else [cond.value])
        clauses = [c for item in items if (c := clause_for_key(item)) is not None]
        if cond.operator in ("eq", "in"):
            return or_(*clauses) if clauses else literal(False)
        if cond.operator in ("neq", "not_in"):
            return ~or_(*clauses) if clauses else literal(True)
        return None

    def _product_filter_clause(
        self, theme: ThemeDefinition, team_id: int, prod_ids: list[int]
    ) -> ColumnElement[bool]:
        if theme.key in PRODUCT_SPLIT_OBJECTS:
            return Opportunity.product_id.in_(prod_ids)
        if theme.key == "customer":
            return exists(
                select(literal(1)).where(
                    CustomerProduct.team_id == team_id,
                    CustomerProduct.customer_id == Customer.id,
                    CustomerProduct.product_id.in_(prod_ids),
                )
            )
        if theme.key == "lead":
            return exists(
                select(literal(1)).where(
                    LeadProduct.team_id == team_id,
                    LeadProduct.lead_id == Lead.id,
                    LeadProduct.product_id.in_(prod_ids),
                )
            )
        # customer_activity: filter via Customer's associated products (Q3=A)
        return exists(
            select(literal(1)).where(
                CustomerProduct.team_id == team_id,
                CustomerProduct.customer_id == CustomerActivity.customer_id,
                CustomerProduct.product_id.in_(prod_ids),
            )
        )

    def _product_null_clause(
        self, theme: ThemeDefinition, team_id: int, *, is_null: bool
    ) -> ColumnElement[bool]:
        if theme.key in PRODUCT_SPLIT_OBJECTS:
            return Opportunity.product_id.is_(None) if is_null else Opportunity.product_id.is_not(None)
        if theme.key == "customer":
            has_any = exists(
                select(literal(1)).where(
                    CustomerProduct.team_id == team_id,
                    CustomerProduct.customer_id == Customer.id,
                )
            )
            return ~has_any if is_null else has_any
        if theme.key == "lead":
            has_any = exists(
                select(literal(1)).where(
                    LeadProduct.team_id == team_id,
                    LeadProduct.lead_id == Lead.id,
                )
            )
            return ~has_any if is_null else has_any
        has_any = exists(
            select(literal(1)).where(
                CustomerProduct.team_id == team_id,
                CustomerProduct.customer_id == CustomerActivity.customer_id,
            )
        )
        return ~has_any if is_null else has_any

    def _global_owner_clause(
        self, theme: ThemeDefinition, owner_ids: list[str]
    ) -> ColumnElement[bool] | None:
        if theme.key in ("lead", "customer", "opportunity", "contract", "customer_activity"):
            return cast("ColumnElement[bool]", theme.model.owner_id.in_(owner_ids))
        if theme.key == "payment_plan":
            return Contract.owner_id.in_(owner_ids)
        if theme.key == "payment":
            return PaymentRecord.creator_id.in_(owner_ids)
        if theme.key == "invoice":
            return InvoiceApplication.applicant_id.in_(owner_ids)
        if theme.key == "business_journey":
            return or_(Opportunity.owner_id.in_(owner_ids), Customer.owner_id.in_(owner_ids))
        return None

    def _resolve_column(
        self,
        theme: ThemeDefinition,
        field_key: str,
        derived_tables: dict[str, Any],
    ) -> ColumnElement[Any] | None:
        if field_key == "product_id" and theme.key in PRODUCT_SPLIT_OBJECTS:
            return cast("ColumnElement[Any]", Opportunity.product_id)
        fld = theme.field(field_key)
        if fld is not None:
            if fld.source is not None:
                subq = derived_tables.get(fld.source)
                if subq is None:
                    return None
                return cast("ColumnElement[Any]", subq.c[fld.column])
            return cast("ColumnElement[Any]", getattr(theme.model, fld.column, None))
        dim = theme.dimension(field_key)
        if dim is not None:
            if dim.key == "amount_band":
                return self._amount_band_expr(getattr(theme.model, dim.column))
            return cast("ColumnElement[Any]", getattr(theme.model, dim.column, None))
        return cast("ColumnElement[Any]", getattr(theme.model, field_key, None))

    @staticmethod
    def _amount_band_expr(col: ColumnElement[Any]) -> ColumnElement[Any]:
        whens = [
            (col <= bound, seg_key)
            for (seg_key, _), bound in zip(AMOUNT_BAND_SEGMENTS, AMOUNT_BAND_UPPER_BOUNDS, strict=False)
        ]
        return case(
            (col.is_(None), None),
            *whens,
            else_=AMOUNT_BAND_SEGMENTS[-1][0],
        )

    def _is_temporal_field(self, theme: ThemeDefinition, key: str) -> bool:
        dim = theme.dimension(key)
        if dim is not None and dim.kind == "temporal":
            return True
        fld = theme.field(key)
        return bool(fld is not None and fld.temporal)

    @staticmethod
    def _date_range_clauses(col: Any, start: date, end: date) -> list[ColumnElement[bool]]:  # noqa: ANN401
        if _is_date_only_column(col):
            return [col >= start, col <= end]
        return [
            col >= datetime.combine(start, time.min),
            col < datetime.combine(end + timedelta(days=1), time.min),
        ]

    def _resolve_global_window(
        self, global_filters: DashboardGlobalFilters, anchor_today: date
    ) -> tuple[date, date] | None:
        if global_filters.start_date and global_filters.end_date:
            return global_filters.start_date, global_filters.end_date
        if global_filters.date_preset:
            return resolve_date_preset(global_filters.date_preset, today=anchor_today)
        return None

    def _resolve_active_window(
        self,
        config: DashboardWidgetConfig,
        global_filters: DashboardGlobalFilters,
        time_field: str,
        anchor_today: date,
    ) -> tuple[date, date] | None:
        g_win = self._resolve_global_window(global_filters, anchor_today)
        if g_win is not None:
            return g_win
        for cond in config.filters.conditions:
            if cond.field != time_field:
                continue
            if cond.operator == "relative_period":
                return resolve_date_preset(str(cond.value or ""), today=anchor_today)
            if cond.operator == "between" and isinstance(cond.value, list) and len(cond.value) == 2:
                d0, d1 = _parse_date_val(cond.value[0]), _parse_date_val(cond.value[1])
                if d0 and d1:
                    return d0, d1
        return None

    @staticmethod
    def _shift_date_window(start: date, end: date) -> tuple[date, date]:
        span_days = (end - start).days + 1
        prev_end = start - timedelta(days=1)
        prev_start = prev_end - timedelta(days=span_days - 1)
        return prev_start, prev_end

    # ------------------------------------------------------------------ Internals: metric SQL

    def _resolve_value_format(self, theme: ThemeDefinition, config: DashboardWidgetConfig) -> DashboardValueFormat:
        if config.metric_op == "standard" and config.standard_metric:
            m = theme.metric(config.standard_metric)
            if m is not None:
                return m.value_format
            for extra in EXTRA_STANDARD_METRICS.get(config.object_key, ()):
                if extra.key == config.standard_metric:
                    return extra.value_format
            return "number"
        if config.metric_op == "count":
            return "number"
        fld = theme.field(config.metric_field or "")
        if fld is not None and fld.kind == "amount":
            return "money"
        if config.metric_op == "avg":
            return "decimal"
        return "number"

    def _resolve_metric_label(self, theme: ThemeDefinition, config: DashboardWidgetConfig) -> str:
        if config.metric_op == "standard" and config.standard_metric:
            m = theme.metric(config.standard_metric)
            if m is not None:
                return m.label
            for extra in EXTRA_STANDARD_METRICS.get(config.object_key, ()):
                if extra.key == config.standard_metric:
                    return extra.label
        if config.metric_op == "count":
            return f"{theme.label}数"
        fld = theme.field(config.metric_field or "")
        op_names = {"sum": "合计", "avg": "均值", "min": "最小值", "max": "最大值"}
        fld_name = fld.label if fld else (config.metric_field or "")
        return f"{fld_name}{op_names.get(config.metric_op, '')}"

    def _metric_exprs(self, env: _QueryEnv, config: DashboardWidgetConfig) -> tuple[str, list[ColumnElement[Any]]]:
        """Return (mode, [sql_exprs]). Mode is 'scalar' (1 expr), 'ratio' (num, den), or 'avg' (sum, cnt)."""
        theme = env.theme
        if config.metric_op == "standard" and config.standard_metric:
            sm = config.standard_metric
            if sm == "opportunity_win_rate":
                num = func.sum(case((Opportunity.status == OpportunityStatus.WON.value, 1), else_=0))
                den = func.count(Opportunity.id)
                return "ratio", [num, den]
            if sm == "lead_conversion_rate":
                num = func.sum(case((Lead.status == LeadStatus.CONVERTED, 1), else_=0))
                den = func.count(Lead.id)
                return "ratio", [num, den]
            if sm == "activity_valid_rate":
                num = func.sum(case((CustomerActivity.effectiveness_is_valid.is_(True), 1), else_=0))
                den = func.count(CustomerActivity.id)
                return "ratio", [num, den]
            m = theme.metric(sm)
            if m is not None:
                if m.measure == "approved_unpaid":
                    assert env.paid_subq is not None
                    unpaid = PaymentPlan.planned_amount - func.coalesce(env.paid_subq.c.paid, 0)
                    clamped = case((unpaid > 0, unpaid), else_=0)
                    return "scalar", [func.coalesce(func.sum(clamped), 0)]
                if m.operator == "count":
                    if m.field:
                        col = self._resolve_column(theme, m.field, env.derived_tables)
                        assert col is not None
                        return "scalar", [func.count(func.distinct(col))]
                    return "scalar", [func.count(theme.model.id)]
                col = self._resolve_column(theme, m.field or "", env.derived_tables)
                assert col is not None
                if m.operator == "sum":
                    return "scalar", [func.coalesce(func.sum(col), 0)]
                if m.operator == "avg":
                    return "avg", [func.sum(col), func.count(col)]
                if m.operator == "min":
                    return "scalar", [func.min(col)]
                if m.operator == "max":
                    return "scalar", [func.max(col)]

        if config.metric_op == "count":
            return "scalar", [func.count(theme.model.id)]

        col = self._resolve_column(theme, config.metric_field or "", env.derived_tables)
        if col is None:
            return "scalar", [func.count(theme.model.id)]
        if config.metric_op == "sum":
            return "scalar", [func.coalesce(func.sum(col), 0)]
        if config.metric_op == "avg":
            return "avg", [func.sum(col), func.count(col)]
        if config.metric_op == "min":
            return "scalar", [func.min(col)]
        if config.metric_op == "max":
            return "scalar", [func.max(col)]
        return "scalar", [func.count(theme.model.id)]

    @staticmethod
    def _eval_metric_tuple(mode: str, values: Sequence[Any]) -> Decimal | None:
        if mode == "scalar":
            raw = values[0]
            if raw is None:
                return None
            return raw if isinstance(raw, Decimal) else Decimal(str(raw))
        if mode == "avg":
            s_val, c_val = values[0], values[1]
            if s_val is None or not c_val:
                return None
            return Decimal(str(s_val)) / Decimal(int(c_val))
        # ratio
        num, den = values[0], values[1]
        if den is None or Decimal(str(den)) == 0:
            return None
        return Decimal(str(num or 0)) / Decimal(str(den))

    def _count_rows(self, conn: Connection, env: _QueryEnv) -> int:
        return self._count_where(conn, env.from_clause, env.base_where)

    @staticmethod
    def _count_where(
        conn: Connection, from_clause: Any, where_clauses: Sequence[ColumnElement[bool]]  # noqa: ANN401
    ) -> int:
        stmt = select(func.count()).select_from(from_clause).where(*where_clauses)
        rows = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
        return int(rows[0][0] or 0) if rows else 0

    def _execute_kpi(
        self,
        *,
        conn: Connection,
        db: Session,
        env: _QueryEnv,
        team_id: int,
        user_id: int,
        permission_codes: frozenset[str],
        theme: ThemeDefinition,
        config: DashboardWidgetConfig,
        global_filters: DashboardGlobalFilters,
        product_map: dict[int, tuple[str, str]],
        value_format: DashboardValueFormat,
        resolved_window: tuple[date, date] | None,
        active_time_field: str,
        anchor_today: date,
        total_records: int,
    ) -> tuple[DashboardKpiSummary, Decimal | None]:
        mode, exprs = self._metric_exprs(env, config)
        stmt = select(*exprs).select_from(env.from_clause).where(*env.base_where)
        rows = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
        current_val = self._eval_metric_tuple(mode, rows[0]) if rows else (Decimal(0) if mode == "scalar" else None)

        prev_val: Decimal | None = None
        delta_rate: float | None = None
        delta_display: str | None = None
        delta_positive: bool | None = None

        if config.compare_previous and resolved_window is not None:
            prev_win = self._shift_date_window(resolved_window[0], resolved_window[1])
            prev_env = self._build_env(
                db=db,
                team_id=team_id,
                user_id=user_id,
                permission_codes=permission_codes,
                theme=theme,
                config=config,
                global_filters=global_filters,
                product_map=product_map,
                override_time_window=(active_time_field, prev_win[0], prev_win[1]),
                anchor_today=anchor_today,
            )
            p_mode, p_exprs = self._metric_exprs(prev_env, config)
            p_stmt = select(*p_exprs).select_from(prev_env.from_clause).where(*prev_env.base_where)
            p_rows = run_readonly_statement(conn, p_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
            prev_val = self._eval_metric_tuple(p_mode, p_rows[0]) if p_rows else None
            if current_val is not None and prev_val is not None:
                diff = current_val - prev_val
                delta_positive = diff >= 0
                if value_format == "ratio":
                    delta_rate = round(float(diff * 100), 1)
                    delta_display = format_point_display(diff)
                elif prev_val != 0:
                    pct = (diff / abs(prev_val)) * Decimal(100)
                    delta_rate = round(float(pct), 1)
                    sign = "+" if pct > 0 else ""
                    delta_display = f"{sign}{pct.quantize(Decimal('0.1'))}%"

        target_rate: float | None = None
        target_display: str | None = None
        target_dec = _normalize_target_value(config.target_value, value_format)
        if target_dec is not None:
            target_display = format_dashboard_value(target_dec, value_format)
            if current_val is not None:
                target_rate = round(float((current_val / target_dec) * Decimal(100)), 1)

        # Sparkline (6 monthly buckets) when kpi_viz == "sparkline"
        sparkline: list[float] = []
        if config.kpi_viz == "sparkline":
            sp_win = resolve_date_preset("last_6_months", today=anchor_today)
            if sp_win is not None:
                sp_env = self._build_env(
                    db=db,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=permission_codes,
                    theme=theme,
                    config=config,
                    global_filters=global_filters,
                    product_map=product_map,
                    override_time_window=(active_time_field, sp_win[0], sp_win[1]),
                    anchor_today=anchor_today,
                )
                sp_t_col = self._resolve_column(theme, active_time_field, sp_env.derived_tables)
                if sp_t_col is not None:
                    sp_mode, sp_exprs = self._metric_exprs(sp_env, config)
                    sp_buckets = _iter_time_buckets(sp_win[0], sp_win[1], "month")
                    sp_stmt = (
                        select(func.date(sp_t_col), *sp_exprs)
                        .select_from(sp_env.from_clause)
                        .where(*sp_env.base_where)
                        .group_by(func.date(sp_t_col))
                    )
                    sp_rows = run_readonly_statement(conn, sp_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
                    acc: dict[str, Decimal] = {bk: Decimal(0) for bk, _ in sp_buckets}
                    for row in sp_rows:
                        d_val = _parse_date_val(row[0])
                        if d_val is None:
                            continue
                        bk, _ = bucket_key(d_val, "month")
                        if bk in acc:
                            mv = self._eval_metric_tuple(sp_mode, row[1:])
                            if mv is not None:
                                acc[bk] += mv
                    sparkline = [float(acc[bk]) for bk, _ in sp_buckets]

        secondary_left = f"共 {total_records:,} 条"
        secondary_right: str | None = None
        if target_display is not None:
            secondary_right = f"目标 {target_display}"
        elif prev_val is not None:
            secondary_right = f"上期 {format_dashboard_value(prev_val, value_format)}"

        kpi = DashboardKpiSummary(
            value=float(current_val) if current_val is not None else None,
            display=format_dashboard_value(current_val, value_format),
            previous_value=float(prev_val) if prev_val is not None else None,
            previous_display=format_dashboard_value(prev_val, value_format) if prev_val is not None else None,
            delta_rate=delta_rate,
            delta_display=delta_display,
            delta_positive=delta_positive,
            target_value=float(target_dec) if target_dec is not None else None,
            target_display=target_display,
            target_rate=target_rate,
            secondary_left=secondary_left,
            secondary_right=secondary_right,
            sparkline=sparkline,
        )
        return kpi, current_val

    def _execute_grouped(
        self,
        *,
        conn: Connection,
        env: _QueryEnv,
        theme: ThemeDefinition,
        config: DashboardWidgetConfig,
        primary_dim: str,
        secondary_dim: str | None,
        is_primary_temporal: bool,
        time_grain: DashboardTimeGrain | None,
    ) -> dict[tuple[str, str], Decimal | None]:
        mode, exprs = self._metric_exprs(env, config)
        p_col = self._resolve_column(theme, primary_dim, env.derived_tables)
        assert p_col is not None
        p_select = func.date(p_col) if is_primary_temporal else p_col

        group_cols: list[Any] = [p_select]
        if secondary_dim:
            s_col = self._resolve_column(theme, secondary_dim, env.derived_tables)
            assert s_col is not None
            group_cols.append(s_col)

        stmt = (
            select(*group_cols, *exprs)
            .select_from(env.from_clause)
            .where(*env.base_where)
            .group_by(*group_cols)
            .limit(20_000)
        )
        rows = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)

        # Accumulate into canonical (bucket_key, series_key)
        acc_scalar: dict[tuple[str, str], Decimal] = {}
        acc_num: dict[tuple[str, str], Decimal] = {}
        acc_den: dict[tuple[str, str], Decimal] = {}
        acc_min: dict[tuple[str, str], Decimal] = {}
        acc_max: dict[tuple[str, str], Decimal] = {}
        op = config.metric_op

        for row in rows:
            raw_p = row[0]
            if is_primary_temporal:
                d_val = _parse_date_val(raw_p)
                if d_val is None:
                    continue
                pk, _ = bucket_key(d_val, time_grain or "month")
            else:
                pk = self._normalize_category_key(theme.key, primary_dim, raw_p)

            if secondary_dim:
                raw_s = row[1]
                sk = self._normalize_category_key(theme.key, secondary_dim, raw_s)
                metric_vals = row[2:]
            else:
                sk = "__single__"
                metric_vals = row[1:]

            cell = (pk, sk)
            if mode == "scalar":
                v = metric_vals[0]
                if v is None:
                    continue
                dec = v if isinstance(v, Decimal) else Decimal(str(v))
                if op == "min":
                    acc_min[cell] = dec if cell not in acc_min else min(acc_min[cell], dec)
                elif op == "max":
                    acc_max[cell] = dec if cell not in acc_max else max(acc_max[cell], dec)
                else:
                    acc_scalar[cell] = acc_scalar.get(cell, Decimal(0)) + dec
            else:
                n_val = Decimal(str(metric_vals[0] or 0))
                d_val_num = Decimal(str(metric_vals[1] or 0))
                acc_num[cell] = acc_num.get(cell, Decimal(0)) + n_val
                acc_den[cell] = acc_den.get(cell, Decimal(0)) + d_val_num

        result: dict[tuple[str, str], Decimal | None] = {}
        if mode == "scalar":
            source = acc_min if op == "min" else (acc_max if op == "max" else acc_scalar)
            for cell, dec in source.items():
                result[cell] = dec
        else:
            for cell, den in acc_den.items():
                result[cell] = (acc_num[cell] / den) if den != 0 else None
        return result

    def _assemble_chart_payload(
        self,
        *,
        raw_data: dict[tuple[str, str], Decimal | None],
        prev_by_index: dict[int, Decimal | None],
        theme: ThemeDefinition,
        config: DashboardWidgetConfig,
        primary_dim: str,
        secondary_dim: str | None,
        is_primary_temporal: bool,
        time_grain: DashboardTimeGrain | None,
        resolved_window: tuple[date, date] | None,
        value_format: DashboardValueFormat,
        metric_label: str,
        member_map: dict[str, str],
        product_map: dict[int, tuple[str, str]],
        total_records: int,
        has_any_filter: bool,
        env: _QueryEnv,
        product_note: str | None,
    ) -> DashboardQueryResponse:
        # 1. Primary buckets ordering + Top-8 + 「其他」 + 「未填写」
        if is_primary_temporal:
            if resolved_window is not None:
                buckets = _iter_time_buckets(resolved_window[0], resolved_window[1], time_grain or "month")
            else:
                unique_keys = sorted({pk for pk, _ in raw_data})
                buckets = [(k, k) for k in unique_keys]
            bucket_merge_map: dict[str, str] = {k: k for k, _ in buckets}
        else:
            totals_by_pk: dict[str, Decimal] = {}
            for (pk, _), val in raw_data.items():
                totals_by_pk[pk] = totals_by_pk.get(pk, Decimal(0)) + (val or Decimal(0))
            non_empty = [k for k in totals_by_pk if k != EMPTY_BUCKET_KEY]
            non_empty.sort(key=lambda k: (-totals_by_pk[k], k))
            top_keys = non_empty[:MAX_CATEGORY_BUCKETS]
            overflow_keys = set(non_empty[MAX_CATEGORY_BUCKETS:])
            buckets = [
                (k, self._category_label(theme.key, primary_dim, k, member_map, product_map))
                for k in top_keys
            ]
            bucket_merge_map = {k: k for k in top_keys}
            if overflow_keys:
                buckets.append((OTHER_BUCKET_KEY, OTHER_BUCKET_LABEL))
                for ok in overflow_keys:
                    bucket_merge_map[ok] = OTHER_BUCKET_KEY
            if EMPTY_BUCKET_KEY in totals_by_pk:
                buckets.append((EMPTY_BUCKET_KEY, EMPTY_BUCKET_LABEL))
                bucket_merge_map[EMPTY_BUCKET_KEY] = EMPTY_BUCKET_KEY

        # 2. Secondary series ordering + Top-8 + 「其他」 + 「未填写」
        if secondary_dim:
            totals_by_sk: dict[str, Decimal] = {}
            for (_, sk), val in raw_data.items():
                totals_by_sk[sk] = totals_by_sk.get(sk, Decimal(0)) + (val or Decimal(0))
            non_empty_s = [k for k in totals_by_sk if k != EMPTY_BUCKET_KEY]
            non_empty_s.sort(key=lambda k: (-totals_by_sk[k], k))
            top_s = non_empty_s[:MAX_SECONDARY_SERIES]
            overflow_s = set(non_empty_s[MAX_SECONDARY_SERIES:])
            series_defs: list[tuple[str, str]] = [
                (k, self._category_label(theme.key, secondary_dim, k, member_map, product_map))
                for k in top_s
            ]
            series_merge_map = {k: k for k in top_s}
            if overflow_s:
                series_defs.append((OTHER_BUCKET_KEY, OTHER_BUCKET_LABEL))
                for ok in overflow_s:
                    series_merge_map[ok] = OTHER_BUCKET_KEY
            if EMPTY_BUCKET_KEY in totals_by_sk:
                series_defs.append((EMPTY_BUCKET_KEY, EMPTY_BUCKET_LABEL))
                series_merge_map[EMPTY_BUCKET_KEY] = EMPTY_BUCKET_KEY
        else:
            series_defs = [("__single__", metric_label)]
            series_merge_map = {"__single__": "__single__"}

        # 3. Fold raw_data through merge maps (respecting min/max/avg semantics when merging into 其他)
        merged: dict[tuple[str, str], Decimal] = {}
        merged_counts: dict[tuple[str, str], int] = {}
        present: set[tuple[str, str]] = set()
        for (pk, sk), val in raw_data.items():
            mp = bucket_merge_map.get(pk)
            ms = series_merge_map.get(sk)
            if mp is None or ms is None or val is None:
                continue
            cell_key = (mp, ms)
            if cell_key not in present:
                merged[cell_key] = val
                merged_counts[cell_key] = 1
                present.add(cell_key)
            elif config.metric_op == "min":
                merged[cell_key] = min(merged[cell_key], val)
            elif config.metric_op == "max":
                merged[cell_key] = max(merged[cell_key], val)
            else:
                merged[cell_key] = merged[cell_key] + val
                merged_counts[cell_key] = merged_counts.get(cell_key, 1) + 1
        if config.metric_op == "avg" or value_format == "ratio":
            for cell_key, cnt in merged_counts.items():
                if cnt > 1:
                    merged[cell_key] = merged[cell_key] / Decimal(cnt)

        target_dec = _normalize_target_value(config.target_value, value_format)
        out_series: list[DashboardSeries] = []
        for sk, slabel in series_defs:
            pts: list[DashboardSeriesPoint] = []
            for idx, (bk, blabel) in enumerate(buckets):
                val = (
                    merged.get((bk, sk))
                    if (bk, sk) in present
                    else (Decimal(0) if config.metric_op in ("count", "sum") else None)
                )
                prev_v = prev_by_index.get(idx) if not secondary_dim else None
                t_rate: float | None = None
                if target_dec is not None and val is not None and not secondary_dim:
                    t_rate = round(float((val / target_dec) * Decimal(100)), 1)
                pts.append(
                    DashboardSeriesPoint(
                        bucket_key=bk,
                        bucket_label=blabel,
                        value=float(val) if val is not None else None,
                        display=format_dashboard_value(val, value_format),
                        previous_value=float(prev_v) if prev_v is not None else None,
                        previous_display=format_dashboard_value(prev_v, value_format) if prev_v is not None else None,
                        target_rate=t_rate,
                    )
                )
            out_series.append(DashboardSeries(key=sk, label=slabel, points=pts))

        # 4. Build linked summary table matching 图 3
        p_label = self._dim_label(theme, primary_dim)
        s_label = self._dim_label(theme, secondary_dim) if secondary_dim else None
        summary_cols: list[DashboardSummaryTableColumn] = [
            DashboardSummaryTableColumn(key="bucket", label=p_label, align="left", kind="dimension")
        ]
        if secondary_dim:
            for sk, slabel in series_defs:
                summary_cols.append(DashboardSummaryTableColumn(key=sk, label=slabel, align="right", kind="series"))
            summary_cols.append(DashboardSummaryTableColumn(key="total", label="合计", align="right", kind="total"))
        else:
            summary_cols.append(
                DashboardSummaryTableColumn(key="__single__", label=metric_label, align="right", kind="total")
            )
            if config.compare_previous and prev_by_index:
                summary_cols.append(
                    DashboardSummaryTableColumn(key="previous", label="上期", align="right", kind="series")
                )
        if target_dec is not None:
            summary_cols.append(
                DashboardSummaryTableColumn(key="target_rate", label="目标达成", align="right", kind="target_rate")
            )

        summary_rows: list[DashboardSummaryTableRow] = []
        grand_total = Decimal(0)
        for idx, (bk, blabel) in enumerate(buckets):
            cells: dict[str, str] = {"bucket": blabel}
            num_cells: dict[str, float | None] = {}
            row_total = Decimal(0)
            row_has_val = False
            for sk, _ in series_defs:
                val = (
                    merged.get((bk, sk))
                    if (bk, sk) in present
                    else (Decimal(0) if config.metric_op in ("count", "sum") else None)
                )
                cells[sk] = _format_summary_value(val, value_format)
                num_cells[sk] = float(val) if val is not None else None
                if val is not None:
                    row_total += val
                    row_has_val = True
            if secondary_dim:
                cells["total"] = _format_summary_value(row_total if row_has_val else None, value_format)
                num_cells["total"] = float(row_total) if row_has_val else None
            elif config.compare_previous and prev_by_index:
                pv = prev_by_index.get(idx)
                cells["previous"] = _format_summary_value(pv, value_format)
                num_cells["previous"] = float(pv) if pv is not None else None

            t_rate_row: float | None = None
            t_met: bool | None = None
            if target_dec is not None:
                if row_has_val:
                    t_rate_row = round(float((row_total / target_dec) * Decimal(100)), 1)
                    t_met = t_rate_row >= 100.0
                    cells["target_rate"] = f"{t_rate_row:.1f}%"
                else:
                    cells["target_rate"] = "—"
            grand_total += row_total
            summary_rows.append(
                DashboardSummaryTableRow(
                    bucket_key=bk,
                    bucket_label=blabel,
                    cells=cells,
                    numeric_cells=num_cells,
                    target_rate=t_rate_row,
                    target_met=t_met,
                )
            )

        status: Literal["ok", "empty", "filtered_empty", "permission_denied", "error"] = "ok"
        if total_records == 0 or not raw_data:
            status = "filtered_empty" if has_any_filter else "empty"

        return DashboardQueryResponse(
            status=status,
            object_key=config.object_key,
            object_label=theme.label,
            chart_type=config.chart_type,
            value_format=value_format,
            metric_label=metric_label,
            primary_dimension_label=p_label,
            secondary_dimension_label=s_label,
            time_grain=time_grain,
            series=out_series,
            bucket_keys=[bk for bk, _ in buckets],
            bucket_labels=[bl for _, bl in buckets],
            summary_columns=summary_cols,
            summary_rows=summary_rows,
            target_value=float(target_dec) if target_dec is not None else None,
            target_display=format_dashboard_value(target_dec, value_format) if target_dec is not None else None,
            scope_label=env.scope_label,
            scope_clipped=env.scope_clipped,
            scope_clip_reason=env.scope_clip_reason,
            product_filter_note=product_note,
            total_records=total_records,
            fingerprint=self._compute_fingerprint(total_records, grand_total),
        )

    # ------------------------------------------------------------------ Internals: Drilldown

    def _build_drilldown_bucket_clauses(
        self,
        *,
        conn: Connection,
        env: _QueryEnv,
        theme: ThemeDefinition,
        config: DashboardWidgetConfig,
        bucket_key_val: str | None,
        series_key_val: str | None,
    ) -> list[ColumnElement[bool]]:
        clauses: list[ColumnElement[bool]] = []
        primary_dim = config.primary_dimension if config.chart_type != "kpi" else None
        secondary_dim = config.secondary_dimension if (primary_dim and config.chart_type != "kpi") else None

        if bucket_key_val and primary_dim:
            is_temp = self._is_temporal_field(theme, primary_dim)
            if is_temp:
                d_range = self._bucket_key_to_date_range(bucket_key_val, config.time_grain or "month")
                if d_range is not None:
                    p_col = self._resolve_column(theme, primary_dim, env.derived_tables)
                    if p_col is not None:
                        clauses.extend(self._date_range_clauses(p_col, d_range[0], d_range[1]))
            else:
                top_keys = (
                    self._compute_top_category_keys(conn, env, theme, config, primary_dim, is_secondary=False)
                    if bucket_key_val == OTHER_BUCKET_KEY
                    else set()
                )
                c = self._category_bucket_clause(theme, primary_dim, bucket_key_val, env.derived_tables, top_keys)
                if c is not None:
                    clauses.append(c)

        if series_key_val and series_key_val != "__single__" and secondary_dim:
            top_s = (
                self._compute_top_category_keys(conn, env, theme, config, secondary_dim, is_secondary=True)
                if series_key_val == OTHER_BUCKET_KEY
                else set()
            )
            c = self._category_bucket_clause(theme, secondary_dim, series_key_val, env.derived_tables, top_s)
            if c is not None:
                clauses.append(c)

        return clauses

    def _compute_top_category_keys(
        self,
        conn: Connection,
        env: _QueryEnv,
        theme: ThemeDefinition,
        config: DashboardWidgetConfig,
        dim_key: str,
        *,
        is_secondary: bool,
    ) -> set[str]:
        mode, exprs = self._metric_exprs(env, config)
        col = self._resolve_column(theme, dim_key, env.derived_tables)
        if col is None:
            return set()
        stmt = select(col, *exprs).select_from(env.from_clause).where(*env.base_where).group_by(col).limit(20_000)
        rows = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
        totals: dict[str, Decimal] = {}
        for row in rows:
            ck = self._normalize_category_key(theme.key, dim_key, row[0])
            if ck == EMPTY_BUCKET_KEY:
                continue
            v = self._eval_metric_tuple(mode, row[1:]) or Decimal(0)
            totals[ck] = totals.get(ck, Decimal(0)) + v
        limit = MAX_SECONDARY_SERIES if is_secondary else MAX_CATEGORY_BUCKETS
        ordered = sorted(totals.keys(), key=lambda k: (-totals[k], k))
        return set(ordered[:limit])

    def _category_bucket_clause(
        self,
        theme: ThemeDefinition,
        dim_key: str,
        bucket_val: str,
        derived_tables: dict[str, Any],
        exclude_top_keys: set[str],
    ) -> ColumnElement[bool] | None:
        col = self._resolve_column(theme, dim_key, derived_tables)
        if col is None:
            return None
        if bucket_val == EMPTY_BUCKET_KEY:
            if dim_key in ("product_id", "amount_band") or (
                theme.key == "customer_activity" and dim_key == "effectiveness_is_valid"
            ):
                return col.is_(None)
            return or_(col.is_(None), col == "")
        if bucket_val == OTHER_BUCKET_KEY:
            coerced_top = [self._coerce_bucket_key(theme.key, dim_key, k) for k in exclude_top_keys]
            if not coerced_top:
                return col.is_not(None)
            return and_(col.is_not(None), col.notin_(coerced_top))
        if theme.key == "contract" and dim_key == "status" and bucket_val == ContractStatus.SIGNED:
            return col.in_([ContractStatus.SIGNED, ContractStatus.EFFECTIVE])
        return col == self._coerce_bucket_key(theme.key, dim_key, bucket_val)

    @staticmethod
    def _coerce_bucket_key(object_key: str, dim_key: str, val: str) -> object:
        if dim_key == "product_id":
            try:
                return int(val)
            except ValueError:
                return val
        return _coerce_value(object_key, dim_key, val)

    @staticmethod
    def _bucket_key_to_date_range(bkey: str, grain: DashboardTimeGrain) -> tuple[date, date] | None:
        try:
            if grain == "month" and len(bkey) == 7 and "-" in bkey:
                y, m = int(bkey[:4]), int(bkey[5:7])
                start = date(y, m, 1)
                end = date(y + 1, 1, 1) - timedelta(days=1) if m == 12 else date(y, m + 1, 1) - timedelta(days=1)
                return start, end
            if grain == "week" and "-W" in bkey:
                y_s, w_s = bkey.split("-W", 1)
                start = date.fromisocalendar(int(y_s), int(w_s), 1)
                return start, start + timedelta(days=6)
            if grain == "quarter" and "-Q" in bkey:
                y_s, q_s = bkey.split("-Q", 1)
                y, q = int(y_s), int(q_s)
                start_m = (q - 1) * 3 + 1
                start = date(y, start_m, 1)
                end = date(y + 1, 1, 1) - timedelta(days=1) if q == 4 else date(y, start_m + 3, 1) - timedelta(days=1)
                return start, end
            if grain == "year" and len(bkey) == 4:
                y = int(bkey)
                return date(y, 1, 1), date(y, 12, 31)
        except ValueError:
            return None
        return None

    def _build_drilldown_summary(
        self,
        *,
        conn: Connection,
        env: _QueryEnv,
        where_clauses: Sequence[ColumnElement[bool]],
        theme: ThemeDefinition,
        total: int,
    ) -> list[DashboardDrilldownKpiCell]:
        amount_col_map: dict[str, tuple[str, Any]] = {
            "opportunity": ("预计总额", Opportunity.total_amount),
            "contract": ("合同总额", Contract.total_amount),
            "payment_plan": ("计划总额", PaymentPlan.planned_amount),
            "payment": ("实收总额", PaymentRecord.actual_amount),
            "invoice": ("开票总额", InvoiceApplication.invoice_amount),
        }
        cells: list[DashboardDrilldownKpiCell] = [
            DashboardDrilldownKpiCell(
                key="count",
                label=f"命中{theme.label}",
                value=f"{total:,} 条",
                tone="default",
            )
        ]

        if theme.key in amount_col_map:
            amt_label, amt_col = amount_col_map[theme.key]
            stmt = (
                select(
                    func.coalesce(func.sum(amt_col), 0),
                    func.avg(amt_col),
                    func.max(amt_col),
                )
                .select_from(env.from_clause)
                .where(*where_clauses)
            )
            row = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)[0]
            sum_d = Decimal(str(row[0] or 0))
            avg_d = Decimal(str(row[1])) if row[1] is not None else None
            max_d = Decimal(str(row[2])) if row[2] is not None else None
            cells.extend(
                [
                    DashboardDrilldownKpiCell(
                        key="sum", label=amt_label, value=format_dashboard_value(sum_d, "money"), tone="brand"
                    ),
                    DashboardDrilldownKpiCell(
                        key="avg", label="均值", value=format_dashboard_value(avg_d, "money"), tone="default"
                    ),
                    DashboardDrilldownKpiCell(
                        key="max", label="单笔最高", value=format_dashboard_value(max_d, "money"), tone="success"
                    ),
                ]
            )
        elif theme.key == "customer_activity":
            stmt = (
                select(
                    func.count(CustomerActivity.id),
                    func.count(func.distinct(CustomerActivity.customer_id)),
                    func.count(func.distinct(CustomerActivity.owner_id)),
                )
                .select_from(env.from_clause)
                .where(*where_clauses)
            )
            row = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)[0]
            total_cnt = int(row[0] or 0)
            cust_cnt = int(row[1] or 0)
            owner_cnt = int(row[2] or 0)
            cells.extend(
                [
                    DashboardDrilldownKpiCell(key="count", label="跟进总数", value=f"{total_cnt:,} 条", tone="brand"),
                    DashboardDrilldownKpiCell(
                        key="customers", label="覆盖客户", value=f"{cust_cnt:,} 家", tone="default"
                    ),
                    DashboardDrilldownKpiCell(
                        key="owners", label="参与成员", value=f"{owner_cnt:,} 人", tone="default"
                    ),
                ]
            )
        elif theme.key == "lead":
            stmt = (
                select(
                    func.sum(case((Lead.status == LeadStatus.CONVERTED, 1), else_=0)),
                    func.sum(case((Lead.status == LeadStatus.FOLLOWING, 1), else_=0)),
                    func.count(func.distinct(Lead.owner_id)),
                )
                .select_from(env.from_clause)
                .where(*where_clauses)
            )
            row = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)[0]
            cells.extend(
                [
                    DashboardDrilldownKpiCell(
                        key="converted", label="已转化", value=f"{int(row[0] or 0):,} 条", tone="success"
                    ),
                    DashboardDrilldownKpiCell(
                        key="following", label="跟进中", value=f"{int(row[1] or 0):,} 条", tone="warning"
                    ),
                    DashboardDrilldownKpiCell(
                        key="owners", label="涉及成员", value=f"{int(row[2] or 0):,} 人", tone="default"
                    ),
                ]
            )
        elif theme.key == "customer":
            stmt = (
                select(
                    func.sum(case((Customer.status == 1, 1), else_=0)),
                    func.sum(case((Customer.status == 0, 1), else_=0)),
                    func.count(func.distinct(Customer.industry)),
                )
                .select_from(env.from_clause)
                .where(*where_clauses)
            )
            row = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)[0]
            cells.extend(
                [
                    DashboardDrilldownKpiCell(
                        key="won", label="已赢单", value=f"{int(row[0] or 0):,} 家", tone="success"
                    ),
                    DashboardDrilldownKpiCell(
                        key="following", label="跟进中", value=f"{int(row[1] or 0):,} 家", tone="brand"
                    ),
                    DashboardDrilldownKpiCell(
                        key="industries", label="覆盖行业", value=f"{int(row[2] or 0):,} 个", tone="default"
                    ),
                ]
            )
        else:
            # business_journey
            stmt = (
                select(
                    func.sum(case((CustomerDealJourney.status.in_(("ACTIVE", "WON")), 1), else_=0)),
                    func.sum(case((CustomerDealJourney.status == "COMPLETED", 1), else_=0)),
                    func.count(func.distinct(CustomerDealJourney.customer_id)),
                )
                .select_from(env.from_clause)
                .where(*where_clauses)
            )
            row = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)[0]
            cells.extend(
                [
                    DashboardDrilldownKpiCell(
                        key="active", label="进行中", value=f"{int(row[0] or 0):,} 个", tone="brand"
                    ),
                    DashboardDrilldownKpiCell(
                        key="completed", label="已完成", value=f"{int(row[1] or 0):,} 个", tone="success"
                    ),
                    DashboardDrilldownKpiCell(
                        key="customers", label="涉及客户", value=f"{int(row[2] or 0):,} 家", tone="default"
                    ),
                ]
            )
        return cells

    def _fetch_drilldown_rows(
        self,
        *,
        conn: Connection,
        env: _QueryEnv,
        where_clauses: Sequence[ColumnElement[bool]],
        theme: ThemeDefinition,
        skip: int,
        limit: int,
        member_map: dict[str, str],
        product_map: dict[int, tuple[str, str]],
    ) -> tuple[list[DashboardDrilldownColumn], str, list[DashboardDrilldownRow]]:
        from_clause = env.from_clause
        team_id = int(
            next(iter(product_map.keys()), 0)
        )
        del team_id  # already filtered via env.base_where

        # Load customer names lookup safely for display
        def load_customers(cids: set[int]) -> dict[int, tuple[str, str]]:
            if not cids:
                return {}
            c_rows = run_readonly_statement(
                conn,
                select(Customer.id, Customer.public_id, Customer.account_name).where(Customer.id.in_(sorted(cids))),
                budget_ms=DEFAULT_QUERY_BUDGET_MS,
                conn=conn,
            )
            return {int(r[0]): (str(r[1]), str(r[2])) for r in c_rows}

        if theme.key == "opportunity":
            cols = [
                DashboardDrilldownColumn(key="title", label="商机 / 客户", width="minmax(200px, 2fr)"),
                DashboardDrilldownColumn(key="product", label="所属产品", width="minmax(90px, 0.9fr)"),
                DashboardDrilldownColumn(key="amount", label="预计金额", width="minmax(100px, 0.9fr)", align="right"),
                DashboardDrilldownColumn(key="stage", label="当前阶段", width="minmax(96px, 0.9fr)"),
                DashboardDrilldownColumn(key="date", label="预计成交", width="minmax(96px, 0.85fr)"),
                DashboardDrilldownColumn(key="owner", label="负责人", width="minmax(76px, 0.75fr)"),
            ]
            stmt = (
                select(
                    Opportunity.public_id,
                    Opportunity.opportunity_name,
                    Opportunity.customer_id,
                    Opportunity.product_id,
                    Opportunity.total_amount,
                    Opportunity.current_stage_name,
                    Opportunity.status,
                    Opportunity.expected_closing_date,
                    Opportunity.owner_id,
                )
                .select_from(from_clause)
                .where(*where_clauses)
                .order_by(desc(Opportunity.total_amount), desc(Opportunity.id))
                .offset(skip)
                .limit(limit)
            )
            raw = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
            custs = load_customers({int(r[2]) for r in raw if r[2]})
            items = [
                DashboardDrilldownRow(
                    row_id=str(r[0]),
                    entity_type="opportunity",
                    entity_id=str(r[0]),
                    customer_id=custs.get(int(r[2]), ("", ""))[0] if r[2] else None,
                    title=str(r[1]),
                    subtitle=custs.get(int(r[2]), ("", "—"))[1] if r[2] else "—",
                    cells={
                        "product": (
                            product_map.get(int(r[3]), ("", EMPTY_BUCKET_LABEL))[1] if r[3] else EMPTY_BUCKET_LABEL
                        ),
                        "amount": format_dashboard_value(Decimal(str(r[4] or 0)), "money"),
                        "stage": str(r[5] or EMPTY_BUCKET_LABEL),
                        "date": str(r[7]) if r[7] else "—",
                        "owner": member_map.get(str(r[8]), "—"),
                    },
                    status_domain="opportunity",
                    status_value={0: "active", 1: "won", 2: "lost"}.get(int(r[6]), "active"),
                )
                for r in raw
            ]
            return cols, "按预计金额降序", items

        if theme.key == "contract":
            cols = [
                DashboardDrilldownColumn(key="title", label="合同 / 客户", width="minmax(200px, 2fr)"),
                DashboardDrilldownColumn(key="amount", label="合同金额", width="minmax(100px, 0.9fr)", align="right"),
                DashboardDrilldownColumn(key="status", label="状态", width="minmax(84px, 0.8fr)"),
                DashboardDrilldownColumn(key="date", label="签署日期", width="minmax(96px, 0.85fr)"),
                DashboardDrilldownColumn(key="owner", label="负责人", width="minmax(76px, 0.75fr)"),
            ]
            contract_stmt = (
                select(
                    Contract.id,
                    Contract.contract_name,
                    Contract.customer_id,
                    Contract.total_amount,
                    Contract.status,
                    Contract.signing_date,
                    Contract.owner_id,
                )
                .select_from(from_clause)
                .where(*where_clauses)
                .order_by(desc(Contract.total_amount), desc(Contract.id))
                .offset(skip)
                .limit(limit)
            )
            raw = run_readonly_statement(conn, contract_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
            custs = load_customers({int(r[2]) for r in raw if r[2]})
            items = [
                DashboardDrilldownRow(
                    row_id=str(r[0]),
                    entity_type="contract",
                    entity_id=str(r[0]),
                    customer_id=custs.get(int(r[2]), ("", ""))[0] if r[2] else None,
                    title=str(r[1]),
                    subtitle=custs.get(int(r[2]), ("", "—"))[1] if r[2] else "—",
                    cells={
                        "amount": format_dashboard_value(Decimal(str(r[3] or 0)), "money"),
                        "status": ENUM_VALUE_LABELS[("contract", "status")].get(str(r[4]), str(r[4])),
                        "date": str(r[5]) if r[5] else "—",
                        "owner": member_map.get(str(r[6]), "—"),
                    },
                    status_domain="contract",
                    status_value=str(r[4]).lower(),
                )
                for r in raw
            ]
            return cols, "按合同金额降序", items

        if theme.key == "customer":
            cols = [
                DashboardDrilldownColumn(key="title", label="客户名称", width="minmax(200px, 2fr)"),
                DashboardDrilldownColumn(key="industry", label="行业", width="minmax(90px, 0.9fr)"),
                DashboardDrilldownColumn(key="city", label="城市", width="minmax(84px, 0.8fr)"),
                DashboardDrilldownColumn(key="status", label="状态", width="minmax(84px, 0.8fr)"),
                DashboardDrilldownColumn(key="owner", label="负责人", width="minmax(76px, 0.75fr)"),
            ]
            customer_stmt = (
                select(
                    Customer.public_id,
                    Customer.account_name,
                    Customer.industry,
                    Customer.city,
                    Customer.status,
                    Customer.owner_id,
                )
                .select_from(from_clause)
                .where(*where_clauses)
                .order_by(desc(Customer.created_time), desc(Customer.id))
                .offset(skip)
                .limit(limit)
            )
            raw = run_readonly_statement(conn, customer_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
            items = [
                DashboardDrilldownRow(
                    row_id=str(r[0]),
                    entity_type="customer",
                    entity_id=str(r[0]),
                    customer_id=str(r[0]),
                    title=str(r[1]),
                    subtitle=str(r[2] or "—"),
                    cells={
                        "industry": str(r[2] or EMPTY_BUCKET_LABEL),
                        "city": str(r[3] or EMPTY_BUCKET_LABEL),
                        "status": ENUM_VALUE_LABELS[("customer", "status")].get(str(r[4]), str(r[4])),
                        "owner": member_map.get(str(r[5]), "公海") if r[5] else "公海",
                    },
                    status_domain="customer",
                    status_value={0: "following", 1: "won", 2: "lost", 3: "expired"}.get(int(r[4]), "following"),
                )
                for r in raw
            ]
            return cols, "按创建时间降序", items

        if theme.key == "lead":
            cols = [
                DashboardDrilldownColumn(key="title", label="线索名称", width="minmax(200px, 2fr)"),
                DashboardDrilldownColumn(key="source", label="来源", width="minmax(96px, 0.9fr)"),
                DashboardDrilldownColumn(key="city", label="城市", width="minmax(84px, 0.8fr)"),
                DashboardDrilldownColumn(key="status", label="状态", width="minmax(84px, 0.8fr)"),
                DashboardDrilldownColumn(key="owner", label="负责人", width="minmax(76px, 0.75fr)"),
            ]
            lead_stmt = (
                select(
                    Lead.public_id,
                    Lead.lead_name,
                    Lead.contact_name,
                    Lead.source,
                    Lead.city,
                    Lead.status,
                    Lead.owner_id,
                )
                .select_from(from_clause)
                .where(*where_clauses)
                .order_by(desc(Lead.created_time), desc(Lead.id))
                .offset(skip)
                .limit(limit)
            )
            raw = run_readonly_statement(conn, lead_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
            items = []
            for r in raw:
                st_name = getattr(r[5], "name", str(r[5]))
                items.append(
                    DashboardDrilldownRow(
                        row_id=str(r[0]),
                        entity_type="lead",
                        entity_id=str(r[0]),
                        title=str(r[1]),
                        subtitle=str(r[2] or "—"),
                        cells={
                            "source": str(r[3] or EMPTY_BUCKET_LABEL),
                            "city": str(r[4] or EMPTY_BUCKET_LABEL),
                            "status": ENUM_VALUE_LABELS[("lead", "status")].get(st_name, st_name),
                            "owner": member_map.get(str(r[6]), "公海") if r[6] else "公海",
                        },
                        status_domain="lead",
                        status_value=st_name.lower(),
                    )
                )
            return cols, "按创建时间降序", items

        if theme.key == "payment_plan":
            cols = [
                DashboardDrilldownColumn(key="title", label="回款计划", width="minmax(180px, 1.8fr)"),
                DashboardDrilldownColumn(key="amount", label="计划金额", width="minmax(100px, 0.9fr)", align="right"),
                DashboardDrilldownColumn(key="status", label="状态", width="minmax(84px, 0.8fr)"),
                DashboardDrilldownColumn(key="date", label="计划日期", width="minmax(96px, 0.85fr)"),
            ]
            plan_stmt = (
                select(
                    PaymentPlan.id,
                    PaymentPlan.plan_number,
                    PaymentPlan.stage_name,
                    PaymentPlan.planned_amount,
                    PaymentPlan.status,
                    PaymentPlan.due_date,
                )
                .select_from(from_clause)
                .where(*where_clauses)
                .order_by(desc(PaymentPlan.due_date), desc(PaymentPlan.id))
                .offset(skip)
                .limit(limit)
            )
            raw = run_readonly_statement(conn, plan_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
            items = [
                DashboardDrilldownRow(
                    row_id=str(r[0]),
                    entity_type="payment_plan",
                    entity_id=str(r[0]),
                    title=str(r[1]),
                    subtitle=str(r[2] or "—"),
                    cells={
                        "amount": format_dashboard_value(Decimal(str(r[3] or 0)), "money"),
                        "status": ENUM_VALUE_LABELS[("payment_plan", "status")].get(str(r[4]), str(r[4])),
                        "date": str(r[5]) if r[5] else "—",
                    },
                    status_domain="paymentPlan",
                    status_value=str(r[4]).lower(),
                )
                for r in raw
            ]
            return cols, "按计划日期降序", items

        if theme.key == "payment":
            cols = [
                DashboardDrilldownColumn(key="title", label="回款记录", width="minmax(180px, 1.8fr)"),
                DashboardDrilldownColumn(key="amount", label="回款金额", width="minmax(100px, 0.9fr)", align="right"),
                DashboardDrilldownColumn(key="status", label="状态", width="minmax(84px, 0.8fr)"),
                DashboardDrilldownColumn(key="date", label="回款日期", width="minmax(96px, 0.85fr)"),
                DashboardDrilldownColumn(key="owner", label="登记人", width="minmax(76px, 0.75fr)"),
            ]
            pay_stmt = (
                select(
                    PaymentRecord.id,
                    PaymentRecord.record_number,
                    PaymentRecord.actual_payer_name,
                    PaymentRecord.actual_amount,
                    PaymentRecord.confirmation_status,
                    PaymentRecord.payment_date,
                    PaymentRecord.creator_id,
                )
                .select_from(from_clause)
                .where(*where_clauses)
                .order_by(desc(PaymentRecord.payment_date), desc(PaymentRecord.id))
                .offset(skip)
                .limit(limit)
            )
            raw = run_readonly_statement(conn, pay_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
            items = [
                DashboardDrilldownRow(
                    row_id=str(r[0]),
                    entity_type="payment",
                    entity_id=str(r[0]),
                    title=str(r[1]),
                    subtitle=str(r[2] or "—"),
                    cells={
                        "amount": format_dashboard_value(Decimal(str(r[3] or 0)), "money"),
                        "status": ENUM_VALUE_LABELS[("payment", "confirmation_status")].get(str(r[4]), str(r[4])),
                        "date": str(r[5]) if r[5] else "—",
                        "owner": member_map.get(str(r[6]), "—"),
                    },
                    status_domain="paymentRecord",
                    status_value=str(r[4]).lower(),
                )
                for r in raw
            ]
            return cols, "按回款日期降序", items

        if theme.key == "invoice":
            cols = [
                DashboardDrilldownColumn(key="title", label="发票申请 / 抬头", width="minmax(200px, 2fr)"),
                DashboardDrilldownColumn(key="amount", label="开票金额", width="minmax(100px, 0.9fr)", align="right"),
                DashboardDrilldownColumn(key="type", label="发票类型", width="minmax(104px, 0.9fr)"),
                DashboardDrilldownColumn(key="status", label="状态", width="minmax(84px, 0.8fr)"),
                DashboardDrilldownColumn(key="owner", label="申请人", width="minmax(76px, 0.75fr)"),
            ]
            inv_stmt = (
                select(
                    InvoiceApplication.id,
                    InvoiceApplication.application_number,
                    InvoiceApplication.invoice_title_text,
                    InvoiceApplication.invoice_amount,
                    InvoiceApplication.invoice_type,
                    InvoiceApplication.status,
                    InvoiceApplication.applicant_id,
                )
                .select_from(from_clause)
                .where(*where_clauses)
                .order_by(desc(InvoiceApplication.created_time), desc(InvoiceApplication.id))
                .offset(skip)
                .limit(limit)
            )
            raw = run_readonly_statement(conn, inv_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
            items = [
                DashboardDrilldownRow(
                    row_id=str(r[0]),
                    entity_type="invoice",
                    entity_id=str(r[0]),
                    title=str(r[1]),
                    subtitle=str(r[2] or "—"),
                    cells={
                        "amount": format_dashboard_value(Decimal(str(r[3] or 0)), "money"),
                        "type": ENUM_VALUE_LABELS[("invoice", "invoice_type")].get(str(r[4]), str(r[4])),
                        "status": ENUM_VALUE_LABELS[("invoice", "status")].get(str(r[5]), str(r[5])),
                        "owner": member_map.get(str(r[6]), "—"),
                    },
                    status_domain="invoiceApplication",
                    status_value=str(r[5]),
                )
                for r in raw
            ]
            return cols, "按申请时间降序", items

        if theme.key == "business_journey":
            cols = [
                DashboardDrilldownColumn(key="title", label="业务旅程 / 客户", width="minmax(200px, 2fr)"),
                DashboardDrilldownColumn(key="status", label="状态", width="minmax(84px, 0.8fr)"),
                DashboardDrilldownColumn(key="date", label="最近动态", width="minmax(104px, 0.9fr)"),
            ]
            journey_stmt = (
                select(
                    CustomerDealJourney.public_id,
                    CustomerDealJourney.name,
                    CustomerDealJourney.customer_id,
                    CustomerDealJourney.status,
                    CustomerDealJourney.last_event_at,
                )
                .select_from(from_clause)
                .where(*where_clauses)
                .order_by(desc(CustomerDealJourney.last_event_at), desc(CustomerDealJourney.id))
                .offset(skip)
                .limit(limit)
            )
            raw = run_readonly_statement(conn, journey_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
            custs = load_customers({int(r[2]) for r in raw if r[2]})
            items = [
                DashboardDrilldownRow(
                    row_id=str(r[0]),
                    entity_type="business_journey",
                    entity_id=str(r[0]),
                    customer_id=custs.get(int(r[2]), ("", ""))[0] if r[2] else None,
                    title=str(r[1]),
                    subtitle=custs.get(int(r[2]), ("", "—"))[1] if r[2] else "—",
                    cells={
                        "status": ENUM_VALUE_LABELS[("business_journey", "status")].get(str(r[3]), str(r[3])),
                        "date": str(r[4])[:10] if r[4] else "—",
                    },
                    status_domain="generic",
                    status_value=str(r[3]),
                )
                for r in raw
            ]
            return cols, "按最近动态降序", items

        # customer_activity
        cols = [
            DashboardDrilldownColumn(key="title", label="活动内容 / 客户", width="minmax(200px, 2fr)"),
            DashboardDrilldownColumn(key="kind", label="活动类型", width="minmax(92px, 0.85fr)"),
            DashboardDrilldownColumn(key="date", label="发生时间", width="minmax(104px, 0.9fr)"),
            DashboardDrilldownColumn(key="owner", label="负责人", width="minmax(76px, 0.75fr)"),
        ]
        act_stmt = (
            select(
                CustomerActivity.id,
                CustomerActivity.title,
                CustomerActivity.brief_summary,
                CustomerActivity.customer_id,
                CustomerActivity.activity_kind,
                CustomerActivity.occurred_at,
                CustomerActivity.owner_id,
            )
            .select_from(from_clause)
            .where(*where_clauses)
            .order_by(desc(CustomerActivity.occurred_at), desc(CustomerActivity.id))
            .offset(skip)
            .limit(limit)
        )
        raw = run_readonly_statement(conn, act_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
        custs = load_customers({int(r[3]) for r in raw if r[3]})
        items = [
            DashboardDrilldownRow(
                row_id=str(r[0]),
                entity_type="customer_activity",
                entity_id=str(r[0]),
                customer_id=custs.get(int(r[3]), ("", ""))[0] if r[3] else None,
                title=str(r[1] or r[2] or "客户活动"),
                subtitle=custs.get(int(r[3]), ("", "—"))[1] if r[3] else "—",
                cells={
                    "kind": ENUM_VALUE_LABELS[("customer_activity", "activity_kind")].get(str(r[4]), str(r[4])),
                    "date": str(r[5])[:10] if r[5] else "—",
                    "owner": member_map.get(str(r[6]), "—"),
                },
            )
            for r in raw
        ]
        return cols, "按发生时间降序", items

    # ------------------------------------------------------------------ Helpers

    @staticmethod
    def _normalize_category_key(object_key: str, dim_key: str, raw: object) -> str:
        if raw is None:
            return EMPTY_BUCKET_KEY
        if isinstance(raw, bool):
            return "true" if raw else "false"
        raw_val = getattr(raw, "value", raw) if hasattr(raw, "name") and hasattr(raw, "value") else raw
        text = str(raw_val).strip()
        if not text:
            return EMPTY_BUCKET_KEY
        if object_key == "contract" and dim_key == "status" and text == ContractStatus.EFFECTIVE:
            return ContractStatus.SIGNED
        return text

    @staticmethod
    def _category_label(
        object_key: str,
        dim_key: str,
        key: str,
        member_map: dict[str, str],
        product_map: dict[int, tuple[str, str]],
    ) -> str:
        if key == EMPTY_BUCKET_KEY:
            return EMPTY_BUCKET_LABEL
        if key == OTHER_BUCKET_KEY:
            return OTHER_BUCKET_LABEL
        if dim_key in ("owner_id", "creator_id", "applicant_id"):
            return member_map.get(key, f"成员 {key}")
        if dim_key == "product_id":
            try:
                pid = int(key)
                if pid in product_map:
                    return product_map[pid][1]
            except ValueError:
                pass
            return key
        if dim_key == "amount_band":
            for sk, sl in AMOUNT_BAND_SEGMENTS:
                if sk == key:
                    return sl
        labels = ENUM_VALUE_LABELS.get((object_key, dim_key))
        if labels and key in labels:
            return labels[key]
        return key

    @staticmethod
    def _dim_label(theme: ThemeDefinition, dim_key: str) -> str:
        if dim_key == "product_id":
            return "所属产品"
        dim = theme.dimension(dim_key)
        if dim is not None:
            return dim.label
        fld = theme.field(dim_key)
        return fld.label if fld is not None else dim_key

    @staticmethod
    def _resolve_team_products(conn: Connection, team_id: int) -> dict[int, tuple[str, str]]:
        stmt = select(Product.id, Product.public_id, Product.name).where(Product.team_id == team_id)
        rows = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
        return {int(r[0]): (str(r[1]), str(r[2])) for r in rows}

    @staticmethod
    def _resolve_team_members(conn: Connection, team_id: int) -> dict[str, str]:
        stmt = (
            select(User.id, User.name)
            .select_from(UserTeam.__table__.join(User.__table__, UserTeam.user_id == User.id))
            .where(UserTeam.team_id == team_id)
        )
        rows = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
        return {str(r[0]): str(r[1] or r[0]) for r in rows}

    @staticmethod
    def _resolve_product_ids(
        raw_ids: Sequence[str], product_map: dict[int, tuple[str, str]]
    ) -> list[int]:
        by_pub = {pub: pid for pid, (pub, _) in product_map.items()}
        resolved: list[int] = []
        for raw in raw_ids:
            text = str(raw).strip()
            if not text:
                continue
            if text in by_pub:
                resolved.append(by_pub[text])
            else:
                try:
                    pid = int(text)
                    if pid in product_map:
                        resolved.append(pid)
                except ValueError:
                    continue
        return resolved

    @staticmethod
    def _compute_fingerprint(total_records: int, value: Decimal | None) -> str:
        payload = json.dumps({"n": total_records, "v": str(value) if value is not None else None}, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


dashboard_query_engine = DashboardQueryEngine()
