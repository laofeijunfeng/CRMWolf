
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.permission import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user_role import UserRole
from app.permissions.catalog import TEMPLATES, template_codes
from app.schemas.role import RoleBase, RoleUpdate


class RoleCRUD:
    """角色属于团队: 所有查询都带 team_id, 其他团队的角色视为不存在 (ADR 0009)。"""

    def get_by_id(self, db: Session, role_id: int, team_id: int) -> Role | None:
        return db.query(Role).filter(Role.id == role_id, Role.team_id == team_id).first()

    def get_by_name(self, db: Session, team_id: int, name: str) -> Role | None:
        return db.query(Role).filter(Role.team_id == team_id, Role.name == name).first()

    def get_by_template(self, db: Session, team_id: int, template_key: str) -> Role | None:
        return (
            db.query(Role)
            .filter(Role.team_id == team_id, Role.template_key == template_key)
            .order_by(Role.id)
            .first()
        )

    def get_multi(self, db: Session, team_id: int, skip: int = 0, limit: int = 100) -> list[Role]:
        return db.query(Role).filter(Role.team_id == team_id).order_by(Role.id).offset(skip).limit(limit).all()

    def get_ids(self, db: Session, team_id: int) -> set[int]:
        return {row[0] for row in db.query(Role.id).filter(Role.team_id == team_id)}

    def create(self, db: Session, team_id: int, obj_in: RoleBase, permission_ids: set[int]) -> Role:
        """创建自定义角色并在同一事务内授权; 不标记模板 (template_key 是身份, ADR 0009)。"""
        db_obj = Role(team_id=team_id, name=obj_in.name, description=obj_in.description)
        db.add(db_obj)
        db.flush()
        db.add_all(RolePermission(role_id=db_obj.id, permission_id=pid) for pid in sorted(permission_ids))
        db.commit()
        db.refresh(db_obj)
        return db_obj

    def permission_ids(self, db: Session, role_id: int) -> set[int]:
        return {row[0] for row in db.query(RolePermission.permission_id).filter(RolePermission.role_id == role_id)}

    def create_from_templates(self, db: Session, team_id: int, permission_ids: dict[str, int]) -> dict[str, Role]:
        """按岗位模板为新团队复制角色和授权 (不提交); `permission_ids` 为权限码 → id。"""
        created: dict[str, Role] = {}
        for template in TEMPLATES:
            role = Role(
                team_id=team_id,
                name=template.name,
                description=template.description,
                template_key=template.key,
                template_synced_codes=sorted(template.codes),
            )
            db.add(role)
            db.flush()
            db.add_all(
                RolePermission(role_id=role.id, permission_id=permission_ids[code])
                for code in sorted(template.codes)
                if code in permission_ids
            )
            created[template.key] = role
        db.flush()
        return created

    def update(self, db: Session, db_obj: Role, obj_in: RoleUpdate) -> Role:
        update_data = obj_in.model_dump(exclude_unset=True)

        for field, value in update_data.items():
            setattr(db_obj, field, value)

        db.commit()
        db.refresh(db_obj)
        return db_obj

    def delete(self, db: Session, db_obj: Role) -> None:
        db.delete(db_obj)
        db.commit()

    def member_counts(self, db: Session, team_id: int) -> dict[int, int]:
        rows = (
            db.query(UserRole.role_id, func.count(UserRole.user_id))
            .filter(UserRole.team_id == team_id)
            .group_by(UserRole.role_id)
        )
        return {role_id: count for role_id, count in rows}

    def pending_template_codes(self, role: Role) -> frozenset[str]:
        """模板在上次同步后新增的权限码; 自定义角色永远为空。"""
        if not role.template_key:
            return frozenset()
        return template_codes(role.template_key) - frozenset(role.template_synced_codes or ())

    def sync_template(self, db: Session, role: Role, permission_ids: dict[str, int]) -> frozenset[str]:
        """授予模板新增的权限并推进基线; 不收回角色已有的任何权限。"""
        pending = self.pending_template_codes(role)
        if not pending:
            return pending
        held = {row[0] for row in db.query(RolePermission.permission_id).filter(RolePermission.role_id == role.id)}
        db.add_all(
            RolePermission(role_id=role.id, permission_id=permission_ids[code])
            for code in sorted(pending)
            if code in permission_ids and permission_ids[code] not in held
        )
        role.template_synced_codes = sorted(set(role.template_synced_codes or ()) | pending)
        db.commit()
        db.refresh(role)
        return pending

    def assign_to_user(self, db: Session, user_id: int, role_id: int, team_id: int, commit: bool = True) -> UserRole:
        """
        为用户在指定团队分配角色 (调用方保证角色属于该团队)

        Args:
            user_id: 用户ID
            role_id: 角色ID
            team_id: 团队ID
        """
        user_role = UserRole(user_id=user_id, role_id=role_id, team_id=team_id)
        db.add(user_role)
        if commit:
            db.commit()
            db.refresh(user_role)
        else:
            db.flush()
        return user_role

    def remove_from_user(self, db: Session, user_id: int, role_id: int, team_id: int) -> bool:
        """
        移除用户在指定团队的角色

        Args:
            user_id: 用户ID
            role_id: 角色ID
            team_id: 团队ID
        """
        user_role = db.query(UserRole).filter(
            UserRole.user_id == user_id,
            UserRole.role_id == role_id,
            UserRole.team_id == team_id
        ).first()

        if user_role:
            db.delete(user_role)
            db.commit()
            return True
        return False

    def get_user_roles(self, db: Session, user_id: int, team_id: int | None = None) -> list[Role]:
        """
        获取用户的角色列表

        Args:
            user_id: 用户ID
            team_id: 团队ID（可选，不传则返回用户在所有团队的角色）
        """
        query = db.query(Role).join(
            UserRole, (Role.id == UserRole.role_id) & (Role.team_id == UserRole.team_id)
        ).filter(UserRole.user_id == user_id)
        if team_id is not None:
            query = query.filter(UserRole.team_id == team_id)
        return query.all()

    def user_template_keys(self, db: Session, user_id: int, team_id: int) -> set[str]:
        """用户在团队内持有的岗位模板 key; 代码只通过 key 识别角色。"""
        return {role.template_key for role in self.get_user_roles(db, user_id, team_id) if role.template_key}

    def get_role_users(self, db: Session, role_id: int, team_id: int) -> list:
        """
        获取团队内拥有指定角色的用户列表

        Args:
            role_id: 角色ID
            team_id: 团队ID
        """
        from app.models.user import User
        return db.query(User).join(UserRole, User.id == UserRole.user_id).filter(
            UserRole.role_id == role_id, UserRole.team_id == team_id
        ).all()

    def update_permissions(self, db: Session, role_id: int, permission_ids: list[int]) -> list[Permission]:
        """批量更新角色权限 (调用方已校验角色属于当前团队)"""
        current_ids = {p[0] for p in db.query(RolePermission.permission_id).filter(RolePermission.role_id == role_id)}
        new_ids = set(permission_ids)

        to_add = new_ids - current_ids
        to_remove = current_ids - new_ids

        if to_remove:
            db.query(RolePermission).filter(
                RolePermission.role_id == role_id,
                RolePermission.permission_id.in_(to_remove)
            ).delete(synchronize_session=False)

        for permission_id in to_add:
            db.add(RolePermission(role_id=role_id, permission_id=permission_id))

        db.commit()

        return db.query(Permission).join(
            RolePermission, Permission.id == RolePermission.permission_id
        ).filter(RolePermission.role_id == role_id).all()

    def remove_all_user_roles_in_team(self, db: Session, user_id: int, team_id: int) -> int:
        """
        删除用户在某团队的所有角色

        Args:
            user_id: 用户ID
            team_id: 团队ID

        Returns:
            int: 删除的记录数
        """
        count = db.query(UserRole).filter(
            UserRole.user_id == user_id,
            UserRole.team_id == team_id
        ).delete(synchronize_session=False)
        db.commit()

        # 清除权限缓存
        from app.services.permission_service import permission_service
        permission_service.clear_user_permissions_cache(user_id, team_id)

        return count

    def assign_roles_to_user(self, db: Session, user_id: int, role_ids: list[int], team_id: int) -> list[UserRole]:
        """
        为用户批量分配角色（替换模式：先清除再分配）

        Args:
            user_id: 用户ID
            role_ids: 角色ID列表 (调用方保证均属于该团队)
            team_id: 团队ID

        Returns:
            List[UserRole]: 新创建的用户角色关联列表
        """
        self.remove_all_user_roles_in_team(db, user_id, team_id)

        user_roles = []
        for role_id in role_ids:
            user_role = UserRole(user_id=user_id, role_id=role_id, team_id=team_id)
            db.add(user_role)
            user_roles.append(user_role)

        db.commit()

        from app.services.permission_service import permission_service
        permission_service.clear_user_permissions_cache(user_id, team_id)

        return user_roles


role_crud = RoleCRUD()
