
from sqlalchemy.orm import Session

from app.models.permission import Permission
from app.models.role_permission import RolePermission
from app.models.user import User
from app.permissions.catalog import CATALOG_CODES


class PermissionCRUD:
    def get_by_id(self, db: Session, permission_id: int) -> Permission | None:
        return db.query(Permission).filter(Permission.id == permission_id).first()

    def get_by_code(self, db: Session, code: str) -> Permission | None:
        return db.query(Permission).filter(Permission.code == code).first()

    def get_multi(
        self,
        db: Session,
        skip: int = 0,
        limit: int = 100,
        resource: str | None = None,
        action: str | None = None,
        include_inactive: bool = False
    ) -> list[Permission]:
        query = db.query(Permission)
        
        if resource:
            query = query.filter(Permission.resource == resource)
        if action:
            query = query.filter(Permission.action == action)
        if not include_inactive:
            query = query.filter(Permission.is_active.is_(True))
        
        return query.order_by(Permission.id).offset(skip).limit(limit).all()

    def get_catalog_ids(self, db: Session) -> dict[str, int]:
        """目录权限码 → 数据库 id。"""
        rows = db.query(Permission.code, Permission.id).filter(Permission.code.in_(CATALOG_CODES))
        return {row.code: row.id for row in rows}

    def assign_to_role(self, db: Session, role_id: int, permission_id: int) -> RolePermission:
        role_permission = RolePermission(role_id=role_id, permission_id=permission_id)
        db.add(role_permission)
        db.commit()
        db.refresh(role_permission)
        return role_permission

    def remove_from_role(self, db: Session, role_id: int, permission_id: int) -> bool:
        role_permission = db.query(RolePermission).filter(
            RolePermission.role_id == role_id,
            RolePermission.permission_id == permission_id
        ).first()
        
        if role_permission:
            db.delete(role_permission)
            db.commit()
            return True
        return False

    def get_role_permissions(self, db: Session, role_id: int) -> list[Permission]:
        return db.query(Permission).join(RolePermission, Permission.id == RolePermission.permission_id).filter(
            RolePermission.role_id == role_id
        ).all()

    def get_user_permissions(self, db: Session, user_id: int, team_id: int | None = None) -> list[Permission]:
        """获取用户的目录内权限，并在 Agent worker 请求中限制为原授权范围。"""

        from app.core.request_scope import agent_worker_permissions
        from app.models.role import Role
        from app.models.user_role import UserRole

        query = db.query(Permission).join(
            RolePermission, Permission.id == RolePermission.permission_id
        ).join(UserRole, RolePermission.role_id == UserRole.role_id).join(
            Role, (Role.id == UserRole.role_id) & (Role.team_id == UserRole.team_id)
        ).filter(
            UserRole.user_id == user_id, Permission.code.in_(CATALOG_CODES)
        )
        if team_id is not None:
            query = query.filter(UserRole.team_id == team_id)
        permissions = query.all()
        granted = agent_worker_permissions.get()
        if granted is None:
            return permissions
        return [permission for permission in permissions if permission.code in granted]


    def get_team_users_with_permission(self, db: Session, team_id: int, code: str) -> list[User]:
        """当前团队中通过任一角色持有指定权限的成员\uff0c按姓名排序。"""

        from app.models.role import Role
        from app.models.team import UserTeam
        from app.models.user_role import UserRole

        return (
            db.query(User)
            .join(UserTeam, (UserTeam.user_id == User.id) & (UserTeam.team_id == team_id))
            .join(UserRole, (UserRole.user_id == User.id) & (UserRole.team_id == team_id))
            .join(Role, (Role.id == UserRole.role_id) & (Role.team_id == UserRole.team_id))
            .join(RolePermission, RolePermission.role_id == Role.id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .filter(Permission.code == code)
            .distinct()
            .order_by(User.name.asc())
            .all()
        )

permission_crud = PermissionCRUD()
