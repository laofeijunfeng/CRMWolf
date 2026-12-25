"""Team automation REST API endpoints (/v1/automations) and standalone confirmation endpoints."""
# ruff: noqa: B008, ARG001

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session  # noqa: TC002

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team, require_permission
from app.models.automation import (
    Automation,
    AutomationConfirmation,
    AutomationRun,
    AutomationRunStep,
    AutomationVersion,
)
from app.models.role import Role
from app.models.team import UserTeam
from app.models.user import User, UserStatus
from app.schemas.automation import (
    AutomationConfirmationEditRequest,
    AutomationConfirmationView,
    AutomationCreateRequest,
    AutomationDetailResponse,
    AutomationLastRunSummary,
    AutomationListItem,
    AutomationManualRunRequest,
    AutomationRecipientsResponse,
    AutomationRoleRef,
    AutomationRunDetailResponse,
    AutomationRunErrorView,
    AutomationRunListItem,
    AutomationRunsListResponse,
    AutomationRunStepView,
    AutomationTransferOwnerRequest,
    AutomationUpdateRequest,
    AutomationUserRef,
    AutomationVersionView,
)
from app.services.automation.confirmations import (
    ConfirmationNotFoundError,
    ConfirmationStateError,
    cancel_card,
    confirm_card,
    edit_confirmation_draft,
    evaluate_confirmation_access,
    get_confirmation_for_user,
)
from app.services.automation.definitions import (
    AutomationConflictError,
    AutomationNotFoundError,
    AutomationValidationError,
    create_automation_draft,
    delete_automation_draft,
    get_automation_or_raise,
    pause_automation,
    publish_automation,
    restore_version_to_draft,
    resume_automation,
    transfer_automation_owner,
    update_automation_draft,
)
from app.services.automation.runner import trigger_manual_or_dry_run
from app.services.automation.templates import automation_catalog_payload, list_templates
from app.services.automation.writes import AutomationPermissionDeniedError, AutomationWriteConflictError
from app.utils.time import business_now

router = APIRouter(prefix="/v1/automations", tags=["自动化"])


def _user_map(db: Session, user_ids: set[int]) -> dict[int, AutomationUserRef]:
    if not user_ids:
        return {}
    rows = db.query(User.id, User.name).filter(User.id.in_(user_ids)).all()
    return {int(uid): AutomationUserRef(id=str(uid), name=str(name or f"用户#{uid}")) for uid, name in rows}


def _user_ref(users: dict[int, AutomationUserRef], user_id: int | None) -> AutomationUserRef:
    if user_id is None:
        return AutomationUserRef(id="", name="未知")
    return users.get(int(user_id), AutomationUserRef(id=str(user_id), name=f"用户#{user_id}"))


def _run_summary(run: AutomationRun | None) -> AutomationLastRunSummary | None:
    if run is None:
        return None
    return AutomationLastRunSummary(
        public_id=str(run.public_id),
        status=str(run.status),
        trigger_source=str(run.trigger_source),
        dry_run=bool(run.dry_run),
        summary_text=run.summary_text,
        notified_count=int(run.notified_count or 0),
        pending_confirmations_count=int(run.pending_confirmations_count or 0),
        elapsed_ms=run.elapsed_ms,
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_time=run.created_time,
    )


def _list_item(
    auto: Automation,
    users: dict[int, AutomationUserRef],
    runs_by_id: dict[int, AutomationRun],
) -> AutomationListItem:
    cfg = auto.draft_config_json or {}
    trig_kind = str((cfg.get("trigger") or {}).get("kind") or "schedule")
    last_run = runs_by_id.get(int(auto.last_run_id)) if auto.last_run_id else None
    return AutomationListItem(
        id=int(auto.id),
        public_id=str(auto.public_id),
        code=f"AUT-{int(auto.id):03d}",
        name=str(auto.name),
        sentence=str(auto.sentence or ""),
        kind=str(auto.kind),
        template_key=str(auto.template_key),
        status=str(auto.status),
        enabled=bool(auto.enabled),
        owner=_user_ref(users, int(auto.owner_id)),
        created_by=_user_ref(users, int(auto.created_by)),
        trigger_kind=trig_kind,
        current_version=int(auto.current_version or 0),
        draft_revision=int(auto.draft_revision or 1),
        has_unpublished_changes=bool(auto.has_unpublished_changes),
        pause_reason=auto.pause_reason,
        last_run=_run_summary(last_run),
        created_time=auto.created_time,
        updated_time=auto.updated_time,
    )


def _detail_response(db: Session, auto: Automation) -> AutomationDetailResponse:
    versions = (
        db.query(AutomationVersion)
        .filter(AutomationVersion.automation_id == auto.id, AutomationVersion.team_id == auto.team_id)
        .order_by(AutomationVersion.version.desc())
        .all()
    )
    uids = {int(auto.owner_id), int(auto.created_by), *(int(v.published_by) for v in versions)}
    users = _user_map(db, uids)
    runs_by_id: dict[int, AutomationRun] = {}
    if auto.last_run_id:
        lr = db.query(AutomationRun).filter(AutomationRun.id == auto.last_run_id).first()
        if lr is not None:
            runs_by_id[int(lr.id)] = lr
    base = _list_item(auto, users, runs_by_id)
    published_ver = next((v for v in versions if int(v.version) == int(auto.current_version or 0)), None)
    return AutomationDetailResponse(
        **base.model_dump(),
        draft_config=dict(auto.draft_config_json or {}),
        published_config=dict(published_ver.config_json or {}) if published_ver else None,
        versions=[
            AutomationVersionView(
                id=int(v.id),
                version=int(v.version),
                name=str(v.name),
                sentence=str(v.sentence or ""),
                config_json=dict(v.config_json or {}),
                published_by=_user_ref(users, int(v.published_by)),
                published_at=v.published_at,
            )
            for v in versions
        ],
    )


def _confirmation_view(
    db: Session,
    card: AutomationConfirmation,
    *,
    automation: Automation | None = None,
    run: AutomationRun | None = None,
    can_confirm: bool | None = None,
    denial_reason: str | None = None,
) -> AutomationConfirmationView:
    confirmer_ids = [int(uid) for uid in (card.confirmer_user_ids_json or []) if str(uid).isdigit()]
    uids = set(confirmer_ids)
    if card.confirmed_by is not None:
        uids.add(int(card.confirmed_by))
    users = _user_map(db, uids)
    return AutomationConfirmationView(
        public_id=str(card.public_id),
        automation_public_id=str(automation.public_id) if automation else None,
        automation_name=str(automation.name) if automation else None,
        run_public_id=str(run.public_id) if run else None,
        write_key=str(card.write_key),
        action_label=str(card.action_label),
        target_type=str(card.target_type),
        target_id=int(card.target_id),
        target_public_id=card.target_public_id,
        target_name=str(card.target_name),
        status=str(card.status),
        version=int(card.version),
        payload=dict(card.payload_json or {}),
        evidence=list(card.evidence_json or []),
        confirmer_tokens=list(card.confirmer_tokens_json or []),
        confirmer_users=[_user_ref(users, uid) for uid in confirmer_ids],
        expires_at=card.expires_at,
        confirmed_by=_user_ref(users, int(card.confirmed_by)) if card.confirmed_by is not None else None,
        confirmed_at=card.confirmed_at,
        receipt=dict(card.receipt_json) if isinstance(card.receipt_json, dict) else None,
        error_message=card.error_message,
        can_confirm=can_confirm,
        denial_reason=denial_reason,
        created_time=card.created_time,
    )


def _run_list_item(run: AutomationRun, automation_public_id: str) -> AutomationRunListItem:
    return AutomationRunListItem(
        public_id=str(run.public_id),
        automation_id=int(run.automation_id),
        automation_public_id=automation_public_id,
        version_number=int(run.version_number or 0),
        trigger_source=str(run.trigger_source),
        dry_run=bool(run.dry_run),
        object_type=run.object_type,
        object_id=run.object_id,
        object_public_id=run.object_public_id,
        object_name=run.object_name,
        status=str(run.status),
        summary_text=run.summary_text,
        notified_count=int(run.notified_count or 0),
        pending_confirmations_count=int(run.pending_confirmations_count or 0),
        step_count=int(run.step_count or 0),
        estimated_cost=f"{float(run.estimated_cost or 0):.4f}",
        cost_is_estimated=bool(run.cost_is_estimated),
        elapsed_ms=run.elapsed_ms,
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_time=run.created_time,
    )


@router.get("/templates")
def get_automation_templates(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(require_permission("automation:read")),
) -> list[dict[str, Any]]:
    return list_templates()


@router.get("/catalog")
def get_automation_catalog(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(require_permission("automation:read")),
) -> dict[str, Any]:
    return automation_catalog_payload()


@router.get("/recipients", response_model=AutomationRecipientsResponse)
def get_automation_recipients(
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:read")),
) -> AutomationRecipientsResponse:
    users = (
        db.query(User)
        .join(UserTeam, UserTeam.user_id == User.id)
        .filter(UserTeam.team_id == team_id, User.status == UserStatus.ACTIVE)
        .order_by(User.id.asc())
        .all()
    )
    roles = db.query(Role).filter(Role.team_id == team_id).order_by(Role.id.asc()).all()
    return AutomationRecipientsResponse(
        users=[AutomationUserRef(id=str(u.id), name=str(u.name)) for u in users],
        roles=[AutomationRoleRef(id=str(r.id), name=str(r.name), code=getattr(r, "template_key", None)) for r in roles],
    )


@router.get("", response_model=list[AutomationListItem], include_in_schema=False)
@router.get("/", response_model=list[AutomationListItem])
def list_automations(
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:read")),
) -> list[AutomationListItem]:
    rows = (
        db.query(Automation)
        .filter(Automation.team_id == team_id)
        .order_by(Automation.updated_time.desc(), Automation.id.desc())
        .all()
    )
    uids = {int(r.owner_id) for r in rows} | {int(r.created_by) for r in rows}
    users = _user_map(db, uids)
    run_ids = [int(r.last_run_id) for r in rows if r.last_run_id is not None]
    runs_by_id = (
        {int(run.id): run for run in db.query(AutomationRun).filter(AutomationRun.id.in_(run_ids)).all()}
        if run_ids
        else {}
    )
    return [_list_item(r, users, runs_by_id) for r in rows]


@router.post("", response_model=AutomationDetailResponse, status_code=status.HTTP_201_CREATED, include_in_schema=False)
@router.post("/", response_model=AutomationDetailResponse, status_code=status.HTTP_201_CREATED)
def create_automation(
    body: AutomationCreateRequest,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:create")),
) -> AutomationDetailResponse:
    try:
        row = create_automation_draft(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            name=body.name,
            template_key=body.template_key,
            config=body.config,
        )
    except AutomationValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "自动化配置无效", "errors": exc.errors},
        ) from exc
    return _detail_response(db, row)


@router.get("/runs/{run_id}", response_model=AutomationRunDetailResponse)
def get_automation_run_detail(
    run_id: str,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:read")),
) -> AutomationRunDetailResponse:
    query = db.query(AutomationRun).filter(AutomationRun.team_id == team_id)
    run = (
        query.filter(AutomationRun.id == int(run_id)).first()
        if run_id.isdigit()
        else query.filter(AutomationRun.public_id == run_id).first()
    )
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="运行记录不存在")
    auto = db.query(Automation).filter(Automation.id == run.automation_id, Automation.team_id == team_id).one()
    steps = (
        db.query(AutomationRunStep)
        .filter(AutomationRunStep.run_id == run.id, AutomationRunStep.team_id == team_id)
        .order_by(AutomationRunStep.step_index.asc())
        .all()
    )
    cards = (
        db.query(AutomationConfirmation)
        .filter(AutomationConfirmation.run_id == run.id, AutomationConfirmation.team_id == team_id)
        .order_by(AutomationConfirmation.id.asc())
        .all()
    )
    ctx = dict(run.context_json or {})
    base = _run_list_item(run, str(auto.public_id))
    error_view = (
        AutomationRunErrorView(
            code=str(run.error_code or "FAILED"),
            message=str(run.error_message or "运行失败"),
            retryable=bool(run.error_retryable),
            suggestion=run.error_suggestion,
            attempt_count=int(run.attempt_count or 0),
        )
        if run.error_message
        else None
    )
    return AutomationRunDetailResponse(
        **base.model_dump(),
        automation_name=str(auto.name),
        prompt_tokens=int(run.prompt_tokens or 0),
        completion_tokens=int(run.completion_tokens or 0),
        error=error_view,
        conclusion=ctx.get("conclusion"),
        draft_summary=ctx.get("draft_summary"),
        evidence=list(ctx.get("evidence") or []),
        links=list(ctx.get("links") or []),
        steps=[
            AutomationRunStepView(
                step_index=int(s.step_index),
                step_key=str(s.step_key),
                step_kind=str(s.step_kind),
                title=str(s.title),
                status=str(s.status),
                input_json=s.input_json,
                output_json=s.output_json,
                error_message=s.error_message,
                elapsed_ms=s.elapsed_ms,
                started_at=s.started_at,
                finished_at=s.finished_at,
            )
            for s in steps
        ],
        confirmations=[
            _confirmation_view(
                db,
                c,
                automation=auto,
                run=run,
                can_confirm=access[0],
                denial_reason=access[1],
            )
            for c in cards
            for access in [evaluate_confirmation_access(db, team_id=team_id, card=c, user=current_user)]
        ],
    )


@router.get("/confirmations/{public_id}", response_model=AutomationConfirmationView)
def get_confirmation_detail(
    public_id: str,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> AutomationConfirmationView:
    try:
        card, auto, run, can_confirm, denial_reason = get_confirmation_for_user(
            db, team_id=team_id, public_id=public_id, user=current_user
        )
    except ConfirmationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _confirmation_view(db, card, automation=auto, run=run, can_confirm=can_confirm, denial_reason=denial_reason)


@router.put("/confirmations/{public_id}", response_model=AutomationConfirmationView)
def update_confirmation_draft(
    public_id: str,
    body: AutomationConfirmationEditRequest,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> AutomationConfirmationView:
    try:
        card = edit_confirmation_draft(
            db,
            team_id=team_id,
            public_id=public_id,
            user=current_user,
            expected_version=body.expected_version,
            updates=body.payload,
        )
    except ConfirmationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except AutomationPermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ConfirmationStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _confirmation_view(db, card, can_confirm=True)


@router.post("/confirmations/{public_id}/confirm", response_model=AutomationConfirmationView)
def post_confirm_card(
    public_id: str,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> AutomationConfirmationView:
    try:
        card = confirm_card(db, team_id=team_id, public_id=public_id, user=current_user)
    except ConfirmationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except AutomationPermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (ConfirmationStateError, AutomationWriteConflictError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _confirmation_view(db, card, can_confirm=False)


@router.post("/confirmations/{public_id}/cancel", response_model=AutomationConfirmationView)
def post_cancel_card(
    public_id: str,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> AutomationConfirmationView:
    try:
        card = cancel_card(db, team_id=team_id, public_id=public_id, user=current_user)
    except ConfirmationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except AutomationPermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ConfirmationStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _confirmation_view(db, card, can_confirm=False)


@router.get("/{automation_id}", response_model=AutomationDetailResponse)
def get_automation_detail(
    automation_id: str,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:read")),
) -> AutomationDetailResponse:
    try:
        row = get_automation_or_raise(db, team_id=team_id, automation_id_or_public=automation_id)
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _detail_response(db, row)


@router.put("/{automation_id}", response_model=AutomationDetailResponse)
def update_automation(
    automation_id: str,
    body: AutomationUpdateRequest,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:edit")),
) -> AutomationDetailResponse:
    try:
        row = get_automation_or_raise(db, team_id=team_id, automation_id_or_public=automation_id)
        updated = update_automation_draft(
            db,
            team_id=team_id,
            automation=row,
            user_id=int(current_user.id),
            name=body.name,
            config=body.config,
            expected_draft_revision=body.expected_draft_revision,
        )
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except AutomationConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except AutomationValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "自动化配置无效", "errors": exc.errors},
        ) from exc
    return _detail_response(db, updated)


@router.delete("/{automation_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def delete_automation(
    automation_id: str,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:edit")),
) -> Response:
    try:
        row = get_automation_or_raise(db, team_id=team_id, automation_id_or_public=automation_id)
        delete_automation_draft(db, automation=row)
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except AutomationConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{automation_id}/publish", response_model=AutomationDetailResponse)
def post_publish_automation(
    automation_id: str,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:publish")),
) -> AutomationDetailResponse:
    try:
        row = get_automation_or_raise(db, team_id=team_id, automation_id_or_public=automation_id)
        updated, _ = publish_automation(db, team_id=team_id, automation=row, user_id=int(current_user.id))
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except AutomationValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "无法发布自动化", "errors": exc.errors},
        ) from exc
    return _detail_response(db, updated)


@router.post("/{automation_id}/pause", response_model=AutomationDetailResponse)
def post_pause_automation(
    automation_id: str,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:publish")),
) -> AutomationDetailResponse:
    try:
        row = get_automation_or_raise(db, team_id=team_id, automation_id_or_public=automation_id)
        updated = pause_automation(db, automation=row, user_id=int(current_user.id))
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except AutomationConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _detail_response(db, updated)


@router.post("/{automation_id}/resume", response_model=AutomationDetailResponse)
def post_resume_automation(
    automation_id: str,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:publish")),
) -> AutomationDetailResponse:
    try:
        row = get_automation_or_raise(db, team_id=team_id, automation_id_or_public=automation_id)
        updated = resume_automation(db, team_id=team_id, automation=row, user_id=int(current_user.id))
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except AutomationConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except AutomationValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "无法启用自动化", "errors": exc.errors},
        ) from exc
    return _detail_response(db, updated)


@router.post("/{automation_id}/versions/{version}/restore", response_model=AutomationDetailResponse)
def post_restore_version(
    automation_id: str,
    version: int,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:edit")),
) -> AutomationDetailResponse:
    try:
        row = get_automation_or_raise(db, team_id=team_id, automation_id_or_public=automation_id)
        updated = restore_version_to_draft(
            db, team_id=team_id, automation=row, version_number=version, user_id=int(current_user.id)
        )
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _detail_response(db, updated)


@router.post("/{automation_id}/transfer-owner", response_model=AutomationDetailResponse)
def post_transfer_owner(
    automation_id: str,
    body: AutomationTransferOwnerRequest,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:publish")),
) -> AutomationDetailResponse:
    try:
        row = get_automation_or_raise(db, team_id=team_id, automation_id_or_public=automation_id)
        updated = transfer_automation_owner(
            db,
            team_id=team_id,
            automation=row,
            new_owner_id=body.owner_id,
            operator_id=int(current_user.id),
        )
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except AutomationValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "负责人无效", "errors": exc.errors},
        ) from exc
    return _detail_response(db, updated)


@router.post("/{automation_id}/dry-run", response_model=AutomationRunListItem)
async def post_dry_run(
    automation_id: str,
    body: AutomationManualRunRequest | None = None,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:edit")),
) -> AutomationRunListItem:
    try:
        row = get_automation_or_raise(db, team_id=team_id, automation_id_or_public=automation_id)
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    req = body or AutomationManualRunRequest()
    run = await trigger_manual_or_dry_run(
        db, automation=row, dry_run=True, object_type=req.object_type, object_id=req.object_id
    )
    return _run_list_item(run, str(row.public_id))


@router.post("/{automation_id}/runs", response_model=AutomationRunListItem)
async def post_manual_run(
    automation_id: str,
    body: AutomationManualRunRequest | None = None,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:publish")),
) -> AutomationRunListItem:
    try:
        row = get_automation_or_raise(db, team_id=team_id, automation_id_or_public=automation_id)
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    req = body or AutomationManualRunRequest()
    try:
        run = await trigger_manual_or_dry_run(
            db, automation=row, dry_run=False, object_type=req.object_type, object_id=req.object_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _run_list_item(run, str(row.public_id))


@router.get("/{automation_id}/runs", response_model=AutomationRunsListResponse)
def list_automation_runs(
    automation_id: str,
    status_filter: str | None = Query(default=None, alias="status"),
    include_dry_run: bool = Query(default=True),
    days: int | None = Query(default=None, ge=1, le=90),
    search: str | None = Query(default=None),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("automation:read")),
) -> AutomationRunsListResponse:
    try:
        row = get_automation_or_raise(db, team_id=team_id, automation_id_or_public=automation_id)
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    query = db.query(AutomationRun).filter(
        AutomationRun.team_id == team_id,
        AutomationRun.automation_id == row.id,
    )
    if status_filter and status_filter != "ALL":
        query = query.filter(AutomationRun.status == status_filter)
    if not include_dry_run:
        query = query.filter(AutomationRun.dry_run.is_(False))
    if days is not None:
        cutoff = business_now() - timedelta(days=days)
        query = query.filter(AutomationRun.created_time >= cutoff)

    runs = query.order_by(AutomationRun.created_time.desc(), AutomationRun.id.desc()).limit(200).all()
    if search and search.strip():
        needle = search.strip().lower()
        runs = [
            r
            for r in runs
            if needle in str(r.public_id).lower()
            or needle in str(r.object_name or "").lower()
            or needle in str(r.event_key).lower()
            or needle in str(r.summary_text or "").lower()
        ]
    total_formal = (
        db.query(AutomationRun)
        .filter(
            AutomationRun.team_id == team_id,
            AutomationRun.automation_id == row.id,
            AutomationRun.dry_run.is_(False),
        )
        .count()
    )
    return AutomationRunsListResponse(
        items=[_run_list_item(r, str(row.public_id)) for r in runs],
        total_formal_runs=total_formal,
    )
