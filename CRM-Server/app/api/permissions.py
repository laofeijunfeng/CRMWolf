
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user_team, require_permission
from app.crud.permission import permission_crud
from app.crud.role import role_crud
from app.permissions.catalog import catalog_groups
from app.schemas.permission import (
    PermissionCatalogGroup,
    PermissionCatalogItem,
    PermissionCatalogResponse,
    PermissionResponse,
    RolePermissionCreate,
)
from app.services.permission_service import permission_service

router = APIRouter(prefix="/permissions", tags=["权限管理"])


@router.get(
    "",
    response_model=list[PermissionResponse],
    summary="获取权限列表",
    description="获取系统中的所有权限列表\uff0c支持按资源和操作类型筛选",
)
def get_permissions(
    skip: int = Query(0, ge=0, description="跳过记录数"),
    limit: int = Query(100, ge=1, le=100, description="返回记录数"),
    resource: str | None = Query(None, description="资源类型"),
    action: str | None = Query(None, description="操作类型"),
    include_inactive: bool = Query(False, description="是否包含已停用权限\uff0c仅用于审计"),
    current_user = Depends(require_permission("permission:manage")),
    db: Session = Depends(get_db)
):
    permissions = permission_crud.get_multi(
        db,
        skip=skip,
        limit=limit,
        resource=resource,
        action=action,
        include_inactive=include_inactive,
    )
    return permissions


@router.get(
    "/catalog",
    response_model=PermissionCatalogResponse,
    summary="获取权限目录",
    description="角色页使用的权限目录: 按业务分组, 组内数据范围在前、功能开关在后",
    dependencies=[Depends(require_permission("role:view"))],
)
def get_permission_catalog(db: Session = Depends(get_db)) -> PermissionCatalogResponse:  # noqa: B008
    ids = permission_crud.get_catalog_ids(db)
    return PermissionCatalogResponse(
        groups=[
            PermissionCatalogGroup(
                key=group.key,
                name=group.name,
                permissions=[
                    PermissionCatalogItem(
                        id=ids[entry.code],
                        code=entry.code,
                        name=entry.name,
                        kind=entry.kind,
                        description=entry.description,
                        requires=sorted(entry.requires),
                    )
                    for entry in entries
                    if entry.code in ids
                ],
            )
            for group, entries in catalog_groups()
        ]
    )


@router.get(
    "/{permission_id}",
    response_model=PermissionResponse,
    summary="获取权限详情",
    description="根据权限ID获取权限的详细信息",
)
def get_permission(
    permission_id: int,
    current_user = Depends(require_permission("permission:manage")),
    db: Session = Depends(get_db)
):
    permission = permission_crud.get_by_id(db, permission_id)
    if not permission:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="权限不存在"
        )
    return permission


@router.post(
    "/{permission_id}/roles",
    status_code=status.HTTP_201_CREATED,
    summary="为角色分配权限",
    description="为指定角色分配权限\uff0c并清除相关用户权限缓存",
)
def assign_permission_to_role(
    permission_id: int,
    role_permission: RolePermissionCreate,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(require_permission("permission:manage")),
    db: Session = Depends(get_db)
):
    permission = permission_crud.get_by_id(db, permission_id)
    if not permission:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="权限不存在"
        )
    
    if role_permission.permission_id != permission_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="权限ID不匹配"
        )
    
    role = role_crud.get_by_id(db, role_permission.role_id, team_id)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="角色不存在"
        )
    
    result = permission_crud.assign_to_role(db, role_permission.role_id, role_permission.permission_id)
    
    permission_service.invalidate_cache_on_role_permission_change(role_permission.role_id, team_id)
    
    return result

@router.delete(
    "/{permission_id}/roles/{role_id}",
    summary="移除角色权限",
    description="移除指定角色的权限\uff0c并清除相关用户权限缓存",
)
def remove_permission_from_role(
    permission_id: int,
    role_id: int,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(require_permission("permission:manage")),
    db: Session = Depends(get_db)
):
    permission = permission_crud.get_by_id(db, permission_id)
    if not permission:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="权限不存在"
        )
    
    role = role_crud.get_by_id(db, role_id, team_id)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="角色不存在"
        )
    
    success = permission_crud.remove_from_role(db, role_id, permission_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="角色权限关联不存在"
        )
    
    permission_service.invalidate_cache_on_role_permission_change(role_id, team_id)
    
    return {"message": "权限已移除"}
