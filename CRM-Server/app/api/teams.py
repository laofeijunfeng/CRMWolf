import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.crud.permission import permission_crud
from app.crud.role import role_crud
from app.crud.team import team_crud
from app.crud.user import user_crud
from app.models.user import User
from app.permissions.catalog import SALES, TEAM_OWNER
from app.schemas.team import (
    AddMemberRequest,
    AssignRolesRequest,
    ResetPasswordRequest,
    RoleSimpleResponse,
    TeamCreate,
    TeamInviteRequest,
    TeamJoinRequest,
    TeamMemberResponse,
    TeamResponse,
    TeamSwitchRequest,
    TeamUpdate,
    UpdateMemberNameRequest,
    UserTeamsListResponse,
)
from app.services.acquisition_source_service import seed_default_sources
from app.services.permission_service import permission_service

router = APIRouter(prefix="/v1/teams", tags=["团队"])


def is_team_admin(db: Session, team_id: int, user_id: int) -> bool:
    """判断用户是否为团队管理员（持有团队负责人模板角色）"""
    return TEAM_OWNER in role_crud.user_template_keys(db, user_id, team_id)


@router.post(
    "/",
    response_model=TeamResponse,
    summary="创建团队",
    description="创建新团队\uff0c创建者自动成为团队管理员",
)
def create_team(
    request: TeamCreate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """创建团队"""
    try:
        team = team_crud.create(db, request, owner_id=current_user.id, commit=False)
        team_crud.add_member(db, team.id, current_user.id, set_current=True, commit=False)
        roles = role_crud.create_from_templates(db, team.id, permission_crud.get_catalog_ids(db))
        role_crud.assign_to_user(db, current_user.id, roles[TEAM_OWNER].id, team.id, commit=False)
        permission_service.clear_user_permissions_cache(current_user.id, team.id)
        seed_default_sources(db, team.id, str(current_user.id))
        db.commit()
        db.refresh(team)
    except Exception:
        db.rollback()
        raise

    return team


@router.post("/join", response_model=TeamResponse, summary="加入团队", description="通过邀请码加入团队")
def join_team(
    request: TeamJoinRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """通过邀请码加入团队"""
    # 查找团队
    team = team_crud.get_by_code(db, request.code)
    if not team:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="邀请码无效\uff0c团队不存在"
        )

    # 检查用户是否已加入该团队
    if team_crud.is_member(db, team.id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="已加入该团队"
        )

    # 加入团队
    team_crud.add_member(db, team.id, current_user.id, set_current=True)

    return team


@router.post("/switch", summary="切换当前团队", description="切换用户的当前活跃团队")
def switch_team(
    request: TeamSwitchRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """切换当前团队"""
    # 验证用户属于该团队
    if not team_crud.is_member(db, request.team_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="不属于该团队"
        )

    # 切换当前团队
    team_crud.set_current_team(db, current_user.id, request.team_id)

    return {"message": "团队已切换", "team_id": request.team_id}


@router.get("/me", response_model=TeamResponse, summary="获取当前团队", description="获取用户当前活跃团队信息")
def get_current_team(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """获取当前活跃团队"""
    team = team_crud.get_by_id(db, team_id)
    if not team:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="团队不存在"
        )
    return team


@router.get(
    "/user-teams",
    response_model=UserTeamsListResponse,
    summary="获取用户所有团队",
    description="获取用户所属的所有团队列表",
)
def get_user_teams_list(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """获取用户所有团队"""
    teams = team_crud.get_user_teams(db, current_user.id)
    current_team_id = team_crud.get_user_current_team(db, current_user.id)

    return UserTeamsListResponse(
        teams=[TeamResponse.model_validate(t) for t in teams],
        current_team_id=current_team_id
    )


@router.get("/{team_id}", response_model=TeamResponse, summary="获取团队详情", description="获取团队详细信息")
def get_team(
    team_id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """获取团队详情"""
    # 验证用户属于该团队
    if not team_crud.is_member(db, team_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权访问该团队"
        )

    team = team_crud.get_by_id(db, team_id)
    if not team:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="团队不存在"
        )

    return team


@router.post("/{team_id}/invite", summary="发送邀请邮件", description="向指定邮箱发送团队邀请邮件")
async def invite_member(
    team_id: int,
    request: TeamInviteRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """发送邀请邮件"""
    from app.services.email_service import email_service

    # 验证用户是团队管理员
    if not is_team_admin(db, team_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只有团队管理员可以邀请成员"
        )

    team = team_crud.get_by_id(db, team_id)
    if not team:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="团队不存在"
        )

    # 发送邀请邮件
    success = await email_service.send_team_invite(
        request.email,
        team.name,
        team.code,
        current_user.name
    )

    if not success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="邀请邮件发送失败"
        )

    return {"message": "邀请邮件已发送", "email": request.email}


@router.get(
    "/{team_id}/members",
    response_model=list[TeamMemberResponse],
    summary="获取团队成员列表",
    description="获取团队成员列表\uff08包含角色信息\uff09",
)
def get_team_members(
    team_id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """获取团队成员列表"""
    # 验证用户属于该团队
    if not team_crud.is_member(db, team_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权查看团队成员"
        )

    members = team_crud.get_member_info(db, team_id)

    return [
        TeamMemberResponse(
            id=m["id"],
            name=m["name"],
            email=m["email"],
            avatar_url=m["avatar_url"],
            current_team=m["current_team"],
            joined_at=m["joined_at"],
            roles=[
                RoleSimpleResponse(id=r["id"], name=r["name"], template_key=r["template_key"])
                for r in (json.loads(m["roles"]) if isinstance(m["roles"], str) else m["roles"])
            ]
        )
        for m in members
    ]


@router.delete(
    "/{team_id}/members/{user_id}",
    summary="移除团队成员",
    description="从团队中移除指定成员\uff0c同步删除角色关系",
)
def remove_member(
    team_id: int,
    user_id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """移除团队成员"""
    # 验证用户是团队管理员
    if not is_team_admin(db, team_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只有团队管理员可以移除成员"
        )

    # 不能移除自己
    if user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="不能移除自己"
        )

    # 移除成员(CRUD 已包含删除角色逻辑)
    success = team_crud.remove_member(db, team_id, user_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="该用户不在团队中"
        )

    return {"message": "成员已移除"}


@router.put("/{team_id}", response_model=TeamResponse, summary="更新团队信息", description="更新团队名称等信息")
def update_team(
    team_id: int,
    request: TeamUpdate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """更新团队信息"""
    # 验证用户是团队管理员
    if not is_team_admin(db, team_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只有团队管理员可以更新团队信息"
        )

    team = team_crud.get_by_id(db, team_id)
    if not team:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="团队不存在"
        )

    updated_team = team_crud.update(db, team, request)
    return updated_team


@router.post("/{team_id}/regenerate-code", summary="重置邀请码", description="重新生成团队邀请码")
def regenerate_invite_code(
    team_id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """重新生成邀请码"""
    # 验证用户是团队管理员
    if not is_team_admin(db, team_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只有团队管理员可以重置邀请码"
        )

    new_code = team_crud.regenerate_code(db, team_id)

    return {"message": "邀请码已重置", "code": new_code}


@router.post(
    "/{team_id}/members",
    summary="直接添加成员",
    description="将用户直接添加到团队\uff0c无需对方同意\uff0c默认分配销售成员角色",
)
def add_member_direct(
    team_id: int,
    request: AddMemberRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """直接添加成员到团队"""
    # 验证用户是团队管理员
    if not is_team_admin(db, team_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只有团队管理员可以添加成员"
        )

    # 检查目标用户是否存在
    from app.crud.user import user_crud
    target_user = user_crud.get_by_id(db, request.user_id)
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="用户不存在"
        )

    # 检查用户是否已在团队中
    if team_crud.is_member(db, team_id, request.user_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="用户已在本团队中"
        )

    # 添加用户到团队
    team_crud.add_member(db, team_id, request.user_id, set_current=True)

    # 自动分配本团队的销售模板角色
    sales_role = role_crud.get_by_template(db, team_id, SALES)
    if sales_role and SALES not in role_crud.user_template_keys(db, request.user_id, team_id):
        role_crud.assign_to_user(db, request.user_id, sales_role.id, team_id)
        permission_service.clear_user_permissions_cache(request.user_id, team_id)

    return {"message": "成员已添加", "user_id": request.user_id}


@router.post(
    "/{team_id}/members/{user_id}/roles",
    summary="分配成员角色",
    description="为团队成员分配角色\uff08替换模式\uff09",
)
def assign_member_roles(
    team_id: int,
    user_id: int,
    request: AssignRolesRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """为团队成员分配角色"""
    # 验证用户是团队管理员
    if not is_team_admin(db, team_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只有团队管理员可以分配角色"
        )

    # 不能修改自己的角色(防止误删自己的团队负责人角色)
    if user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="不能修改自己的角色"
        )

    # 检查目标用户是否在团队中
    if not team_crud.is_member(db, team_id, user_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="该用户不在团队中"
        )

    # 验证角色属于本团队
    team_role_ids = role_crud.get_ids(db, team_id)
    for role_id in request.role_ids:
        if role_id not in team_role_ids:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"角色 ID {role_id} 不存在"
            )

    # 批量分配角色(替换模式)
    role_crud.assign_roles_to_user(db, user_id, request.role_ids, team_id)

    return {"message": "角色已分配", "user_id": user_id, "role_ids": request.role_ids}


@router.get(
    "/{team_id}/members/{user_id}/roles",
    response_model=list[RoleSimpleResponse],
    summary="获取成员角色",
    description="获取团队成员的角色列表",
)
def get_member_roles(
    team_id: int,
    user_id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """获取团队成员的角色列表"""
    # 验证用户属于该团队
    if not team_crud.is_member(db, team_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权查看"
        )

    # 检查目标用户是否在团队中
    if not team_crud.is_member(db, team_id, user_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="该用户不在团队中"
        )

    roles = role_crud.get_user_roles(db, user_id, team_id)
    return [RoleSimpleResponse(id=r.id, name=r.name, template_key=r.template_key) for r in roles]


@router.get(
    "/{team_id}/roles",
    response_model=list[RoleSimpleResponse],
    summary="获取团队角色名录",
    description="团队成员可读的角色 id/名称列表，用于显示审批节点等处引用的角色",
)
def get_team_roles(
    team_id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    if not team_crud.is_member(db, team_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权查看"
        )
    return [RoleSimpleResponse(id=r.id, name=r.name, template_key=r.template_key) for r in role_crud.get_multi(db, team_id)]


@router.put(
    "/{team_id}/members/{user_id}/name",
    summary="修改成员用户名",
    description="修改团队成员用户名\uff08仅团队负责人 可调用\uff09",
)
async def update_member_name(
    team_id: int,
    user_id: int,
    request: UpdateMemberNameRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    修改团队成员用户名\uff08仅团队负责人 可调用\uff09
    """
    # 权限检查:仅团队负责人 可调用
    if not is_team_admin(db, team_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅团队所有者可修改成员用户名"
        )

    # 检查目标用户是否属于该团队
    target_user = user_crud.get_by_id(db, user_id)
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="用户不存在"
        )

    user_roles = role_crud.get_user_roles(db, user_id, team_id)
    if not user_roles:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该用户不属于当前团队"
        )

    target_user.name = request.name
    db.commit()
    db.refresh(target_user)

    return {"message": f"已修改 {target_user.email} 的用户名", "user_id": target_user.id, "name": target_user.name}


@router.post(
    "/{team_id}/members/{user_id}/reset-password",
    summary="重置成员密码",
    description="重置团队成员密码\uff08仅团队负责人 可调用\uff09",
)
async def reset_member_password(
    team_id: int,
    user_id: int,
    request: ResetPasswordRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    重置团队成员密码\uff08仅团队负责人 可调用\uff09

    直接设置新密码\uff0c无需验证旧密码
    """
    # 权限检查:仅团队负责人 可调用
    if not is_team_admin(db, team_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅团队所有者可重置成员密码"
        )

    # 检查目标用户是否属于该团队
    target_user = user_crud.get_by_id(db, user_id)
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="用户不存在"
        )

    # 检查目标用户是否属于该团队(通过角色关联)
    user_roles = role_crud.get_user_roles(db, user_id, team_id)
    if not user_roles:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该用户不属于当前团队"
        )

    # 更新密码(复用现有 CRUD 方法)
    user_crud.set_password(db, target_user, request.new_password)

    return {"message": f"已重置 {target_user.name} 的密码"}
