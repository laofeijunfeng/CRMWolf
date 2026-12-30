# ruff: noqa: RUF001, ANN401 -- Chinese user-facing copy; follow_up and customer handles are dynamically typed.
"""Deterministic customer-activity draft pipeline shared by 3.5 Draft-as-Tool and button continuations.

Responsibilities (zero multi-turn NL state machines):
1. Classify activity channel & locate customer mention in parallel.
2. Resolve customer candidates with strict RBAC isolation.
3. Run deterministic structuring (with segmented chunking for long transcripts) and QualityGate scoring.
4. Enforce temporal evidence projection & blocking ambiguity gates.
5. Attach follow-up CRM context & opportunity ranking/selection.
6. Freeze & sign the confirmation card via `confirmation.py` (never commits to CRM).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from time import monotonic
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from app.models.assistant import AssistantTask, AssistantWaitingType
from app.services.assistant.action_evidence import SourceSegment, append_source
from app.services.assistant.activity_channel import (
    CANONICAL_KINDS,
    apply_channel_resolution,
    resolve_channel,
    selected_kind,
)
from app.services.assistant.activity_edit import activity_edit_time
from app.services.assistant.confirmation import (
    build_activity_confirmation,
    persist_activity_confirmation,
)
from app.services.assistant.contracts import DraftField, TaskAuthority, TaskDraft, TaskWaiting
from app.services.assistant.customer_resolution import resolve_customer_candidates_for_assistant
from app.services.assistant.events import NullProgressReporter, ProgressReporter, stage
from app.services.assistant.intake_flow import (
    _budget_exhausted,
    fail_model_stage,
    intake_step,
    kind_waiting,
)
from app.services.assistant.llm import AssistantLLMError
from app.services.assistant.readiness import time_gap
from app.services.assistant.segmented_structure import SINGLE_CALL_LIMIT
from app.services.assistant.task_state import (
    InvalidTaskTransitionError,
    TaskUpdate,
    apply_task_update,
    load_authority,
    load_draft,
    load_waiting,
)

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

    from app.services.assistant.intake import KindStructurer
    from app.services.assistant.quality_gate import QualityGate
    from app.services.assistant.reply_cards import ReplyCategory

logger = logging.getLogger(__name__)

_LOCATE_MAX_CHARS = 4000
_LOCATE_HEAD_CHARS = 2500
_LOCATE_TAIL_CHARS = 1000


@dataclass(frozen=True)
class ActivityDraftStepResult:
    """Outcome of running the deterministic activity draft pipeline."""

    task: AssistantTask
    message: str
    waiting: TaskWaiting | None
    ready_to_confirm: bool = False
    reply_category: ReplyCategory | None = None
    error_code: str | None = None


def _bounded_locate_text(user_text: str) -> str:
    if len(user_text) <= _LOCATE_MAX_CHARS:
        return user_text
    return f"{user_text[:_LOCATE_HEAD_CHARS]}\n...\n{user_text[-_LOCATE_TAIL_CHARS:]}"


async def locate_customer_mention(
    follow_up: object, db: Session, *, team_id: int, user_text: str
) -> tuple[str, str]:
    from app.services.assistant.follow_up_context import RealFollowUpContext
    from app.services.assistant.llm_contracts import CustomerMention

    bounded = _bounded_locate_text(user_text)
    if (
        isinstance(follow_up, RealFollowUpContext)
        and type(follow_up).locate_customer is RealFollowUpContext.locate_customer
    ):
        mention = await follow_up.llm.locate_customer(db, team_id=team_id, user_text=bounded)
        return mention.customer_name.strip(), mention.contact_name.strip()
    found = await follow_up.locate_customer(db, team_id=team_id, user_text=bounded)  # type: ignore[attr-defined]
    if isinstance(found, CustomerMention):
        return found.customer_name.strip(), found.contact_name.strip()
    if isinstance(found, tuple) and len(found) == 2:
        return str(found[0] or "").strip(), str(found[1] or "").strip()
    return str(found or "").strip(), ""


def _ask_customer_step(db: Session, task: AssistantTask, *, code: str | None = None) -> ActivityDraftStepResult:
    waiting = TaskWaiting(
        type=AssistantWaitingType.FIELD,
        field="customer",
        question_id=f"q_customer_{task.public_id}_{task.version}",
        prompt="未找到对应客户，请核对并提供客户准确名称。" if code else "请提供客户准确名称。",
    )
    result = apply_task_update(
        db,
        task,
        TaskUpdate(
            waiting=waiting,
            error_code=code,
            action_actor="SYSTEM",
            action_name="ask_customer_name",
            action_result={"code": code, "prompt": waiting.prompt},
        ),
    )
    return ActivityDraftStepResult(
        task=result.task,
        message=waiting.prompt,
        waiting=load_waiting(result.task),
        error_code=code,
    )


def _customer_permission_denied_step(db: Session, task: AssistantTask) -> ActivityDraftStepResult:
    result = apply_task_update(
        db,
        task,
        TaskUpdate(
            error_code="PERMISSION_DENIED",
            action_actor="SYSTEM",
            action_name="customer_permission_denied",
            action_result={"code": "PERMISSION_DENIED"},
        ),
    )
    return ActivityDraftStepResult(
        task=result.task,
        message="没有权限记录该客户活动，请联系管理员确认客户访问权限。",
        waiting=None,
        reply_category="cannot_handle",
        error_code="PERMISSION_DENIED",
    )


async def classify_channel(
    db: Session,
    task: AssistantTask,
    user_text: str,
    *,
    structurer: KindStructurer,
    reporter: ProgressReporter,
    accept_source: bool,
) -> ActivityDraftStepResult | AssistantTask:
    from app.services.assistant.noise import record_noise
    from app.services.assistant.time_reading import remember_reading

    draft = load_draft(task)
    if accept_source and append_source(db, task, draft, user_text):
        task = apply_task_update(
            db,
            task,
            TaskUpdate(
                draft=draft,
                action_actor="USER",
                action_name="accept_source",
                action_result={"segment_id": draft.source_records[-1].segment_id},
            ),
        ).task
        db.commit()
        db.refresh(task)
        draft = load_draft(task)
    if _budget_exhausted():
        fail_model_stage(db, task, TimeoutError(), stage="classify", draft=draft)
    reporter.stage_start(stage("classify"))
    started = monotonic()
    try:
        reading = await structurer.read(db, team_id=task.team_id, user_text=user_text[:SINGLE_CALL_LIMIT])
        decision = reading.decision()
    except (AssistantLLMError, TimeoutError, ValueError, TypeError, ValidationError) as exc:
        fail_model_stage(db, task, exc, stage="classify", draft=draft)
    reporter.stage_done(stage("classify"), ms=int((monotonic() - started) * 1000))
    draft = load_draft(task)
    remember_reading(draft, reading, user_text[:SINGLE_CALL_LIMIT])
    record_noise(draft, user_text, decision)
    resolution = resolve_channel(user_text, decision, model_failed=False)
    if resolution.status == "family_unclear":
        if accept_source:
            append_source(db, task, draft, user_text)
        waiting = kind_waiting(task)
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                draft=draft,
                waiting=waiting,
                action_actor="SYSTEM",
                action_name="ask_activity_kind",
                action_result={"reason": resolution.reason},
            ),
        )
        return ActivityDraftStepResult(
            task=result.task,
            message=waiting.prompt,
            waiting=load_waiting(result.task),
        )
    allowed_families = {"FOLLOW_UP", "ONLINE_MEETING", "OFFLINE_MEETING"}
    family = resolution.family if resolution.family in allowed_families else "FOLLOW_UP"
    draft = apply_channel_resolution(draft, resolution)  # type: ignore[assignment]
    result = apply_task_update(
        db,
        task,
        TaskUpdate(
            draft=draft,
            activity_kind=family,
            action_actor="SYSTEM",
            action_name="set_activity_kind",
            action_result={
                "kind": resolution.kind,
                "family": family,
                "source": resolution.source or "unresolved",
                "status": resolution.status,
            },
        ),
    )
    return result.task


def gate_temporal_evidence(
    db: Session,
    task: AssistantTask,
    draft: TaskDraft,
    *,
    persist_waiting: bool = True,
) -> ActivityDraftStepResult | tuple[AssistantTask, datetime | None, str]:
    from app.services.assistant.temporal_evidence import (
        project_draft,
        resolved_sales_follow_up,
        temporal_waiting,
    )

    project_draft(draft)
    spec = temporal_waiting(draft)
    if spec is not None:
        raw_candidates = spec.get("candidates")
        candidates = (
            [item for item in raw_candidates if isinstance(item, dict)]
            if isinstance(raw_candidates, list)
            else []
        )
        waiting = TaskWaiting(
            type=AssistantWaitingType.FIELD,
            field="temporal_choice" if candidates else "next_follow_time",
            question_id=f"q_time_{task.public_id}_{task.version}",
            prompt=str(spec["prompt"]),
            candidates=candidates,
            temporal_target={
                "mention_id": spec.get("mention_id"),
                "business_action_id": spec.get("business_action_id"),
                "reason": spec["reason"],
                "time_role": spec.get("time_role", "SALES_FOLLOW_UP"),
            },
        )
        if not persist_waiting:
            return ActivityDraftStepResult(task=task, message=waiting.prompt, waiting=waiting)
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                draft=draft,
                waiting=waiting,
                action_actor="SYSTEM",
                action_name="ask_temporal_evidence",
                action_result={
                    "reason": spec["reason"],
                    "candidate_count": len(candidates),
                    "prompt": waiting.prompt,
                },
            ),
        )
        return ActivityDraftStepResult(
            task=result.task,
            message=waiting.prompt,
            waiting=load_waiting(result.task),
        )
    resolved, granularity = resolved_sales_follow_up(draft)
    if resolved is not None and granularity == "DATE":
        resolved = resolved.replace(hour=9)
    if not persist_waiting:
        return task, resolved, granularity
    result = apply_task_update(
        db,
        task,
        TaskUpdate(draft=draft, action_actor="SYSTEM", action_name="project_temporal_evidence"),
    )
    return result.task, resolved, granularity


async def attach_follow_up_context(
    db: Session,
    task: AssistantTask,
    customer: Any,
    *,
    follow_up: Any,
    reporter: ProgressReporter,
    pending_draft: TaskDraft | None = None,
) -> ActivityDraftStepResult | tuple[dict[str, object], dict[str, object] | None, bool]:
    """Read follow-up CRM context & rank/bind opportunity without committing."""
    from app.services.assistant.follow_up_context import (
        OPPORTUNITY_PROMPT,
        OpportunityChoice,
        RealFollowUpContext,
        _ask,
        _permission_codes,
        load_visible_opportunity,
        name_hits,
        render_change_card,
        select_opportunity,
        verify_comparison,
    )

    authority = load_authority(task)
    draft = load_draft(task)
    user_text = "\n".join(draft.source_segments)
    reporter.stage_start(stage("context"))
    started = monotonic()
    pack = follow_up.read_evidence(db, team_id=task.team_id, user_id=task.user_id, customer=customer)
    if all(
        status != "failed"
        for status in (
            pack.activities_status,
            pack.tasks_status,
            pack.opportunities_status,
            pack.commitments_status,
        )
    ):
        reporter.stage_done(stage("context"), ms=int((monotonic() - started) * 1000))
    else:
        reporter.stage_failed(stage("context"))

    judged = pending_draft if pending_draft is not None else draft
    can_parallel_context = (
        isinstance(follow_up, RealFollowUpContext)
        and type(follow_up).choose_opportunity is RealFollowUpContext.choose_opportunity
        and type(follow_up).judge is RealFollowUpContext.judge
        and pack.opportunities_status == "ready"
        and not authority.opportunity_public_id
        and len(pack.opportunities) > 1
        and not name_hits(pack.opportunities, user_text)
        and bool(pack.known_refs())
    )
    records: list[SourceSegment] = []
    if can_parallel_context:
        try:
            records = [SourceSegment.model_validate(item) for item in judged.source_records]
        except (ValidationError, TypeError):
            records = []
        can_parallel_context = bool(records)

    precomputed_judge: object | None = None
    precomputed_judge_failed = False
    if can_parallel_context:
        assert isinstance(follow_up, RealFollowUpContext)
        codes = _permission_codes(db, task.user_id, task.team_id)
        customer_id = int(customer.id)
        candidates_payload = [
            {"index": item.index, "name": item.name, "stage": item.stage} for item in pack.opportunities
        ]
        source_records_payload = [item.model_dump(mode="json") for item in records]
        action_evidence = judged.content_json.get("temporal_evidence")
        evidence_payload = pack.model_items()
        reporter.stage_start(stage("judge"))
        judge_started = monotonic()
        rank_res, judge_res = await asyncio.gather(
            follow_up.llm.rank_opportunities(
                db,
                team_id=task.team_id,
                user_text=user_text,
                candidates=candidates_payload,
            ),
            follow_up.llm.judge_change(
                db,
                team_id=task.team_id,
                source_records=source_records_payload,
                action_evidence=action_evidence,
                evidence=evidence_payload,
                opportunity_name=None,
                opportunity_stage=None,
            ),
            return_exceptions=True,
        )
        ranking: list[tuple[int, float]] | None = None
        rank_failed = False
        if isinstance(rank_res, AssistantLLMError):
            rank_failed = True
        elif isinstance(rank_res, BaseException):
            raise rank_res
        else:
            ranking = [(item.index, item.confidence) for item in rank_res.ranked]
        choice = select_opportunity(pack.opportunities, user_text, ranking, rank_failed=rank_failed)
        if choice.kind == "bound" and choice.public_id is not None:
            confirmed = load_visible_opportunity(
                db,
                team_id=task.team_id,
                user_id=task.user_id,
                customer_id=customer_id,
                public_id=choice.public_id,
                permission_codes=codes,
            )
            if confirmed is None:
                choice = _ask(pack.opportunities)
            else:
                choice = OpportunityChoice(
                    "bound", confirmed.public_id, confirmed.opportunity_name, confirmed.current_stage_name
                )
        if isinstance(judge_res, (AssistantLLMError, ValidationError, TypeError, ValueError)):
            precomputed_judge_failed = True
            reporter.stage_failed(stage("judge"))
        elif isinstance(judge_res, BaseException):
            reporter.stage_failed(stage("judge"))
            raise judge_res
        else:
            precomputed_judge = judge_res
            reporter.stage_done(stage("judge"), ms=int((monotonic() - judge_started) * 1000))
    else:
        choice = await follow_up.choose_opportunity(
            db,
            team_id=task.team_id,
            user_id=task.user_id,
            customer=customer,
            user_text=user_text,
            pack=pack,
            bound_public_id=authority.opportunity_public_id,
            bound_stage=authority.opportunity_stage_name,
        )
    if choice.kind == "ask":
        waiting = TaskWaiting(
            type=AssistantWaitingType.OBJECT_SELECTION,
            field="opportunity",
            question_id=f"q_opp_{task.public_id}_{task.version}",
            prompt=OPPORTUNITY_PROMPT,
            candidates=[dict(item) for item in choice.candidates],
        )
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                draft=pending_draft,
                clear_follow_up_opportunity=True,
                clear_frozen_activity_command=pending_draft is not None,
                waiting=waiting,
                action_actor="SYSTEM",
                action_name="choose_opportunity",
                action_result={"candidate_count": len(choice.candidates)},
            ),
        )
        return ActivityDraftStepResult(
            task=result.task,
            message=waiting.prompt,
            waiting=load_waiting(result.task),
        )
    cleared = not (choice.kind == "bound" and choice.public_id)
    context_authority: dict[str, object] | None = None
    if cleared:
        if pending_draft is None:
            task = apply_task_update(
                db,
                task,
                TaskUpdate(
                    clear_follow_up_opportunity=True,
                    action_actor="SYSTEM",
                    action_name="clear_opportunity",
                    action_result={"reason": choice.kind},
                ),
            ).task
    elif pending_draft is None:
        task = apply_task_update(
            db,
            task,
            TaskUpdate(
                authority=TaskAuthority(
                    customer_public_id=customer.public_id,
                    opportunity_public_id=choice.public_id,
                    opportunity_stage_name=choice.stage or "",
                ),
                action_actor="SYSTEM",
                action_name="bind_opportunity",
                action_result={"opportunity_public_id": choice.public_id},
            ),
        ).task
    if not cleared:
        context_authority = {
            "opportunity_public_id": choice.public_id,
            "opportunity_stage_name": choice.stage or "",
        }
    if can_parallel_context:
        comparison = None
        status: str | None = "未形成可验证的历史对比，仍可确认本次活动。"
        if precomputed_judge_failed:
            status = "历史对比暂时不可用，仍可确认本次活动。"
        elif precomputed_judge is not None:
            comparison = verify_comparison(
                precomputed_judge, pack=pack, source_records=records, content_json=judged.content_json
            )
            if comparison is not None:
                status = None
            elif getattr(precomputed_judge, "classification", None) == "SALES_ACTION":
                status = "本次是销售行动，不作为客户新增承诺。"
            elif getattr(precomputed_judge, "classification", None) == "NO_CHANGE":
                status = "未发现可单独展示的历史差异。"
        card = render_change_card(pack, choice, comparison=comparison, status=status)
    else:
        card = await follow_up.judge(
            db,
            team_id=task.team_id,
            pack=pack,
            choice=choice,
            source_records=judged.source_records,
            content_json=judged.content_json,
            reporter=reporter,
        )
    return context_authority or {}, card.as_command(), cleared


def _resolve_assistant_deal_journey(
    db: Session,
    *,
    customer: object,
    team_id: int,
    operator_user_id: int,
    source_text: str,
    opportunity_public_id: str | None = None,
) -> dict[str, object] | None:
    """Resolve co-sourced smart DealJourney binding + candidate list for Sales Assistant confirmation cards."""
    from sqlalchemy import inspect as sa_inspect

    from app.models.opportunity import Opportunity
    from app.models.product import Product
    from app.services.deal_journey_service import deal_journey_service

    customer_id = getattr(customer, "id", None)
    if not isinstance(customer_id, int) or isinstance(customer_id, bool):
        return None
    try:
        if not sa_inspect(db.connection()).has_table("crm_customer_deal_journeys"):
            return None
    except Exception:
        return None

    recommendation = deal_journey_service.recommend_for_customer(
        db,
        customer_id=customer_id,
        team_id=team_id,
        operator_user_id=str(operator_user_id),
    )
    active_journeys = list(recommendation.active_journeys)
    if not active_journeys:
        return {
            "deal_journey_public_id": None,
            "deal_journey_name": "不关联旅程（仅客户级）",
            "deal_journey_binding_mode": "customer_only",
            "deal_journey_status_label": "无进行中旅程",
            "deal_journey_options": [],
        }

    selected = recommendation.journey or active_journeys[0]
    status_label = "自动推荐"

    if len(active_journeys) >= 2:
        opp_matched = None
        if opportunity_public_id:
            opp_row = (
                db.query(Opportunity.deal_journey_id)
                .filter(
                    Opportunity.team_id == team_id,
                    Opportunity.customer_id == customer_id,
                    Opportunity.public_id == opportunity_public_id,
                )
                .first()
            )
            if opp_row and opp_row[0] is not None:
                opp_matched = next((j for j in active_journeys if int(j.id) == int(opp_row[0])), None)
        if opp_matched is not None:
            selected = opp_matched
        else:
            lower_source = (source_text or "").lower()
            if lower_source.strip():
                primary_opp_ids = [
                    int(j.primary_opportunity_id)
                    for j in active_journeys
                    if j.primary_opportunity_id is not None
                ]
                opp_names: dict[int, tuple[str, int | None]] = {}
                prod_names: dict[int, str] = {}
                if primary_opp_ids:
                    for oid, oname, pid in (
                        db.query(Opportunity.id, Opportunity.opportunity_name, Opportunity.product_id)
                        .filter(Opportunity.team_id == team_id, Opportunity.id.in_(primary_opp_ids))
                        .all()
                    ):
                        opp_names[int(oid)] = (str(oname or ""), int(pid) if pid is not None else None)
                    pids = {pid for _, pid in opp_names.values() if pid is not None}
                    if pids:
                        for pid, pname in (
                            db.query(Product.id, Product.name)
                            .filter(Product.team_id == team_id, Product.id.in_(pids))
                            .all()
                        ):
                            if pname:
                                prod_names[int(pid)] = str(pname)
                matched_journeys = []
                for journey in active_journeys:
                    tokens = [str(journey.name or "").strip()]
                    if journey.primary_opportunity_id is not None:
                        oname, pid = opp_names.get(int(journey.primary_opportunity_id), ("", None))
                        if oname.strip():
                            tokens.append(oname.strip())
                        if pid is not None and pid in prod_names:
                            tokens.append(prod_names[pid].strip())
                    if any(len(tok) >= 2 and tok.lower() in lower_source for tok in tokens):
                        matched_journeys.append(journey)
                if len(matched_journeys) == 1:
                    selected = matched_journeys[0]

    options = [
        {"value": f"journey:{j.public_id}", "label": str(j.name or j.public_id)}
        for j in active_journeys[:9]
    ]
    options.append({"value": "journey:__CUSTOMER_ONLY__", "label": "不关联旅程（仅客户级）"})
    return {
        "deal_journey_public_id": selected.public_id,
        "deal_journey_name": str(selected.name or selected.public_id),
        "deal_journey_binding_mode": "auto",
        "deal_journey_status_label": status_label,
        "deal_journey_options": options,
    }


async def prepare_activity_confirmation(
    db: Session,
    task: AssistantTask,
    *,
    follow_up: Any | None = None,
    reporter: ProgressReporter | None = None,
    pending_draft: TaskDraft | None = None,
    edit_action: str | None = None,
    edit_input: dict[str, object] | None = None,
) -> ActivityDraftStepResult:
    """Validate temporal evidence, customer binding, follow-up context, and sign the confirmation card."""
    reporter = reporter or NullProgressReporter()
    draft = pending_draft if pending_draft is not None else load_draft(task)
    edited_time = activity_edit_time(draft.content_json, "next_follow_time")

    if edited_time is None and time_gap(draft) is not None:
        gated = gate_temporal_evidence(db, task, draft, persist_waiting=pending_draft is None)
        if isinstance(gated, ActivityDraftStepResult):
            return gated

    if draft.quality_score.status != "CANDIDATE":
        waiting = load_waiting(task)
        prompt = waiting.prompt if waiting is not None else "请继续补充沟通内容或下一步计划。"
        return ActivityDraftStepResult(task=task, message=prompt, waiting=waiting)

    if task.authority_json.get("frozen_activity_command") and edit_action is None and pending_draft is None:
        raise InvalidTaskTransitionError("frozen activity requires its matching waiting action")

    temporal = draft.content_json.get("temporal_evidence")
    next_follow_time_granularity: str
    if edited_time is not None:
        next_follow_time, next_follow_time_granularity = edited_time
        if next_follow_time is not None and next_follow_time_granularity == "DATE":
            next_follow_time = next_follow_time.replace(hour=9)
    elif isinstance(temporal, dict) and temporal.get("version") == "temporal-evidence-v1":
        gated = gate_temporal_evidence(db, task, draft, persist_waiting=pending_draft is None)
        if isinstance(gated, ActivityDraftStepResult):
            return gated
        task, next_follow_time, next_follow_time_granularity = gated
        if pending_draft is None:
            draft = load_draft(task)
    else:
        from app.services.assistant.time_reading import typed_time

        time_text = (draft.next_follow_time.value or "").strip()
        typed = typed_time(time_text) if time_text else None
        next_follow_time_granularity = typed[1] if typed is not None else "UNKNOWN"
        next_follow_time = typed[0] if typed is not None else None
        if next_follow_time is not None and next_follow_time_granularity == "DATE":
            next_follow_time = next_follow_time.replace(hour=9)
        if time_text and (
            next_follow_time is None
            or (
                draft.next_follow_time.status != "ACCEPTED"
                and not any(time_text in segment for segment in draft.source_segments)
            )
        ):
            waiting = TaskWaiting(
                type=AssistantWaitingType.FIELD,
                field="next_follow_time",
                question_id=f"q_time_{task.public_id}_{task.version}",
                prompt="下次跟进时间无法确定，请提供具体日期和时间。",
            )
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    waiting=waiting,
                    action_actor="SYSTEM",
                    action_name="ask_follow_up_time",
                    action_result={"reason": "UNRESOLVED_TIME", "prompt": waiting.prompt},
                ),
            )
            return ActivityDraftStepResult(
                task=result.task,
                message=waiting.prompt,
                waiting=load_waiting(result.task),
            )

    customer_id = task.authority_json.get("customer_public_id")
    if customer_id:
        from app.crud.permission import permission_crud
        from app.services.customer_activity_access_policy import (
            CustomerActivityAccessDeniedError,
            CustomerActivityCustomerNotFoundError,
            customer_activity_access_policy,
        )

        codes = {
            permission.code for permission in permission_crud.get_user_permissions(db, task.user_id, task.team_id)
        }
        try:
            customer = customer_activity_access_policy.resolve_customer(
                db,
                customer_identifier=customer_id,
                team_id=task.team_id,
                user_id=task.user_id,
                permission_codes=codes,
            )
        except CustomerActivityAccessDeniedError:
            return _customer_permission_denied_step(db, task)
        except CustomerActivityCustomerNotFoundError:
            return _ask_customer_step(db, task, code="NOT_FOUND")
    elif draft.customer.value:
        resolution = resolve_customer_candidates_for_assistant(
            db,
            team_id=task.team_id,
            user_id=task.user_id,
            customer_name=draft.customer.value,
        )
        if resolution.status == "RESOLVED":
            customer = resolution.customer
        elif resolution.status == "AMBIGUOUS":
            waiting = TaskWaiting(
                type=AssistantWaitingType.OBJECT_SELECTION,
                field="customer",
                question_id=f"q_cust_{task.public_id}_{task.version}",
                prompt="请选择这次沟通对应的客户。",
                candidates=resolution.candidates,
            )
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    waiting=waiting,
                    action_actor="SYSTEM",
                    action_name="choose_customer",
                    action_result={"candidate_count": len(resolution.candidates)},
                ),
            )
            return ActivityDraftStepResult(
                task=result.task,
                message=waiting.prompt,
                waiting=load_waiting(result.task),
            )
        elif resolution.status == "DEPENDENCY_FAILURE":
            raise RuntimeError("customer resolution unavailable")
        elif resolution.status == "PERMISSION_DENIED":
            return _customer_permission_denied_step(db, task)
        else:
            return _ask_customer_step(db, task, code="NOT_FOUND")
    else:
        return _ask_customer_step(db, task)

    context_card = None
    scoped_authority: dict[str, object] | None = None
    context_cleared_opportunity = False
    if follow_up is not None and (task.activity_kind or "") == "FOLLOW_UP":
        attached = await attach_follow_up_context(
            db, task, customer, follow_up=follow_up, reporter=reporter, pending_draft=pending_draft
        )
        if isinstance(attached, ActivityDraftStepResult):
            return attached
        scoped_authority, context_card, context_cleared_opportunity = attached

    matched_opp_public_id = (
        str(scoped_authority["opportunity_public_id"])
        if isinstance(scoped_authority, dict) and scoped_authority.get("opportunity_public_id")
        else load_authority(task).opportunity_public_id
    )
    deal_journey_binding = _resolve_assistant_deal_journey(
        db,
        customer=customer,
        team_id=task.team_id,
        operator_user_id=task.user_id,
        source_text="\n".join(draft.source_segments),
        opportunity_public_id=matched_opp_public_id,
    )
    command, waiting = build_activity_confirmation(
        task,
        draft=draft,
        customer=customer,
        next_follow_time=next_follow_time,
        next_follow_time_granularity=next_follow_time_granularity,
        context_card=context_card,
        deal_journey_binding=deal_journey_binding,
    )
    updated, waiting = persist_activity_confirmation(
        db,
        task,
        draft=draft,
        command=command,
        waiting=waiting,
        action_name=edit_action or "freeze_activity",
        action_input=edit_input,
        context_authority=scoped_authority,
        clear_opportunity=context_cleared_opportunity and edit_action is not None,
    )
    return ActivityDraftStepResult(
        task=updated,
        message=waiting.prompt,
        waiting=waiting,
        ready_to_confirm=True,
    )


async def run_activity_intake_pipeline(
    db: Session,
    task: AssistantTask,
    *,
    user_text: str,
    structurer: KindStructurer,
    quality_gate: QualityGate | None = None,
    follow_up: Any | None = None,
    explicit_activity_kind: str | None = None,
    explicit_customer_name: str | None = None,
    reporter: ProgressReporter | None = None,
    accept_source: bool = True,
) -> ActivityDraftStepResult:
    """Run full deterministic intake for a new or drafting activity task through confirmation signing."""
    reporter = reporter or NullProgressReporter()

    async def _discard_task(bg: asyncio.Task[tuple[tuple[str, str], int]] | None) -> None:
        if bg is None:
            return
        if not bg.done():
            bg.cancel()
        try:
            await bg
        except (asyncio.CancelledError, Exception):
            return

    if explicit_activity_kind:
        if explicit_activity_kind in CANONICAL_KINDS:
            res = selected_kind(explicit_activity_kind)
            draft = apply_channel_resolution(load_draft(task), res)
            task = apply_task_update(
                db,
                task,
                TaskUpdate(
                    draft=draft,  # type: ignore[arg-type]
                    activity_kind=res.family,
                    clear_waiting=True,
                    action_actor="USER",
                    action_name="select_activity_kind",
                    action_result={"kind": explicit_activity_kind, "family": res.family},
                ),
            ).task
        elif (
            explicit_activity_kind in {"FOLLOW_UP", "ONLINE_MEETING", "OFFLINE_MEETING"}
            and task.activity_kind is None
        ):
            task = apply_task_update(
                db,
                task,
                TaskUpdate(
                    activity_kind=explicit_activity_kind,
                    clear_waiting=True,
                    action_actor="USER",
                    action_name="select_activity_kind",
                    action_result={"family": explicit_activity_kind},
                ),
            ).task

    if explicit_customer_name and not load_authority(task).customer_public_id:
        resolution = resolve_customer_candidates_for_assistant(
            db,
            team_id=task.team_id,
            user_id=task.user_id,
            customer_name=explicit_customer_name,
        )
        if resolution.status == "RESOLVED" and resolution.customer is not None:
            draft = load_draft(task)
            draft.customer = DraftField(status="ACCEPTED", value=resolution.customer.account_name)
            task = apply_task_update(
                db,
                task,
                TaskUpdate(
                    draft=draft,
                    clear_waiting=True,
                    authority=TaskAuthority(customer_public_id=resolution.customer.public_id),
                    action_actor="SYSTEM",
                    action_name="bind_customer",
                    action_result={"customer_public_id": resolution.customer.public_id},
                ),
            ).task
        elif resolution.status == "AMBIGUOUS":
            draft = load_draft(task)
            if accept_source and user_text.strip():
                append_source(db, task, draft, user_text)
            waiting = TaskWaiting(
                type=AssistantWaitingType.OBJECT_SELECTION,
                field="customer",
                question_id=f"q_cust_{task.public_id}_{task.version}",
                prompt="请选择这次沟通对应的客户。",
                candidates=resolution.candidates,
            )
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    draft=draft,
                    waiting=waiting,
                    action_actor="SYSTEM",
                    action_name="choose_customer",
                    action_result={"candidate_count": len(resolution.candidates)},
                ),
            )
            return ActivityDraftStepResult(
                task=result.task,
                message=waiting.prompt,
                waiting=load_waiting(result.task),
            )
        elif resolution.status == "PERMISSION_DENIED":
            return _customer_permission_denied_step(db, task)

    kind = task.activity_kind
    needs_channel = kind is None or (kind == "FOLLOW_UP" and load_draft(task).channel_status is None)
    needs_locate = not load_authority(task).customer_public_id and follow_up is not None
    locate_task: asyncio.Task[tuple[tuple[str, str], int]] | None = None

    if needs_channel:
        if accept_source and kind is None and user_text.strip():
            draft = load_draft(task)
            if append_source(db, task, draft, user_text):
                task = apply_task_update(
                    db,
                    task,
                    TaskUpdate(
                        draft=draft,
                        action_actor="USER",
                        action_name="accept_source",
                        action_result={"segment_id": draft.source_records[-1].segment_id},
                    ),
                ).task
                db.commit()
                db.refresh(task)
        if needs_locate and not _budget_exhausted():
            async def _run_locate() -> tuple[tuple[str, str], int]:
                locate_started = monotonic()
                found = await locate_customer_mention(follow_up, db, team_id=task.team_id, user_text=user_text)
                return found, int((monotonic() - locate_started) * 1000)

            locate_task = asyncio.create_task(_run_locate())
        try:
            classified = await classify_channel(
                db,
                task,
                user_text,
                structurer=structurer,
                reporter=reporter,
                accept_source=False,
            )
        except BaseException:
            await _discard_task(locate_task)
            raise
        if isinstance(classified, ActivityDraftStepResult):
            await _discard_task(locate_task)
            return classified
        task = classified
        kind = task.activity_kind

    if kind != "FOLLOW_UP":
        await _discard_task(locate_task)
        updated, message, paused, failed = await intake_step(
            db,
            task,
            user_text,
            structurer,
            gate=quality_gate,
            reporter=reporter,
            accept_source=accept_source,
        )
        if failed or paused is not None:
            return ActivityDraftStepResult(
                task=updated,
                message=message,
                waiting=paused,
                reply_category="cannot_handle" if failed else None,
            )
        return await prepare_activity_confirmation(
            db, updated, follow_up=follow_up, reporter=reporter
        )

    if not load_authority(task).customer_public_id and follow_up is not None:
        reporter.stage_start(stage("locate"))
        started = monotonic()
        try:
            if locate_task is not None:
                (customer_name, contact_name), locate_ms = await locate_task
            else:
                customer_name, contact_name = await locate_customer_mention(
                    follow_up, db, team_id=task.team_id, user_text=user_text
                )
                locate_ms = int((monotonic() - started) * 1000)
        except AssistantLLMError as exc:
            reporter.stage_failed(stage("locate"))
            from app.services.assistant.failure_contract import (
                CONFIG_FAILURE_CODES,
                ROOT_RETRYABLE_FAILURE_CODES,
                AssistantFailureCode,
                root_failure_code,
                root_failure_presentation,
            )

            failure_code = root_failure_code(exc.code)
            preserve_real = failure_code in CONFIG_FAILURE_CODES or failure_code in {
                AssistantFailureCode.UPSTREAM_TIMEOUT,
                AssistantFailureCode.UPSTREAM_UNAVAILABLE,
                AssistantFailureCode.MODEL_OUTPUT_INVALID,
            }
            preserved_code = failure_code.value if preserve_real else "CUSTOMER_LOCATOR_UNAVAILABLE"
            failure_message = (
                root_failure_presentation(failure_code).message
                if preserve_real
                else "客户暂时没有识别出来，请稍后重试。"
            )
            retryable = failure_code in ROOT_RETRYABLE_FAILURE_CODES if preserve_real else True
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    error_code=preserved_code,
                    action_actor="SYSTEM",
                    action_name="locate_customer",
                    action_result={"accepted": False, "retryable": retryable},
                ),
            )
            return ActivityDraftStepResult(
                task=result.task,
                message=failure_message,
                waiting=None,
                reply_category="cannot_handle",
                error_code=preserved_code,
            )
        reporter.stage_done(stage("locate"), ms=locate_ms)
        if not customer_name and not contact_name:
            draft = load_draft(task)
            if accept_source and user_text.strip():
                append_source(db, task, draft, user_text)
                apply_task_update(
                    db, task, TaskUpdate(draft=draft, action_actor="USER", action_name="accept_source")
                )
            return _ask_customer_step(db, task)
        resolution = resolve_customer_candidates_for_assistant(
            db,
            team_id=task.team_id,
            user_id=task.user_id,
            customer_name=customer_name,
            contact_name=contact_name or None,
        )
        if resolution.status == "AMBIGUOUS":
            draft = load_draft(task)
            if accept_source and user_text.strip():
                append_source(db, task, draft, user_text)
            waiting = TaskWaiting(
                type=AssistantWaitingType.OBJECT_SELECTION,
                field="customer",
                question_id=f"q_cust_{task.public_id}_{task.version}",
                prompt="请选择这次沟通对应的客户。",
                candidates=resolution.candidates,
            )
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    draft=draft,
                    waiting=waiting,
                    action_actor="SYSTEM",
                    action_name="choose_customer",
                    action_result={"candidate_count": len(resolution.candidates)},
                ),
            )
            return ActivityDraftStepResult(
                task=result.task,
                message=waiting.prompt,
                waiting=load_waiting(result.task),
            )
        if resolution.status == "RESOLVED" and resolution.customer is not None:
            draft = load_draft(task)
            draft.customer = DraftField(status="ACCEPTED", value=resolution.customer.account_name)
            if accept_source and user_text.strip():
                append_source(db, task, draft, user_text)
            task = apply_task_update(
                db,
                task,
                TaskUpdate(
                    draft=draft,
                    authority=TaskAuthority(customer_public_id=resolution.customer.public_id),
                    action_actor="SYSTEM",
                    action_name="bind_customer",
                    action_result={"customer_public_id": resolution.customer.public_id},
                ),
            ).task
        elif resolution.status == "DEPENDENCY_FAILURE":
            raise RuntimeError("customer resolution unavailable")
        elif resolution.status == "PERMISSION_DENIED":
            return _customer_permission_denied_step(db, task)
        else:
            draft = load_draft(task)
            if accept_source and user_text.strip():
                append_source(db, task, draft, user_text)
                apply_task_update(
                    db, task, TaskUpdate(draft=draft, action_actor="USER", action_name="accept_source")
                )
            return _ask_customer_step(db, task, code="NOT_FOUND")
    else:
        await _discard_task(locate_task)

    segments = load_draft(task).source_segments
    fresh = accept_source and bool(user_text.strip()) and user_text.strip() not in segments
    intake_text = user_text if fresh or user_text.strip() in segments or not segments else segments[-1]
    updated, message, paused, failed = await intake_step(
        db,
        task,
        intake_text,
        structurer,
        gate=quality_gate,
        reporter=reporter,
        accept_source=fresh,
    )
    if failed or paused is not None:
        return ActivityDraftStepResult(
            task=updated,
            message=message,
            waiting=paused,
            reply_category="cannot_handle" if failed else None,
        )
    return await prepare_activity_confirmation(
        db, updated, follow_up=follow_up, reporter=reporter
    )


__all__ = [
    "ActivityDraftStepResult",
    "attach_follow_up_context",
    "classify_channel",
    "gate_temporal_evidence",
    "locate_customer_mention",
    "prepare_activity_confirmation",
    "run_activity_intake_pipeline",
]
