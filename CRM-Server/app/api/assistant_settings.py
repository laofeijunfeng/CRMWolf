"""/v1/assistant settings routes: preferences, team conventions and saved questions (CRM-294)."""
# ruff: noqa: B008

from __future__ import annotations

from typing import TYPE_CHECKING, NoReturn

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team, require_permission
from app.schemas.assistant_settings import (
    AmbiguityTermView,
    AssistantPreferenceUpdate,
    AssistantPreferenceView,
    ConventionCreateRequest,
    ConventionDeleteRequest,
    ConventionEnabledRequest,
    ConventionPublishRequest,
    ConventionUpdateRequest,
    ConventionView,
    SavedQuestionCreateRequest,
    SavedQuestionView,
    SavedQuestionWrite,
)
from app.services.assistant import conventions, preferences, saved_questions
from app.services.assistant.conventions import ConventionConflict

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.user import User

router = APIRouter(
    prefix="/v1/assistant",
    tags=["CRM Sales Assistant"],
)

_convention_manage = Depends(require_permission("assistant:convention:manage:team"))


def _fail(db: Session, exc: Exception) -> NoReturn:
    """Roll back first, then answer with the status the service error stands for; nothing is dressed up."""
    db.rollback()
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, ConventionConflict):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    raise exc


@router.get("/preferences", response_model=AssistantPreferenceView)
def get_preferences(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> AssistantPreferenceView:
    return preferences.get_view(db, team_id=team_id, user_id=int(current_user.id))


@router.put("/preferences", response_model=AssistantPreferenceView)
def put_preferences(
    request: AssistantPreferenceUpdate,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> AssistantPreferenceView:
    try:
        return preferences.save(db, team_id=team_id, user_id=int(current_user.id), update=request)
    except ValueError as exc:
        _fail(db, exc)


@router.get("/ambiguity-terms", response_model=list[AmbiguityTermView])
def get_ambiguity_terms(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> list[AmbiguityTermView]:
    del team_id, current_user  # The dependencies only require a signed-in member of the team.
    return preferences.list_terms(db)


@router.get("/conventions", response_model=list[ConventionView])
def list_conventions(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> list[ConventionView]:
    # Who may manage conventions is decided here from the granted permissions, never by the client.
    return conventions.list_for(db, team_id=team_id, user_id=int(current_user.id))


@router.post("/conventions", response_model=ConventionView, status_code=status.HTTP_201_CREATED)
def create_convention(
    request: ConventionCreateRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = _convention_manage,
    db: Session = Depends(get_db),
) -> ConventionView:
    return conventions.create(
        db, team_id=team_id, user_id=int(current_user.id), kind=request.kind, title=request.title, body=request.body
    )


@router.patch("/conventions/{public_id}", response_model=ConventionView, dependencies=[_convention_manage])
def update_convention(
    public_id: str,
    request: ConventionUpdateRequest,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
) -> ConventionView:
    try:
        return conventions.update(
            db,
            team_id=team_id,
            public_id=public_id,
            expected_version=request.expected_version,
            title=request.title,
            body=request.body,
        )
    except (LookupError, ValueError) as exc:
        _fail(db, exc)


@router.post("/conventions/{public_id}/publish", response_model=ConventionView)
def publish_convention(
    public_id: str,
    request: ConventionPublishRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = _convention_manage,
    db: Session = Depends(get_db),
) -> ConventionView:
    try:
        return conventions.publish(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            public_id=public_id,
            expected_version=request.expected_version,
        )
    except (LookupError, ValueError) as exc:
        _fail(db, exc)


@router.post("/conventions/{public_id}/enabled", response_model=ConventionView, dependencies=[_convention_manage])
def set_convention_enabled(
    public_id: str,
    request: ConventionEnabledRequest,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
) -> ConventionView:
    try:
        return conventions.set_enabled(
            db, team_id=team_id, public_id=public_id, enabled=request.enabled, expected_version=request.expected_version
        )
    except (LookupError, ValueError) as exc:
        _fail(db, exc)


@router.delete(
    "/conventions/{public_id}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[_convention_manage],
)
def delete_convention(
    public_id: str,
    request: ConventionDeleteRequest,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
) -> None:
    try:
        conventions.delete(db, team_id=team_id, public_id=public_id, expected_version=request.expected_version)
    except (LookupError, ValueError) as exc:
        _fail(db, exc)


@router.get("/saved-questions", response_model=list[SavedQuestionView])
def list_saved_questions(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> list[SavedQuestionView]:
    return saved_questions.list_own(db, team_id=team_id, user_id=int(current_user.id))


@router.post("/saved-questions", response_model=SavedQuestionView, status_code=status.HTTP_201_CREATED)
def create_saved_question(
    request: SavedQuestionCreateRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> SavedQuestionView:
    try:
        return saved_questions.create(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            title=request.title,
            content=request.content,
            client_request_id=request.client_request_id,
        )
    except ValueError as exc:
        _fail(db, exc)


@router.patch("/saved-questions/{public_id}", response_model=SavedQuestionView)
def update_saved_question(
    public_id: str,
    request: SavedQuestionWrite,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> SavedQuestionView:
    try:
        return saved_questions.update(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            public_id=public_id,
            title=request.title,
            content=request.content,
        )
    except LookupError as exc:
        _fail(db, exc)


@router.delete("/saved-questions/{public_id}", response_model=None, status_code=status.HTTP_204_NO_CONTENT)
def delete_saved_question(
    public_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> None:
    try:
        saved_questions.delete(db, team_id=team_id, user_id=int(current_user.id), public_id=public_id)
    except LookupError as exc:
        _fail(db, exc)
