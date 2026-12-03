"""
权限初始化服务

应用启动时按权限目录 (app.permissions.catalog) 对齐权限行。
角色属于团队, 只在建团时从岗位模板复制; 模板新增的权限由各团队在角色页自行同步, 启动时不自动授予 (ADR 0009)。
"""
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.permission import Permission
from app.permissions.catalog import PERMISSIONS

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



def init_permissions() -> None:
    """按目录对齐权限 (幂等操作)"""
    db = SessionLocal()
    try:
        permissions, _created = ensure_permissions_exist(db)
        logger.info(f"权限初始化完成: 权限 {len(permissions)} 个")
    except Exception as e:
        logger.error(f"权限初始化失败: {e}")
        db.rollback()
    finally:
        db.close()
