from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.crud.opportunity import _bump_opportunity_version, _lock_opportunity, opportunity_crud
from app.crud.procurement import opportunity_stage_snapshot_crud, procurement_stage_template_crud
from app.models.opportunity import Opportunity
from app.models.procurement import OpportunityStageSnapshot
from app.models.user import User
from app.schemas.procurement import OpportunityStageSnapshotResponse, ProcurementStageTemplateResponse
from app.utils.public_id import is_opportunity_public_id

router = APIRouter(prefix="/v1/opportunities", tags=["商机阶段管理"])


def _get_opportunity_or_404(db: Session, opportunity_id: str, team_id: int) -> Opportunity:
    if not is_opportunity_public_id(opportunity_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="商机不存在或不属于当前团队"
        )
    opportunity = opportunity_crud.get_by_public_id(db, opportunity_id, team_id)
    if not opportunity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="商机不存在或不属于当前团队"
        )
    return opportunity


def _snapshot_response(snapshot: OpportunityStageSnapshot, opportunity_public_id: str) -> dict:
    return {
        "id": snapshot.id,
        "opportunity_id": opportunity_public_id,
        "procurement_stage_template_id": snapshot.procurement_stage_template_id,
        "stage_name": snapshot.stage_name,
        "win_probability": snapshot.win_probability,
        "template_sort_order": snapshot.template_sort_order,
        "template_code": snapshot.template_code,
        "snapshot_version": snapshot.snapshot_version,
        "entered_at": snapshot.entered_at,
        "exited_at": snapshot.exited_at,
    }


@router.get(
    "/{opportunity_id}/current-stage",
    response_model=OpportunityStageSnapshotResponse,
    summary="获取商机当前阶段",
    description="""
获取商机当前所在的阶段快照信息。

**业务规则：**
- 返回最新的未退出的阶段快照
- 包含阶段名称、赢率、进入时间等信息
""",
)
def get_opportunity_current_stage(
    opportunity_id: str = Path(..., description="商机对外ID（路径参数）"),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user)
):
    opportunity = _get_opportunity_or_404(db, opportunity_id, team_id)

    snapshot = opportunity_stage_snapshot_crud.get_current(db, opportunity.id)
    if not snapshot:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"商机 {opportunity_id} 没有当前阶段"
        )
    return _snapshot_response(snapshot, opportunity.public_id)


@router.get(
    "/{opportunity_id}/stage-history",
    response_model=list[OpportunityStageSnapshotResponse],
    summary="获取商机阶段历史",
    description="""
获取商机的所有阶段历史记录。

**业务规则：**
- 按进入时间倒序返回
- 包含已退出的历史阶段
- 显示每个阶段的停留时间
""",
)
def get_opportunity_stage_history(
    opportunity_id: str = Path(..., description="商机对外ID（路径参数）"),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user)
):
    opportunity = _get_opportunity_or_404(db, opportunity_id, team_id)

    history = opportunity_stage_snapshot_crud.get_history(db, opportunity.id)
    return [_snapshot_response(snapshot, opportunity.public_id) for snapshot in history]


@router.get(
    "/{opportunity_id}/available-stages",
    response_model=list[ProcurementStageTemplateResponse],
    summary="获取可推进到的阶段",
    description="""
获取商机可以推进到的阶段列表。

**业务规则：**
- 只返回当前阶段之后的阶段
- 包括允许跳过的阶段
- 按sort_order排序
""",
)
def get_available_stages(
    opportunity_id: str = Path(..., description="商机对外ID（路径参数）"),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user)
):
    opportunity = _get_opportunity_or_404(db, opportunity_id, team_id)

    # 获取可用的阶段
    available = opportunity_stage_snapshot_crud.get_available_stages(db, opportunity.id)
    return available


@router.post(
    "/{opportunity_id}/set-procurement-method",
    response_model=OpportunityStageSnapshotResponse,
    summary="设置商机采购方式",
    description="""
为商机设置采购方式，并自动进入默认起始阶段。

**业务规则：**
- 只能为没有阶段的商机设置采购方式
- 设置后会自动创建默认起始阶段的快照
- 同时更新商机的采购方式字段

**使用场景：**
- 创建商机时没有选择采购方式
- 需要修改商机的采购方式
""",
)
def set_opportunity_procurement_method(
    opportunity_id: str,
    procurement_method_id: int,
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user)
):
    opportunity = _get_opportunity_or_404(db, opportunity_id, team_id)
    # The customer source fence must precede the opportunity row lock and any snapshot write.
    opportunity = _lock_opportunity(db, opportunity.id, team_id)
    if opportunity is None or opportunity.public_id != opportunity_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="商机不存在或不属于当前团队"
        )

    # Recheck permission and current stage while holding the opportunity row lock.
    if opportunity.owner_id != str(current_user.id) and not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只有商机负责人或管理员可以设置采购方式"
        )

    from app.crud.procurement import procurement_method_crud
    procurement_method = procurement_method_crud.get(db, procurement_method_id)
    if procurement_method is None or procurement_method.team_id != team_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"采购方式 {procurement_method_id} 不存在"
        )
    if procurement_method.is_active != 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="只能使用已启用的采购方式"
        )

    existing_snapshot = opportunity_stage_snapshot_crud.get_current(db, opportunity.id)
    if existing_snapshot:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="商机已有阶段，不能修改采购方式。请使用推进阶段功能"
        )

    default_stage = procurement_stage_template_crud.get_default_stage(
        db, procurement_method_id, team_id
    )
    if not default_stage:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"采购方式 {procurement_method_id} 没有设置默认起始阶段"
        )

    try:
        # CRUD flushes the snapshot and source progress without committing either.
        new_snapshot = opportunity_stage_snapshot_crud.create(
            db, opportunity.id, default_stage, commit=False
        )
        opportunity.procurement_method_id = procurement_method_id
        opportunity.current_stage_snapshot_id = new_snapshot.id
        opportunity.current_stage_name = new_snapshot.stage_name
        opportunity.current_win_probability = new_snapshot.win_probability
        opportunity.current_stage_entered_at = new_snapshot.entered_at
        response = _snapshot_response(new_snapshot, opportunity.public_id)
        _bump_opportunity_version(opportunity)
        from app.models.deal_journey import DealJourneyEventType, DealJourneySourceType
        from app.services.automation.events import enqueue_deal_journey_event

        enqueue_deal_journey_event(
            db,
            team_id=team_id,
            customer_id=int(opportunity.customer_id),
            deal_journey_id=opportunity.deal_journey_id,
            event_type=DealJourneyEventType.OPPORTUNITY_STAGE_CHANGED,
            source_type=DealJourneySourceType.OPPORTUNITY_STAGE_SNAPSHOT,
            source_id=int(new_snapshot.id),
            event_time=new_snapshot.entered_at,
            actor_id=str(current_user.id),
            summary=f"商机进入初始阶段: {new_snapshot.stage_name}",
            metadata={"opportunity_id": int(opportunity.id), "stage_name": new_snapshot.stage_name},
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return response
