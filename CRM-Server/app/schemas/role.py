from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.permission import PermissionResponse


class RoleBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=50, description="角色名称")
    description: str | None = Field(None, description="角色描述")


# 新建角色的基础模板: 团队所有者不可选; blank = 空白角色 (不带任何权限)。
RoleBaseTemplate = Literal["sales_director", "sales", "presales", "delivery", "finance", "exec_readonly", "blank"]


class RoleCreate(RoleBase):
    base_template: RoleBaseTemplate = Field(..., description="基础模板: 复制其权限; blank 为空白角色")


class RoleCopy(RoleBase):
    """复制为新角色: 复制源角色已保存的权限"""


class RoleUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=50, description="角色名称")
    description: str | None = Field(None, description="角色描述")


class RoleResponse(RoleBase):
    id: int
    team_id: int
    template_key: str | None = Field(None, description="来源岗位模板; 自定义角色为空")
    template_pending_count: int = Field(0, description="模板新增但尚未同步的权限数")
    member_count: int = Field(0, description="团队内持有该角色的成员数")
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class RoleWithPermissions(RoleResponse):
    permissions: list[PermissionResponse] = []


class RoleTemplateSync(BaseModel):
    """模板新增、尚未同步到该角色的权限"""
    role_id: int
    template_key: str | None
    pending: list[PermissionResponse] = []


class UserRoleCreate(BaseModel):
    user_id: int = Field(..., description="用户ID")
    role_id: int = Field(..., description="角色ID")
    team_id: int = Field(..., description="团队ID")


class UserRoleResponse(BaseModel):
    id: int
    user_id: int
    role_id: int
    created_at: datetime

    class Config:
        from_attributes = True


class RoleUserResponse(BaseModel):
    id: int
    name: str
    email: str
    avatar_url: str | None = None
    status: str

    class Config:
        from_attributes = True


class RolePermissionsUpdate(BaseModel):
    """批量更新角色权限的请求"""
    permission_ids: list[int] = Field(..., description="权限ID列表")
