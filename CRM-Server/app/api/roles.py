
from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user_team, require_permission
from app.crud.permission import permission_crud
from app.crud.role import role_crud
from app.crud.team import user_team_crud
from app.models.permission import Permission
from app.models.role import Role
from app.permissions.catalog import TEAM_OWNER, template_codes
from app.schemas.permission import PermissionResponse
from app.schemas.role import (
    RoleCopy,
    RoleCreate,
    RolePermissionsUpdate,
    RoleResponse,
    RoleTemplateSync,
    RoleUpdate,
    RoleUserResponse,
    RoleWithPermissions,
    UserRoleCreate,
)
from app.services.permission_service import permission_service

router = APIRouter(prefix="/roles", tags=["角色管理"])


def _team_role(db: Session, role_id: int, team_id: int) -> Role:
    """其他团队的角色与不存在的角色同样返回 404, 不泄露存在性。"""
    role = role_crud.get_by_id(db, role_id, team_id)
    if role is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="角色不存在")
    return role


def _ensure_unique_name(db: Session, team_id: int, name: str, role_id: int | None = None) -> None:
    existing = role_crud.get_by_name(db, team_id, name)
    if existing is not None and existing.id != role_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="本团队已有同名角色")


def _response(role: Role, member_count: int = 0) -> RoleResponse:
    return RoleResponse(
        id=role.id,
        team_id=role.team_id,
        name=role.name,
        description=role.description,
        template_key=role.template_key,
        template_pending_count=len(role_crud.pending_template_codes(role)),
        member_count=member_count,
        created_at=role.created_at,
        updated_at=role.updated_at,
    )


@router.get("", response_model=list[RoleResponse], summary="获取角色列表", description="获取当前团队的角色列表")
def get_roles(
    skip: int = Query(0, ge=0, description="跳过记录数"),
    limit: int = Query(100, ge=1, le=100, description="返回记录数"),
    current_user = Depends(require_permission("role:view")),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    counts = role_crud.member_counts(db, team_id)
    return [_response(role, counts.get(role.id, 0)) for role in role_crud.get_multi(db, team_id, skip=skip, limit=limit)]


@router.get(
    "/{role_id}",
    response_model=RoleWithPermissions,
    summary="获取角色详情",
    description="获取当前团队指定角色的详细信息，包括该角色拥有的所有权限",
)
def get_role(
    role_id: int,
    current_user = Depends(require_permission("role:view")),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    role = _team_role(db, role_id, team_id)
    counts = role_crud.member_counts(db, team_id)
    return RoleWithPermissions(
        **_response(role, counts.get(role.id, 0)).model_dump(),
        permissions=permission_crud.get_role_permissions(db, role_id),
    )


@router.get(
    "/{role_id}/users",
    response_model=list[RoleUserResponse],
    summary="获取角色成员",
    description="获取当前团队内拥有指定角色的成员",
)
def get_role_users(
    role_id: int,
    current_user = Depends(require_permission("role:view")),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    _team_role(db, role_id, team_id)
    users = role_crud.get_role_users(db, role_id, team_id)
    return [
        RoleUserResponse(
            id=user.id,
            name=user.name,
            email=user.email,
            avatar_url=user.avatar_url,
            status=user.status.value if hasattr(user.status, "value") else str(user.status),
        )
        for user in users
    ]


@router.post(
    "",
    response_model=RoleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建角色",
    description="在当前团队按基础模板创建自定义角色，名称在团队内唯一，空白角色不带任何权限",
)
def create_role(
    role: RoleCreate,
    current_user = Depends(require_permission("role:manage")),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    _ensure_unique_name(db, team_id, role.name)
    ids = permission_crud.get_catalog_ids(db)
    codes = template_codes(role.base_template)
    return _response(role_crud.create(db, team_id, role, {ids[code] for code in codes if code in ids}))


@router.post(
    "/{role_id}/copy",
    response_model=RoleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="复制角色",
    description="复制当前团队指定角色已保存的权限为新的自定义角色",
)
def copy_role(
    role_id: int,
    role: RoleCopy,
    current_user = Depends(require_permission("role:manage")),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    source = _team_role(db, role_id, team_id)
    _ensure_unique_name(db, team_id, role.name)
    return _response(role_crud.create(db, team_id, role, role_crud.permission_ids(db, source.id)))


@router.put("/{role_id}", response_model=RoleResponse, summary="更新角色", description="更新当前团队指定角色的信息")
def update_role(
    role_id: int,
    role: RoleUpdate,
    current_user = Depends(require_permission("role:manage")),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    db_role = _team_role(db, role_id, team_id)
    if role.name is not None:
        _ensure_unique_name(db, team_id, role.name, role_id)
    updated = role_crud.update(db, db_role, role)
    return _response(updated, role_crud.member_counts(db, team_id).get(role_id, 0))


@router.delete(
    "/{role_id}",
    response_model=RoleResponse,
    summary="删除角色",
    description="删除当前团队没有成员的角色；团队负责人角色不可删除",
)
def delete_role(
    role_id: int,
    current_user = Depends(require_permission("role:manage")),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    role = _team_role(db, role_id, team_id)
    if role.template_key == TEAM_OWNER:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="团队负责人角色不可删除")
    if role_crud.member_counts(db, team_id).get(role_id, 0):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="角色仍有成员，请先移除成员")
    response = _response(role)
    role_crud.delete(db, role)
    return response


@router.get(
    "/{role_id}/template-sync",
    response_model=RoleTemplateSync,
    summary="查看模板更新",
    description="列出岗位模板新增、尚未同步到该角色的权限",
)
def get_template_sync(
    role_id: int,
    current_user = Depends(require_permission("role:view")),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    role = _team_role(db, role_id, team_id)
    pending = role_crud.pending_template_codes(role)
    permissions = (
        db.query(Permission).filter(Permission.code.in_(pending)).order_by(Permission.code).all() if pending else []
    )
    return RoleTemplateSync(role_id=role.id, template_key=role.template_key, pending=permissions)


@router.post(
    "/{role_id}/template-sync",
    response_model=RoleResponse,
    summary="同步模板更新",
    description="把岗位模板新增的权限授予该角色；不收回已有权限，不同步则保持不变",
)
def sync_template(
    role_id: int,
    current_user = Depends(require_permission("permission:manage")),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    role = _team_role(db, role_id, team_id)
    if role_crud.sync_template(db, role, permission_crud.get_catalog_ids(db)):
        permission_service.invalidate_cache_on_role_permission_change(role_id, team_id)
    return _response(role, role_crud.member_counts(db, team_id).get(role_id, 0))


@router.post(
    "/{role_id}/users",
    status_code=status.HTTP_201_CREATED,
    summary="为用户分配角色",
    description="为指定用户分配角色",
)
def assign_role_to_user(
    role_id: int,
    user_role: UserRoleCreate,
    current_user = Depends(require_permission("role:manage")),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    _team_role(db, role_id, team_id)
    if user_role.role_id != role_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="角色ID不匹配"
        )
    if user_role.team_id != team_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="不能管理其他团队的角色")
    if user_team_crud.get_by_user_and_team(db, user_role.user_id, team_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="团队成员不存在")

    result = role_crud.assign_to_user(db, user_role.user_id, user_role.role_id, user_role.team_id)
    permission_service.clear_user_permissions_cache(user_role.user_id, user_role.team_id)
    return result


@router.delete("/{role_id}/users/{user_id}", summary="移除用户角色", description="移除指定用户在指定团队的角色")
def remove_role_from_user(
    role_id: int,
    user_id: int,
    team_id: int = Query(..., description="团队ID"),
    current_user = Depends(require_permission("role:manage")),
    current_team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    if team_id != current_team_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="不能管理其他团队的角色")
    _team_role(db, role_id, team_id)
    if user_team_crud.get_by_user_and_team(db, user_id, team_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="团队成员不存在")

    success = role_crud.remove_from_user(db, user_id, role_id, team_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="用户角色关联不存在"
        )

    permission_service.clear_user_permissions_cache(user_id, team_id)
    return {"message": "角色已移除"}


@router.put(
    "/{role_id}/permissions",
    response_model=list[PermissionResponse],
    summary="更新角色权限",
    description="批量更新当前团队角色的权限列表",
)
def update_role_permissions(
    role_id: int,
    data: RolePermissionsUpdate = Body(..., description="权限ID列表"),
    current_user = Depends(require_permission("permission:manage")),
    team_id: int = Depends(get_current_user_team),
    db: Session = Depends(get_db)
):
    """批量更新角色权限

    - permission_ids: 新的权限ID列表，会替换原有权限
    """
    _team_role(db, role_id, team_id)

    for permission_id in data.permission_ids:
        permission = permission_crud.get_by_id(db, permission_id)
        if not permission:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"权限 {permission_id} 不存在"
            )

    permissions = role_crud.update_permissions(db, role_id, data.permission_ids)
    permission_service.invalidate_cache_on_role_permission_change(role_id, team_id)
    return permissions
