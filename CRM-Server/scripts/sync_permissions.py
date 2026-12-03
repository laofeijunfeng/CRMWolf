"""
按权限目录同步权限与角色到数据库（与应用启动时的初始化一致）。

用法: python scripts/sync_permissions.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.init_service import init_roles_permissions  # noqa: E402

if __name__ == "__main__":
    init_roles_permissions()
