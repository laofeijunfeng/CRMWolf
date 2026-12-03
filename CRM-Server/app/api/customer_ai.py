"""
AI 解析客户信息接口

包含两个功能\uff1a
1. 客户活动解析\uff08MagicWand 魔术棒功能\uff09- 已有
2. 客户创建解析\uff08AI 智能创建\uff09- 新增
"""
import json
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.customers import _ensure_customer_name_available
from app.core.database import SessionLocal, get_db
from app.core.deps import (
    check_customer_activity_permission,
    check_customer_view_permission,
    get_current_active_user,
    get_current_user_team,
)
from app.models.user import User
from app.schemas.customer_ai import CustomerAICreateRequest as CustomerActivityAICreateRequest

# 已有功能(MagicWand)
from app.schemas.customer_ai import CustomerAIParseRequest

# 新增功能(AI 创建客户)
from app.schemas.customer_ai_create import CustomerAICreateParseRequest
from app.schemas.customer_ai_create import CustomerAICreateRequest as CustomerCreateAIRequest
from app.services.ai_parser.factory import EntityAIParserFactory
from app.services.customer_ai_confirmed_write_service import customer_ai_confirmed_write_service
from app.services.customer_lifecycle_post_commit_coordinator import (
    customer_lifecycle_post_commit_coordinator,
)
from app.services.follow_up_parser import follow_up_parser_service

router = APIRouter(prefix="/v1/customers/ai", tags=["AI 客户活动"])
logger = logging.getLogger(__name__)


@router.post("/parse")
async def parse_customer_activity(
    request: CustomerAIParseRequest,
    current_user: User = Depends(get_current_active_user),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    """
    AI 解析客户活动信息\uff08SSE 流式响应\uff09

    SSE 事件类型\uff1a
    - status: 状态更新
    - content: AI 思考过程内容片段
    - parsed: 解析完成\uff0c返回结构化信息
    - error: 错误信息
    """
    customer = check_customer_view_permission(request.customer_id, team_id, current_user, db)

    async def generate_sse() -> AsyncIterator[str]:
        db = SessionLocal()
        try:
            # 构建带客户上下文的消息
            context_message = (
                f"[客户\uff1a{request.customer_name}\uff08ID\uff1a{customer.public_id}\uff09]\n"
                f"{request.content}"
            )

            async for event in follow_up_parser_service.parse_follow_up_info_stream(
                db=db,
                user_message=context_message,
                team_id=team_id
            ):
                # 添加客户信息到 parsed 事件
                if event["event"] == "parsed":
                    event["customer_id"] = customer.public_id
                    event["customer_name"] = request.customer_name
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            db.close()

    return StreamingResponse(
        generate_sse(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


@router.post("/create", status_code=status.HTTP_201_CREATED)
async def create_customer_activity_from_ai(
    request: CustomerActivityAICreateRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    从 AI 解析结果创建客户活动\uff08用户确认后提交\uff09

    处理 next_action 和 next_follow_time\uff08相对时间转换为具体日期\uff09
    """
    customer = check_customer_activity_permission(request.customer_id, team_id, current_user, db)
    result = await customer_ai_confirmed_write_service.create_customer_activity(
        db=db,
        customer_id=customer.id,
        customer_public_id=customer.public_id,
        team_id=team_id,
        user_id=current_user.id,
        content=request.content,
        method=request.method,
        next_action=request.next_action,
        next_follow_time_text=request.next_follow_time,
        operator_name=current_user.name if hasattr(current_user, "name") else None,
        action_namespace="customer_activity_magic_wand",
    )
    activity = result.activity

    return {
        "id": activity.id,
        "customer_id": customer.public_id,
        "source_content": request.content,
        "activity_kind": activity.activity_kind,
        "next_action": request.next_action,
        "next_follow_time": result.next_follow_time_iso,
        "idempotent_replay": result.idempotent_replay,
    }


# ==================== 新增功能:AI 创建客户 ====================

@router.post("/create/parse")
async def parse_customer_create_info(
    request: CustomerAICreateParseRequest,
    current_user: User = Depends(get_current_active_user),
    team_id: int = Depends(get_current_user_team)
):
    """
    AI 解析客户创建信息\uff08SSE 流式响应\uff09
    
    用于 AI 智能创建客户
    """
    parser = EntityAIParserFactory.get_parser("customer")
    if not parser:
        raise HTTPException(status_code=500, detail="Parser not found")
    
    async def generate_sse() -> AsyncIterator[str]:
        db = SessionLocal()
        try:
            async for event in parser.parse_stream(db, request.content, team_id):
                yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
        except Exception as e:
            logger.exception("Customer create AI parse stream failed")
            event = {"event": "error", "message": f"AI 解析失败\uff1a{e!s}"}
            yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
        finally:
            db.close()
    
    return StreamingResponse(
        generate_sse(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


@router.post("/create/submit", status_code=status.HTTP_201_CREATED)
async def create_customer_from_ai(
    request: CustomerCreateAIRequest,
    current_user: User = Depends(get_current_active_user),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    """
    从 AI 解析结果创建客户\uff08用户确认后提交\uff09
    
    创建客户 + 主联系人 + 触发档案生成 + 创建客户活动
    """
    parser = EntityAIParserFactory.get_parser("customer")
    if not parser:
        raise HTTPException(status_code=500, detail="Parser not found")

    _ensure_customer_name_available(db, request.customer_info.account_name, team_id)
    
    try:
        # 创建客户 + 主联系人
        customer = await parser.create_entity(
            db=db,
            parsed_data={
                "customer_info": request.customer_info.model_dump(),
                "contact_info": request.contact_info.model_dump(),
                "follow_up_info": request.follow_up_info.model_dump() if request.follow_up_info else None
            },
            user_id=str(current_user.id),
            team_id=team_id
        )
        try:
            lifecycle_work = customer_lifecycle_post_commit_coordinator.enqueue_after_commit(
                customer=customer,
                actor_id=str(current_user.id),
                trigger_type="customer_created",
            )
            lifecycle_warnings = customer_lifecycle_post_commit_coordinator.kick(lifecycle_work)
            if lifecycle_warnings:
                logger.warning("AI 创建客户后台任务已有恢复凭据: %s", "; ".join(lifecycle_warnings))
        except Exception:
            logger.exception("AI 创建客户后的后台任务唤醒失败")
        
        # 执行创建后的额外操作(仅创建客户活动)
        await parser.post_create_actions(
            db=db,
            entity=customer,
            parsed_data={
                "customer_info": request.customer_info.model_dump(),
                "contact_info": request.contact_info.model_dump(),
                "follow_up_info": request.follow_up_info.model_dump() if request.follow_up_info else None
            },
            user_id=str(current_user.id),
            team_id=team_id
        )
        
        return {
            "id": customer.public_id,
            "public_id": customer.public_id,
            "account_name": customer.account_name,
            "city": customer.city,
            "status": customer.status
        }
    
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建失败\uff1a{e!s}")
