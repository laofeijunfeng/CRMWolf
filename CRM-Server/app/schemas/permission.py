from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class PermissionBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, description="权限名称")
    code: str = Field(..., min_length=1, max_length=100, description="权限代码")
    resource: str = Field(..., min_length=1, max_length=50, description="资源类型")
    action: str = Field(..., min_length=1, max_length=50, description="操作类型")
    scope: str | None = Field(None, max_length=50, description="权限范围")
    description: str | None = Field(None, description="权限描述")


class PermissionResponse(PermissionBase):
    id: int
    is_active: bool = Field(True, description="是否可用于新授权")
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class RolePermissionCreate(BaseModel):
    role_id: int = Field(..., description="角色ID")
    permission_id: int = Field(..., description="权限ID")


class RolePermissionResponse(BaseModel):
    id: int
    role_id: int
    permission_id: int
    created_at: datetime

    class Config:
        from_attributes = True


class UserPermissionResponse(BaseModel):
    id: int = Field(..., description="权限ID")
    code: str = Field(..., description="权限编码")
    name: str = Field(..., description="权限名称")
    resource: str = Field(..., description="资源类型")
    action: str = Field(..., description="操作类型")
    scope: str | None = Field(None, description="权限范围")
    description: str | None = Field(None, description="权限描述")

    class Config:
        from_attributes = True


class UserPermissionsListResponse(BaseModel):
    permissions: list[UserPermissionResponse] = Field(..., description="权限列表")
    total: int = Field(..., description="权限总数")
    cached: bool = Field(False, description="是否来自缓存")


class PermissionCatalogItem(BaseModel):
    id: int = Field(..., description="权限ID")
    code: str = Field(..., description="权限编码")
    name: str = Field(..., description="权限名称")
    kind: Literal["scope", "feature"] = Field(..., description="scope=数据范围\uff0cfeature=功能开关")
    description: str | None = Field(None, description="权限说明")
    requires: list[str] = Field(default_factory=list, description="依赖的权限码: 依赖未开启时不可开启")


class PermissionCatalogGroup(BaseModel):
    key: str = Field(..., description="分组键")
    name: str = Field(..., description="分组名称")
    permissions: list[PermissionCatalogItem]


class PermissionCatalogResponse(BaseModel):
    groups: list[PermissionCatalogGroup]
