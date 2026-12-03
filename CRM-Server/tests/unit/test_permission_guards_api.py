"""角色页勾选框即后端门禁: 取消勾选返回 403, 勾选后放行 (ADR 0008 规则 2) 。"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import contracts, customer_activities, customers, leads
from app.core import deps

GUARDED_ROUTES = [
    ("post", "/v1/customers/7/contacts", "customer:contact:create"),
    ("post", "/v1/customers/7/return-to-pool", "customer:return"),
    ("post", "/v1/leads/7/assign", "lead:assign"),
    ("post", "/v1/contracts/", "contract:create"),
    ("post", "/v1/contracts/from-opportunity/7", "contract:create"),
    ("delete", "/v1/customer-activities/7", "customer:activity:delete"),
]


@pytest.fixture()
def client_with(monkeypatch):
    app = FastAPI()
    for module in (contracts, customer_activities, customers, leads):
        app.include_router(module.router)
    app.dependency_overrides[deps.get_db] = lambda: MagicMock()
    app.dependency_overrides[deps.get_current_user_team] = lambda: 1
    app.dependency_overrides[deps.get_current_active_user] = lambda: SimpleNamespace(id="u-1", name="销售")

    def build(granted: set[str]) -> TestClient:
        monkeypatch.setattr(
            deps.permission_crud,
            "get_user_permissions",
            lambda *_args, **_kwargs: [SimpleNamespace(code=code) for code in granted],
        )
        return TestClient(app, raise_server_exceptions=False)

    return build


@pytest.mark.parametrize(("method", "path", "code"), GUARDED_ROUTES)
def test_unchecked_permission_is_forbidden(client_with, method, path, code):
    response = client_with(set()).request(method, path, json={})

    assert response.status_code == 403
    assert response.json() == {"detail": f"\u7f3a\u5c11\u6743\u9650: {code}"}


@pytest.mark.parametrize(("method", "path", "code"), GUARDED_ROUTES)
def test_checked_permission_passes_guard(client_with, method, path, code):
    response = client_with({code}).request(method, path, json={})

    # 放行后仍可能被数据范围/参数校验拒绝, 但不再是角色权限门禁。
    assert f"\u7f3a\u5c11\u6743\u9650: {code}" not in response.text
