"""The retired CRM AI Agent new-input endpoint (ADR 0003 §3)."""

# ruff: noqa: B008, TC001, TC002 -- FastAPI resolves the endpoint's annotations at import time.
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials

from app.core.deps import get_current_active_user, get_current_user_team, security
from app.models.user import User
from app.services.agent.ui.schemas import AgentChatRequest

router = APIRouter(prefix="/v1/agent", tags=["CRM AI Agent"])


@router.post("/chat/stream")
async def stream_agent_chat(
    request: AgentChatRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> None:
    """Answer 410 after the same auth, team and type checks the live endpoint had; never dispatch."""

    payload = getattr(current_user, "_token_payload", {}) or {}
    if payload.get("purpose") == "agent_worker":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="无效的执行凭证")
    del request, team_id, credentials
    raise HTTPException(status_code=status.HTTP_410_GONE, detail="AI Agent 已下线。请使用销售助手。")
