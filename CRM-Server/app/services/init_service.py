"""
角色权限初始化服务

应用启动时按权限目录 (app.permissions.catalog) 对齐权限行与角色。
默认模板只在权限或角色首次创建时授予; 已有角色上被取消勾选的权限不会在重启后被加回。
"""
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.permission import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.permissions.catalog import PERMISSIONS, ROLES_DATA, default_codes_for

logger = get_logger(__name__)


def ensure_permissions_exist(db: Session) -> tuple[dict[str, Permission], set[str]]:
    """确保目录权限存在且名称/说明与目录一致, 返回 ({code: permission}, 本次新建的 code)。"""
    existing = {
        perm.code: perm
        for perm in db.query(Permission).filter(Permission.code.in_([entry.code for entry in PERMISSIONS]))
    }
    created: set[str] = set()
    for entry in PERMISSIONS:
        perm = existing.get(entry.code)
        if perm is None:
            perm = Permission(
                code=entry.code,
                name=entry.name,
                resource=entry.resource,
                action=entry.action,
                scope=entry.scope,
                description=entry.description,
            )
            db.add(perm)
            existing[entry.code] = perm
            created.add(entry.code)
            logger.info(f"创建权限: {entry.code} - {entry.name}")
        elif perm.name != entry.name or perm.description != entry.description:
            perm.name = entry.name
            perm.description = entry.description
    db.commit()
    return existing, created


def ensure_roles_exist(db: Session) -> tuple[dict[str, Role], set[str]]:
    """确保角色存在并更新名称, 返回 ({code: role}, 本次新建的 code)。"""
    roles: dict[str, Role] = {}
    created: set[str] = set()
    for role_data in ROLES_DATA:
        role = db.query(Role).filter(Role.code == role_data["code"]).first()
        if not role:
            role = Role(**role_data)
            db.add(role)
            created.add(role_data["code"])
            logger.info(f"创建角色: {role_data['code']} - {role_data['name']}")
        elif role.name != role_data["name"] or role.description != role_data["description"]:
            role.name = role_data["name"]
            role.description = role_data["description"]
        roles[role_data["code"]] = role
    db.commit()
    return roles, created


def ensure_role_permissions(
    db: Session,
    roles: dict[str, Role],
    permissions: dict[str, Permission],
    created_roles: set[str],
    created_permissions: set[str],
) -> None:
    """新角色授予完整默认模板; 已有角色只授予本次新建权限中属于其默认模板的部分。"""
    for role_code, role in roles.items():
        defaults = default_codes_for(role_code)
        target = defaults if role_code in created_roles else defaults & created_permissions
        if not target:
            continue
        existing_ids = {
            row[0] for row in db.query(RolePermission.permission_id).filter(RolePermission.role_id == role.id)
        }
        for code in sorted(target):
            perm = permissions[code]
            if perm.id not in existing_ids:
                db.add(RolePermission(role_id=role.id, permission_id=perm.id))
                logger.info(f"为角色 {role_code} 分配权限: {code}")
    db.commit()


def init_roles_permissions() -> None:
    """初始化角色和权限 (幂等操作) """
    db = SessionLocal()
    try:
        logger.info("开始初始化角色权限...")
        permissions, created_permissions = ensure_permissions_exist(db)
        roles, created_roles = ensure_roles_exist(db)
        ensure_role_permissions(db, roles, permissions, created_roles, created_permissions)
        logger.info(f"角色权限初始化完成: 权限 {len(permissions)} 个\uff0c角色 {len(roles)} 个")
    except Exception as e:
        logger.error(f"角色权限初始化失败: {e}")
        db.rollback()
    finally:
        db.close()
