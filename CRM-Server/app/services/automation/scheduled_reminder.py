"""Scheduled reminder evaluator preserving legacy v1/v2 semantics & waterline deduplication (O2 / O7 / T12)."""
# ruff: noqa: RUF001 -- Chinese reminder templates use native punctuation.

from __future__ import annotations

from datetime import date, datetime, time
from hashlib import sha256
from typing import TYPE_CHECKING, Any

from app.models.approval import Approval
from app.models.automation import (
    Automation,
    AutomationEvent,
    AutomationEventStatus,
    AutomationRun,
    AutomationRunStatus,
    AutomationRunStep,
    AutomationStepStatus,
)
from app.models.contract import Contract
from app.models.customer import Customer
from app.models.customer_activity import CustomerActivity
from app.models.customer_license import CustomerLicense
from app.models.deal_journey import CustomerDealJourney, CustomerDealJourneyEvent, DealJourneyEventType
from app.models.lead import Lead
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan
from app.models.product import Product
from app.models.sales_commitment import FollowUpTask
from app.services.automation.notifications import resolve_recipient_user_ids, send_automation_notification
from app.services.automation.templates import V2_DATE_FIELDS, V2_OWNER_FIELDS
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from sqlalchemy.orm import Session

    DeliverFn = Callable[[int, list[int], str, str], Awaitable[dict[str, int]]]
V2_MODELS: dict[str, Any] = {
    "business_journey": CustomerDealJourney,
    "opportunity": Opportunity,
    "customer": Customer,
    "lead": Lead,
    "follow_up_task": FollowUpTask,
    "approval": Approval,
    "payment_plan": PaymentPlan,
}
V2_NUMERIC_STATUSES: dict[str, dict[str, int]] = {
    "opportunity": {"FOLLOWING": 0, "WON": 1, "LOST": 2},
    "customer": {"FOLLOWING": 0, "WON": 1, "LOST": 2, "INACTIVE": 3},
    "lead": {"NEW": 0, "FOLLOWING": 1, "CONVERTED": 2, "INVALID": 3},
}
EFFECTIVE_JOURNEY_EVENTS = {
    DealJourneyEventType.OPPORTUNITY_CREATED,
    DealJourneyEventType.OPPORTUNITY_APPROVED,
    DealJourneyEventType.OPPORTUNITY_STAGE_CHANGED,
    DealJourneyEventType.OPPORTUNITY_WON,
    DealJourneyEventType.OPPORTUNITY_LOST,
    DealJourneyEventType.CONTRACT_CREATED,
    DealJourneyEventType.CONTRACT_SIGNED,
    DealJourneyEventType.PAYMENT_PLAN_CREATED,
    DealJourneyEventType.PAYMENT_RECEIVED,
    DealJourneyEventType.PAYMENT_CONFIRMED,
    DealJourneyEventType.INVOICE_APPLIED,
    DealJourneyEventType.INVOICE_ISSUED,
    DealJourneyEventType.ACTIVITY_ADDED,
    DealJourneyEventType.FOLLOW_UP_ADDED,
}


def _render_template(template: str, values: dict[str, str]) -> str:
    rendered = template
    for key, val in values.items():
        rendered = rendered.replace("{" + key + "}", val)
    return rendered


def _latest_activity_at(db: Session, team_id: int, customer_id: int) -> datetime | None:
    row = (
        db.query(CustomerActivity.occurred_at)
        .filter(CustomerActivity.team_id == team_id, CustomerActivity.customer_id == customer_id)
        .order_by(CustomerActivity.occurred_at.desc())
        .first()
    )
    return row[0] if row else None


def _latest_effective_journey_event(db: Session, team_id: int, journey_id: int) -> CustomerDealJourneyEvent | None:
    return (
        db.query(CustomerDealJourneyEvent)
        .filter(
            CustomerDealJourneyEvent.team_id == team_id,
            CustomerDealJourneyEvent.deal_journey_id == journey_id,
            CustomerDealJourneyEvent.event_type.in_(EFFECTIVE_JOURNEY_EVENTS),
        )
        .order_by(CustomerDealJourneyEvent.event_time.desc(), CustomerDealJourneyEvent.id.desc())
        .first()
    )


def _extract_object_values(
    db: Session,
    *,
    team_id: int,
    object_type: str,
    obj: Any,  # noqa: ANN401
    needed_fields: set[str],
    license_row: CustomerLicense | None = None,
    product_name: str = "",
) -> tuple[dict[str, Any], dict[str, str]] | None:
    values: dict[str, Any] = {"status": getattr(obj, "status", None)}
    msg: dict[str, str] = {}

    if object_type == "business_journey":
        customer = db.query(Customer).filter(Customer.id == obj.customer_id, Customer.team_id == team_id).first()
        opp = (
            db.query(Opportunity)
            .filter(Opportunity.id == obj.primary_opportunity_id, Opportunity.team_id == team_id)
            .first()
            if obj.primary_opportunity_id
            else None
        )
        latest = _latest_effective_journey_event(db, team_id, int(obj.id))
        values["last_effective_event_at"] = latest.event_time if latest else obj.started_at
        msg["业务旅程名称"] = str(obj.name or "")
        msg["客户名称"] = str(customer.account_name or "") if customer else ""
        msg["customer_id"] = str(obj.customer_id or "")
        msg["customer_owner"] = str(customer.owner_id or "") if customer else ""
        msg["primary_opportunity_owner"] = str(opp.owner_id or "") if opp else ""
        msg["最近动态摘要"] = str(latest.summary or "") if latest else ""
        msg["最近业务动态时间"] = latest.event_time.strftime("%Y-%m-%d") if latest and latest.event_time else ""
    elif object_type == "payment_plan":
        contract = db.query(Contract).filter(Contract.id == obj.contract_id, Contract.team_id == team_id).first()
        msg["回款计划"] = str(getattr(obj, "plan_name", None) or f"第{getattr(obj, 'installment_number', '')}期")
        msg["contract_owner"] = str(contract.owner_id or "") if contract else ""
        msg["customer_id"] = str(contract.customer_id or "") if contract else ""
    else:
        owner_attr = "submitter_id" if object_type == "approval" else "owner_id"
        owner_key = "submitter" if object_type == "approval" else "owner"
        msg[owner_key] = str(getattr(obj, owner_attr, "") or "")
        if object_type == "customer":
            msg["customer_id"] = str(obj.id)
        elif hasattr(obj, "customer_id") and getattr(obj, "customer_id", None) is not None:
            msg["customer_id"] = str(obj.customer_id)
        label_map = {
            "opportunity": ("商机名称", "opportunity_name"),
            "customer": ("客户名称", "account_name"),
            "lead": ("线索名称", "lead_name"),
            "follow_up_task": ("任务标题", "title"),
            "approval": ("单据名称", "business_type"),
        }
        var_name, attr_name = label_map[object_type]
        msg[var_name] = str(getattr(obj, attr_name, "") or "")
        if object_type == "opportunity":
            msg["当前阶段"] = str(getattr(obj, "current_stage_name", "") or "")
        if object_type == "customer" and "last_activity_at" in needed_fields:
            values["last_activity_at"] = _latest_activity_at(db, team_id, int(obj.id))

    if object_type == "customer" and license_row is not None:
        values["license_expiry_date"] = license_row.expiry_date
        msg["产品名称"] = product_name or "未指定产品"
        msg["到期日期"] = license_row.expiry_date.isoformat() if license_row.expiry_date else ""

    for field_name in needed_fields & V2_DATE_FIELDS.get(object_type, {}).keys():
        if field_name not in values:
            values[field_name] = getattr(obj, field_name, None)
    for field_name in V2_OWNER_FIELDS.get(object_type, {}):
        values[field_name] = msg.get(field_name, "")
    return values, msg


def _prefilter_candidates(
    db: Session, *, team_id: int, object_type: str, conditions: list[dict[str, Any]]
) -> list[Any]:
    """Push status filters down to SQL to avoid pulling full team tables into memory (O7)."""
    model = V2_MODELS[object_type]
    query = db.query(model).filter(model.team_id == team_id)
    for cond in conditions:
        if cond.get("field") == "status" and isinstance(cond.get("value"), list) and cond["value"]:
            mapping = V2_NUMERIC_STATUSES.get(object_type)
            if mapping:
                numeric_vals = [mapping[v] for v in cond["value"] if v in mapping]
                if numeric_vals:
                    query = query.filter(model.status.in_(numeric_vals))
            else:
                query = query.filter(model.status.in_(cond["value"]))
    return list(query.all())


def _customer_license_candidates(
    db: Session, team_id: int, conditions: list[dict[str, Any]]
) -> list[tuple[Customer, CustomerLicense | None, str]]:
    customers = _prefilter_candidates(db, team_id=team_id, object_type="customer", conditions=conditions)
    if not customers:
        return []
    customer_ids = [int(c.id) for c in customers]
    licenses = (
        db.query(CustomerLicense)
        .filter(CustomerLicense.team_id == team_id, CustomerLicense.customer_id.in_(customer_ids))
        .all()
    )
    product_ids = {int(lic.product_id) for lic in licenses if lic.product_id}
    products = (
        {int(p.id): str(p.name) for p in db.query(Product).filter(Product.id.in_(product_ids)).all()}
        if product_ids
        else {}
    )
    by_cust: dict[int, list[CustomerLicense]] = {}
    for lic in licenses:
        by_cust.setdefault(int(lic.customer_id), []).append(lic)
    items: list[tuple[Customer, CustomerLicense | None, str]] = []
    for cust in customers:
        lics = by_cust.get(int(cust.id), [])
        for lic in lics:
            items.append((cust, lic, products.get(int(lic.product_id), "") if lic.product_id else ""))
    return items


def _legacy_waterline_delivered_users(
    db: Session, *, team_id: int, automation_id: int, object_id: int, window_key: str
) -> set[int]:
    """Check both legacy migrated waterlines and new schedule events so cutover never double-sends (O2)."""
    keys = [
        f"legacy:{automation_id}:{object_id}:{window_key}"[:200],
        f"sched:{automation_id}:{object_id}:{window_key}"[:200],
    ]
    rows = (
        db.query(AutomationEvent)
        .filter(
            AutomationEvent.team_id == team_id,
            AutomationEvent.event_key.in_(keys),
        )
        .all()
    )
    delivered: set[int] = set()
    for row in rows:
        payload = row.payload_json or {}
        for uid in payload.get("delivered_user_ids") or []:
            if isinstance(uid, int) or str(uid).isdigit():
                delivered.add(int(uid))
        if not payload.get("delivered_user_ids") and row.status == AutomationEventStatus.PROCESSED:
            # Legacy v1 waterline without per-recipient delta suppresses entire window.
            delivered.add(-1)
    return delivered


async def execute_scheduled_reminder_automation(
    db: Session,
    *,
    automation: Automation,
    version_id: int | None,
    version_number: int,
    config: dict[str, Any],
    now: datetime,
    deliver: DeliverFn | None = None,
) -> int:
    """Execute one scheduled_reminder automation (both migrated legacy rules & newly created ones)."""
    trigger = config.get("trigger") or {}
    time_str = str(trigger.get("time") or "09:00")
    hour, minute = (int(p) for p in time_str.split(":"))
    scheduled_at = datetime.combine(now.date(), time(hour, minute))
    if now < scheduled_at:
        return 0

    legacy = config.get("legacy") if isinstance(config.get("legacy"), dict) else None
    object_type = str(config.get("object_type") or (legacy.get("object_type") if legacy else "") or "")
    if object_type not in V2_MODELS:
        return 0

    conditions = list(config.get("conditions") or [])
    if legacy and legacy.get("version") == 1 and not conditions:
        # Preserve v1 inactive_days / offset_days / status conditions dynamically.
        raw_rule = legacy.get("rule") or {}
        if raw_rule.get("status"):
            conditions.append({"field": "status", "operator": "in", "value": [raw_rule["status"]]})
        if raw_rule.get("inactive_days") is not None:
            date_field = {
                "business_journey": "last_effective_event_at",
                "opportunity": "current_stage_entered_at",
                "customer": "last_activity_at",
                "lead": "last_modified_time",
                "approval": "created_time",
            }.get(object_type, "created_time")
            conditions.append(
                {
                    "field": date_field,
                    "operator": "older_than_days",
                    "value": int(raw_rule["inactive_days"]) + int(raw_rule.get("offset_days") or 0),
                }
            )
        elif raw_rule.get("date_field") and raw_rule.get("offset_days") is not None:
            conditions.append(
                {
                    "field": str(raw_rule["date_field"]),
                    "operator": "due_in_days",
                    "value": abs(int(raw_rule["offset_days"])),
                }
            )

    needed_fields = {str(c.get("field") or "") for c in conditions if isinstance(c, dict)}
    steps = config.get("steps") or []
    step_cfg = steps[0] if steps and isinstance(steps[0], dict) else {}
    message_title = str(step_cfg.get("title") or automation.name)
    message_template = str(step_cfg.get("message_template") or "{天数} 天未跟进，请及时处理。")
    recipients_tokens = list(config.get("recipients") or ["owner"])

    if object_type == "customer" and "license_expiry_date" in needed_fields:
        candidates: list[tuple[Any, CustomerLicense | None, str]] = _customer_license_candidates(
            db, int(automation.team_id), conditions
        )
    else:
        candidates = [
            (obj, None, "")
            for obj in _prefilter_candidates(
                db, team_id=int(automation.team_id), object_type=object_type, conditions=conditions
            )
        ]

    sent_runs = 0
    team_id = int(automation.team_id)
    automation_id = int(automation.id)

    for obj, license_row, product_name in candidates:
        extracted = _extract_object_values(
            db,
            team_id=team_id,
            object_type=object_type,
            obj=obj,
            needed_fields=needed_fields,
            license_row=license_row,
            product_name=product_name,
        )
        if extracted is None:
            continue
        values, msg_values = extracted
        anchors: list[tuple[str, str]] = []
        eligible = True
        for cond in conditions:
            field_name = str(cond.get("field") or "")
            operator = str(cond.get("operator") or "")
            expected = cond.get("value")
            actual = values.get(field_name)
            if field_name == "status":
                mapping = V2_NUMERIC_STATUSES.get(object_type)
                eligible = (
                    any(mapping.get(str(v)) == actual for v in (expected or []))
                    if mapping
                    else actual in (expected or [])
                )
            elif operator == "not_empty":
                eligible = bool(str(actual or "").strip())
            elif operator == "is_empty":
                eligible = actual is None or str(actual).strip() == ""
            elif operator in {"older_than_days", "due_in_days"}:
                if not isinstance(actual, (date, datetime)):
                    eligible = False
                else:
                    anchor_date = actual.date() if isinstance(actual, datetime) else actual
                    if operator == "older_than_days":
                        eligible = (now.date() - anchor_date).days >= int(expected or 0)
                    else:
                        eligible = (anchor_date - now.date()).days <= int(expected or 0)
                    key_suffix = "" if license_row is None else f":license{license_row.id}"
                    anchors.append((f"{field_name}{key_suffix}", actual.isoformat()))
                    days_delta = (now.date() - anchor_date).days
                    msg_values["天数"] = str(days_delta)
                    if field_name == "last_effective_event_at":
                        msg_values["静默天数"] = str(days_delta)
            if not eligible:
                break

        if not eligible:
            continue

        # Check v1 require_no_new_activity guard if present on migrated legacy v1 opportunity rule.
        if legacy and legacy.get("version") == 1 and object_type == "opportunity":
            raw_rule = legacy.get("rule") or {}
            if raw_rule.get("require_no_new_activity") and getattr(obj, "current_stage_entered_at", None):
                recent_act = _latest_activity_at(db, team_id, int(obj.customer_id))
                if recent_act is not None and recent_act >= obj.current_stage_entered_at:
                    continue

        anchor_key = "|".join(f"{k}:{v}" for k, v in sorted(anchors)) if anchors else "object"
        window_key = sha256(anchor_key.encode()).hexdigest()
        delivered_before = _legacy_waterline_delivered_users(
            db, team_id=team_id, automation_id=automation_id, object_id=int(obj.id), window_key=window_key
        )
        if -1 in delivered_before:
            continue

        target_users = resolve_recipient_user_ids(
            db, team_id=team_id, tokens=recipients_tokens, context_values=msg_values
        )
        pending_users = [uid for uid in target_users if uid not in delivered_before]
        if not pending_users:
            continue

        title = _render_template(message_title, msg_values)
        content = _render_template(message_template, msg_values)
        if license_row is not None and "{产品名称}" not in message_template:
            content = f"{content}\n产品：{msg_values.get('产品名称', '')} · 到期：{msg_values.get('到期日期', '')}"

        event_key = f"sched:{automation_id}:{obj.id}:{window_key}"[:200]
        event_row = (
            db.query(AutomationEvent)
            .filter(AutomationEvent.team_id == team_id, AutomationEvent.event_key == event_key)
            .first()
        )
        if event_row is None:
            event_row = AutomationEvent(
                team_id=team_id,
                event_key=event_key,
                source_kind="schedule",
                event_type="scheduled_reminder",
                automation_id=automation_id,
                object_type=object_type,
                object_id=str(obj.id),
                object_public_id=getattr(obj, "public_id", None),
                object_name=msg_values.get("商机名称")
                or msg_values.get("客户名称")
                or msg_values.get("任务标题")
                or msg_values.get("回款计划")
                or msg_values.get("业务旅程名称")
                or msg_values.get("线索名称")
                or f"{object_type}#{obj.id}",
                payload_json={"window_key": window_key, "delivered_user_ids": sorted(delivered_before)},
                status=AutomationEventStatus.PROCESSED,
                processed_at=now,
                created_time=now,
            )
            db.add(event_row)
            db.flush()

        run_event_key = f"{event_key}:batch:{len(delivered_before)}"[:200]
        run_row = AutomationRun(
            team_id=team_id,
            automation_id=automation_id,
            version_id=version_id,
            version_number=version_number,
            event_id=int(event_row.id),
            event_key=run_event_key,
            trigger_source="schedule",
            dry_run=False,
            object_type=object_type,
            object_id=str(obj.id),
            object_public_id=getattr(obj, "public_id", None),
            object_name=event_row.object_name,
            status=AutomationRunStatus.RUNNING,
            started_at=now,
            created_time=now,
            updated_time=now,
        )
        db.add(run_row)
        db.flush()

        run_path = f"/settings/automation/{automation.public_id}/runs/{run_row.public_id}"
        if deliver is not None:
            receipt = await deliver(team_id, pending_users, title, content)
            sent_n = int(receipt.get("sent", receipt.get("success", 0)))
        else:
            receipt = await send_automation_notification(
                db,
                team_id=team_id,
                user_ids=pending_users,
                automation_name=title,
                trigger_summary=f"定时提醒 · {event_row.object_name}",
                conclusion=content,
                evidence_lines=[],
                run_path=run_path,
            )
            sent_n = int(receipt.get("success", 0))

        new_delivered = sorted(delivered_before | set(pending_users)) if sent_n > 0 else sorted(delivered_before)
        event_row.payload_json = {"window_key": window_key, "delivered_user_ids": new_delivered}
        finished = business_now()
        run_row.status = AutomationRunStatus.COMPLETED
        run_row.notified_count = sent_n
        run_row.summary_text = f"成功 · 已通知 {sent_n} 人" if sent_n > 0 else "已完成 · 无可投递飞书账号"
        run_row.finished_at = finished
        run_row.elapsed_ms = max(1, int((finished - now).total_seconds() * 1000))
        db.add(
            AutomationRunStep(
                team_id=team_id,
                run_id=int(run_row.id),
                step_index=0,
                step_key="notify_step",
                step_kind="fixed_notify",
                title=title[:120],
                status=AutomationStepStatus.COMPLETED,
                input_json={"recipients": pending_users},
                output_json={"notified": sent_n > 0, "receipt": receipt, "content": content[:2000]},
                elapsed_ms=run_row.elapsed_ms,
                started_at=now,
                finished_at=finished,
                created_time=now,
            )
        )
        automation.last_run_id = int(run_row.id)
        db.add(automation)
        db.add(event_row)
        db.add(run_row)
        db.commit()
        if sent_n > 0:
            sent_runs += 1
    return sent_runs
