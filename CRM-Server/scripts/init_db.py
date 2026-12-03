"""
数据库初始化脚本

仅创建数据库表结构。
权限由 app.services.init_service.init_permissions() 对齐; 角色在建团时从岗位模板复制。
"""
from app.core.database import engine, Base
from app.models import User, Role, Permission, UserRole, RolePermission, Lead, LeadFollowUp, CustomerActivity  # noqa: F401
from app.models.customer import Customer, Contact  # noqa: F401
from app.services.init_service import init_permissions


def init_database():
    Base.metadata.create_all(bind=engine)
    print("数据库表创建成功")


if __name__ == "__main__":
    print("开始初始化数据库...")
    init_database()
    init_permissions()
    print("数据库初始化完成!")
