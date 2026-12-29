"""License 文档导出 API 文件名、响应头与权限边界回归测试 (CRM-331)。"""

from datetime import date, datetime
from pathlib import Path
from urllib.parse import unquote

import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.api import license_application as license_api
from app.core.database import Base, get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.main import app as main_app
from app.models.customer import Customer, CustomerMember, CustomerProduct
from app.models.customer_legacy_source_progress import CustomerLegacySourceProgress
from app.models.deployment import DeploymentInfo
from app.models.license_application import LicenseApplication, LicenseApplicationStatus, LicenseType
from app.models.permission import Permission
from app.models.product import Product
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User, UserStatus
from app.models.user_role import UserRole


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


def _parse_filename_star(content_disposition: str) -> str:
    prefix = "filename*=UTF-8''"
    assert prefix in content_disposition
    encoded = content_disposition.split(prefix, 1)[1].split(";", 1)[0].strip()
    return unquote(encoded)


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        Customer.__table__,
        CustomerLegacySourceProgress.__table__,
        CustomerProduct.__table__,
        CustomerMember.__table__,
        Product.__table__,
        DeploymentInfo.__table__,
        LicenseApplication.__table__,
        Role.__table__,
        Permission.__table__,
        RolePermission.__table__,
        User.__table__,
        UserRole.__table__,
    ]
    renamed_indexes = []
    for table in tables:
        for index in table.indexes:
            if index.name:
                renamed_indexes.append((index, index.name))
                index.name = f"{table.name}_{index.name}"
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for index, original_name in renamed_indexes:
            index.name = original_name
    session = sessionmaker(bind=engine)()
    yield session
    session.close()
    engine.dispose()


def _seed_user_with_permission(db, *, user_id: int, team_id: int, perm_code: str | None) -> User:
    user = User(
        id=user_id,
        email=f"u{user_id}@example.com",
        name=f"User {user_id}",
        password_hash="hashed",
        status=UserStatus.ACTIVE,
    )
    db.add(user)
    if perm_code is not None:
        role = Role(id=user_id * 10, team_id=team_id, name=f"role_{user_id}")
        perm = db.query(Permission).filter(Permission.code == perm_code).first()
        if perm is None:
            perm = Permission(
                id=user_id * 10,
                code=perm_code,
                name=perm_code,
                resource="customer",
                action="view",
            )
            db.add(perm)
        db.add(role)
        db.flush()
        db.add_all(
            [
                RolePermission(role_id=role.id, permission_id=perm.id),
                UserRole(user_id=user.id, role_id=role.id, team_id=team_id),
            ]
        )
    db.commit()
    return user


def _make_client(db, user: User, team_id: int) -> TestClient:
    test_app = FastAPI()
    test_app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )
    test_app.include_router(license_api.router, prefix="/api")
    test_app.dependency_overrides[get_db] = lambda: db
    test_app.dependency_overrides[get_current_active_user] = lambda: user
    test_app.dependency_overrides[get_current_user_team] = lambda: team_id
    return TestClient(test_app)


def test_export_filename_formats_normal_illegal_and_missing_customer_names(monkeypatch):
    monkeypatch.setattr(license_api, "business_now", lambda: datetime(2026, 12, 29, 9, 30, 0))

    normal = LicenseApplication(customer=Customer(account_name="星云制造科技有限公司"))
    assert license_api._export_filename(normal) == "私有化部署License-星云制造科技有限公司_20261229.docx"

    special = LicenseApplication(customer=Customer(account_name='星云/制造:科技*有限公司?"<>|\r\n'))
    assert license_api._export_filename(special) == "私有化部署License-星云制造科技有限公司_20261229.docx"

    percent_name = LicenseApplication(customer=Customer(account_name="100%智算"))
    filename = license_api._export_filename(percent_name)
    assert filename == "私有化部署License-100%智算_20261229.docx"
    assert _parse_filename_star(license_api._content_disposition(filename)) == filename

    for empty_customer in (
        None,
        Customer(account_name=None),
        Customer(account_name=""),
        Customer(account_name="   "),
        Customer(account_name='\\/:*?"<>|\r\n'),
    ):
        app_row = LicenseApplication(customer=empty_customer)
        assert license_api._export_filename(app_row) == "私有化部署License-客户_20261229.docx"


def test_main_app_cors_exposes_content_disposition():
    cors_middlewares = [m for m in main_app.user_middleware if m.cls is CORSMiddleware]
    assert len(cors_middlewares) == 1
    expose_headers = cors_middlewares[0].kwargs.get("expose_headers") or []
    assert "Content-Disposition" in expose_headers


def test_export_endpoint_returns_utf8_filename_and_enforces_status_and_team_isolation(
    db, monkeypatch, tmp_path: Path
):
    monkeypatch.setattr(license_api, "business_now", lambda: datetime(2026, 12, 29, 10, 0, 0))
    dummy_docx = tmp_path / "license.docx"
    dummy_docx.write_bytes(b"PK\x03\x04fake-docx")
    monkeypatch.setattr(license_api, "export_license_document", lambda _app: str(dummy_docx))

    owner = _seed_user_with_permission(db, user_id=101, team_id=1, perm_code="customer:view:own")
    other_member = _seed_user_with_permission(db, user_id=102, team_id=1, perm_code="customer:view:own")
    other_team_user = _seed_user_with_permission(db, user_id=201, team_id=2, perm_code="customer:view:all")

    customer = Customer(
        id=1,
        team_id=1,
        public_id="cus_nebula",
        account_name="星云/制造:科技*有限公司",
        city="上海",
        creator_id="101",
        owner_id="101",
    )
    db.add(customer)
    db.flush()

    issued = LicenseApplication(
        id=11,
        team_id=1,
        application_number="LIC202612290002",
        customer_id=customer.id,
        authorized_users=50,
        expiry_date=date(2027, 12, 31),
        license_type=LicenseType.OFFICIAL,
        status=LicenseApplicationStatus.ISSUED,
        applicant_id="101",
    )
    draft = LicenseApplication(
        id=12,
        team_id=1,
        application_number="LIC202612290003",
        customer_id=customer.id,
        authorized_users=50,
        expiry_date=date(2027, 12, 31),
        license_type=LicenseType.TRIAL,
        status=LicenseApplicationStatus.DRAFT,
        applicant_id="101",
    )
    db.add_all([issued, draft])
    db.commit()

    # 已签发记录: 允许下载并返回过滤非法符号后的统一中文文件名, 且 CORS 放行 Content-Disposition
    owner_client = _make_client(db, owner, team_id=1)
    resp = owner_client.get(
        "/api/v1/license-applications/11/export",
        headers={"Origin": "http://127.0.0.1:5173"},
    )
    assert resp.status_code == 200
    expected_name = "私有化部署License-星云制造科技有限公司_20261229.docx"
    assert _parse_filename_star(resp.headers["content-disposition"]) == expected_name
    assert "Content-Disposition" in resp.headers.get("access-control-expose-headers", "")

    # 未签发记录: 拒绝下载
    draft_resp = owner_client.get("/api/v1/license-applications/12/export")
    assert draft_resp.status_code == 400

    # 同团队无该客户查看权限: 403
    unauth_client = _make_client(db, other_member, team_id=1)
    assert unauth_client.get("/api/v1/license-applications/11/export").status_code == 403

    # 跨团队用户: 404 隔离
    cross_team_client = _make_client(db, other_team_user, team_id=2)
    assert cross_team_client.get("/api/v1/license-applications/11/export").status_code == 404
