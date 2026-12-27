"""Automation definition lifecycle: drafts, immutable versions, owner transfer & team policy limits."""
# ruff: noqa: RUF001 -- Chinese user-facing errors and messages use native punctuation.

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from app.core.config import get_settings
from app.crud.permission import permission_crud
from app.models.automation import (
    Automation,
    AutomationKind,
    AutomationStatus,
    AutomationVersion,
)
from app.models.system_config import ConfigType, SystemConfig
from app.models.team import UserTeam
from app.models.user import User, UserStatus
from app.services.automation.templates import (
    describe_automation_config,
    validate_automation_config,
)
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class AutomationNotFoundError(LookupError):
    pass


class AutomationValidationError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("；".join(errors))


class AutomationConflictError(ValueError):
    pass


@dataclass(frozen=True)
class TeamAutomationLimits:
    max_steps: int
    timeout_seconds: int
    cost_limit: float
    max_concurrency: int
    daily_run_limit: int
    retention_days: int


def get_team_automation_limits(db: Session, team_id: int) -> TeamAutomationLimits:
    """Resolve automation runtime budgets from core settings with optional team overrides (T14)."""
    settings = get_settings()
    overrides: dict[str, Any] = {}
    rows = (
        db.query(SystemConfig)
        .filter(
            SystemConfig.team_id == team_id,
            SystemConfig.config_type == ConfigType.AUTOMATION.value,
        )
        .all()
    )
    for row in rows:
        overrides[str(row.config_key)] = row.config_value

    def _int(key: str, default: int, minimum: int = 1) -> int:
        raw = overrides.get(key)
        try:
            return max(minimum, int(raw)) if raw is not None else default
        except (TypeError, ValueError):
            return default

    def _float(key: str, default: float, minimum: float = 0.01) -> float:
        raw = overrides.get(key)
        try:
            return max(minimum, float(raw)) if raw is not None else default
        except (TypeError, ValueError):
            return default

    return TeamAutomationLimits(
        max_steps=_int("max_steps", settings.AUTOMATION_DEFAULT_MAX_STEPS),
        timeout_seconds=_int("timeout_seconds", settings.AUTOMATION_DEFAULT_TIMEOUT_SECONDS, minimum=5),
        cost_limit=_float("cost_limit", settings.AUTOMATION_DEFAULT_COST_LIMIT),
        max_concurrency=_int("max_concurrency", settings.AUTOMATION_DEFAULT_MAX_CONCURRENCY),
        daily_run_limit=_int("daily_run_limit", settings.AUTOMATION_DEFAULT_DAILY_RUN_LIMIT),
        retention_days=_int("retention_days", settings.AUTOMATION_RETENTION_DAYS),
    )


def _validate_team_explicit_users(db: Session, team_id: int, config: dict[str, Any]) -> list[str]:
    tokens = [*(config.get("recipients") or []), *(config.get("confirmers") or [])]
    explicit_ids = {
        int(tok[5:]) for tok in tokens if isinstance(tok, str) and tok.startswith("user:") and tok[5:].isdigit()
    }
    if not explicit_ids:
        return []
    active_ids = {
        int(row[0])
        for row in db.query(User.id)
        .join(UserTeam, UserTeam.user_id == User.id)
        .filter(
            User.id.in_(explicit_ids),
            User.status == UserStatus.ACTIVE,
            UserTeam.team_id == team_id,
        )
        .all()
    }
    if explicit_ids != active_ids:
        return ["指定成员必须是本团队的有效成员"]
    return []


def is_owner_valid_for_execution(db: Session, *, team_id: int, owner_id: int) -> tuple[bool, str | None]:
    """Verify automation owner is still an active member of this team (Q1=A)."""
    user = (
        db.query(User)
        .join(UserTeam, UserTeam.user_id == User.id)
        .filter(
            User.id == owner_id,
            UserTeam.team_id == team_id,
        )
        .first()
    )
    if user is None:
        return False, "自动化负责人已不在当前团队"
    if user.status != UserStatus.ACTIVE:
        return False, "自动化负责人账号已停用"
    perms = {p.code for p in permission_crud.get_user_permissions(db, owner_id, team_id)}
    # Active team member with at least one view permission or team ownership can run read-only checks.
    if not perms:
        from app.models.team import Team

        team = db.query(Team).filter(Team.id == team_id).first()
        if team is None or int(team.owner_id or 0) != owner_id:
            return False, "自动化负责人当前无任何数据查看权限"
    return True, None


def find_team_automation_admins(db: Session, team_id: int) -> list[int]:
    """Return active team members who hold automation:edit (or team owner) for pause alerts."""
    from app.models.team import Team

    member_rows = (
        db.query(User.id)
        .join(UserTeam, UserTeam.user_id == User.id)
        .filter(UserTeam.team_id == team_id, User.status == UserStatus.ACTIVE)
        .all()
    )
    admins: list[int] = []
    team = db.query(Team).filter(Team.id == team_id).first()
    owner_id = int(team.owner_id) if team and team.owner_id else None
    for (uid,) in member_rows:
        uid_int = int(uid)
        if owner_id == uid_int:
            admins.append(uid_int)
            continue
        perms = {p.code for p in permission_crud.get_user_permissions(db, uid_int, team_id)}
        if "automation:edit" in perms or "automation:publish" in perms:
            admins.append(uid_int)
    return sorted(set(admins))


def get_automation_or_raise(db: Session, *, team_id: int, automation_id_or_public: int | str) -> Automation:
    query = db.query(Automation).filter(Automation.team_id == team_id)
    if isinstance(automation_id_or_public, int) or str(automation_id_or_public).isdigit():
        row = query.filter(Automation.id == int(automation_id_or_public)).first()
    else:
        row = query.filter(Automation.public_id == str(automation_id_or_public)).first()
    if row is None:
        raise AutomationNotFoundError("自动化不存在")
    return row


def create_automation_draft(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    name: str,
    template_key: str,
    config: dict[str, Any],
) -> Automation:
    errors = validate_automation_config(template_key, config)
    errors.extend(_validate_team_explicit_users(db, team_id, config))
    if errors:
        raise AutomationValidationError(errors)

    now = business_now()
    row = Automation(
        team_id=team_id,
        name=name.strip()[:120],
        sentence=describe_automation_config(config),
        kind=AutomationKind.AGENT,
        template_key=template_key,
        status=AutomationStatus.DRAFT,
        enabled=False,
        owner_id=user_id,
        created_by=user_id,
        updated_by=user_id,
        draft_config_json=config,
        current_version=0,
        draft_revision=1,
        has_unpublished_changes=True,
        created_time=now,
        updated_time=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update_automation_draft(
    db: Session,
    *,
    team_id: int,
    automation: Automation,
    user_id: int,
    name: str,
    config: dict[str, Any],
    expected_draft_revision: int,
) -> Automation:
    if int(automation.draft_revision) != expected_draft_revision:
        raise AutomationConflictError("自动化草稿已被他人修改，请刷新后重试")
    errors = validate_automation_config(str(automation.template_key), config)
    errors.extend(_validate_team_explicit_users(db, team_id, config))
    if errors:
        raise AutomationValidationError(errors)

    automation.name = name.strip()[:120]
    automation.draft_config_json = config
    automation.sentence = describe_automation_config(config)
    automation.draft_revision = int(automation.draft_revision) + 1
    automation.has_unpublished_changes = True
    automation.updated_by = user_id
    automation.updated_time = business_now()
    db.add(automation)
    db.commit()
    db.refresh(automation)
    return automation


def publish_automation(
    db: Session,
    *,
    team_id: int,
    automation: Automation,
    user_id: int,
) -> tuple[Automation, AutomationVersion]:
    config = dict(automation.draft_config_json or {})
    errors = validate_automation_config(str(automation.template_key), config)
    errors.extend(_validate_team_explicit_users(db, team_id, config))
    if errors:
        raise AutomationValidationError(errors)

    valid_owner, reason = is_owner_valid_for_execution(db, team_id=team_id, owner_id=int(automation.owner_id))
    if not valid_owner:
        raise AutomationValidationError([reason or "自动化负责人无效，请先转交负责人后再发布"])

    next_version = int(automation.current_version or 0) + 1
    now = business_now()
    sentence = describe_automation_config(config)
    ver = AutomationVersion(
        team_id=team_id,
        automation_id=int(automation.id),
        version=next_version,
        name=str(automation.name),
        sentence=sentence,
        config_json=config,
        published_by=user_id,
        published_at=now,
    )
    db.add(ver)
    db.flush()

    automation.current_version = next_version
    automation.sentence = sentence
    automation.status = AutomationStatus.PUBLISHED
    automation.enabled = True
    automation.has_unpublished_changes = False
    automation.pause_reason = None
    automation.updated_by = user_id
    automation.updated_time = now
    db.add(automation)
    db.commit()
    db.refresh(automation)
    db.refresh(ver)
    return automation, ver


def pause_automation(
    db: Session,
    *,
    automation: Automation,
    user_id: int,
    reason: str | None = None,
) -> Automation:
    if automation.status == AutomationStatus.DRAFT:
        raise AutomationConflictError("草稿状态的自动化不能暂停")
    automation.status = AutomationStatus.PAUSED
    automation.enabled = False
    automation.pause_reason = reason[:255] if reason else None
    automation.updated_by = user_id
    automation.updated_time = business_now()
    db.add(automation)
    db.commit()
    db.refresh(automation)
    return automation


def resume_automation(
    db: Session,
    *,
    team_id: int,
    automation: Automation,
    user_id: int,
) -> Automation:
    if int(automation.current_version or 0) <= 0:
        raise AutomationConflictError("尚未发布的草稿请先发布，不能直接启用")
    valid_owner, reason = is_owner_valid_for_execution(db, team_id=team_id, owner_id=int(automation.owner_id))
    if not valid_owner:
        raise AutomationValidationError([reason or "自动化负责人无效，请先转交负责人"])
    automation.status = AutomationStatus.PUBLISHED
    automation.enabled = True
    automation.pause_reason = None
    automation.updated_by = user_id
    automation.updated_time = business_now()
    db.add(automation)
    db.commit()
    db.refresh(automation)
    return automation


def restore_version_to_draft(
    db: Session,
    *,
    team_id: int,
    automation: Automation,
    version_number: int,
    user_id: int,
) -> Automation:
    ver = (
        db.query(AutomationVersion)
        .filter(
            AutomationVersion.team_id == team_id,
            AutomationVersion.automation_id == automation.id,
            AutomationVersion.version == version_number,
        )
        .first()
    )
    if ver is None:
        raise AutomationNotFoundError(f"版本 v{version_number} 不存在")
    automation.name = str(ver.name)
    automation.draft_config_json = dict(ver.config_json or {})
    automation.sentence = describe_automation_config(automation.draft_config_json)
    automation.draft_revision = int(automation.draft_revision) + 1
    automation.has_unpublished_changes = True
    automation.updated_by = user_id
    automation.updated_time = business_now()
    db.add(automation)
    db.commit()
    db.refresh(automation)
    return automation


def transfer_automation_owner(
    db: Session,
    *,
    team_id: int,
    automation: Automation,
    new_owner_id: int,
    operator_id: int,
) -> Automation:
    valid, reason = is_owner_valid_for_execution(db, team_id=team_id, owner_id=new_owner_id)
    if not valid:
        raise AutomationValidationError([reason or "新负责人必须是本团队有效成员"])
    automation.owner_id = new_owner_id
    automation.updated_by = operator_id
    automation.updated_time = business_now()
    db.add(automation)
    db.commit()
    db.refresh(automation)
    return automation


def delete_automation_draft(db: Session, *, automation: Automation) -> None:
    if automation.status != AutomationStatus.DRAFT or int(automation.current_version or 0) > 0:
        raise AutomationConflictError("已发布或已暂停的自动化为保留审计记录不可删除，请改为暂停")
    db.delete(automation)
    db.commit()
