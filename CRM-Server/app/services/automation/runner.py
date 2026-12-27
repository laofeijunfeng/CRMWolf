"""Automation runtime engine: inbox consumer, lease/retry/recovery, schedules, manual & dry-run, cleanup."""
# ruff: noqa: RUF001 -- Chinese status summaries and user-facing messages use native punctuation.

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from time import monotonic
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.models.approval import Approval
from app.models.automation import (
    Automation,
    AutomationConfirmation,
    AutomationConfirmationStatus,
    AutomationEvent,
    AutomationEventStatus,
    AutomationRun,
    AutomationRunStatus,
    AutomationRunStep,
    AutomationStatus,
    AutomationStepStatus,
    AutomationVersion,
)
from app.models.contract import Contract
from app.models.customer import Customer
from app.models.customer_activity import CustomerActivity
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan
from app.models.user import User
from app.services.automation.agent import AutomationAgentError, AutomationAgentResult, AutomationAgentRunner
from app.services.automation.confirmations import create_confirmation_card, expire_overdue_confirmations
from app.services.automation.definitions import (
    find_team_automation_admins,
    get_team_automation_limits,
    is_owner_valid_for_execution,
    pause_automation,
)
from app.services.automation.events import enqueue_in_transaction
from app.services.automation.notifications import resolve_recipient_user_ids, send_automation_notification
from app.services.automation.scheduled_reminder import execute_scheduled_reminder_automation
from app.services.feishu_notification import feishu_notification_service
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def _latest_published_version(db: Session, automation: Automation) -> AutomationVersion | None:
    if int(automation.current_version or 0) <= 0:
        return None
    return (
        db.query(AutomationVersion)
        .filter(
            AutomationVersion.automation_id == automation.id,
            AutomationVersion.version == automation.current_version,
        )
        .first()
    )


def _check_team_quota(db: Session, *, team_id: int, dry_run: bool) -> str | None:
    limits = get_team_automation_limits(db, team_id)
    active_count = (
        db.query(AutomationRun)
        .filter(
            AutomationRun.team_id == team_id,
            AutomationRun.status.in_(AutomationRunStatus.ACTIVE),
        )
        .count()
    )
    if active_count >= limits.max_concurrency:
        return f"团队当前并发运行数已达上限（{limits.max_concurrency}）"
    if not dry_run:
        day_start = datetime.combine(business_now().date(), time.min)
        today_count = (
            db.query(AutomationRun)
            .filter(
                AutomationRun.team_id == team_id,
                AutomationRun.dry_run.is_(False),
                AutomationRun.created_time >= day_start,
            )
            .count()
        )
        if today_count >= limits.daily_run_limit:
            return f"团队今日运行次数已达上限（{limits.daily_run_limit} 次/天）"
    return None


def _build_trigger_context(
    db: Session,
    *,
    team_id: int,
    object_type: str | None,
    object_id: str | None,
    event_payload: dict[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, str]]]:
    """Return (trigger_context_for_agent, recipient_context_values, business_links)."""
    payload = dict(event_payload or {})
    recipient_ctx: dict[str, Any] = {}
    links: list[dict[str, str]] = []
    ctx: dict[str, Any] = {"object_type": object_type, "object_id": object_id, "event": payload}

    if object_type == "opportunity" and object_id and str(object_id).isdigit():
        opp = db.query(Opportunity).filter(Opportunity.id == int(object_id), Opportunity.team_id == team_id).first()
        if opp is not None:
            ctx.update(
                {
                    "id": int(opp.id),
                    "public_id": opp.public_id,
                    "name": opp.opportunity_name,
                    "stage_name": opp.current_stage_name,
                    "stage_entered_at": opp.current_stage_entered_at.isoformat()
                    if opp.current_stage_entered_at
                    else None,
                    "customer_id": int(opp.customer_id),
                    "owner_id": opp.owner_id,
                    "status": opp.status,
                }
            )
            recipient_ctx["owner"] = opp.owner_id
            recipient_ctx["customer_id"] = int(opp.customer_id)
            links.append(
                {
                    "type": "opportunity",
                    "label": f"商机：{opp.opportunity_name}",
                    "path": f"/opportunities?id={opp.public_id}",
                }
            )
            cust = db.query(Customer).filter(Customer.id == opp.customer_id, Customer.team_id == team_id).first()
            if cust is not None:
                ctx["customer_public_id"] = cust.public_id
                ctx["customer_name"] = cust.account_name
                links.append(
                    {
                        "type": "customer",
                        "label": f"客户：{cust.account_name}",
                        "path": f"/customers?id={cust.public_id}",
                    }
                )

    elif object_type == "payment_plan" and object_id and str(object_id).isdigit():
        plan = db.query(PaymentPlan).filter(PaymentPlan.id == int(object_id), PaymentPlan.team_id == team_id).first()
        if plan is not None:
            contract = db.query(Contract).filter(Contract.id == plan.contract_id, Contract.team_id == team_id).first()
            ctx.update(
                {
                    "id": int(plan.id),
                    "plan_id": int(plan.id),
                    "due_date": plan.due_date.isoformat() if plan.due_date else None,
                    "planned_amount": str(plan.planned_amount),
                    "status": str(plan.status),
                }
            )
            if contract is not None:
                ctx["contract_id"] = int(contract.id)
                ctx["contract_name"] = contract.contract_name
                ctx["customer_id"] = int(contract.customer_id)
                recipient_ctx["contract_owner"] = contract.owner_id
                recipient_ctx["owner"] = contract.owner_id
                recipient_ctx["customer_id"] = int(contract.customer_id)
                links.append(
                    {
                        "type": "payment_plan",
                        "label": f"回款计划：{contract.contract_name}",
                        "path": f"/payments/plans?planId={plan.id}",
                    }
                )
                cust = (
                    db.query(Customer).filter(Customer.id == contract.customer_id, Customer.team_id == team_id).first()
                )
                if cust is not None:
                    ctx["customer_public_id"] = cust.public_id
                    ctx["customer_name"] = cust.account_name
                    links.append(
                        {
                            "type": "customer",
                            "label": f"客户：{cust.account_name}",
                            "path": f"/customers?id={cust.public_id}",
                        }
                    )

    elif object_type == "approval" and object_id and str(object_id).isdigit():
        app_row = db.query(Approval).filter(Approval.id == int(object_id), Approval.team_id == team_id).first()
        if app_row is not None:
            ctx.update(
                {
                    "id": int(app_row.id),
                    "business_type": str(app_row.business_type),
                    "business_id": app_row.business_id,
                    "status": str(app_row.status),
                    "submitter_id": app_row.submitter_id,
                }
            )
            recipient_ctx["submitter"] = app_row.submitter_id
            links.append(
                {"type": "approval", "label": f"审批单 #{app_row.id}", "path": f"/approvals?approvalId={app_row.id}"}
            )
            if str(app_row.business_type) == "CONTRACT" and app_row.business_id:
                contract = (
                    db.query(Contract).filter(Contract.id == app_row.business_id, Contract.team_id == team_id).first()
                )
                if contract is not None:
                    ctx["contract_id"] = int(contract.id)
                    ctx["contract_name"] = contract.contract_name
                    ctx["contract_amount"] = str(contract.total_amount)
                    ctx["customer_id"] = int(contract.customer_id)
                    recipient_ctx["contract_owner"] = contract.owner_id
                    recipient_ctx["owner"] = contract.owner_id
                    recipient_ctx["customer_id"] = int(contract.customer_id)
                    cust = (
                        db.query(Customer)
                        .filter(Customer.id == contract.customer_id, Customer.team_id == team_id)
                        .first()
                    )
                    if cust is not None:
                        ctx["customer_name"] = cust.account_name
                        links.append(
                            {
                                "type": "customer",
                                "label": f"客户：{cust.account_name}",
                                "path": f"/customers?id={cust.public_id}",
                            }
                        )

    elif object_type == "customer" and object_id and str(object_id).isdigit():
        cust = db.query(Customer).filter(Customer.id == int(object_id), Customer.team_id == team_id).first()
        if cust is not None:
            ctx.update(
                {
                    "id": int(cust.id),
                    "customer_id": int(cust.id),
                    "public_id": cust.public_id,
                    "name": cust.account_name,
                    "owner_id": cust.owner_id,
                    "status": cust.status,
                }
            )
            recipient_ctx["owner"] = cust.owner_id
            recipient_ctx["customer_owner"] = cust.owner_id
            recipient_ctx["customer_id"] = int(cust.id)
            links.append(
                {"type": "customer", "label": f"客户：{cust.account_name}", "path": f"/customers?id={cust.public_id}"}
            )

    elif object_type == "owner_brief":
        owner_uid = payload.get("owner_id")
        recipient_ctx["owner"] = owner_uid
        ctx.update(payload)

    return ctx, recipient_ctx, links


def _evaluate_conditions(
    db: Session,
    *,
    team_id: int,
    config: dict[str, Any],
    trigger_ctx: dict[str, Any],
    now: datetime,
) -> tuple[bool, str]:
    conditions = config.get("conditions") or []
    if not conditions:
        return True, "无附加条件，直接进入执行"

    object_type = str(config.get("object_type") or "")
    for cond in conditions:
        if not isinstance(cond, dict):
            continue
        field = str(cond.get("field") or "")
        op = str(cond.get("operator") or "")
        expected = cond.get("value")

        if field == "business_type" and op == "in":
            actual_bt = str(trigger_ctx.get("business_type") or "")
            if actual_bt not in set(expected or []):
                return False, f"审批类型 {actual_bt} 不在配置的 {expected} 范围内"

        elif field == "status" and op == "in":
            status_map = {
                "opportunity": {"FOLLOWING": 0, "WON": 1, "LOST": 2},
                "customer": {"FOLLOWING": 0, "WON": 1, "LOST": 2, "INACTIVE": 3},
            }.get(object_type)
            actual_st = trigger_ctx.get("status")
            if status_map is not None:
                allowed_nums = {status_map.get(str(v)) for v in (expected or [])}
                if actual_st not in allowed_nums:
                    return False, "对象状态不满足条件"
            elif actual_st is not None and str(actual_st) not in {str(v) for v in (expected or [])}:
                return False, f"对象状态 {actual_st} 不满足条件"

        elif field == "current_stage_entered_at" and op == "older_than_days":
            raw = trigger_ctx.get("stage_entered_at")
            if not raw:
                return False, "商机缺少当前阶段进入时间"
            dt = datetime.fromisoformat(str(raw))
            if (now.date() - dt.date()).days < int(expected or 0):
                return False, f"当前阶段停留不足 {expected} 天"

        elif field == "due_date" and op == "older_than_days":
            raw = trigger_ctx.get("due_date")
            if not raw:
                return False, "回款计划缺少到期日期"
            due_d = date.fromisoformat(str(raw)[:10])
            if (now.date() - due_d).days < int(expected or 0):
                return False, f"距离到期日不足 {expected} 天"

        elif field == "last_effective_activity_at" and op == "is_empty":
            cust_id = trigger_ctx.get("customer_id")
            entered_raw = trigger_ctx.get("stage_entered_at")
            if cust_id and entered_raw:
                entered_dt = datetime.fromisoformat(str(entered_raw))
                recent = (
                    db.query(CustomerActivity.id)
                    .filter(
                        CustomerActivity.team_id == team_id,
                        CustomerActivity.customer_id == int(cust_id),
                        CustomerActivity.occurred_at >= entered_dt,
                    )
                    .first()
                )
                if recent is not None:
                    return False, "进入当前阶段后已有新的有效客户动态"

    return True, "全部条件已满足"


def _upsert_step(
    db: Session,
    *,
    run: AutomationRun,
    step_index: int,
    step_key: str,
    step_kind: str,
    title: str,
    status: str,
    input_json: dict[str, Any] | None = None,
    output_json: dict[str, Any] | None = None,
    error_message: str | None = None,
    elapsed_ms: int | None = None,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
) -> AutomationRunStep:
    row = (
        db.query(AutomationRunStep)
        .filter(AutomationRunStep.run_id == run.id, AutomationRunStep.step_index == step_index)
        .first()
    )
    now = business_now()
    if row is None:
        row = AutomationRunStep(
            team_id=int(run.team_id),
            run_id=int(run.id),
            step_index=step_index,
            step_key=step_key,
            step_kind=step_kind,
            title=title[:120],
            status=status,
            input_json=input_json,
            output_json=output_json,
            error_message=error_message,
            elapsed_ms=elapsed_ms,
            started_at=started_at or now,
            finished_at=finished_at,
            created_time=now,
        )
    else:
        row.status = status
        if input_json is not None:
            row.input_json = input_json
        if output_json is not None:
            row.output_json = output_json
        row.error_message = error_message
        if elapsed_ms is not None:
            row.elapsed_ms = elapsed_ms
        if finished_at is not None:
            row.finished_at = finished_at
    db.add(row)
    db.flush()
    return row


def _create_run_record(
    db: Session,
    *,
    automation: Automation,
    version: AutomationVersion | None,
    event: AutomationEvent | None,
    event_key: str,
    trigger_source: str,
    dry_run: bool,
    object_type: str | None,
    object_id: str | None,
    object_public_id: str | None,
    object_name: str | None,
    config_snapshot: dict[str, Any] | None = None,
) -> AutomationRun:
    existing = (
        db.query(AutomationRun)
        .filter(AutomationRun.automation_id == automation.id, AutomationRun.event_key == event_key)
        .first()
    )
    if existing is not None:
        return existing

    now = business_now()
    quota_err = _check_team_quota(db, team_id=int(automation.team_id), dry_run=dry_run)
    run = AutomationRun(
        team_id=int(automation.team_id),
        automation_id=int(automation.id),
        version_id=int(version.id) if version is not None else None,
        version_number=int(version.version) if version is not None else int(automation.current_version or 0),
        event_id=int(event.id) if event is not None else None,
        event_key=event_key[:200],
        trigger_source=trigger_source,
        dry_run=dry_run,
        object_type=object_type,
        object_id=object_id,
        object_public_id=object_public_id,
        object_name=object_name[:255] if isinstance(object_name, str) else None,
        status=AutomationRunStatus.FAILED if quota_err else AutomationRunStatus.QUEUED,
        error_code="LIMIT_EXCEEDED" if quota_err else None,
        error_message=quota_err,
        error_retryable=False,
        error_suggestion="请稍后重试，或在团队系统配置中调整并发/每日运行上限。" if quota_err else None,
        summary_text=f"失败 · {quota_err}" if quota_err else "排队中",
        config_snapshot_json=config_snapshot,
        finished_at=now if quota_err else None,
        created_time=now,
        updated_time=now,
    )
    try:
        with db.begin_nested():
            db.add(run)
            db.flush()
    except IntegrityError:
        found = (
            db.query(AutomationRun)
            .filter(AutomationRun.automation_id == automation.id, AutomationRun.event_key == event_key)
            .one()
        )
        return found
    if not dry_run:
        automation.last_run_id = int(run.id)
        db.add(automation)
    db.commit()
    db.refresh(run)
    return run


def claim_run_lease(db: Session, *, run_id: int) -> tuple[AutomationRun | None, str | None]:
    settings = get_settings()
    now = business_now()
    run = db.query(AutomationRun).filter(AutomationRun.id == run_id).populate_existing().with_for_update().one_or_none()
    if run is None:
        return None, None
    if run.status in AutomationRunStatus.TERMINAL or run.status == AutomationRunStatus.WAITING_CONFIRMATION:
        return None, None
    if run.status == AutomationRunStatus.RUNNING and run.lease_expires_at and run.lease_expires_at > now:
        return None, None
    if run.next_attempt_at and run.next_attempt_at > now:
        return None, None

    token = uuid4().hex
    run.status = AutomationRunStatus.RUNNING
    run.attempt_count = int(run.attempt_count or 0) + 1
    run.lease_token = token
    run.lease_expires_at = now + timedelta(seconds=max(30, settings.AUTOMATION_LEASE_SECONDS))
    run.started_at = run.started_at or now
    run.updated_time = now
    db.add(run)
    db.commit()
    db.refresh(run)
    return run, token


async def execute_run(
    db: Session,
    *,
    run_id: int,
    agent_runner: AutomationAgentRunner | None = None,
) -> AutomationRun | None:
    """Execute one queued/retryable/expired-lease run with durable per-step checkpointing."""
    run, lease_token = claim_run_lease(db, run_id=run_id)
    if run is None or lease_token is None:
        return None

    started_mono = monotonic()
    now = business_now()
    team_id = int(run.team_id)
    automation = db.query(Automation).filter(Automation.id == run.automation_id, Automation.team_id == team_id).one()

    # Verify owner validity before running (Q1=A); auto-pause & alert admins if invalid.
    valid_owner, invalid_reason = is_owner_valid_for_execution(db, team_id=team_id, owner_id=int(automation.owner_id))
    if not valid_owner:
        pause_automation(db, automation=automation, user_id=int(automation.owner_id), reason=invalid_reason)
        admins = find_team_automation_admins(db, team_id)
        if admins and not run.dry_run:
            try:
                await feishu_notification_service.notify_markdown_card(
                    db,
                    team_id,
                    admins,
                    title=f"自动化已自动暂停：{automation.name}",
                    markdown=f"原因：{invalid_reason}。\n请前往「设置 → 自动化」转交负责人后重新启用。",
                    template="orange",
                )
            except Exception:
                logger.exception("负责人失效暂停通知发送失败: automation_id=%s", automation.id)
        run.status = AutomationRunStatus.FAILED
        run.error_code = "OWNER_INVALID"
        run.error_message = invalid_reason
        run.error_retryable = False
        run.error_suggestion = "请在自动化详情页转交负责人为有效团队成员后重新启用。"
        run.summary_text = f"失败 · {invalid_reason}"
        run.lease_token = None
        run.lease_expires_at = None
        run.finished_at = business_now()
        run.elapsed_ms = max(1, int((monotonic() - started_mono) * 1000))
        db.add(run)
        db.commit()
        return run

    if run.version_id is not None:
        version = db.query(AutomationVersion).filter(AutomationVersion.id == run.version_id).first()
        config = dict(version.config_json or {}) if version else dict(automation.draft_config_json or {})
    elif run.config_snapshot_json:
        config = dict(run.config_snapshot_json)
    else:
        config = dict(automation.draft_config_json or {})

    event_row = db.query(AutomationEvent).filter(AutomationEvent.id == run.event_id).first() if run.event_id else None
    event_payload = dict(event_row.payload_json or {}) if event_row else {}
    trigger_ctx, recipient_ctx, links = _build_trigger_context(
        db,
        team_id=team_id,
        object_type=run.object_type,
        object_id=run.object_id,
        event_payload=event_payload,
    )

    existing_steps = {
        int(s.step_index): s for s in db.query(AutomationRunStep).filter(AutomationRunStep.run_id == run.id).all()
    }

    # Step 0: trigger record
    if 0 not in existing_steps or existing_steps[0].status != AutomationStepStatus.COMPLETED:
        _upsert_step(
            db,
            run=run,
            step_index=0,
            step_key="trigger",
            step_kind="trigger",
            title="触发接收",
            status=AutomationStepStatus.COMPLETED,
            input_json={"trigger_source": run.trigger_source, "dry_run": bool(run.dry_run)},
            output_json={"object_type": run.object_type, "object_name": run.object_name, "event_key": run.event_key},
            elapsed_ms=1,
            finished_at=now,
        )
        db.commit()

    # Step 1: condition check
    if 1 not in existing_steps or existing_steps[1].status != AutomationStepStatus.COMPLETED:
        passed, cond_reason = _evaluate_conditions(db, team_id=team_id, config=config, trigger_ctx=trigger_ctx, now=now)
        _upsert_step(
            db,
            run=run,
            step_index=1,
            step_key="condition",
            step_kind="condition",
            title="条件判断",
            status=AutomationStepStatus.COMPLETED if passed else AutomationStepStatus.SKIPPED,
            input_json={"conditions": config.get("conditions") or []},
            output_json={"passed": passed, "reason": cond_reason},
            elapsed_ms=1,
            finished_at=business_now(),
        )
        if not passed:
            run.status = AutomationRunStatus.SKIPPED
            run.summary_text = f"已跳过 · {cond_reason}"
            run.lease_token = None
            run.lease_expires_at = None
            run.finished_at = business_now()
            run.elapsed_ms = max(1, int((monotonic() - started_mono) * 1000))
            run.context_json = {"links": links}
            db.add(run)
            db.commit()
            return run
        db.commit()

    # Analysis steps (1-3 steps); notifications & confirmations happen once after all analysis completes (O8).
    step_configs = list(config.get("steps") or [])
    limits = get_team_automation_limits(db, team_id)
    runner = agent_runner or AutomationAgentRunner()

    aggregated_conclusions: list[str] = []
    aggregated_evidence: list[dict[str, Any]] = []
    aggregated_drafts: list[str] = []
    aggregated_writes: list[dict[str, Any]] = []
    total_steps_used = 0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost = Decimal("0.0000")

    for offset, step_cfg in enumerate(step_configs):
        step_idx = 2 + offset
        prev = existing_steps.get(step_idx)
        if prev is not None and prev.status == AutomationStepStatus.COMPLETED:
            out = prev.output_json or {}
            if out.get("conclusion"):
                aggregated_conclusions.append(str(out["conclusion"]))
            aggregated_evidence.extend(out.get("evidence") or [])
            if out.get("draft_summary"):
                aggregated_drafts.append(str(out["draft_summary"]))
            aggregated_writes.extend(out.get("proposed_writes") or [])
            continue

        step_started = monotonic()
        skind = str(step_cfg.get("kind") or "fixed_notify")
        stitle = str(step_cfg.get("title") or ("Agent 分析" if skind == "agent" else "固定通知组装"))
        if skind == "fixed_notify":
            tpl = str(step_cfg.get("message_template") or f"自动化「{automation.name}」已触发。")
            conclusion = tpl
            if trigger_ctx.get("contract_name"):
                conclusion = f"合同「{trigger_ctx['contract_name']}」：{tpl}"
            elif run.object_name:
                conclusion = f"{run.object_name}：{tpl}"
            aggregated_conclusions.append(conclusion)
            _upsert_step(
                db,
                run=run,
                step_index=step_idx,
                step_key=str(step_cfg.get("key") or f"step_{offset + 1}"),
                step_kind="fixed_notify",
                title=stitle,
                status=AutomationStepStatus.COMPLETED,
                input_json={"template": tpl},
                output_json={"conclusion": conclusion, "evidence": [], "proposed_writes": []},
                elapsed_ms=max(1, int((monotonic() - step_started) * 1000)),
                finished_at=business_now(),
            )
            db.commit()
            continue

        # Agent step
        try:
            agent_res: AutomationAgentResult = await runner.run(
                db,
                team_id=team_id,
                owner_id=int(automation.owner_id),
                run_public_id=str(run.public_id),
                goal=str(step_cfg.get("goal") or ""),
                allowed_tools=list(step_cfg.get("tools") or []),
                allowed_writes=list(config.get("allowed_writes") or []),
                trigger_context=trigger_ctx,
                max_steps=min(int(step_cfg.get("max_steps") or limits.max_steps), limits.max_steps),
                timeout_seconds=limits.timeout_seconds,
                cost_limit=min(float(step_cfg.get("cost_limit") or limits.cost_limit), limits.cost_limit),
            )
        except AutomationAgentError as exc:
            _handle_run_failure(
                db,
                run=run,
                step_index=step_idx,
                step_key=str(step_cfg.get("key") or f"step_{offset + 1}"),
                step_kind="agent",
                title=stitle,
                code=exc.code,
                message=str(exc),
                retryable=exc.retryable,
                suggestion=exc.suggestion,
                started_mono=started_mono,
                links=links,
            )
            return run

        total_steps_used += agent_res.step_count
        total_prompt_tokens += agent_res.prompt_tokens
        total_completion_tokens += agent_res.completion_tokens
        total_cost += agent_res.estimated_cost
        aggregated_conclusions.append(agent_res.conclusion)
        aggregated_evidence.extend(agent_res.evidence)
        if agent_res.draft_summary:
            aggregated_drafts.append(agent_res.draft_summary)
        aggregated_writes.extend(agent_res.proposed_writes)

        _upsert_step(
            db,
            run=run,
            step_index=step_idx,
            step_key=str(step_cfg.get("key") or f"step_{offset + 1}"),
            step_kind="agent",
            title=stitle,
            status=AutomationStepStatus.COMPLETED,
            input_json={"goal": str(step_cfg.get("goal") or ""), "tools": list(step_cfg.get("tools") or [])},
            output_json={
                "conclusion": agent_res.conclusion,
                "evidence": agent_res.evidence,
                "draft_summary": agent_res.draft_summary,
                "proposed_writes": agent_res.proposed_writes,
                "tool_calls": agent_res.tool_calls,
                "dropped_items": agent_res.dropped_items,
                "step_count": agent_res.step_count,
                "estimated_cost": f"{agent_res.estimated_cost:.4f}",
            },
            elapsed_ms=max(1, int((monotonic() - step_started) * 1000)),
            finished_at=business_now(),
        )
        db.commit()

    # Confirmation step (unified after all analysis steps complete - O8)
    confirm_step_idx = 2 + len(step_configs)
    created_cards: list[AutomationConfirmation] = []
    confirmer_tokens = list(config.get("confirmers") or [])
    confirmer_user_ids = resolve_recipient_user_ids(
        db, team_id=team_id, tokens=confirmer_tokens, context_values=recipient_ctx
    )
    if aggregated_writes:
        if run.dry_run:
            _upsert_step(
                db,
                run=run,
                step_index=confirm_step_idx,
                step_key="confirm_preview",
                step_kind="confirm",
                title="写入动作预览（试运行不生成确认）",
                status=AutomationStepStatus.COMPLETED,
                output_json={"dry_run": True, "proposed_writes": aggregated_writes, "confirmers": confirmer_user_ids},
                elapsed_ms=1,
                finished_at=business_now(),
            )
        else:
            for item in aggregated_writes:
                card = create_confirmation_card(
                    db,
                    team_id=team_id,
                    automation_id=int(automation.id),
                    run_id=int(run.id),
                    step_index=confirm_step_idx,
                    write_key=str(item["write_key"]),
                    target_type=str(item.get("target_type") or "customer"),
                    target_id=int(item["target_id"]),
                    target_public_id=item.get("target_public_id"),
                    target_name=str(item.get("target_name") or run.object_name or "目标对象"),
                    payload=dict(item.get("payload") or {}),
                    evidence=aggregated_evidence,
                    confirmer_tokens=confirmer_tokens,
                    confirmer_user_ids=confirmer_user_ids,
                )
                created_cards.append(card)
            _upsert_step(
                db,
                run=run,
                step_index=confirm_step_idx,
                step_key="confirm",
                step_kind="confirm",
                title="生成待确认写入卡",
                status=AutomationStepStatus.WAITING_CONFIRMATION,
                output_json={
                    "confirmation_public_ids": [c.public_id for c in created_cards],
                    "count": len(created_cards),
                },
                elapsed_ms=1,
                finished_at=business_now(),
            )
        db.commit()

    # Notification step (idempotent: skips if already notified)
    notify_step_idx = confirm_step_idx + (1 if aggregated_writes else 0)
    prev_notify = existing_steps.get(notify_step_idx)
    recipient_user_ids = resolve_recipient_user_ids(
        db, team_id=team_id, tokens=list(config.get("recipients") or []), context_values=recipient_ctx
    )
    conclusion_text = "\n\n".join(aggregated_conclusions) or "已完成分析。"
    evidence_lines = [f"{e.get('title', '')}（{e.get('detail', '')}）".strip("（）") for e in aggregated_evidence]
    notified_count = 0

    if run.dry_run:
        _upsert_step(
            db,
            run=run,
            step_index=notify_step_idx,
            step_key="notify_preview",
            step_kind="notify",
            title="通知预览（试运行不实际发送）",
            status=AutomationStepStatus.COMPLETED,
            output_json={"dry_run": True, "recipient_user_ids": recipient_user_ids, "conclusion": conclusion_text},
            elapsed_ms=1,
            finished_at=business_now(),
        )
    elif prev_notify is None or not (prev_notify.output_json or {}).get("notified"):
        first_confirm_path = f"/automation-confirm/{created_cards[0].public_id}" if created_cards else None
        run_path = f"/settings/automation/{automation.public_id}/runs/{run.public_id}"
        try:
            receipt = await send_automation_notification(
                db,
                team_id=team_id,
                user_ids=recipient_user_ids,
                automation_name=str(automation.name),
                trigger_summary=f"{run.object_name or automation.name}",
                conclusion=conclusion_text,
                evidence_lines=evidence_lines,
                run_path=run_path,
                confirm_path=first_confirm_path,
            )
            notified_count = int(receipt.get("success", 0))
            _upsert_step(
                db,
                run=run,
                step_index=notify_step_idx,
                step_key="notify",
                step_kind="notify",
                title="发送飞书卡片通知",
                status=AutomationStepStatus.COMPLETED,
                input_json={"recipient_user_ids": recipient_user_ids},
                output_json={"notified": True, "receipt": receipt},
                elapsed_ms=1,
                finished_at=business_now(),
            )
        except Exception as exc:
            _handle_run_failure(
                db,
                run=run,
                step_index=notify_step_idx,
                step_key="notify",
                step_kind="notify",
                title="发送飞书卡片通知",
                code="NOTIFY_FAILED",
                message=f"飞书卡片发送失败：{exc}",
                retryable=True,
                suggestion="飞书接口暂时异常，系统将自动退避重试。",
                started_mono=started_mono,
                links=links,
            )
            return run
    else:
        notified_count = int(((prev_notify.output_json or {}).get("receipt") or {}).get("success", 0))

    run.step_count = total_steps_used
    run.prompt_tokens = total_prompt_tokens
    run.completion_tokens = total_completion_tokens
    run.estimated_cost = total_cost
    run.notified_count = notified_count
    run.pending_confirmations_count = len(created_cards)
    run.lease_token = None
    run.lease_expires_at = None
    run.elapsed_ms = max(1, int((monotonic() - started_mono) * 1000))
    run.context_json = {
        "conclusion": conclusion_text,
        "draft_summary": "\n".join(aggregated_drafts),
        "evidence": aggregated_evidence,
        "links": links,
    }
    if created_cards and not run.dry_run:
        run.status = AutomationRunStatus.WAITING_CONFIRMATION
        run.summary_text = f"等待确认 · {len(created_cards)} 项"
    else:
        run.status = AutomationRunStatus.COMPLETED
        run.finished_at = business_now()
        if run.dry_run:
            run.summary_text = "试运行完成（未发送通知、未写入 CRM）"
        else:
            run.summary_text = f"成功 · 已通知 {notified_count} 人"
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def _handle_run_failure(
    db: Session,
    *,
    run: AutomationRun,
    step_index: int,
    step_key: str,
    step_kind: str,
    title: str,
    code: str,
    message: str,
    retryable: bool,
    suggestion: str,
    started_mono: float,
    links: list[dict[str, str]],
) -> None:
    settings = get_settings()
    now = business_now()
    _upsert_step(
        db,
        run=run,
        step_index=step_index,
        step_key=step_key,
        step_kind=step_kind,
        title=title,
        status=AutomationStepStatus.FAILED,
        error_message=message,
        finished_at=now,
    )
    max_total_attempts = 1 + max(0, settings.AUTOMATION_MAX_RETRIES)
    can_retry_again = retryable and int(run.attempt_count or 1) < max_total_attempts
    if can_retry_again:
        backoff_idx = min(max(0, int(run.attempt_count or 1) - 1), len(settings.AUTOMATION_RETRY_BACKOFF_SECONDS) - 1)
        delay = settings.AUTOMATION_RETRY_BACKOFF_SECONDS[backoff_idx]
        run.status = AutomationRunStatus.QUEUED
        run.next_attempt_at = now + timedelta(seconds=delay)
        run.summary_text = f"待重试（第 {run.attempt_count} 次失败）· {message[:80]}"
    else:
        run.status = AutomationRunStatus.FAILED
        run.next_attempt_at = None
        run.finished_at = now
        run.summary_text = f"失败 · {message[:80]}"
    run.error_code = code
    run.error_message = message
    run.error_retryable = retryable
    run.error_suggestion = suggestion
    run.lease_token = None
    run.lease_expires_at = None
    run.elapsed_ms = max(1, int((monotonic() - started_mono) * 1000))
    run.context_json = {"links": links}
    db.add(run)
    db.commit()


async def trigger_manual_or_dry_run(
    db: Session,
    *,
    automation: Automation,
    dry_run: bool,
    object_type: str | None = None,
    object_id: str | None = None,
    agent_runner: AutomationAgentRunner | None = None,
) -> AutomationRun:
    """Trigger an immediate dry-run or manual real run (Q5=A)."""
    version = None if dry_run else _latest_published_version(db, automation)
    if not dry_run and version is None:
        raise ValueError("尚未发布版本，请先发布后再点击「立即运行」")
    if dry_run:
        config = dict(automation.draft_config_json or {})
    else:
        assert version is not None
        config = dict(version.config_json or {})
    resolved_type = object_type or str(config.get("object_type") or "")
    event_key = f"{'dry' if dry_run else 'manual'}:{uuid4().hex}"
    run = _create_run_record(
        db,
        automation=automation,
        version=version,
        event=None,
        event_key=event_key,
        trigger_source="dry_run" if dry_run else "manual",
        dry_run=dry_run,
        object_type=resolved_type,
        object_id=object_id,
        object_public_id=None,
        object_name=f"{resolved_type}#{object_id}" if object_id else automation.name,
        config_snapshot=config if dry_run else None,
    )
    if run.status == AutomationRunStatus.QUEUED:
        executed = await execute_run(db, run_id=int(run.id), agent_runner=agent_runner)
        if executed is not None:
            return executed
    return run


async def consume_pending_events(db: Session, *, limit: int = 20) -> int:
    """Match pending inbox events to published event-triggered automations and enqueue runs."""
    now = business_now()
    events = (
        db.query(AutomationEvent)
        .filter(
            AutomationEvent.status == AutomationEventStatus.PENDING,
            or_(AutomationEvent.next_process_at.is_(None), AutomationEvent.next_process_at <= now),
        )
        .order_by(AutomationEvent.id.asc())
        .limit(limit)
        .all()
    )
    created_runs = 0
    for ev in events:
        if ev.automation_id is not None:
            automations = (
                db.query(Automation)
                .filter(
                    Automation.id == ev.automation_id,
                    Automation.team_id == ev.team_id,
                    Automation.status == AutomationStatus.PUBLISHED,
                    Automation.enabled.is_(True),
                )
                .all()
            )
        else:
            automations = (
                db.query(Automation)
                .filter(
                    Automation.team_id == ev.team_id,
                    Automation.status == AutomationStatus.PUBLISHED,
                    Automation.enabled.is_(True),
                )
                .all()
            )
        for auto in automations:
            ver = _latest_published_version(db, auto)
            if ver is None:
                continue
            cfg = ver.config_json or {}
            trig = cfg.get("trigger") or {}
            if ev.source_kind == "event":
                if trig.get("kind") != "event":
                    continue
                if ev.event_type not in set(trig.get("event_types") or []):
                    continue
            elif ev.automation_id is None:
                continue
            _create_run_record(
                db,
                automation=auto,
                version=ver,
                event=ev,
                event_key=str(ev.event_key),
                trigger_source=str(ev.source_kind),
                dry_run=False,
                object_type=ev.object_type,
                object_id=ev.object_id,
                object_public_id=ev.object_public_id,
                object_name=ev.object_name,
            )
            created_runs += 1
        ev.status = AutomationEventStatus.PROCESSED
        ev.processed_at = now
        db.add(ev)
        db.commit()
    return created_runs


async def recover_pending_runs(
    db: Session,
    *,
    limit: int = 20,
    agent_runner: AutomationAgentRunner | None = None,
) -> int:
    """Claim and run queued, retry-due, or lease-expired automation runs."""
    now = business_now()
    candidates = (
        db.query(AutomationRun.id)
        .filter(
            or_(
                and_(
                    AutomationRun.status == AutomationRunStatus.QUEUED,
                    or_(AutomationRun.next_attempt_at.is_(None), AutomationRun.next_attempt_at <= now),
                ),
                and_(
                    AutomationRun.status == AutomationRunStatus.RUNNING,
                    AutomationRun.lease_expires_at.is_not(None),
                    AutomationRun.lease_expires_at <= now,
                ),
            )
        )
        .order_by(AutomationRun.id.asc())
        .limit(limit)
        .all()
    )
    processed = 0
    for (run_id,) in candidates:
        res = await execute_run(db, run_id=int(run_id), agent_runner=agent_runner)
        if res is not None:
            processed += 1
    return processed


async def scan_due_scheduled_automations(
    db: Session,
    *,
    now: datetime | None = None,
) -> int:
    """Periodic 15-minute scan for published scheduled automations (O6 / O7 / Q7=A)."""
    current = now or business_now()
    automations = (
        db.query(Automation)
        .filter(
            Automation.status == AutomationStatus.PUBLISHED,
            Automation.enabled.is_(True),
        )
        .order_by(Automation.id.asc())
        .all()
    )
    enqueued = 0
    for auto in automations:
        ver = _latest_published_version(db, auto)
        if ver is None:
            continue
        cfg = dict(ver.config_json or {})
        trig = cfg.get("trigger") or {}
        if trig.get("kind") != "schedule":
            continue

        if auto.template_key == "scheduled_reminder":
            enqueued += await execute_scheduled_reminder_automation(
                db,
                automation=auto,
                version_id=int(ver.id),
                version_number=int(ver.version),
                config=cfg,
                now=current,
            )
            continue

        freq = str(trig.get("frequency") or "daily")
        if freq == "weekly" and current.weekday() != int(trig.get("weekday") or 0):
            continue
        time_str = str(trig.get("time") or "09:00")
        hour, minute = (int(p) for p in time_str.split(":"))
        if current < datetime.combine(current.date(), time(hour, minute)):
            continue

        team_id = int(auto.team_id)
        day_slot = current.date().isoformat()

        if auto.template_key == "opportunity_stage_stagnant":
            days = 3
            for c in cfg.get("conditions") or []:
                if c.get("field") == "current_stage_entered_at" and c.get("operator") == "older_than_days":
                    days = int(c.get("value") or 3)
            cutoff = current - timedelta(days=days)
            opps = (
                db.query(Opportunity)
                .filter(
                    Opportunity.team_id == team_id,
                    Opportunity.status == 0,
                    Opportunity.current_stage_entered_at.is_not(None),
                    Opportunity.current_stage_entered_at <= cutoff,
                )
                .all()
            )
            for opp in opps:
                anchor = opp.current_stage_entered_at.isoformat() if opp.current_stage_entered_at else day_slot
                ek = f"sched:{auto.id}:opp:{opp.id}:{anchor}"
                if enqueue_in_transaction(
                    db,
                    team_id=team_id,
                    event_key=ek,
                    source_kind="schedule",
                    event_type="opportunity_stage_stagnant",
                    automation_id=int(auto.id),
                    object_type="opportunity",
                    object_id=int(opp.id),
                    object_public_id=opp.public_id,
                    object_name=opp.opportunity_name,
                ):
                    enqueued += 1
            db.commit()

        elif auto.template_key == "payment_overdue_collection":
            # Q7=A: evaluate overdue strictly by due_date < today without mutating PaymentPlan.status.
            plans = (
                db.query(PaymentPlan)
                .filter(
                    PaymentPlan.team_id == team_id,
                    PaymentPlan.status.in_(["PENDING", "PARTIAL", "OVERDUE"]),
                    PaymentPlan.due_date.is_not(None),
                    PaymentPlan.due_date < current.date(),
                )
                .all()
            )
            for plan in plans:
                anchor = plan.due_date.isoformat() if plan.due_date else day_slot
                ek = f"sched:{auto.id}:plan:{plan.id}:{anchor}"
                if enqueue_in_transaction(
                    db,
                    team_id=team_id,
                    event_key=ek,
                    source_kind="schedule",
                    event_type="payment_overdue_collection",
                    automation_id=int(auto.id),
                    object_type="payment_plan",
                    object_id=int(plan.id),
                    object_name=f"回款计划 #{plan.id}",
                ):
                    enqueued += 1
            db.commit()

        elif auto.template_key == "weekly_customer_brief":
            # O6 / Q8=A: aggregate per owner so each sales rep gets 1 consolidated Monday briefing.
            week_key = f"{current.isocalendar().year}-W{current.isocalendar().week:02d}"
            week_ago = current - timedelta(days=7)
            opp_custs = {
                int(r[0])
                for r in db.query(Opportunity.customer_id)
                .filter(Opportunity.team_id == team_id, Opportunity.status == 0)
                .all()
            }
            act_custs = {
                int(r[0])
                for r in db.query(CustomerActivity.customer_id)
                .filter(
                    CustomerActivity.team_id == team_id,
                    CustomerActivity.customer_id.is_not(None),
                    CustomerActivity.occurred_at >= week_ago,
                )
                .all()
            }
            overdue_custs = {
                int(r[0])
                for r in db.query(Contract.customer_id)
                .join(PaymentPlan, PaymentPlan.contract_id == Contract.id)
                .filter(
                    PaymentPlan.team_id == team_id,
                    PaymentPlan.status.in_(["PENDING", "PARTIAL", "OVERDUE"]),
                    PaymentPlan.due_date < current.date(),
                )
                .all()
            }
            hit_ids = opp_custs | act_custs | overdue_custs
            if hit_ids:
                customers = db.query(Customer).filter(Customer.team_id == team_id, Customer.id.in_(hit_ids)).all()
                by_owner: dict[str, list[dict[str, Any]]] = {}
                for cust in customers:
                    if cust.owner_id:
                        by_owner.setdefault(str(cust.owner_id), []).append(
                            {"id": int(cust.id), "public_id": cust.public_id, "name": cust.account_name}
                        )
                for owner_uid, cust_list in by_owner.items():
                    owner_user = (
                        db.query(User).filter(User.id == int(owner_uid)).first() if owner_uid.isdigit() else None
                    )
                    owner_name = owner_user.name if owner_user else f"负责人#{owner_uid}"
                    ek = f"sched:{auto.id}:brief:{owner_uid}:{week_key}"
                    if enqueue_in_transaction(
                        db,
                        team_id=team_id,
                        event_key=ek,
                        source_kind="schedule",
                        event_type="weekly_customer_brief",
                        automation_id=int(auto.id),
                        object_type="owner_brief",
                        object_id=owner_uid,
                        object_name=f"{owner_name} 周度客户简报（{len(cust_list)} 家客户）",
                        payload={"owner_id": owner_uid, "week": week_key, "customers": cust_list},
                    ):
                        enqueued += 1
                db.commit()

    return enqueued


def cleanup_expired_runs(db: Session, *, now: datetime | None = None) -> int:
    """Delete runs older than retention days (default 90), keeping runs with PENDING confirmations (Q11=A)."""
    settings = get_settings()
    current = now or business_now()
    cutoff = current - timedelta(days=max(1, settings.AUTOMATION_RETENTION_DAYS))

    pending_run_ids = {
        int(row[0])
        for row in db.query(AutomationConfirmation.run_id)
        .filter(AutomationConfirmation.status == AutomationConfirmationStatus.PENDING)
        .distinct()
        .all()
    }
    query = db.query(AutomationRun).filter(AutomationRun.created_time < cutoff)
    if pending_run_ids:
        query = query.filter(~AutomationRun.id.in_(pending_run_ids))
    stale_runs = query.all()
    if not stale_runs:
        return 0
    stale_ids = [int(r.id) for r in stale_runs]
    # Detach last_run_id pointers on definitions before deleting stale runs.
    db.query(Automation).filter(Automation.last_run_id.in_(stale_ids)).update(
        {Automation.last_run_id: None}, synchronize_session=False
    )
    for run in stale_runs:
        db.delete(run)
    db.commit()
    logger.info(
        "自动化运行记录清理完成：已清理 %s 条超过 %s 天的记录", len(stale_ids), settings.AUTOMATION_RETENTION_DAYS
    )
    return len(stale_ids)


async def run_recovery_tick(db: Session, *, limit: int = 20) -> dict[str, int]:
    """Single recovery cycle: expire overdue confirmations, consume inbox events, execute runs, clean stale."""
    expired = expire_overdue_confirmations(db)
    enqueued = await consume_pending_events(db, limit=limit)
    executed = await recover_pending_runs(db, limit=limit)
    cleaned = cleanup_expired_runs(db)
    return {
        "expired_confirmations": expired,
        "enqueued_runs": enqueued,
        "executed_runs": executed,
        "cleaned_runs": cleaned,
    }
