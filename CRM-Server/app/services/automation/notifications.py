"""Recipient resolution (T11) and Feishu interactive card delivery for automations."""
# ruff: noqa: RUF001 -- Chinese Feishu card copy uses native punctuation.

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.models.customer import CustomerMember
from app.models.role import Role
from app.models.team import UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.services.feishu_notification import FeishuNotificationService, feishu_notification_service

if TYPE_CHECKING:
    from collections.abc import Iterable

    from sqlalchemy.orm import Session


def _active_team_user_ids(db: Session, team_id: int, candidate_ids: Iterable[int]) -> list[int]:
    unique = sorted({int(uid) for uid in candidate_ids if isinstance(uid, int) or str(uid).isdigit()})
    if not unique:
        return []
    rows = (
        db.query(User.id)
        .join(UserTeam, UserTeam.user_id == User.id)
        .filter(
            User.id.in_(unique),
            User.status == UserStatus.ACTIVE,
            UserTeam.team_id == team_id,
        )
        .all()
    )
    return sorted({int(row[0]) for row in rows})


def _users_by_role_id(db: Session, team_id: int, role_id: int) -> list[int]:
    rows = (
        db.query(UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .filter(Role.id == role_id, Role.team_id == team_id)
        .all()
    )
    return [int(row[0]) for row in rows]


def _users_by_template_or_name(
    db: Session, team_id: int, template_keys: set[str], name_hints: tuple[str, ...]
) -> list[int]:
    roles = db.query(Role).filter(Role.team_id == team_id).all()
    matched_role_ids: list[int] = []
    for role in roles:
        tkey = str(getattr(role, "template_key", "") or "").lower()
        name = str(getattr(role, "name", "") or "")
        if tkey in template_keys or any(hint in name for hint in name_hints):
            matched_role_ids.append(int(role.id))
    if not matched_role_ids:
        return []
    rows = db.query(UserRole.user_id).filter(UserRole.role_id.in_(matched_role_ids)).all()
    return [int(row[0]) for row in rows]


def _customer_member_ids(db: Session, team_id: int, customer_id: int | str | None) -> list[int]:
    if customer_id is None or not str(customer_id).isdigit():
        return []
    rows = (
        db.query(CustomerMember.user_id)
        .filter(
            CustomerMember.team_id == team_id,
            CustomerMember.customer_id == int(customer_id),
            CustomerMember.is_active.is_(True),
        )
        .all()
    )
    return [int(row[0]) for row in rows if str(row[0]).isdigit()]


def resolve_recipient_user_ids(
    db: Session,
    *,
    team_id: int,
    tokens: Iterable[str],
    context_values: dict[str, Any],
) -> list[int]:
    """Resolve recipient/confirmer tokens to active team member user IDs."""
    candidates: list[int] = []
    for raw_token in tokens:
        token = str(raw_token).strip()
        if not token:
            continue
        if token == "customer_members":
            candidates.extend(_customer_member_ids(db, team_id, context_values.get("customer_id")))
        elif token.startswith("user:") and token[5:].isdigit():
            candidates.append(int(token[5:]))
        elif token.startswith("role:") and token[5:].isdigit():
            candidates.extend(_users_by_role_id(db, team_id, int(token[5:])))
        elif token == "manager":
            candidates.extend(
                _users_by_template_or_name(
                    db,
                    team_id,
                    {"sales_director", "sales_manager", "team_owner"},
                    ("销售经理", "销售总监"),
                )
            )
        elif token == "finance":
            candidates.extend(
                _users_by_template_or_name(
                    db,
                    team_id,
                    {"finance"},
                    ("财务",),
                )
            )
        else:
            raw_val = context_values.get(token)
            if raw_val is not None and str(raw_val).isdigit():
                candidates.append(int(str(raw_val)))
    return _active_team_user_ids(db, team_id, candidates)


def build_automation_card(
    db: Session,
    *,
    team_id: int,
    automation_name: str,
    trigger_summary: str,
    conclusion: str,
    evidence_lines: list[str],
    run_path: str,
    confirm_path: str | None = None,
    service: FeishuNotificationService | None = None,
) -> dict[str, Any]:
    notifier = service or feishu_notification_service
    elements: list[dict[str, Any]] = [
        {"tag": "div", "text": {"tag": "lark_md", "content": f"**触发摘要**：{trigger_summary}"}},
        {"tag": "div", "text": {"tag": "lark_md", "content": f"**结论与内容**：\n{conclusion}"}},
    ]
    if evidence_lines:
        ev_md = "\n".join(f"- {line}" for line in evidence_lines[:6])
        elements.append({"tag": "div", "text": {"tag": "lark_md", "content": f"**依据**：\n{ev_md}"}})

    actions: list[dict[str, Any]] = []
    if confirm_path:
        confirm_url = notifier._absolute_frontend_url(db, team_id, confirm_path)
        if confirm_url:
            actions.append(
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "去确认"},
                    "type": "primary",
                    "url": confirm_url,
                }
            )
    run_url = notifier._absolute_frontend_url(db, team_id, run_path)
    if run_url:
        actions.append(
            {
                "tag": "button",
                "text": {"tag": "plain_text", "content": "查看运行详情"},
                "type": "default" if actions else "primary",
                "url": run_url,
            }
        )
    if actions:
        elements.append({"tag": "action", "actions": actions})

    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": "blue",
            "title": {"tag": "plain_text", "content": f"自动化：{automation_name}"},
        },
        "elements": elements,
    }


async def send_automation_notification(
    db: Session,
    *,
    team_id: int,
    user_ids: list[int],
    automation_name: str,
    trigger_summary: str,
    conclusion: str,
    evidence_lines: list[str],
    run_path: str,
    confirm_path: str | None = None,
    notifier: FeishuNotificationService | None = None,
) -> dict[str, int]:
    if not user_ids:
        return {"success": 0, "failed": 0, "skipped": 0}
    svc = notifier or feishu_notification_service
    card = build_automation_card(
        db,
        team_id=team_id,
        automation_name=automation_name,
        trigger_summary=trigger_summary,
        conclusion=conclusion,
        evidence_lines=evidence_lines,
        run_path=run_path,
        confirm_path=confirm_path,
        service=svc,
    )
    return await svc.send_to_users(db, team_id, user_ids, "interactive", card)
