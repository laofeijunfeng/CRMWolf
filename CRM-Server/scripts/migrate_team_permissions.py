"""
团队权限数据迁移脚本

用于生产环境部署后：
1. 按权限目录对齐角色与权限（同应用启动初始化）
2. 清除所有权限缓存

执行方式：
cd CRM-Server && python3 scripts/migrate_team_permissions.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.init_service import init_roles_permissions  # noqa: E402
from app.services.permission_service import permission_service  # noqa: E402


def main() -> None:
    init_roles_permissions()
    if permission_service.clear_all_permissions_cache():
        print("权限缓存已清除")
    else:
        print("权限缓存清除失败（可能 Redis 未连接）")
        sys.exit(1)


if __name__ == "__main__":
    main()
