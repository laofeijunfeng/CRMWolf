"""
Pytest 配置文件

Description: 共享 fixtures 和测试配置
"""

import pytest
from unittest.mock import Mock


@pytest.fixture
def mock_db_session():
    """Mock 数据库会话 fixture"""
    session = Mock()
    session.add = Mock()
    session.commit = Mock()
    session.rollback = Mock()
    session.refresh = Mock()
    session.execute = Mock()
    session.close = Mock()
    return session


@pytest.fixture
def mock_redis():
    """Mock Redis fixture"""
    redis = Mock()
    redis.get = Mock(return_value=None)
    redis.set = Mock()
    redis.delete = Mock()
    return redis


@pytest.fixture
def mock_current_user():
    """Mock 当前用户 fixture"""
    return {
        "id": "ou_test123",
        "name": "测试用户",
        "roles": ["sales"],
        "permissions": ["customer:view_own", "customer:create"],
    }


@pytest.fixture(autouse=True)
def _manual_license_row_for_mock_sessions(monkeypatch):
    """Mock 会话里没有授权行表: 用客户身上的汇总列充当手填授权行, 真实会话原样放行 (CRM-298)."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from app.crud import customer as customer_module

    real_load = customer_module.load_manual_license
    real_write = customer_module.write_manual_license

    def _locked_row(db: MagicMock) -> object:
        root = db.query.return_value
        chains = (
            root.filter.return_value,
            root.options.return_value.filter.return_value,
        )
        for chain in chains:
            candidate = chain.populate_existing.return_value.with_for_update.return_value.first.return_value
            if isinstance(candidate, SimpleNamespace):
                return candidate
        return chains[0].populate_existing.return_value.with_for_update.return_value.first.return_value

    def load(db, team_id, customer_id):
        if not isinstance(db, MagicMock):
            return real_load(db, team_id, customer_id)
        held = _locked_row(db)
        return SimpleNamespace(
            license_type=getattr(held, "license_type", None),
            is_permanent=bool(getattr(held, "license_is_permanent", False)),
            expiry_date=getattr(held, "license_expiry_date", None),
            authorized_users=getattr(held, "license_authorized_users", None),
            product_id=None,
        )

    def write(
        db,
        team_id,
        customer,
        *,
        license_type,
        is_permanent,
        expiry_date,
        authorized_users,
        users_provided,
        product_id,
        today,
    ):
        if not isinstance(db, MagicMock):
            return real_write(
                db,
                team_id,
                customer,
                license_type=license_type,
                is_permanent=is_permanent,
                expiry_date=expiry_date,
                authorized_users=authorized_users,
                users_provided=users_provided,
                product_id=product_id,
                today=today,
            )
        customer.license_type = license_type
        customer.license_expiry_date = expiry_date
        customer.license_is_permanent = is_permanent
        if license_type is None:
            customer.license_authorized_users = None
        elif users_provided or getattr(customer, "license_authorized_users", None) is None:
            customer.license_authorized_users = authorized_users
        return None

    monkeypatch.setattr(customer_module, "load_manual_license", load)
    monkeypatch.setattr(customer_module, "write_manual_license", write)
