"""Stage analytics engine for Data Dashboards (CRM-314).

Implements:
1. Stage track metadata (unified canonical stages + per-team procurement methods, Q1=A).
2. ``ever_entered`` stage history filter predicate (works across all 5 modes & drilldowns).
3. ``conversion_funnel`` (forward-transitive reachability for positive terminals,
   non-fabricating reachability for negative terminals; single source of truth for
   ``funnel``, ``bar``, and ``kpi`` morphologies).
4. ``stage_duration`` (avg/max/min dwell days, Q2=A ``dwell_only_active`` toggle,
   strict P3 stagnation tones ``<=7d neutral / 8-15d warning / >=16d danger``,
   legacy closed-opportunity capping, descending dwell drilldown matching Figure 4).
5. ``stage_advancement`` (stage-entry bucketing by week/month/quarter, per-bucket
   deduplication against same-period rollback re-entry, ``compare_previous`` on bar/line,
   target reference line, and exact drilldown).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import func, select
from sqlalchemy import inspect as sa_inspect

from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer
from app.models.customer_activity import CustomerActivity
from app.models.dashboard import DashboardStatusTransition
from app.models.deal_journey import (
    CustomerDealJourney,
    CustomerDealJourneyEvent,
    DealJourneyEventType,
    DealJourneyStatus,
)
from app.models.invoice import InvoiceApplication
from app.models.lead import Lead, LeadStatus
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentPlan
from app.models.procurement import (
    OpportunityStageSnapshot,
    ProcurementMethod,
    ProcurementStageTemplate,
)
from app.schemas.dashboard import (
    DashboardAnalysisMode,
    DashboardDrilldownColumn,
    DashboardDrilldownKpiCell,
    DashboardDrilldownRequest,
    DashboardDrilldownResponse,
    DashboardDrilldownRow,
    DashboardFunnelStep,
    DashboardGlobalFilters,
    DashboardHeaderBadge,
    DashboardKpiSummary,
    DashboardObjectKey,
    DashboardQueryResponse,
    DashboardSeries,
    DashboardSeriesPoint,
    DashboardStageMeta,
    DashboardStageTrackMeta,
    DashboardSummaryTableColumn,
    DashboardSummaryTableRow,
    DashboardTimeGrain,
    DashboardTone,
    DashboardValueFormat,
    DashboardWidgetConfig,
)
from app.services.agent.bi.compiler import _iter_time_buckets, bucket_key
from app.services.agent.bi.executor import DEFAULT_QUERY_BUDGET_MS, run_readonly_statement
from app.services.agent.bi.formatting import format_point_display
from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.dashboard.snapshot_service import SNAPSHOT_SUPPORTED_OBJECTS
from app.services.deal_journey_stage import BOARD_STAGE_LABELS
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.engine import Connection
    from sqlalchemy.orm import Session

    from app.services.dashboard.query_engine import DashboardQueryEngine, _QueryEnv

STAGE_CAPABLE_OBJECTS: frozenset[DashboardObjectKey] = frozenset(
    {"opportunity", "business_journey", "lead", "contract", "payment_plan", "invoice"}
)

STAGNATION_WARNING_DAYS = 8.0
STAGNATION_DANGER_DAYS = 16.0

_BOARD_LABEL_TO_KEY: dict[str, str] = {
    **{label: key for key, label in BOARD_STAGE_LABELS.items()},
    "已赢单": "won",
}

_OPP_BOARD_TRACK = DashboardStageTrackMeta(
    key="board_stage",
    label="统一商机阶段",
    stages=[
        DashboardStageMeta(key="early_communication", label="初期交流"),
        DashboardStageMeta(key="active_progress", label="持续推进"),
        DashboardStageMeta(key="closing_soon", label="即将签约"),
    ],
    terminals=[
        DashboardStageMeta(key="won", label="已赢单", is_terminal=True, terminal_polarity="positive"),
        DashboardStageMeta(key="lost", label="已输单", is_terminal=True, terminal_polarity="negative"),
    ],
    default_stage_keys=["early_communication", "active_progress", "closing_soon"],
    default_terminal_key="won",
)

_JOURNEY_BOARD_TRACK = DashboardStageTrackMeta(
    key="board_stage",
    label="业务旅程全周期阶段",
    stages=[
        DashboardStageMeta(key="early_communication", label="初期交流"),
        DashboardStageMeta(key="active_progress", label="持续推进"),
        DashboardStageMeta(key="closing_soon", label="即将签约"),
        DashboardStageMeta(key="contract_processing", label="签约中"),
        DashboardStageMeta(key="payment_processing", label="回款中"),
        DashboardStageMeta(key="invoice_processing", label="开票中"),
    ],
    terminals=[
        DashboardStageMeta(key="completed", label="已完成", is_terminal=True, terminal_polarity="positive"),
        DashboardStageMeta(key="lost", label="已输单", is_terminal=True, terminal_polarity="negative"),
    ],
    default_stage_keys=[
        "early_communication",
        "active_progress",
        "closing_soon",
        "contract_processing",
        "payment_processing",
        "invoice_processing",
    ],
    default_terminal_key="completed",
)

_STATIC_STATUS_TRACKS: dict[DashboardObjectKey, DashboardStageTrackMeta] = {
    "lead": DashboardStageTrackMeta(
        key="status",
        label="线索状态",
        stages=[
            DashboardStageMeta(key="NEW", label="新建"),
            DashboardStageMeta(key="FOLLOWING", label="跟进中"),
        ],
        terminals=[
            DashboardStageMeta(key="CONVERTED", label="已转化", is_terminal=True, terminal_polarity="positive"),
            DashboardStageMeta(key="INVALID", label="无效", is_terminal=True, terminal_polarity="negative"),
        ],
        default_stage_keys=["NEW", "FOLLOWING"],
        default_terminal_key="CONVERTED",
    ),
    "contract": DashboardStageTrackMeta(
        key="status",
        label="合同状态",
        stages=[
            DashboardStageMeta(key="DRAFT", label="草稿"),
            DashboardStageMeta(key="PENDING_REVIEW", label="审批中"),
        ],
        terminals=[
            DashboardStageMeta(key="SIGNED", label="已签署", is_terminal=True, terminal_polarity="positive"),
            DashboardStageMeta(key="REVOKED", label="已撤销", is_terminal=True, terminal_polarity="negative"),
        ],
        default_stage_keys=["DRAFT", "PENDING_REVIEW"],
        default_terminal_key="SIGNED",
    ),
    "payment_plan": DashboardStageTrackMeta(
        key="status",
        label="回款计划状态",
        stages=[
            DashboardStageMeta(key="PENDING", label="待登记"),
            DashboardStageMeta(key="PARTIAL", label="部分回款"),
            DashboardStageMeta(key="OVERDUE", label="已逾期"),
        ],
        terminals=[
            DashboardStageMeta(key="COMPLETED", label="已登记", is_terminal=True, terminal_polarity="positive"),
            DashboardStageMeta(key="INVALIDATED", label="已作废", is_terminal=True, terminal_polarity="negative"),
        ],
        default_stage_keys=["PENDING", "PARTIAL"],
        default_terminal_key="COMPLETED",
    ),
    "invoice": DashboardStageTrackMeta(
        key="status",
        label="发票状态",
        stages=[
            DashboardStageMeta(key="DRAFT", label="草稿"),
            DashboardStageMeta(key="PENDING_REVIEW", label="待审批"),
            DashboardStageMeta(key="APPROVED", label="已批准"),
        ],
        terminals=[
            DashboardStageMeta(key="ISSUED", label="已开票", is_terminal=True, terminal_polarity="positive"),
            DashboardStageMeta(key="REJECTED", label="已驳回", is_terminal=True, terminal_polarity="negative"),
        ],
        default_stage_keys=["DRAFT", "PENDING_REVIEW", "APPROVED"],
        default_terminal_key="ISSUED",
    ),
}


@dataclass(frozen=True)
class StageVisit:
    record_id: int
    stage_key: str
    entered_at: datetime
    exited_at: datetime
    is_open: bool


@dataclass(frozen=True)
class StageEntry:
    record_id: int
    stage_key: str
    occurred_at: datetime


@dataclass
class RecordStageHistory:
    record_id: int
    visited_stages: set[str]
    visits: list[StageVisit]
    entries: list[StageEntry]
    current_stage_key: str | None


def supported_analysis_modes_for_object(object_key: DashboardObjectKey) -> list[DashboardAnalysisMode]:
    modes: list[DashboardAnalysisMode] = ["current_distribution"]
    if object_key in STAGE_CAPABLE_OBJECTS:
        modes.extend(["conversion_funnel", "stage_duration", "stage_advancement"])
    if object_key in SNAPSHOT_SUPPORTED_OBJECTS:
        modes.append("historical_snapshot")
    return modes


def stagnation_tone(days: float) -> DashboardTone:
    """Strict P3 / AC #3 stagnation scale: <=7d neutral, 8-15d warning, >=16d danger."""
    if days >= STAGNATION_DANGER_DAYS:
        return "danger"
    if days >= STAGNATION_WARNING_DAYS:
        return "warning"
    return "neutral"


def _win_prob_to_board_stage(win_probability: int | None) -> str:
    if win_probability is None or win_probability < 50:
        return "early_communication"
    if win_probability < 80:
        return "active_progress"
    if win_probability >= 100:
        return "won"
    return "closing_soon"


def build_stage_tracks_for_object(
    db: Session,
    team_id: int,
    object_key: DashboardObjectKey,
) -> list[DashboardStageTrackMeta]:
    if object_key == "opportunity":
        tracks: list[DashboardStageTrackMeta] = [_OPP_BOARD_TRACK.model_copy(deep=True)]
        bind = db.get_bind()
        insp = sa_inspect(bind)
        if insp.has_table(ProcurementMethod.__tablename__) and insp.has_table(ProcurementStageTemplate.__tablename__):
            methods = (
                db.query(ProcurementMethod)
                .filter(ProcurementMethod.team_id == team_id, ProcurementMethod.is_active == 1)
                .order_by(ProcurementMethod.sort_order.asc(), ProcurementMethod.id.asc())
                .all()
            )
            for method in methods:
                tpls = (
                    db.query(ProcurementStageTemplate)
                    .filter(
                        ProcurementStageTemplate.team_id == team_id,
                        ProcurementStageTemplate.procurement_method_id == method.id,
                    )
                    .order_by(ProcurementStageTemplate.sort_order.asc(), ProcurementStageTemplate.id.asc())
                    .all()
                )
                stage_items = [
                    DashboardStageMeta(key=f"tpl:{tpl.id}", label=str(tpl.stage_name))
                    for tpl in tpls
                    if int(tpl.win_probability or 0) < 100
                ]
                if not stage_items:
                    continue
                tracks.append(
                    DashboardStageTrackMeta(
                        key=f"procurement_stage:{method.id}",
                        label=f"采购方式 · {method.name}",
                        stages=stage_items,
                        terminals=[
                            DashboardStageMeta(
                                key="won", label="已赢单", is_terminal=True, terminal_polarity="positive"
                            ),
                            DashboardStageMeta(
                                key="lost", label="已输单", is_terminal=True, terminal_polarity="negative"
                            ),
                        ],
                        default_stage_keys=[s.key for s in stage_items],
                        default_terminal_key="won",
                    )
                )
        return tracks

    if object_key == "business_journey":
        return [_JOURNEY_BOARD_TRACK.model_copy(deep=True)]

    static = _STATIC_STATUS_TRACKS.get(object_key)
    return [static.model_copy(deep=True)] if static is not None else []


def _resolve_track(
    db: Session,
    team_id: int,
    object_key: DashboardObjectKey,
    stage_field: str | None,
) -> DashboardStageTrackMeta | None:
    tracks = build_stage_tracks_for_object(db, team_id, object_key)
    if not tracks:
        return None
    if stage_field:
        for t in tracks:
            if t.key == stage_field:
                return t
    return tracks[0]


def _normalize_stage_token(token: str) -> str:
    txt = str(token).strip()
    if txt in _BOARD_LABEL_TO_KEY:
        return _BOARD_LABEL_TO_KEY[txt]
    return txt


# ------------------------------------------------------------------ ever_entered Filter Predicate


def resolve_ever_entered_record_ids(
    conn: Connection,
    *,
    team_id: int,
    object_key: DashboardObjectKey,
    field: str,
    raw_value: object,
) -> set[int]:
    """Return record primary keys that ever entered any stage/status in ``raw_value``."""
    raw_items = raw_value if isinstance(raw_value, list) else ([] if raw_value is None else [raw_value])
    tokens = [str(item).strip() for item in raw_items if item is not None and str(item).strip()]
    if not tokens:
        return set()

    norm_tokens = {_normalize_stage_token(t) for t in tokens}
    raw_set = set(tokens)
    matched: set[int] = set()

    if object_key == "opportunity":
        insp = sa_inspect(conn)
        if insp.has_table(OpportunityStageSnapshot.__tablename__):
            snap_stmt = select(
                OpportunityStageSnapshot.opportunity_id,
                OpportunityStageSnapshot.procurement_stage_template_id,
                OpportunityStageSnapshot.stage_name,
                OpportunityStageSnapshot.win_probability,
            ).where(OpportunityStageSnapshot.team_id == team_id)
            for oid, tpl_id, sname, wp in run_readonly_statement(
                conn, snap_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn
            ):
                board_k = _win_prob_to_board_stage(int(wp) if wp is not None else None)
                tpl_k = f"tpl:{tpl_id}" if tpl_id is not None else ""
                if (
                    board_k in norm_tokens
                    or tpl_k in raw_set
                    or (sname and str(sname).strip() in raw_set)
                    or (sname and _normalize_stage_token(str(sname)) in norm_tokens)
                ):
                    matched.add(int(oid))

        opp_stmt = select(
            Opportunity.id,
            Opportunity.status,
            Opportunity.current_stage_name,
            Opportunity.current_win_probability,
            Opportunity.win_probability,
        ).where(Opportunity.team_id == team_id)
        for oid, st, sname, cwp, wp in run_readonly_statement(
            conn, opp_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn
        ):
            eff_wp = int(cwp) if cwp is not None else (int(wp) if wp is not None else None)
            board_k = _win_prob_to_board_stage(eff_wp)
            if (
                (int(st) == OpportunityStatus.WON.value and "won" in norm_tokens)
                or (int(st) == OpportunityStatus.LOST.value and "lost" in norm_tokens)
                or board_k in norm_tokens
                or (sname and str(sname).strip() in raw_set)
            ):
                matched.add(int(oid))
        return matched

    if object_key == "business_journey":
        # Reuse opportunity stage history for opportunity stages
        opp_stage_tokens = norm_tokens & {"early_communication", "active_progress", "closing_soon", "won", "lost"}
        if opp_stage_tokens or any(t.startswith("tpl:") for t in raw_set):
            opp_ids = resolve_ever_entered_record_ids(
                conn, team_id=team_id, object_key="opportunity", field=field, raw_value=tokens
            )
            if opp_ids:
                j_rows = run_readonly_statement(
                    conn,
                    select(CustomerDealJourney.id).where(
                        CustomerDealJourney.team_id == team_id,
                        CustomerDealJourney.primary_opportunity_id.in_(sorted(opp_ids)),
                    ),
                    budget_ms=DEFAULT_QUERY_BUDGET_MS,
                    conn=conn,
                )
                matched.update(int(r[0]) for r in j_rows)

        if "contract_processing" in norm_tokens:
            c_rows = run_readonly_statement(
                conn,
                select(Contract.deal_journey_id).where(
                    Contract.team_id == team_id,
                    Contract.deleted_at.is_(None),
                    Contract.deal_journey_id.is_not(None),
                ),
                budget_ms=DEFAULT_QUERY_BUDGET_MS,
                conn=conn,
            )
            matched.update(int(r[0]) for r in c_rows if r[0] is not None)
        if "payment_processing" in norm_tokens:
            p_rows = run_readonly_statement(
                conn,
                select(Contract.deal_journey_id)
                .select_from(
                    PaymentPlan.__table__.join(Contract.__table__, PaymentPlan.contract_id == Contract.id)
                )
                .where(
                    PaymentPlan.team_id == team_id,
                    Contract.team_id == team_id,
                    Contract.deleted_at.is_(None),
                    Contract.deal_journey_id.is_not(None),
                ),
                budget_ms=DEFAULT_QUERY_BUDGET_MS,
                conn=conn,
            )
            matched.update(int(r[0]) for r in p_rows if r[0] is not None)
        if "invoice_processing" in norm_tokens:
            i_rows = run_readonly_statement(
                conn,
                select(InvoiceApplication.deal_journey_id).where(
                    InvoiceApplication.team_id == team_id,
                    InvoiceApplication.deal_journey_id.is_not(None),
                ),
                budget_ms=DEFAULT_QUERY_BUDGET_MS,
                conn=conn,
            )
            matched.update(int(r[0]) for r in i_rows if r[0] is not None)
        if "completed" in norm_tokens or "lost" in norm_tokens:
            statuses: list[str] = []
            if "completed" in norm_tokens:
                statuses.append(DealJourneyStatus.COMPLETED)
            if "lost" in norm_tokens:
                statuses.append(DealJourneyStatus.LOST)
            j_rows = run_readonly_statement(
                conn,
                select(CustomerDealJourney.id).where(
                    CustomerDealJourney.team_id == team_id,
                    CustomerDealJourney.status.in_(statuses),
                ),
                budget_ms=DEFAULT_QUERY_BUDGET_MS,
                conn=conn,
            )
            matched.update(int(r[0]) for r in j_rows)
        return matched

    # Non-opportunity stateful objects via crm_dashboard_status_transitions + current status
    norm_upper = {t.upper() for t in tokens}
    if object_key == "contract" and ContractStatus.SIGNED in norm_upper:
        norm_upper.add(ContractStatus.EFFECTIVE)

    if sa_inspect(conn).has_table(DashboardStatusTransition.__tablename__):
        tr_rows = run_readonly_statement(
            conn,
            select(DashboardStatusTransition.record_id, DashboardStatusTransition.to_value).where(
                DashboardStatusTransition.team_id == team_id,
                DashboardStatusTransition.object_key == object_key,
            ),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        )
        for rid, to_val in tr_rows:
            if str(to_val).upper() in norm_upper:
                matched.add(int(rid))

    if object_key == "lead":
        for lid, st in run_readonly_statement(
            conn,
            select(Lead.id, Lead.status).where(Lead.team_id == team_id),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        ):
            st_name = st.name if isinstance(st, LeadStatus) else str(st)
            if st_name.upper() in norm_upper or str(getattr(st, "value", st)) in raw_set:
                matched.add(int(lid))
    elif object_key == "contract":
        for cid, st in run_readonly_statement(
            conn,
            select(Contract.id, Contract.status).where(Contract.team_id == team_id, Contract.deleted_at.is_(None)),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        ):
            if str(st).upper() in norm_upper:
                matched.add(int(cid))
    elif object_key == "payment_plan":
        for pid, st in run_readonly_statement(
            conn,
            select(PaymentPlan.id, PaymentPlan.status).where(PaymentPlan.team_id == team_id),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        ):
            if str(st).upper() in norm_upper:
                matched.add(int(pid))
    elif object_key == "invoice":
        for iid, st in run_readonly_statement(
            conn,
            select(InvoiceApplication.id, InvoiceApplication.status).where(InvoiceApplication.team_id == team_id),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        ):
            if str(st).upper() in norm_upper:
                matched.add(int(iid))

    return matched


# ------------------------------------------------------------------ Stage History Reconstruction


def _load_candidate_record_ids(
    conn: Connection,
    env: _QueryEnv,
    *,
    procurement_method_id: int | None = None,
) -> list[int]:
    where = list(env.base_where)
    if procurement_method_id is not None and env.theme.key == "opportunity":
        where.append(Opportunity.procurement_method_id == procurement_method_id)
    stmt = select(env.theme.model.id).select_from(env.from_clause).where(*where).limit(20_000)
    rows = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
    return sorted({int(r[0]) for r in rows})


def _load_opportunity_histories(
    conn: Connection,
    *,
    team_id: int,
    record_ids: Sequence[int],
    track: DashboardStageTrackMeta,
    now_dt: datetime,
) -> dict[int, RecordStageHistory]:
    if not record_ids:
        return {}
    ids = sorted(set(record_ids))
    use_procurement = track.key.startswith("procurement_stage:")
    tpl_label_to_key = {s.label: s.key for s in track.stages}
    valid_tpl_keys = {s.key for s in track.stages}

    opp_rows = run_readonly_statement(
        conn,
        select(
            Opportunity.id,
            Opportunity.status,
            Opportunity.win_probability,
            Opportunity.current_win_probability,
            Opportunity.current_stage_name,
            Opportunity.current_stage_entered_at,
            Opportunity.actual_closing_date,
            Opportunity.created_time,
            Opportunity.last_modified_time,
        ).where(Opportunity.team_id == team_id, Opportunity.id.in_(ids)),
        budget_ms=DEFAULT_QUERY_BUDGET_MS,
        conn=conn,
    )

    insp = sa_inspect(conn)
    snaps_by_opp: dict[int, list[tuple[int | None, str, int, datetime, datetime | None]]] = {}
    if insp.has_table(OpportunityStageSnapshot.__tablename__):
        snap_rows = run_readonly_statement(
            conn,
            select(
                OpportunityStageSnapshot.opportunity_id,
                OpportunityStageSnapshot.procurement_stage_template_id,
                OpportunityStageSnapshot.stage_name,
                OpportunityStageSnapshot.win_probability,
                OpportunityStageSnapshot.entered_at,
                OpportunityStageSnapshot.exited_at,
            )
            .where(
                OpportunityStageSnapshot.team_id == team_id,
                OpportunityStageSnapshot.opportunity_id.in_(ids),
            )
            .order_by(OpportunityStageSnapshot.entered_at.asc(), OpportunityStageSnapshot.id.asc()),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        )
        for oid, tpl_id, sname, wp, entered_at, exited_at in snap_rows:
            snaps_by_opp.setdefault(int(oid), []).append(
                (int(tpl_id) if tpl_id is not None else None, str(sname or ""), int(wp or 0), entered_at, exited_at)
            )

    # Close timestamps from CustomerDealJourneyEvent for legacy won/lost opportunities missing exited_at
    close_event_by_opp: dict[int, datetime] = {}
    if insp.has_table(CustomerDealJourneyEvent.__tablename__) and insp.has_table(CustomerDealJourney.__tablename__):
        ev_rows = run_readonly_statement(
            conn,
            select(CustomerDealJourney.primary_opportunity_id, func.min(CustomerDealJourneyEvent.event_time))
            .select_from(
                CustomerDealJourneyEvent.__table__.join(
                    CustomerDealJourney.__table__,
                    CustomerDealJourneyEvent.deal_journey_id == CustomerDealJourney.id,
                )
            )
            .where(
                CustomerDealJourney.team_id == team_id,
                CustomerDealJourney.primary_opportunity_id.in_(ids),
                CustomerDealJourneyEvent.event_type.in_(
                    [DealJourneyEventType.OPPORTUNITY_WON, DealJourneyEventType.OPPORTUNITY_LOST]
                ),
            )
            .group_by(CustomerDealJourney.primary_opportunity_id),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        )
        for oid, ev_time in ev_rows:
            if oid is not None and ev_time is not None:
                close_event_by_opp[int(oid)] = ev_time

    histories: dict[int, RecordStageHistory] = {}
    for oid, st, wp, cwp, sname, stage_entered_at, closing_date, created_at, modified_at in opp_rows:
        rec_id = int(oid)
        status_int = int(st)
        is_closed = status_int in (OpportunityStatus.WON.value, OpportunityStatus.LOST.value)
        fallback_close_dt: datetime | None = None
        if is_closed:
            if closing_date is not None:
                fallback_close_dt = min(now_dt, datetime.combine(closing_date, time(23, 59, 59)))
            elif rec_id in close_event_by_opp:
                fallback_close_dt = close_event_by_opp[rec_id]
            else:
                fallback_close_dt = modified_at or created_at or now_dt

        visited: set[str] = set()
        visits: list[StageVisit] = []
        entries: list[StageEntry] = []
        last_stage: str | None = None

        raw_snaps = snaps_by_opp.get(rec_id, [])
        for tpl_id, snap_name, snap_wp, entered_at, exited_at in raw_snaps:
            if entered_at is None:
                continue
            if use_procurement:
                tpl_key = f"tpl:{tpl_id}" if tpl_id is not None else ""
                sk = tpl_key if tpl_key in valid_tpl_keys else tpl_label_to_key.get(snap_name)
                if sk is None:
                    if snap_wp >= 100:
                        visited.add("won")
                        entries.append(StageEntry(record_id=rec_id, stage_key="won", occurred_at=entered_at))
                    continue
            else:
                sk = _win_prob_to_board_stage(snap_wp)

            visited.add(sk)
            entries.append(StageEntry(record_id=rec_id, stage_key=sk, occurred_at=entered_at))
            last_stage = sk

            if sk != "won":
                if exited_at is not None:
                    eff_exit = max(entered_at, exited_at)
                    is_open = False
                elif is_closed and fallback_close_dt is not None:
                    eff_exit = max(entered_at, fallback_close_dt)
                    is_open = False
                else:
                    eff_exit = max(entered_at, now_dt)
                    is_open = True
                visits.append(
                    StageVisit(
                        record_id=rec_id,
                        stage_key=sk,
                        entered_at=entered_at,
                        exited_at=eff_exit,
                        is_open=is_open,
                    )
                )

        if not raw_snaps:
            eff_wp = int(cwp) if cwp is not None else (int(wp) if wp is not None else 0)
            if use_procurement:
                sk_opt = tpl_label_to_key.get(str(sname or ""))
            else:
                sk_opt = _win_prob_to_board_stage(eff_wp) if status_int == OpportunityStatus.FOLLOWING.value else None
            if sk_opt is not None and sk_opt != "won":
                ent = stage_entered_at or created_at or now_dt
                visited.add(sk_opt)
                entries.append(StageEntry(record_id=rec_id, stage_key=sk_opt, occurred_at=ent))
                eff_exit = max(ent, fallback_close_dt) if (is_closed and fallback_close_dt) else max(ent, now_dt)
                visits.append(
                    StageVisit(
                        record_id=rec_id,
                        stage_key=sk_opt,
                        entered_at=ent,
                        exited_at=eff_exit,
                        is_open=not is_closed,
                    )
                )
                last_stage = sk_opt

        if status_int == OpportunityStatus.WON.value:
            visited.add("won")
            win_dt = (
                datetime.combine(closing_date, time(12, 0, 0))
                if closing_date is not None
                else (close_event_by_opp.get(rec_id) or modified_at or created_at or now_dt)
            )
            entries.append(StageEntry(record_id=rec_id, stage_key="won", occurred_at=win_dt))
            last_stage = "won"
        elif status_int == OpportunityStatus.LOST.value:
            visited.add("lost")
            lost_dt = close_event_by_opp.get(rec_id) or modified_at or created_at or now_dt
            entries.append(StageEntry(record_id=rec_id, stage_key="lost", occurred_at=lost_dt))
            last_stage = "lost"

        histories[rec_id] = RecordStageHistory(
            record_id=rec_id,
            visited_stages=visited,
            visits=visits,
            entries=entries,
            current_stage_key=last_stage,
        )
    return histories


def _load_journey_histories(
    conn: Connection,
    *,
    team_id: int,
    record_ids: Sequence[int],
    now_dt: datetime,
) -> dict[int, RecordStageHistory]:
    if not record_ids:
        return {}
    ids = sorted(set(record_ids))
    j_rows = run_readonly_statement(
        conn,
        select(
            CustomerDealJourney.id,
            CustomerDealJourney.status,
            CustomerDealJourney.primary_opportunity_id,
            CustomerDealJourney.created_time,
            CustomerDealJourney.last_event_at,
        ).where(CustomerDealJourney.team_id == team_id, CustomerDealJourney.id.in_(ids)),
        budget_ms=DEFAULT_QUERY_BUDGET_MS,
        conn=conn,
    )
    opp_ids = [int(r[2]) for r in j_rows if r[2] is not None]
    opp_histories = (
        _load_opportunity_histories(
            conn, team_id=team_id, record_ids=opp_ids, track=_OPP_BOARD_TRACK, now_dt=now_dt
        )
        if opp_ids
        else {}
    )

    # First contract, payment plan, and invoice creation timestamps per journey
    contract_first: dict[int, datetime] = {}
    for jid, dt in run_readonly_statement(
        conn,
        select(Contract.deal_journey_id, func.min(Contract.created_time))
        .where(
            Contract.team_id == team_id,
            Contract.deleted_at.is_(None),
            Contract.deal_journey_id.in_(ids),
        )
        .group_by(Contract.deal_journey_id),
        budget_ms=DEFAULT_QUERY_BUDGET_MS,
        conn=conn,
    ):
        if jid is not None and dt is not None:
            contract_first[int(jid)] = dt

    plan_first: dict[int, datetime] = {}
    for jid, dt in run_readonly_statement(
        conn,
        select(Contract.deal_journey_id, func.min(PaymentPlan.created_time))
        .select_from(PaymentPlan.__table__.join(Contract.__table__, PaymentPlan.contract_id == Contract.id))
        .where(
            PaymentPlan.team_id == team_id,
            Contract.team_id == team_id,
            Contract.deleted_at.is_(None),
            Contract.deal_journey_id.in_(ids),
        )
        .group_by(Contract.deal_journey_id),
        budget_ms=DEFAULT_QUERY_BUDGET_MS,
        conn=conn,
    ):
        if jid is not None and dt is not None:
            plan_first[int(jid)] = dt

    invoice_first: dict[int, datetime] = {}
    for jid, dt in run_readonly_statement(
        conn,
        select(InvoiceApplication.deal_journey_id, func.min(InvoiceApplication.created_time))
        .where(
            InvoiceApplication.team_id == team_id,
            InvoiceApplication.deal_journey_id.in_(ids),
        )
        .group_by(InvoiceApplication.deal_journey_id),
        budget_ms=DEFAULT_QUERY_BUDGET_MS,
        conn=conn,
    ):
        if jid is not None and dt is not None:
            invoice_first[int(jid)] = dt

    histories: dict[int, RecordStageHistory] = {}
    for jid_raw, status, opp_id, created_at, last_event_at in j_rows:
        jid = int(jid_raw)
        visited: set[str] = set()
        visits: list[StageVisit] = []
        entries: list[StageEntry] = []

        if opp_id is not None and int(opp_id) in opp_histories:
            oh = opp_histories[int(opp_id)]
            for v in oh.visits:
                visited.add(v.stage_key)
                visits.append(
                    StageVisit(
                        record_id=jid,
                        stage_key=v.stage_key,
                        entered_at=v.entered_at,
                        exited_at=v.exited_at,
                        is_open=(
                            v.is_open
                            and jid not in contract_first
                            and status not in (DealJourneyStatus.COMPLETED, DealJourneyStatus.LOST)
                        ),
                    )
                )
            for e in oh.entries:
                if e.stage_key not in ("won", "lost"):
                    visited.add(e.stage_key)
                    entries.append(StageEntry(record_id=jid, stage_key=e.stage_key, occurred_at=e.occurred_at))

        milestones: list[tuple[str, datetime]] = []
        if jid in contract_first:
            milestones.append(("contract_processing", contract_first[jid]))
        if jid in plan_first:
            milestones.append(("payment_processing", plan_first[jid]))
        if jid in invoice_first:
            milestones.append(("invoice_processing", invoice_first[jid]))
        milestones.sort(key=lambda item: item[1])

        terminal_dt = last_event_at or created_at or now_dt
        is_closed = status in (DealJourneyStatus.COMPLETED, DealJourneyStatus.LOST)
        for idx, (st_key, start_dt) in enumerate(milestones):
            visited.add(st_key)
            entries.append(StageEntry(record_id=jid, stage_key=st_key, occurred_at=start_dt))
            if idx + 1 < len(milestones):
                end_dt = max(start_dt, milestones[idx + 1][1])
                is_open = False
            elif is_closed:
                end_dt = max(start_dt, terminal_dt)
                is_open = False
            else:
                end_dt = max(start_dt, now_dt)
                is_open = True
            visits.append(
                StageVisit(
                    record_id=jid,
                    stage_key=st_key,
                    entered_at=start_dt,
                    exited_at=end_dt,
                    is_open=is_open,
                )
            )

        if status == DealJourneyStatus.COMPLETED:
            visited.add("completed")
            entries.append(StageEntry(record_id=jid, stage_key="completed", occurred_at=terminal_dt))
        elif status == DealJourneyStatus.LOST:
            visited.add("lost")
            entries.append(StageEntry(record_id=jid, stage_key="lost", occurred_at=terminal_dt))

        current_sk = (
            "completed"
            if status == DealJourneyStatus.COMPLETED
            else (
                "lost"
                if status == DealJourneyStatus.LOST
                else (milestones[-1][0] if milestones else (visits[-1].stage_key if visits else "early_communication"))
            )
        )
        histories[jid] = RecordStageHistory(
            record_id=jid,
            visited_stages=visited,
            visits=visits,
            entries=entries,
            current_stage_key=current_sk,
        )
    return histories


def _load_status_transition_histories(
    conn: Connection,
    *,
    team_id: int,
    object_key: DashboardObjectKey,
    record_ids: Sequence[int],
    now_dt: datetime,
) -> dict[int, RecordStageHistory]:
    if not record_ids:
        return {}
    ids = sorted(set(record_ids))
    track = _STATIC_STATUS_TRACKS[object_key]
    terminal_keys = {t.key for t in track.terminals}

    def norm_status(raw: object) -> str:
        if isinstance(raw, LeadStatus):
            return raw.name
        txt = str(raw or "").upper()
        if object_key == "contract" and txt == ContractStatus.EFFECTIVE:
            return ContractStatus.SIGNED
        return txt

    # Load logged transitions
    trans_by_rec: dict[int, list[tuple[str, datetime]]] = {}
    if sa_inspect(conn).has_table(DashboardStatusTransition.__tablename__):
        tr_rows = run_readonly_statement(
            conn,
            select(
                DashboardStatusTransition.record_id,
                DashboardStatusTransition.to_value,
                DashboardStatusTransition.occurred_at,
            )
            .where(
                DashboardStatusTransition.team_id == team_id,
                DashboardStatusTransition.object_key == object_key,
                DashboardStatusTransition.record_id.in_(ids),
            )
            .order_by(DashboardStatusTransition.occurred_at.asc(), DashboardStatusTransition.id.asc()),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        )
        for rid, to_val, occ_at in tr_rows:
            if occ_at is not None:
                trans_by_rec.setdefault(int(rid), []).append((norm_status(to_val), occ_at))

    # Load live current status & created/terminal timestamps for fallback (never fabricating intermediate states)
    entity_info: dict[int, tuple[str, datetime, datetime | None]] = {}
    if object_key == "lead":
        for rid, st, ct, ut in run_readonly_statement(
            conn,
            select(Lead.id, Lead.status, Lead.created_time, Lead.last_modified_time).where(
                Lead.team_id == team_id, Lead.id.in_(ids)
            ),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        ):
            entity_info[int(rid)] = (norm_status(st), ct or now_dt, ut)
    elif object_key == "contract":
        for rid, st, ct, sign_d, ut in run_readonly_statement(
            conn,
            select(
                Contract.id,
                Contract.status,
                Contract.created_time,
                Contract.signing_date,
                Contract.last_modified_time,
            ).where(
                Contract.team_id == team_id, Contract.deleted_at.is_(None), Contract.id.in_(ids)
            ),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        ):
            term_dt = datetime.combine(sign_d, time(12, 0, 0)) if sign_d is not None else ut
            entity_info[int(rid)] = (norm_status(st), ct or now_dt, term_dt)
    elif object_key == "payment_plan":
        for rid, st, ct, ut in run_readonly_statement(
            conn,
            select(
                PaymentPlan.id, PaymentPlan.status, PaymentPlan.created_time, PaymentPlan.last_modified_time
            ).where(PaymentPlan.team_id == team_id, PaymentPlan.id.in_(ids)),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        ):
            entity_info[int(rid)] = (norm_status(st), ct or now_dt, ut)
    elif object_key == "invoice":
        for rid, st, ct, issued_tm, ut in run_readonly_statement(
            conn,
            select(
                InvoiceApplication.id,
                InvoiceApplication.status,
                InvoiceApplication.created_time,
                InvoiceApplication.issued_time,
                InvoiceApplication.last_modified_time,
            ).where(InvoiceApplication.team_id == team_id, InvoiceApplication.id.in_(ids)),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        ):
            entity_info[int(rid)] = (norm_status(st), ct or now_dt, issued_tm or ut)

    histories: dict[int, RecordStageHistory] = {}
    for rid in ids:
        cur_status, created_dt, term_dt = entity_info.get(rid, ("", now_dt, None))
        events = list(trans_by_rec.get(rid, []))
        if not events and cur_status:
            events.append((cur_status, term_dt if (cur_status in terminal_keys and term_dt) else created_dt))
        elif cur_status and (not events or events[-1][0] != cur_status):
            events.append((cur_status, term_dt or now_dt))

        visited: set[str] = set()
        visits: list[StageVisit] = []
        entries: list[StageEntry] = []
        for idx, (st_key, ent_dt) in enumerate(events):
            visited.add(st_key)
            entries.append(StageEntry(record_id=rid, stage_key=st_key, occurred_at=ent_dt))
            if st_key in terminal_keys:
                continue
            if idx + 1 < len(events):
                exit_dt = max(ent_dt, events[idx + 1][1])
                is_open = False
            else:
                exit_dt = max(ent_dt, now_dt)
                is_open = True
            visits.append(
                StageVisit(record_id=rid, stage_key=st_key, entered_at=ent_dt, exited_at=exit_dt, is_open=is_open)
            )
        histories[rid] = RecordStageHistory(
            record_id=rid,
            visited_stages=visited,
            visits=visits,
            entries=entries,
            current_stage_key=cur_status or None,
        )
    return histories


def _load_histories_for_object(
    conn: Connection,
    *,
    team_id: int,
    object_key: DashboardObjectKey,
    record_ids: Sequence[int],
    track: DashboardStageTrackMeta,
    now_dt: datetime,
) -> dict[int, RecordStageHistory]:
    if object_key == "opportunity":
        return _load_opportunity_histories(conn, team_id=team_id, record_ids=record_ids, track=track, now_dt=now_dt)
    if object_key == "business_journey":
        return _load_journey_histories(conn, team_id=team_id, record_ids=record_ids, now_dt=now_dt)
    return _load_status_transition_histories(
        conn, team_id=team_id, object_key=object_key, record_ids=record_ids, now_dt=now_dt
    )


def _load_secondary_dimension_map(
    engine: DashboardQueryEngine,
    conn: Connection,
    *,
    env: _QueryEnv,
    secondary_dim: str,
    record_ids: Sequence[int],
) -> dict[int, str]:
    if not record_ids:
        return {}
    col = engine._resolve_column(env.theme, secondary_dim, env.derived_tables)
    if col is None:
        return {}
    stmt = (
        select(env.theme.model.id, col)
        .select_from(env.from_clause)
        .where(*env.base_where, env.theme.model.id.in_(sorted(set(record_ids))))
    )
    rows = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
    return {int(r[0]): engine._normalize_category_key(env.theme.key, secondary_dim, r[1]) for r in rows}


def _load_metric_values_by_record(
    engine: DashboardQueryEngine,
    conn: Connection,
    *,
    env: _QueryEnv,
    config: DashboardWidgetConfig,
    record_ids: Sequence[int],
) -> dict[int, Decimal | None]:
    if not record_ids or config.metric_op == "count":
        return {int(rid): Decimal(1) for rid in record_ids}
    col = engine._resolve_column(env.theme, config.metric_field or "", env.derived_tables)
    if col is None:
        return {int(rid): Decimal(1) for rid in record_ids}
    stmt = (
        select(env.theme.model.id, col)
        .select_from(env.from_clause)
        .where(*env.base_where, env.theme.model.id.in_(sorted(set(record_ids))))
    )
    rows = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
    return {int(r[0]): (Decimal(str(r[1])) if r[1] is not None else None) for r in rows}


# ------------------------------------------------------------------ 1. Conversion Funnel


def _compute_funnel_steps(
    histories: dict[int, RecordStageHistory],
    *,
    track: DashboardStageTrackMeta,
    stage_keys: list[str],
    terminal_key: str | None,
) -> tuple[list[DashboardFunnelStep], dict[str, set[int]]]:
    stage_meta_map = {s.key: s for s in track.stages}
    term_meta_map = {t.key: t for t in track.terminals}

    ordered_non_term = [k for k in stage_keys if k in stage_meta_map] or list(track.default_stage_keys)
    if terminal_key and terminal_key in term_meta_map:
        eff_terminal: str | None = terminal_key
    elif terminal_key is None and not stage_keys:
        eff_terminal = track.default_terminal_key
    else:
        eff_terminal = None
    term_meta = term_meta_map.get(eff_terminal) if eff_terminal else None
    is_positive_terminal = term_meta is None or term_meta.terminal_polarity != "negative"

    step_record_ids: dict[str, set[int]] = {k: set() for k in ordered_non_term}
    if term_meta is not None:
        step_record_ids[term_meta.key] = set()

    for rec_id, hist in histories.items():
        visited = hist.visited_stages
        reached_term = term_meta is not None and term_meta.key in visited
        # Find highest non-terminal index reached
        highest_idx = -1
        for idx, sk in enumerate(ordered_non_term):
            if sk in visited:
                highest_idx = idx
        if reached_term and is_positive_terminal:
            # Forward-transitive reachability through all prior stages
            highest_idx = len(ordered_non_term) - 1

        if highest_idx >= 0:
            for idx in range(highest_idx + 1):
                step_record_ids[ordered_non_term[idx]].add(rec_id)
        if reached_term and term_meta is not None:
            # For negative terminal (e.g. 已输单), only count in S_0 if visited or reached terminal directly
            if not is_positive_terminal and highest_idx < 0 and ordered_non_term:
                step_record_ids[ordered_non_term[0]].add(rec_id)
            step_record_ids[term_meta.key].add(rec_id)

    all_steps_meta: list[DashboardStageMeta] = [stage_meta_map[k] for k in ordered_non_term]
    if term_meta is not None:
        all_steps_meta.append(term_meta)

    first_count = len(step_record_ids[all_steps_meta[0].key]) if all_steps_meta else 0
    steps: list[DashboardFunnelStep] = []
    prev_count = first_count
    for idx, sm in enumerate(all_steps_meta):
        cnt = len(step_record_ids[sm.key])
        step_rate = (
            100.0
            if (idx == 0 and cnt > 0)
            else (round((cnt / prev_count) * 100.0, 1) if prev_count > 0 else 0.0)
        )
        overall_rate = round((cnt / first_count) * 100.0, 1) if first_count > 0 else 0.0
        dropoff = max(0, prev_count - cnt) if idx > 0 else 0
        steps.append(
            DashboardFunnelStep(
                key=sm.key,
                label=sm.label,
                count=cnt,
                display=f"{cnt:,}",
                step_rate=step_rate,
                overall_rate=overall_rate,
                dropoff_count=dropoff,
                is_terminal=sm.is_terminal,
                terminal_polarity=sm.terminal_polarity,
            )
        )
        prev_count = cnt

    return steps, step_record_ids


def execute_conversion_funnel_query(
    engine: DashboardQueryEngine,
    db: Session,
    conn: Connection,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    config: DashboardWidgetConfig,
    global_filters: DashboardGlobalFilters,
    product_map: dict[int, tuple[str, str]],
    anchor_today: date,
) -> DashboardQueryResponse:
    theme = DATA_SEMANTIC_REGISTRY.get(config.object_key)
    assert theme is not None
    track = _resolve_track(db, team_id, config.object_key, config.stage_field)
    if track is None:
        return DashboardQueryResponse(
            status="empty",
            object_key=config.object_key,
            object_label=theme.label,
            chart_type=config.chart_type,
            analysis_mode="conversion_funnel",
            value_format="ratio" if config.chart_type in ("kpi", "bar") else "number",
            metric_label="转化率",
        )

    proc_method_id = int(track.key.split(":", 1)[1]) if track.key.startswith("procurement_stage:") else None
    now_dt = business_now()
    env = engine._build_env(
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
    record_ids = _load_candidate_record_ids(conn, env, procurement_method_id=proc_method_id)
    histories = _load_histories_for_object(
        conn, team_id=team_id, object_key=config.object_key, record_ids=record_ids, track=track, now_dt=now_dt
    )
    steps, _ = _compute_funnel_steps(
        histories,
        track=track,
        stage_keys=config.stage_keys,
        terminal_key=config.funnel_terminal_stage,
    )

    first_cnt = steps[0].count if steps else 0
    last_step = steps[-1] if steps else None
    overall_ratio = (
        (Decimal(str(last_step.overall_rate)) / Decimal(100)) if (last_step and first_cnt > 0) else Decimal(0)
    )
    has_any_filter = bool(
        config.filters.conditions
        or global_filters.date_preset
        or global_filters.start_date
        or global_filters.end_date
        or global_filters.owner_ids
        or global_filters.product_ids
    )
    status: Literal["ok", "empty", "filtered_empty", "permission_denied", "error"] = (
        "ok" if first_cnt > 0 else ("filtered_empty" if has_any_filter else "empty")
    )

    # Shared summary table across all 3 funnel morphologies
    summary_cols = [
        DashboardSummaryTableColumn(key="bucket", label="阶段", align="left", kind="dimension"),
        DashboardSummaryTableColumn(key="count", label="进入数", align="right", kind="total"),
        DashboardSummaryTableColumn(key="step_rate", label="步进转化率", align="right", kind="series"),
        DashboardSummaryTableColumn(key="overall_rate", label="总转化率", align="right", kind="series"),
        DashboardSummaryTableColumn(key="dropoff", label="流失数", align="right", kind="series"),
    ]
    summary_rows = [
        DashboardSummaryTableRow(
            bucket_key=s.key,
            bucket_label=s.label,
            cells={
                "bucket": s.label,
                "count": f"{s.count:,}",
                "step_rate": f"{s.step_rate:.1f}%",
                "overall_rate": f"{s.overall_rate:.1f}%",
                "dropoff": f"{s.dropoff_count:,}",
            },
            numeric_cells={
                "count": float(s.count),
                "step_rate": s.step_rate,
                "overall_rate": s.overall_rate,
                "dropoff": float(s.dropoff_count),
            },
        )
        for s in steps
    ]

    # Single-value KPI morphology (Figure 1 商机总赢单率 28.2%)
    kpi: DashboardKpiSummary | None = None
    if config.chart_type == "kpi" and last_step is not None:
        prev_ratio: Decimal | None = None
        delta_rate: float | None = None
        delta_display: str | None = None
        delta_positive: bool | None = None
        if config.compare_previous:
            active_time_field = theme.business_date or "created_time"
            resolved_window = engine._resolve_active_window(config, global_filters, active_time_field, anchor_today)
            if resolved_window is not None:
                prev_win = engine._shift_date_window(resolved_window[0], resolved_window[1])
                prev_env = engine._build_env(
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
                prev_ids = _load_candidate_record_ids(conn, prev_env, procurement_method_id=proc_method_id)
                prev_hist = _load_histories_for_object(
                    conn, team_id=team_id, object_key=config.object_key, record_ids=prev_ids, track=track, now_dt=now_dt
                )
                prev_steps, _ = _compute_funnel_steps(
                    prev_hist,
                    track=track,
                    stage_keys=config.stage_keys,
                    terminal_key=config.funnel_terminal_stage,
                )
                if prev_steps and prev_steps[0].count > 0:
                    prev_ratio = Decimal(str(prev_steps[-1].overall_rate)) / Decimal(100)
                    diff = overall_ratio - prev_ratio
                    delta_positive = diff >= 0
                    delta_rate = round(float(diff * 100), 1)
                    delta_display = format_point_display(diff)

        kpi = DashboardKpiSummary(
            value=float(overall_ratio),
            display=f"{last_step.overall_rate:.1f}%",
            previous_value=float(prev_ratio) if prev_ratio is not None else None,
            previous_display=f"{float(prev_ratio * 100):.1f}%" if prev_ratio is not None else None,
            delta_rate=delta_rate,
            delta_display=delta_display,
            delta_positive=delta_positive,
            secondary_left=f"进入 {first_cnt:,} 单",
            secondary_right=f"{last_step.label} {last_step.count:,} / {first_cnt:,}",
        )

    is_rate_bar = config.chart_type == "bar"
    points = [
        DashboardSeriesPoint(
            bucket_key=s.key,
            bucket_label=s.label,
            value=round(s.step_rate / 100.0, 4) if is_rate_bar else float(s.count),
            display=f"{s.step_rate:.1f}%" if is_rate_bar else f"{s.count:,}",
        )
        for s in steps
    ]

    return DashboardQueryResponse(
        status=status,
        object_key=config.object_key,
        object_label=theme.label,
        chart_type=config.chart_type,
        analysis_mode="conversion_funnel",
        value_format="ratio" if config.chart_type in ("kpi", "bar") else "number",
        metric_label="步进转化率" if is_rate_bar else ("总转化率" if config.chart_type == "kpi" else "进入数"),
        primary_dimension_label=track.label,
        kpi=kpi,
        series=[DashboardSeries(key="__single__", label="步进转化率" if is_rate_bar else "阶段漏斗", points=points)],
        bucket_keys=[s.key for s in steps],
        bucket_labels=[s.label for s in steps],
        summary_columns=summary_cols,
        summary_rows=summary_rows,
        scope_label=env.scope_label,
        scope_clipped=env.scope_clipped,
        scope_clip_reason=env.scope_clip_reason,
        funnel_steps=steps,
        total_records=first_cnt,
        fingerprint=engine._compute_fingerprint(first_cnt, overall_ratio),
    )


def execute_conversion_funnel_drilldown(
    engine: DashboardQueryEngine,
    db: Session,
    conn: Connection,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    req: DashboardDrilldownRequest,
    member_map: dict[str, str],
    product_map: dict[int, tuple[str, str]],
    anchor_today: date,
) -> DashboardDrilldownResponse:
    config = req.config
    theme = DATA_SEMANTIC_REGISTRY.get(config.object_key)
    assert theme is not None
    track = _resolve_track(db, team_id, config.object_key, config.stage_field)
    proc_method_id = (
        int(track.key.split(":", 1)[1]) if (track and track.key.startswith("procurement_stage:")) else None
    )
    now_dt = business_now()

    env = engine._build_env(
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
    record_ids = _load_candidate_record_ids(conn, env, procurement_method_id=proc_method_id)
    if track is None:
        matched_ids: set[int] = set()
    else:
        histories = _load_histories_for_object(
            conn, team_id=team_id, object_key=config.object_key, record_ids=record_ids, track=track, now_dt=now_dt
        )
        _, step_id_map = _compute_funnel_steps(
            histories,
            track=track,
            stage_keys=config.stage_keys,
            terminal_key=config.funnel_terminal_stage,
        )
        if req.bucket_key and req.bucket_key in step_id_map:
            matched_ids = step_id_map[req.bucket_key]
        else:
            # KPI click drills into terminal step or initial cohort
            eff_term = config.funnel_terminal_stage or track.default_terminal_key
            matched_ids = step_id_map.get(eff_term or "", set(record_ids))

    id_clause = env.theme.model.id.in_(sorted(matched_ids)) if matched_ids else (env.theme.model.id == -1)
    where_clauses = [*env.base_where, id_clause]
    total = len(matched_ids)
    summary_cells = engine._build_drilldown_summary(
        conn=conn, env=env, where_clauses=where_clauses, theme=theme, total=total
    )
    columns, sort_label, items = engine._fetch_drilldown_rows(
        conn=conn,
        env=env,
        where_clauses=where_clauses,
        theme=theme,
        skip=req.skip,
        limit=req.limit,
        member_map=member_map,
        product_map=product_map,
    )
    step_lbl = req.bucket_label or "漏斗"
    return DashboardDrilldownResponse(
        title=f"{step_lbl} · 漏斗命中{theme.label}",
        badge=f"共 {total:,} 条",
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


# ------------------------------------------------------------------ 2. Stage Duration (Dwell Days)


def _compute_record_stage_dwell(
    histories: dict[int, RecordStageHistory],
    *,
    stage_keys: Sequence[str],
    only_active: bool,
) -> dict[str, dict[int, float]]:
    """Return {stage_key: {record_id: total_dwell_days}} summing rollbacks per record."""
    allowed = set(stage_keys)
    per_stage: dict[str, dict[int, float]] = {k: {} for k in stage_keys}
    for rec_id, hist in histories.items():
        for v in hist.visits:
            if v.stage_key not in allowed:
                continue
            if only_active and not v.is_open:
                continue
            days = max(0.0, (v.exited_at - v.entered_at).total_seconds() / 86400.0)
            stage_map = per_stage[v.stage_key]
            stage_map[rec_id] = stage_map.get(rec_id, 0.0) + days
    return per_stage


def _aggregate_dwell(values: Sequence[float], agg: Literal["avg", "max", "min"]) -> float | None:
    if not values:
        return None
    if agg == "max":
        return round(max(values), 1)
    if agg == "min":
        return round(min(values), 1)
    return round(sum(values) / len(values), 1)


def _format_relative_activity(dt: datetime | None, now_dt: datetime) -> str:
    if dt is None:
        return "—"
    delta_days = max(0, (now_dt.date() - dt.date()).days)
    if delta_days == 0:
        return "今天"
    if delta_days == 1:
        return "昨天"
    return f"{delta_days} 天前"


def execute_stage_duration_query(
    engine: DashboardQueryEngine,
    db: Session,
    conn: Connection,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    config: DashboardWidgetConfig,
    global_filters: DashboardGlobalFilters,
    member_map: dict[str, str],
    product_map: dict[int, tuple[str, str]],
    anchor_today: date,
) -> DashboardQueryResponse:
    from app.services.dashboard.query_engine import MAX_SECONDARY_SERIES, _normalize_target_value

    theme = DATA_SEMANTIC_REGISTRY.get(config.object_key)
    assert theme is not None
    track = _resolve_track(db, team_id, config.object_key, config.stage_field)
    agg_labels = {"avg": "平均停留天数", "max": "最长停留天数", "min": "最短停留天数"}
    metric_label = agg_labels[config.dwell_agg]

    if track is None:
        return DashboardQueryResponse(
            status="empty",
            object_key=config.object_key,
            object_label=theme.label,
            chart_type=config.chart_type,
            analysis_mode="stage_duration",
            value_format="decimal",
            metric_label=metric_label,
        )

    proc_method_id = int(track.key.split(":", 1)[1]) if track.key.startswith("procurement_stage:") else None
    stage_meta_map = {s.key: s for s in track.stages}
    ordered_stages = [k for k in config.stage_keys if k in stage_meta_map] or list(track.default_stage_keys)

    now_dt = business_now()
    env = engine._build_env(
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
    record_ids = _load_candidate_record_ids(conn, env, procurement_method_id=proc_method_id)
    histories = _load_histories_for_object(
        conn, team_id=team_id, object_key=config.object_key, record_ids=record_ids, track=track, now_dt=now_dt
    )
    dwell_by_stage = _compute_record_stage_dwell(
        histories, stage_keys=ordered_stages, only_active=config.dwell_only_active
    )

    sec_dim = config.secondary_dimension
    sec_map = (
        _load_secondary_dimension_map(engine, conn, env=env, secondary_dim=sec_dim, record_ids=record_ids)
        if sec_dim
        else {}
    )
    if sec_dim:
        seen_sec: list[str] = []
        for st_map in dwell_by_stage.values():
            for rid in st_map:
                sk = sec_map.get(rid, "__empty__")
                if sk not in seen_sec:
                    seen_sec.append(sk)
        seen_sec = seen_sec[:MAX_SECONDARY_SERIES]
        series_defs = [
            (sk, engine._category_label(theme.key, sec_dim, sk, member_map, product_map))
            for sk in seen_sec
        ] or [("__single__", metric_label)]
    else:
        series_defs = [("__single__", metric_label)]

    target_dec = _normalize_target_value(config.target_value, "decimal")
    bucket_keys = list(ordered_stages)
    bucket_labels = [stage_meta_map[k].label for k in ordered_stages]

    # Overall stage values determine bottleneck badge & stagnation bucket_tones
    overall_vals: dict[str, float | None] = {}
    bucket_tones: list[DashboardTone] = []
    worst_label: str | None = None
    worst_val: float = -1.0
    total_samples = 0
    for sk in ordered_stages:
        vals = list(dwell_by_stage[sk].values())
        total_samples += len(vals)
        agg_v = _aggregate_dwell(vals, config.dwell_agg)
        overall_vals[sk] = agg_v
        bucket_tones.append(stagnation_tone(agg_v) if agg_v is not None else "neutral")
        if agg_v is not None and agg_v > worst_val:
            worst_val = agg_v
            worst_label = stage_meta_map[sk].label

    out_series: list[DashboardSeries] = []
    for s_key, s_label in series_defs:
        pts: list[DashboardSeriesPoint] = []
        for bk, blabel in zip(bucket_keys, bucket_labels, strict=True):
            st_map = dwell_by_stage[bk]
            if sec_dim and s_key != "__single__":
                vals = [d for rid, d in st_map.items() if sec_map.get(rid, "__empty__") == s_key]
            else:
                vals = list(st_map.values())
            agg_v = _aggregate_dwell(vals, config.dwell_agg)
            t_rate = (
                round((agg_v / float(target_dec)) * 100.0, 1)
                if (target_dec is not None and agg_v is not None and not sec_dim)
                else None
            )
            pts.append(
                DashboardSeriesPoint(
                    bucket_key=bk,
                    bucket_label=blabel,
                    value=agg_v,
                    display=f"{agg_v:.1f} 天" if agg_v is not None else "—",
                    target_rate=t_rate,
                )
            )
        out_series.append(DashboardSeries(key=s_key, label=s_label, points=pts))

    summary_cols: list[DashboardSummaryTableColumn] = [
        DashboardSummaryTableColumn(key="bucket", label="阶段", align="left", kind="dimension"),
    ]
    if sec_dim and series_defs != [("__single__", metric_label)]:
        for s_key, s_label in series_defs:
            summary_cols.append(DashboardSummaryTableColumn(key=s_key, label=s_label, align="right", kind="series"))
    else:
        summary_cols.extend(
            [
                DashboardSummaryTableColumn(key="avg", label="平均停留", align="right", kind="total"),
                DashboardSummaryTableColumn(key="max", label="最长停留", align="right", kind="series"),
                DashboardSummaryTableColumn(key="min", label="最短停留", align="right", kind="series"),
                DashboardSummaryTableColumn(key="samples", label="样本数", align="right", kind="series"),
                DashboardSummaryTableColumn(key="stagnant", label="≥16 天停滞", align="right", kind="series"),
            ]
        )

    summary_rows: list[DashboardSummaryTableRow] = []
    for idx, (bk, blabel) in enumerate(zip(bucket_keys, bucket_labels, strict=True)):
        vals = list(dwell_by_stage[bk].values())
        cells: dict[str, str] = {"bucket": blabel}
        num_cells: dict[str, float | None] = {}
        if sec_dim and series_defs != [("__single__", metric_label)]:
            for s in out_series:
                pt = s.points[idx]
                cells[s.key] = pt.display
                num_cells[s.key] = pt.value
        else:
            avg_v = _aggregate_dwell(vals, "avg")
            max_v = _aggregate_dwell(vals, "max")
            min_v = _aggregate_dwell(vals, "min")
            stag_cnt = sum(1 for d in vals if d >= STAGNATION_DANGER_DAYS)
            cells["avg"] = f"{avg_v:.1f} 天" if avg_v is not None else "—"
            cells["max"] = f"{max_v:.1f} 天" if max_v is not None else "—"
            cells["min"] = f"{min_v:.1f} 天" if min_v is not None else "—"
            cells["samples"] = f"{len(vals):,}"
            cells["stagnant"] = f"{stag_cnt:,}"
            num_cells = {
                "avg": avg_v,
                "max": max_v,
                "min": min_v,
                "samples": float(len(vals)),
                "stagnant": float(stag_cnt),
            }
        summary_rows.append(
            DashboardSummaryTableRow(
                bucket_key=bk,
                bucket_label=blabel,
                cells=cells,
                numeric_cells=num_cells,
            )
        )

    header_badge: DashboardHeaderBadge | None = None
    if worst_label is not None and worst_val >= 0:
        w_tone = stagnation_tone(worst_val)
        header_badge = DashboardHeaderBadge(
            label=f"{worst_label} {worst_val:.1f} 天",
            tone=w_tone,
            dot=(w_tone in ("warning", "danger")),
        )

    has_any_filter = bool(
        config.filters.conditions
        or global_filters.date_preset
        or global_filters.start_date
        or global_filters.end_date
        or global_filters.owner_ids
        or global_filters.product_ids
    )
    status: Literal["ok", "empty", "filtered_empty", "permission_denied", "error"] = (
        "ok" if total_samples > 0 else ("filtered_empty" if has_any_filter else "empty")
    )
    return DashboardQueryResponse(
        status=status,
        object_key=config.object_key,
        object_label=theme.label,
        chart_type=config.chart_type,
        analysis_mode="stage_duration",
        value_format="decimal",
        metric_label=metric_label,
        primary_dimension_label=track.label,
        secondary_dimension_label=engine._dim_label(theme, sec_dim) if sec_dim else None,
        series=out_series,
        bucket_keys=bucket_keys,
        bucket_labels=bucket_labels,
        summary_columns=summary_cols,
        summary_rows=summary_rows,
        target_value=float(target_dec) if target_dec is not None else None,
        target_display=f"{float(target_dec):.1f} 天" if target_dec is not None else None,
        scope_label=env.scope_label,
        scope_clipped=env.scope_clipped,
        scope_clip_reason=env.scope_clip_reason,
        header_badge=header_badge,
        bucket_tones=bucket_tones,
        total_records=len({rid for m in dwell_by_stage.values() for rid in m}),
        fingerprint=engine._compute_fingerprint(total_samples, Decimal(str(max(0.0, worst_val)))),
    )


def execute_stage_duration_drilldown(
    engine: DashboardQueryEngine,
    db: Session,
    conn: Connection,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    req: DashboardDrilldownRequest,
    member_map: dict[str, str],
    product_map: dict[int, tuple[str, str]],
    anchor_today: date,
) -> DashboardDrilldownResponse:
    from app.services.dashboard.query_engine import EMPTY_BUCKET_LABEL, format_dashboard_value

    config = req.config
    theme = DATA_SEMANTIC_REGISTRY.get(config.object_key)
    assert theme is not None
    track = _resolve_track(db, team_id, config.object_key, config.stage_field)
    proc_method_id = (
        int(track.key.split(":", 1)[1]) if (track and track.key.startswith("procurement_stage:")) else None
    )
    now_dt = business_now()

    env = engine._build_env(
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
    record_ids = _load_candidate_record_ids(conn, env, procurement_method_id=proc_method_id)
    if track is None:
        dwell_map: dict[int, float] = {}
        stage_label = req.bucket_label or "阶段"
    else:
        stage_meta_map = {s.key: s for s in track.stages}
        target_stage = (
            req.bucket_key if (req.bucket_key and req.bucket_key in stage_meta_map) else track.default_stage_keys[0]
        )
        stage_label = (
            stage_meta_map[target_stage].label
            if target_stage in stage_meta_map
            else (req.bucket_label or target_stage)
        )
        histories = _load_histories_for_object(
            conn, team_id=team_id, object_key=config.object_key, record_ids=record_ids, track=track, now_dt=now_dt
        )
        dwell_by_stage = _compute_record_stage_dwell(
            histories, stage_keys=[target_stage], only_active=config.dwell_only_active
        )
        dwell_map = dict(dwell_by_stage.get(target_stage, {}))
        if req.series_key and req.series_key != "__single__" and config.secondary_dimension:
            sec_map = _load_secondary_dimension_map(
                engine, conn, env=env, secondary_dim=config.secondary_dimension, record_ids=list(dwell_map.keys())
            )
            dwell_map = {rid: d for rid, d in dwell_map.items() if sec_map.get(rid, "__empty__") == req.series_key}

    # Strictly sort descending by dwell days (Figure 4 & AC #3)
    sorted_pairs = sorted(dwell_map.items(), key=lambda kv: (-kv[1], -kv[0]))
    total = len(sorted_pairs)
    all_days = [d for _, d in sorted_pairs]
    avg_days = round(sum(all_days) / len(all_days), 1) if all_days else 0.0
    stagnant_count = sum(1 for d in all_days if d >= STAGNATION_DANGER_DAYS)
    avg_tone = stagnation_tone(avg_days) if all_days else "neutral"
    kpi_avg_tone: Literal["default", "brand", "success", "warning", "danger"] = (
        "default" if avg_tone == "neutral" else avg_tone
    )

    page_pairs = sorted_pairs[req.skip : req.skip + req.limit]
    page_ids = [rid for rid, _ in page_pairs]
    all_matched_ids = [rid for rid, _ in sorted_pairs]

    def load_customers(cids: set[int]) -> dict[int, tuple[str, str]]:
        if not cids:
            return {}
        c_rows = run_readonly_statement(
            conn,
            select(Customer.id, Customer.public_id, Customer.account_name).where(
                Customer.team_id == team_id, Customer.id.in_(sorted(cids))
            ),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        )
        return {int(r[0]): (str(r[1]), str(r[2])) for r in c_rows}

    def format_dwell_pill(days: float) -> str:
        if days >= 1.0:
            return f"{round(days)} 天"
        return f"{days:.1f} 天"

    unit_suffix = "单" if config.object_key == "opportunity" else "条"
    total_amount_dec = Decimal(0)
    items: list[DashboardDrilldownRow] = []

    if config.object_key == "opportunity":
        if all_matched_ids:
            sum_row = run_readonly_statement(
                conn,
                select(func.coalesce(func.sum(Opportunity.total_amount), 0)).where(
                    Opportunity.team_id == team_id, Opportunity.id.in_(all_matched_ids)
                ),
                budget_ms=DEFAULT_QUERY_BUDGET_MS,
                conn=conn,
            )
            total_amount_dec = Decimal(str(sum_row[0][0] or 0)) if sum_row else Decimal(0)

        columns = [
            DashboardDrilldownColumn(key="title", label="商机 / 客户", width="minmax(200px, 2fr)"),
            DashboardDrilldownColumn(key="product", label="所属产品", width="minmax(86px, 0.85fr)"),
            DashboardDrilldownColumn(key="amount", label="预计金额", width="minmax(96px, 0.85fr)", align="right"),
            DashboardDrilldownColumn(key="dwell_days", label="停留天数", width="minmax(92px, 0.85fr)"),
            DashboardDrilldownColumn(key="recent_activity", label="最近动态", width="minmax(84px, 0.8fr)"),
            DashboardDrilldownColumn(key="owner", label="负责人", width="minmax(72px, 0.7fr)"),
        ]
        opp_by_id: dict[int, Any] = {}
        last_act_by_cust: dict[int, datetime] = {}
        if page_ids:
            o_rows = run_readonly_statement(
                conn,
                select(
                    Opportunity.id,
                    Opportunity.public_id,
                    Opportunity.opportunity_name,
                    Opportunity.customer_id,
                    Opportunity.product_id,
                    Opportunity.total_amount,
                    Opportunity.owner_id,
                    Opportunity.last_modified_time,
                ).where(Opportunity.team_id == team_id, Opportunity.id.in_(page_ids)),
                budget_ms=DEFAULT_QUERY_BUDGET_MS,
                conn=conn,
            )
            opp_by_id = {int(r[0]): r for r in o_rows}
            cust_ids = {int(r[3]) for r in o_rows if r[3] is not None}
            custs = load_customers(cust_ids)
            if cust_ids and sa_inspect(conn).has_table(CustomerActivity.__tablename__):
                act_rows = run_readonly_statement(
                    conn,
                    select(CustomerActivity.customer_id, func.max(CustomerActivity.occurred_at))
                    .where(CustomerActivity.team_id == team_id, CustomerActivity.customer_id.in_(sorted(cust_ids)))
                    .group_by(CustomerActivity.customer_id),
                    budget_ms=DEFAULT_QUERY_BUDGET_MS,
                    conn=conn,
                )
                last_act_by_cust = {int(r[0]): r[1] for r in act_rows if r[1] is not None}
            for rid, days in page_pairs:
                r = opp_by_id.get(rid)
                if r is None:
                    continue
                cid = int(r[3]) if r[3] is not None else None
                cust_pub, cust_name = custs.get(cid, ("", "—")) if cid is not None else ("", "—")
                latest_dt = last_act_by_cust.get(cid) if cid is not None else None
                if latest_dt is None or (r[7] is not None and r[7] > latest_dt):
                    latest_dt = r[7]
                tone = stagnation_tone(days)
                items.append(
                    DashboardDrilldownRow(
                        row_id=str(r[1]),
                        entity_type="opportunity",
                        entity_id=str(r[1]),
                        customer_id=cust_pub or None,
                        title=str(r[2]),
                        subtitle=cust_name,
                        cells={
                            "product": product_map.get(int(r[4]), ("", EMPTY_BUCKET_LABEL))[1]
                            if r[4]
                            else EMPTY_BUCKET_LABEL,
                            "amount": format_dashboard_value(Decimal(str(r[5] or 0)), "money"),
                            "dwell_days": format_dwell_pill(days),
                            "recent_activity": _format_relative_activity(latest_dt, now_dt),
                            "owner": member_map.get(str(r[6]), "—"),
                        },
                        cell_tones={"dwell_days": tone},
                    )
                )
        summary_cells = [
            DashboardDrilldownKpiCell(key="count", label="命中商机", value=f"{total:,} 单", tone="default"),
            DashboardDrilldownKpiCell(
                key="amount", label="预计总额", value=format_dashboard_value(total_amount_dec, "money"), tone="brand"
            ),
            DashboardDrilldownKpiCell(key="avg_dwell", label="平均停留", value=f"{avg_days:.1f} 天", tone=kpi_avg_tone),
            DashboardDrilldownKpiCell(
                key="stagnant",
                label="≥16 天停滞",
                value=f"{stagnant_count:,} 单",
                tone="danger" if stagnant_count > 0 else "default",
            ),
        ]
    else:
        # Generic stage-duration drilldown for business_journey, lead, contract, payment_plan, invoice
        where_page = [*env.base_where, env.theme.model.id.in_(page_ids) if page_ids else (env.theme.model.id == -1)]
        base_cols, _, base_items = engine._fetch_drilldown_rows(
            conn=conn,
            env=env,
            where_clauses=where_page,
            theme=theme,
            skip=0,
            limit=max(1, len(page_ids)),
            member_map=member_map,
            product_map=product_map,
        )
        # Re-order by dwell days descending and inject dwell_days column
        # Map id/public_id -> base_item
        pub_to_rid: dict[str, int] = {}
        if page_ids:
            pub_col = getattr(theme.model, "public_id", theme.model.id)
            for rid_val, pub_val in run_readonly_statement(
                conn,
                select(theme.model.id, pub_col).where(theme.model.team_id == team_id, theme.model.id.in_(page_ids)),
                budget_ms=DEFAULT_QUERY_BUDGET_MS,
                conn=conn,
            ):
                pub_to_rid[str(pub_val)] = int(rid_val)
        item_by_rid: dict[int, DashboardDrilldownRow] = {}
        for it in base_items:
            rid_mapped = pub_to_rid.get(it.entity_id)
            if rid_mapped is not None:
                item_by_rid[rid_mapped] = it
        columns = [
            *base_cols[:2],
            DashboardDrilldownColumn(key="dwell_days", label="停留天数", width="minmax(92px, 0.85fr)"),
            *base_cols[2:],
        ]
        for rid, days in page_pairs:
            base_it = item_by_rid.get(rid)
            if base_it is None:
                continue
            tone = stagnation_tone(days)
            items.append(
                base_it.model_copy(
                    update={
                        "cells": {**base_it.cells, "dwell_days": format_dwell_pill(days)},
                        "cell_tones": {**base_it.cell_tones, "dwell_days": tone},
                    }
                )
            )
        max_days = round(max(all_days), 1) if all_days else 0.0
        summary_cells = [
            DashboardDrilldownKpiCell(
                key="count", label=f"命中{theme.label}", value=f"{total:,} {unit_suffix}", tone="default"
            ),
            DashboardDrilldownKpiCell(key="avg_dwell", label="平均停留", value=f"{avg_days:.1f} 天", tone=kpi_avg_tone),
            DashboardDrilldownKpiCell(key="max_dwell", label="最长停留", value=f"{max_days:.1f} 天", tone="default"),
            DashboardDrilldownKpiCell(
                key="stagnant",
                label="≥16 天停滞",
                value=f"{stagnant_count:,} {unit_suffix}",
                tone="danger" if stagnant_count > 0 else "default",
            ),
        ]

    header_badge = DashboardHeaderBadge(
        label=f"平均 {avg_days:.1f} 天",
        tone=avg_tone,
        dot=(avg_tone in ("warning", "danger")),
    )
    return DashboardDrilldownResponse(
        title=f"{stage_label}停留{theme.label}",
        badge=f"平均 {avg_days:.1f} 天",
        header_badge=header_badge,
        object_key=config.object_key,
        object_label=theme.label,
        total=total,
        skip=req.skip,
        limit=req.limit,
        sort_label="按停留天数降序",
        summary_cells=summary_cells,
        columns=columns,
        items=items,
        scope_clipped=env.scope_clipped,
        scope_clip_reason=env.scope_clip_reason,
    )


# ------------------------------------------------------------------ 3. Stage Advancement


def _default_advancement_window(grain: DashboardTimeGrain, anchor_today: date) -> tuple[date, date]:
    if grain == "week":
        return anchor_today - timedelta(days=83), anchor_today
    if grain == "quarter":
        return anchor_today - timedelta(days=364), anchor_today
    if grain == "year":
        return date(anchor_today.year - 2, 1, 1), anchor_today
    y = anchor_today.year
    m = anchor_today.month - 5
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, 1), anchor_today


def _strip_advancement_time_filters(
    config: DashboardWidgetConfig,
    business_date_field: str,
) -> DashboardWidgetConfig:
    kept = [
        c
        for c in config.filters.conditions
        if not (c.field == business_date_field and c.operator in ("relative_period", "between"))
    ]
    return config.model_copy(update={"filters": config.filters.model_copy(update={"conditions": kept})})


def _collect_advancement_bucket_records(
    histories: dict[int, RecordStageHistory],
    *,
    target_stages: set[str],
    win_start: date,
    win_end: date,
    grain: DashboardTimeGrain,
) -> dict[str, set[int]]:
    """Collect deduplicated record_ids entering ``target_stages`` per time bucket."""
    by_bucket: dict[str, set[int]] = {}
    for rec_id, hist in histories.items():
        for entry in hist.entries:
            if entry.stage_key not in target_stages:
                continue
            d = entry.occurred_at.date()
            if d < win_start or d > win_end:
                continue
            bk, _ = bucket_key(d, grain)
            by_bucket.setdefault(bk, set()).add(rec_id)
    return by_bucket


def _aggregate_record_metrics(
    rec_ids: Sequence[int],
    metric_map: dict[int, Decimal | None],
    metric_op: str,
) -> Decimal | None:
    if metric_op == "count":
        return Decimal(len(rec_ids))
    vals = [metric_map[rid] for rid in rec_ids if metric_map.get(rid) is not None]
    if not vals:
        return Decimal(0) if metric_op in ("sum", "standard") else None
    clean_vals = [v for v in vals if v is not None]
    if metric_op in ("sum", "standard"):
        return sum(clean_vals, Decimal(0))
    if metric_op == "avg":
        return sum(clean_vals, Decimal(0)) / Decimal(len(clean_vals))
    if metric_op == "min":
        return min(clean_vals)
    if metric_op == "max":
        return max(clean_vals)
    return Decimal(len(rec_ids))


def execute_stage_advancement_query(
    engine: DashboardQueryEngine,
    db: Session,
    conn: Connection,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    config: DashboardWidgetConfig,
    global_filters: DashboardGlobalFilters,
    member_map: dict[str, str],
    product_map: dict[int, tuple[str, str]],
    anchor_today: date,
) -> DashboardQueryResponse:
    from app.services.dashboard.query_engine import (
        MAX_SECONDARY_SERIES,
        _normalize_target_value,
        format_dashboard_value,
    )

    theme = DATA_SEMANTIC_REGISTRY.get(config.object_key)
    assert theme is not None
    value_format: DashboardValueFormat = engine._resolve_value_format(theme, config)
    metric_label = engine._resolve_metric_label(theme, config)
    grain: DashboardTimeGrain = config.time_grain or "month"
    track = _resolve_track(db, team_id, config.object_key, config.stage_field)
    if track is None:
        return DashboardQueryResponse(
            status="empty",
            object_key=config.object_key,
            object_label=theme.label,
            chart_type=config.chart_type,
            analysis_mode="stage_advancement",
            value_format=value_format,
            metric_label=metric_label,
            time_grain=grain,
        )

    proc_method_id = int(track.key.split(":", 1)[1]) if track.key.startswith("procurement_stage:") else None
    valid_stage_keys = {s.key for s in track.stages} | {t.key for t in track.terminals}
    target_stages = {k for k in config.stage_keys if k in valid_stage_keys}
    if not target_stages:
        default_t = track.default_terminal_key or (track.stages[-1].key if track.stages else "")
        target_stages = {default_t} if default_t else set()

    business_date_field = theme.business_date or "created_time"
    resolved_win = engine._resolve_active_window(config, global_filters, business_date_field, anchor_today)
    win_start, win_end = resolved_win if resolved_win is not None else _default_advancement_window(grain, anchor_today)
    buckets = _iter_time_buckets(win_start, win_end, grain)

    # Candidate records: RBAC + non-time filters so older records advancing in this period are included!
    no_time_config = _strip_advancement_time_filters(config, business_date_field)
    no_time_global = global_filters.model_copy(update={"date_preset": None, "start_date": None, "end_date": None})
    env = engine._build_env(
        db=db,
        team_id=team_id,
        user_id=user_id,
        permission_codes=permission_codes,
        theme=theme,
        config=no_time_config,
        global_filters=no_time_global,
        product_map=product_map,
        override_time_window=None,
        anchor_today=anchor_today,
    )
    record_ids = _load_candidate_record_ids(conn, env, procurement_method_id=proc_method_id)
    now_dt = business_now()
    histories = _load_histories_for_object(
        conn, team_id=team_id, object_key=config.object_key, record_ids=record_ids, track=track, now_dt=now_dt
    )
    bucket_rec_map = _collect_advancement_bucket_records(
        histories, target_stages=target_stages, win_start=win_start, win_end=win_end, grain=grain
    )

    all_hit_ids = sorted({rid for s in bucket_rec_map.values() for rid in s})
    metric_map = _load_metric_values_by_record(engine, conn, env=env, config=config, record_ids=all_hit_ids)

    sec_dim = config.secondary_dimension
    sec_map = (
        _load_secondary_dimension_map(engine, conn, env=env, secondary_dim=sec_dim, record_ids=all_hit_ids)
        if sec_dim
        else {}
    )
    if sec_dim:
        seen_sec: list[str] = []
        for rid in all_hit_ids:
            sk = sec_map.get(rid, "__empty__")
            if sk not in seen_sec:
                seen_sec.append(sk)
        seen_sec = seen_sec[:MAX_SECONDARY_SERIES]
        series_defs = [
            (sk, engine._category_label(theme.key, sec_dim, sk, member_map, product_map))
            for sk in seen_sec
        ] or [("__single__", metric_label)]
    else:
        series_defs = [("__single__", "本期" if config.compare_previous else metric_label)]

    # Previous period comparison (both bar and line supported!)
    prev_by_index: dict[int, Decimal | None] = {}
    if config.compare_previous and not sec_dim:
        prev_start, prev_end = engine._shift_date_window(win_start, win_end)
        prev_buckets = _iter_time_buckets(prev_start, prev_end, grain)
        if len(prev_buckets) > len(buckets):
            prev_buckets = prev_buckets[-len(buckets) :]
        if prev_buckets:
            first_prng = engine._bucket_key_to_date_range(prev_buckets[0][0], grain)
            last_prng = engine._bucket_key_to_date_range(prev_buckets[-1][0], grain)
            if first_prng is not None:
                prev_start = first_prng[0]
            if last_prng is not None:
                prev_end = last_prng[1]
        prev_rec_map = _collect_advancement_bucket_records(
            histories, target_stages=target_stages, win_start=prev_start, win_end=prev_end, grain=grain
        )
        prev_ids = sorted({rid for s in prev_rec_map.values() for rid in s})
        prev_metric_map = _load_metric_values_by_record(engine, conn, env=env, config=config, record_ids=prev_ids)
        for idx, (pbk, _) in enumerate(prev_buckets):
            rids = sorted(prev_rec_map.get(pbk, set()))
            prev_by_index[idx] = _aggregate_record_metrics(rids, prev_metric_map, config.metric_op)

    target_dec = _normalize_target_value(config.target_value, value_format)
    out_series: list[DashboardSeries] = []
    grand_total = Decimal(0)

    for s_key, s_label in series_defs:
        pts: list[DashboardSeriesPoint] = []
        for idx, (bk, blabel) in enumerate(buckets):
            rids = sorted(bucket_rec_map.get(bk, set()))
            if sec_dim and s_key != "__single__":
                rids = [rid for rid in rids if sec_map.get(rid, "__empty__") == s_key]
            val = _aggregate_record_metrics(rids, metric_map, config.metric_op)
            if val is not None:
                grand_total += val
            prev_v = prev_by_index.get(idx) if not sec_dim else None
            t_rate = (
                round(float((val / target_dec) * Decimal(100)), 1)
                if (target_dec is not None and val is not None and not sec_dim)
                else None
            )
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
        out_series.append(DashboardSeries(key=s_key, label=s_label, points=pts))

    # Summary table
    summary_cols: list[DashboardSummaryTableColumn] = [
        DashboardSummaryTableColumn(key="bucket", label="推进周期", align="left", kind="dimension")
    ]
    if sec_dim and series_defs != [("__single__", metric_label)]:
        for s_key, s_label in series_defs:
            summary_cols.append(DashboardSummaryTableColumn(key=s_key, label=s_label, align="right", kind="series"))
        summary_cols.append(DashboardSummaryTableColumn(key="total", label="合计", align="right", kind="total"))
    else:
        summary_cols.append(
            DashboardSummaryTableColumn(key="__single__", label=metric_label, align="right", kind="total")
        )
        if config.compare_previous:
            summary_cols.append(
                DashboardSummaryTableColumn(key="previous", label="上期", align="right", kind="series")
            )
    if target_dec is not None:
        summary_cols.append(
            DashboardSummaryTableColumn(key="target_rate", label="目标达成", align="right", kind="target_rate")
        )

    summary_rows: list[DashboardSummaryTableRow] = []
    for idx, (bk, blabel) in enumerate(buckets):
        cells: dict[str, str] = {"bucket": blabel}
        num_cells: dict[str, float | None] = {}
        row_total = Decimal(0)
        row_has = False
        for s in out_series:
            pt = s.points[idx]
            cells[s.key] = pt.display
            num_cells[s.key] = pt.value
            if pt.value is not None:
                row_total += Decimal(str(pt.value))
                row_has = True
        if sec_dim and series_defs != [("__single__", metric_label)]:
            cells["total"] = format_dashboard_value(row_total if row_has else None, value_format)
            num_cells["total"] = float(row_total) if row_has else None
        elif config.compare_previous:
            pv = prev_by_index.get(idx)
            cells["previous"] = format_dashboard_value(pv, value_format) if pv is not None else "—"
            num_cells["previous"] = float(pv) if pv is not None else None
        t_rate_row: float | None = None
        t_met: bool | None = None
        if target_dec is not None:
            if row_has:
                t_rate_row = round(float((row_total / target_dec) * Decimal(100)), 1)
                t_met = t_rate_row >= 100.0
                cells["target_rate"] = f"{t_rate_row:.1f}%"
            else:
                cells["target_rate"] = "—"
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

    has_any_filter = bool(
        config.filters.conditions
        or global_filters.date_preset
        or global_filters.start_date
        or global_filters.end_date
        or global_filters.owner_ids
        or global_filters.product_ids
    )
    status: Literal["ok", "empty", "filtered_empty", "permission_denied", "error"] = (
        "ok" if all_hit_ids else ("filtered_empty" if has_any_filter else "empty")
    )
    return DashboardQueryResponse(
        status=status,
        object_key=config.object_key,
        object_label=theme.label,
        chart_type=config.chart_type,
        analysis_mode="stage_advancement",
        value_format=value_format,
        metric_label=metric_label,
        primary_dimension_label="推进周期",
        secondary_dimension_label=engine._dim_label(theme, sec_dim) if sec_dim else None,
        time_grain=grain,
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
        total_records=len(all_hit_ids),
        fingerprint=engine._compute_fingerprint(len(all_hit_ids), grand_total),
    )


def execute_stage_advancement_drilldown(
    engine: DashboardQueryEngine,
    db: Session,
    conn: Connection,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    req: DashboardDrilldownRequest,
    member_map: dict[str, str],
    product_map: dict[int, tuple[str, str]],
    anchor_today: date,
) -> DashboardDrilldownResponse:
    config = req.config
    theme = DATA_SEMANTIC_REGISTRY.get(config.object_key)
    assert theme is not None
    grain: DashboardTimeGrain = config.time_grain or "month"
    track = _resolve_track(db, team_id, config.object_key, config.stage_field)
    proc_method_id = (
        int(track.key.split(":", 1)[1]) if (track and track.key.startswith("procurement_stage:")) else None
    )

    business_date_field = theme.business_date or "created_time"
    resolved_win = engine._resolve_active_window(config, req.global_filters, business_date_field, anchor_today)
    win_start, win_end = resolved_win if resolved_win is not None else _default_advancement_window(grain, anchor_today)
    if req.bucket_key:
        b_rng = engine._bucket_key_to_date_range(req.bucket_key, grain)
        if b_rng is not None:
            win_start, win_end = b_rng

    no_time_config = _strip_advancement_time_filters(config, business_date_field)
    no_time_global = req.global_filters.model_copy(update={"date_preset": None, "start_date": None, "end_date": None})
    env = engine._build_env(
        db=db,
        team_id=team_id,
        user_id=user_id,
        permission_codes=permission_codes,
        theme=theme,
        config=no_time_config,
        global_filters=no_time_global,
        product_map=product_map,
        override_time_window=None,
        anchor_today=anchor_today,
    )
    record_ids = _load_candidate_record_ids(conn, env, procurement_method_id=proc_method_id)
    if track is None:
        matched_ids: set[int] = set()
    else:
        valid_stage_keys = {s.key for s in track.stages} | {t.key for t in track.terminals}
        target_stages = {k for k in config.stage_keys if k in valid_stage_keys}
        if not target_stages:
            default_t = track.default_terminal_key or (track.stages[-1].key if track.stages else "")
            target_stages = {default_t} if default_t else set()
        histories = _load_histories_for_object(
            conn,
            team_id=team_id,
            object_key=config.object_key,
            record_ids=record_ids,
            track=track,
            now_dt=business_now(),
        )
        bucket_rec_map = _collect_advancement_bucket_records(
            histories, target_stages=target_stages, win_start=win_start, win_end=win_end, grain=grain
        )
        if req.bucket_key:
            matched_ids = set(bucket_rec_map.get(req.bucket_key, set()))
        else:
            matched_ids = {rid for s in bucket_rec_map.values() for rid in s}
        if req.series_key and req.series_key != "__single__" and config.secondary_dimension:
            sec_map = _load_secondary_dimension_map(
                engine, conn, env=env, secondary_dim=config.secondary_dimension, record_ids=sorted(matched_ids)
            )
            matched_ids = {rid for rid in matched_ids if sec_map.get(rid, "__empty__") == req.series_key}

    id_clause = env.theme.model.id.in_(sorted(matched_ids)) if matched_ids else (env.theme.model.id == -1)
    where_clauses = [*env.base_where, id_clause]
    total = len(matched_ids)
    summary_cells = engine._build_drilldown_summary(
        conn=conn, env=env, where_clauses=where_clauses, theme=theme, total=total
    )
    columns, sort_label, items = engine._fetch_drilldown_rows(
        conn=conn,
        env=env,
        where_clauses=where_clauses,
        theme=theme,
        skip=req.skip,
        limit=req.limit,
        member_map=member_map,
        product_map=product_map,
    )
    lbl = req.bucket_label or "周期"
    return DashboardDrilldownResponse(
        title=f"{lbl} · 阶段推进{theme.label}",
        badge=f"共 {total:,} 条",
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
