# ruff: noqa: RUF001 -- Chinese CRM copy and fixtures use native punctuation.
"""Unit tests for CRM-316 global quick search, pinyin matching, index sync, Tier-2 activities, and recent views."""

from __future__ import annotations

import importlib.util
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import BigInteger, Table, create_engine, inspect
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.models.contract import Contract, ContractStatus
from app.models.customer import Contact, Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.customer_fact import CustomerFact, CustomerFactStatus
from app.models.customer_identity_term import CustomerIdentityTerm
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.global_search import GlobalSearchEntityType, GlobalSearchEntry, UserRecentView
from app.models.industry import Industry
from app.models.invoice import InvoiceApplication, InvoiceApplicationStatus, InvoiceType, TitleTypeEnum
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentPlan
from app.models.permission import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User
from app.models.user_role import UserRole
from app.services.customer_activity_kinds import CustomerActivityKind
from app.services.customer_qdrant_index_service import CustomerEvidenceSearchResult
from app.services.global_search import GlobalSearchService
from app.services.global_search_index import register_global_search_listeners
from app.utils.pinyin import mask_mobile_number, match_masked_mobile_spans, match_text

if TYPE_CHECKING:
    from collections.abc import Sequence

register_global_search_listeners()


@compiles(BigInteger, "sqlite")  # type: ignore[no-untyped-call, untyped-decorator]
def _compile_bigint_sqlite(_type: object, _compiler: object, **_kwargs: object) -> str:
    return "INTEGER"


def _make_session() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    tables = [
        User.__table__,
        Role.__table__,
        Permission.__table__,
        RolePermission.__table__,
        UserRole.__table__,
        Industry.__table__,
        Customer.__table__,
        Contact.__table__,
        CustomerMember.__table__,
        CustomerFact.__table__,
        CustomerIdentityTerm.__table__,
        CustomerActivity.__table__,
        CustomerDealJourney.__table__,
        Opportunity.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        InvoiceApplication.__table__,
        GlobalSearchEntry.__table__,
        UserRecentView.__table__,
    ]
    with engine.begin() as conn:
        for table in tables:
            conn.execute(CreateTable(cast("Table", table)))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()

def _grant_permissions(db: Session, team_id: int, user: User, role_name: str, codes: Sequence[str]) -> None:
    role = Role(team_id=team_id, name=f"{role_name}_{team_id}_{user.id}")
    db.add(role)
    db.flush()
    for code in codes:
        perm = db.query(Permission).filter(Permission.code == code).first()
        if perm is None:
            resource = code.split(":")[0]
            perm = Permission(code=code, name=code, resource=resource, action=code)
            db.add(perm)
            db.flush()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    db.add(UserRole(team_id=team_id, user_id=user.id, role_id=role.id))
    db.flush()


class _FakeEmbedding:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[int, str]] = []

    def embed_query(self, _db: Session, team_id: int, query: str) -> list[float]:
        self.calls.append((team_id, query))
        if self.fail:
            raise RuntimeError("embedding unavailable")
        return [0.25, 0.5, 0.75]


class _FakeQdrant:
    def __init__(self, *, enabled: bool = True, hits: list[CustomerEvidenceSearchResult] | None = None) -> None:
        self.enabled = enabled
        self._hits = hits or []

    def search_team_customer_evidence(self, **_kwargs: object) -> list[CustomerEvidenceSearchResult]:
        return list(self._hits)


def _seed_workspace(db: Session) -> dict[str, object]:
    now = datetime(2026, 12, 20, 10, 0, 0)
    admin = User(id=1, password_hash="x", name="林致远", email="admin@example.com")
    owner_a = User(id=2, password_hash="x", name="王销售", email="a@example.com")
    collab_u = User(id=3, password_hash="x", name="陈协作", email="c@example.com")
    outsider = User(id=4, password_hash="x", name="赵外部", email="o@example.com")
    db.add_all([admin, owner_a, collab_u, outsider])
    db.flush()

    _grant_permissions(
        db,
        team_id=1,
        user=admin,
        role_name="admin",
        codes=(
            "customer:view:all",
            "opportunity:view:all",
            "contract:view:all",
            "invoice:view:all",
            "payment:view:all",
        ),
    )
    _grant_permissions(
        db,
        team_id=1,
        user=owner_a,
        role_name="sales_own",
        codes=(
            "customer:view:own",
            "opportunity:view:own",
            "contract:view:own",
            "invoice:view:own",
            "payment:view:own",
        ),
    )
    # Collaborator has no team-wide or payment/invoice view permissions, only active CustomerMember VIEW
    _grant_permissions(db, team_id=1, user=collab_u, role_name="collab_basic", codes=())
    _grant_permissions(db, team_id=1, user=outsider, role_name="no_perm", codes=())

    # Team 1 - Customer 1 (owned by owner_a, collab_u is VIEW member)
    cust_ys = Customer(
        id=101,
        public_id="cus_yunshan01",
        team_id=1,
        account_name="云杉智算科技有限公司",
        city="北京",
        industry="互联网",
        owner_id=str(owner_a.id),
        creator_id=str(owner_a.id),
        license_expiry_date=date.today() + timedelta(days=12),
        license_is_permanent=False,
        last_modified_time=now,
    )
    # Team 1 - Customer 2 (owned by admin, NOT visible to owner_a or collab_u)
    cust_hd = Customer(
        id=102,
        public_id="cus_huadong02",
        team_id=1,
        account_name="华东重工集团",
        city="上海",
        industry="制造业",
        owner_id=str(admin.id),
        creator_id=str(admin.id),
        last_modified_time=now - timedelta(days=2),
    )
    # Team 2 - Customer 3 (different team, same name keyword!)
    cust_other_team = Customer(
        id=201,
        public_id="cus_team2ys",
        team_id=2,
        account_name="云杉海外分公司",
        city="深圳",
        industry="互联网",
        owner_id=str(admin.id),
        creator_id=str(admin.id),
        last_modified_time=now,
    )
    db.add_all([cust_ys, cust_hd, cust_other_team])
    db.flush()

    db.add(
        CustomerMember(
            team_id=1,
            customer_id=cust_ys.id,
            user_id=str(collab_u.id),
            member_role="PRE_SALES",
            access_level="VIEW",
            is_active=True,
            created_by=str(owner_a.id),
        )
    )
    db.add(
        CustomerFact(
            fact_key="fact_ys_alias_1",
            tenant_id=1,
            team_id=1,
            customer_id=cust_ys.id,
            fact_type="alias",
            subject="云杉科技",
            content="云杉科技",
            status=CustomerFactStatus.ACTIVE,
        )
    )

    c_zw = Contact(
        id=301,
        team_id=1,
        customer_id=cust_ys.id,
        name="张伟",
        position="CTO",
        mobile="13812346621",
        is_primary=1,
        is_decision_maker=1,
    )
    c_cm = Contact(
        id=302,
        team_id=1,
        customer_id=cust_ys.id,
        name="陈明",
        position="采购总监",
        mobile="13987659810",
        is_primary=0,
    )
    c_hd = Contact(
        id=303,
        team_id=1,
        customer_id=cust_hd.id,
        name="单志远",
        position="VP",
        mobile="13611112222",
        is_primary=1,
    )
    db.add_all([c_zw, c_cm, c_hd])

    journey = CustomerDealJourney(
        id=401,
        public_id="djy_ys001",
        team_id=1,
        customer_id=cust_ys.id,
        name="云杉智算一期采购旅程",
        status=DealJourneyStatus.ACTIVE,
    )
    db.add(journey)
    db.flush()

    opp_ys = Opportunity(
        id=501,
        public_id="opp_ys001",
        team_id=1,
        opportunity_number="SJ-2026-0001",
        opportunity_name="云杉智算一期私有化部署",
        customer_id=cust_ys.id,
        deal_journey_id=journey.id,
        current_stage_name="方案验证",
        total_amount=Decimal("480000"),
        user_count=100,
        unit_price=Decimal("4800"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="NEW",
        expected_closing_date=date(2026, 6, 30),
        owner_id=str(owner_a.id),
        creator_id=str(owner_a.id),
        status=OpportunityStatus.FOLLOWING.value,
    )
    opp_hd = Opportunity(
        id=502,
        public_id="opp_hd002",
        team_id=1,
        opportunity_number="SJ-2026-0002",
        opportunity_name="华东重工二期扩容",
        customer_id=cust_hd.id,
        current_stage_name="商务谈判",
        total_amount=Decimal("900000"),
        user_count=200,
        unit_price=Decimal("4500"),
        license_type="PERPETUAL",
        purchase_type="EXPANSION",
        expected_closing_date=date(2026, 7, 15),
        owner_id=str(admin.id),
        creator_id=str(admin.id),
        status=OpportunityStatus.FOLLOWING.value,
    )
    db.add_all([opp_ys, opp_hd])
    db.flush()
    journey.primary_opportunity_id = cast("Any", opp_ys.id)

    con_ys = Contract(
        id=601,
        team_id=1,
        contract_number="HT-2026-0042",
        contract_name="云杉智算企业版年度许可合同",
        customer_id=cust_ys.id,
        opportunity_id=opp_ys.id,
        user_count=100,
        total_amount=Decimal("450000"),
        total_paid_amount=Decimal("225000"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        standard_unit_price=Decimal("4500"),
        status=ContractStatus.EFFECTIVE,
        owner_id=str(owner_a.id),
        creator_id=str(owner_a.id),
    )
    db.add(con_ys)
    db.flush()

    plan = PaymentPlan(
        id=701,
        team_id=1,
        contract_id=con_ys.id,
        plan_number="HK-2026-0001",
        stage_name="首付款",
        planned_amount=Decimal("180000"),
        due_date=date(2026, 4, 1),
    )
    db.add(plan)
    db.flush()

    inv_ys = InvoiceApplication(
        id=801,
        team_id=1,
        application_number="FP-2026-0118",
        customer_id=cust_ys.id,
        contract_id=con_ys.id,
        opportunity_id=opp_ys.id,
        payment_plan_id=plan.id,
        invoice_amount=Decimal("180000"),
        invoice_type=InvoiceType.VAT_SPECIAL,
        status=InvoiceApplicationStatus.ISSUED,
        applicant_id=str(owner_a.id),
        invoice_title_type=TitleTypeEnum.COMPANY,
        invoice_title_text="云杉智算科技有限公司",
        invoice_taxpayer_id="91110108MA000001XX",
        invoice_number="2611200000998877",
        issued_time=datetime(2026, 4, 15, 14, 0, 0),
    )
    db.add(inv_ys)

    act_meeting = CustomerActivity(
        id=901,
        team_id=1,
        customer_id=cust_ys.id,
        activity_kind=CustomerActivityKind.ONLINE_MEETING,
        title="私有化部署与预算评审",
        summary="与张伟确认私有化部署方案，二期预算约48万，联系 13812346621 跟进报价审批",
        source_content="与张伟确认私有化部署方案，二期预算约48万，联系 13812346621 跟进报价审批",
        occurred_at=datetime(2026, 12, 18, 15, 0, 0),
        creator_id=str(owner_a.id),
        owner_id=str(owner_a.id),
    )
    act_followup = CustomerActivity(
        id=902,
        team_id=1,
        customer_id=cust_ys.id,
        activity_kind=CustomerActivityKind.PHONE_FOLLOW_UP,
        title="等保与内网隔离沟通",
        summary="客户提出本地化落地和等保三级合规要求",
        source_content="客户提出本地化落地和等保三级合规要求",
        occurred_at=datetime(2026, 12, 19, 10, 0, 0),
        creator_id=str(admin.id),
        owner_id=str(owner_a.id),
    )
    act_hd = CustomerActivity(
        id=903,
        team_id=1,
        customer_id=cust_hd.id,
        activity_kind=CustomerActivityKind.VISIT_FOLLOW_UP,
        title="华东私有化预算交流",
        summary="华东重工明确私有化部署与预算范围",
        source_content="华东重工明确私有化部署与预算范围",
        occurred_at=datetime(2026, 12, 19, 11, 0, 0),
        creator_id=str(admin.id),
        owner_id=str(admin.id),
    )
    db.add_all([act_meeting, act_followup, act_hd])
    db.commit()

    return {
        "admin": admin,
        "owner_a": owner_a,
        "collab_u": collab_u,
        "outsider": outsider,
        "cust_ys": cust_ys,
        "cust_hd": cust_hd,
        "c_zw": c_zw,
        "opp_ys": opp_ys,
        "con_ys": con_ys,
        "inv_ys": inv_ys,
        "journey": journey,
        "act_meeting": act_meeting,
        "act_followup": act_followup,
        "act_hd": act_hd,
    }


def test_pinyin_matching_and_masked_mobile_spans() -> None:
    # Full pinyin prefix
    m1 = match_text("云杉智算科技有限公司", "yunshan")
    assert m1 is not None
    assert m1.spans == ((0, 2),)

    # Non-contiguous ordered initials subsequence: yskj -> 云杉...科技
    m2 = match_text("云杉智算科技有限公司", "yskj")
    assert m2 is not None
    assert m2.kind == "pinyin_subsequence"
    assert m2.spans == ((0, 2), (4, 6))

    # Polyphone readings (重庆 cq, 招商银行 zsyh, 单志远 szy)
    assert match_text("重庆智造", "cq") is not None
    assert match_text("招商银行", "zsyh") is not None
    assert match_text("单志远", "szy") is not None

    # Masked mobile never leaks middle 4 digits
    assert mask_mobile_number("13812346621") == "138****6621"
    masked, tail_spans = match_masked_mobile_spans("13812346621", "6621")
    assert masked == "138****6621"
    assert tail_spans == ((7, 11),)

    # Searching middle 4 digits yields NO spans inside the masked asterisks
    masked_mid, mid_spans = match_masked_mobile_spans("13812346621", "1234")
    assert masked_mid == "138****6621"
    assert mid_spans == ()

    # Searching full 11-digit phone highlights only prefix and suffix, skipping positions 3..7
    _, full_spans = match_masked_mobile_spans("13812346621", "13812346621")
    assert full_spans == ((0, 3), (7, 11))


def test_quick_search_grouping_pinyin_alias_and_live_sync() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    admin = data["admin"]
    assert isinstance(admin, User)
    svc = GlobalSearchService(embedding_service=_FakeEmbedding(), qdrant_index_service=_FakeQdrant(enabled=False))

    # 1. Exact keyword "云杉" matches all 5 categories in team 1 and excludes team 2
    res = svc.quick_search(db, team_id=1, current_user=admin, query="云杉", entity_type="all")
    assert res.counts.customer == 1
    assert res.counts.contact == 2  # Q3=A: customer name matches its contacts
    assert res.counts.opportunity == 1
    assert res.counts.contract == 1
    assert res.counts.invoice == 1
    assert res.counts.all == 6
    assert [g.entity_type for g in res.groups] == ["customer", "contact", "opportunity", "contract", "invoice"]

    # Customer displays alias badge + license expiry warning + city/industry/owner/followup
    cust_item = res.groups[0].items[0]
    assert cust_item.title == "云杉智算科技有限公司"
    assert cust_item.matched_alias == "云杉科技"
    assert cust_item.badge is not None and "授权剩" in cust_item.badge.label
    subtitle_text = " ".join(seg.text for seg in cust_item.subtitle_parts)
    assert "北京" in subtitle_text and "林致远" not in subtitle_text and "王销售" in subtitle_text

    # Contacts: primary contact Zhang Wei ranks first, mobile masked, customer name highlighted
    contact_items = res.groups[1].items
    assert contact_items[0].title == "张伟"
    assert contact_items[0].title_tag == "主联系人"
    assert contact_items[0].open_target_type == "customer"
    assert contact_items[0].open_target_id == "cus_yunshan01"
    assert contact_items[0].open_hint == "打开所属客户"
    assert any(seg.text == "138****6621" for seg in contact_items[0].subtitle_parts)
    assert all("1234" not in seg.text for seg in contact_items[0].subtitle_parts)

    # 2. Pinyin initials subsequence "yskj" finds customer & related docs
    py_res = svc.quick_search(db, team_id=1, current_user=admin, query="yskj")
    assert py_res.counts.customer == 1
    assert py_res.groups[0].items[0].title == "云杉智算科技有限公司"
    assert len(py_res.groups[0].items[0].title_highlights) >= 1

    # 3. Search by invoice_number / application_number / contract_number
    inv_res = svc.quick_search(db, team_id=1, current_user=admin, query="FP-2026-0118")
    assert inv_res.counts.invoice == 1
    assert inv_res.groups[0].items[0].title == "云杉智算科技有限公司"
    assert inv_res.groups[0].items[0].code == "FP-2026-0118"

    inv_num_res = svc.quick_search(db, team_id=1, current_user=admin, query="998877")
    assert inv_num_res.counts.invoice == 1
    assert any("2611200000998877" in seg.text for seg in inv_num_res.groups[0].items[0].subtitle_parts)

    # 4. Live after_flush sync on customer rename cascades to child contacts & soft-delete removes contract
    cust_ys = data["cust_ys"]
    con_ys = data["con_ys"]
    assert isinstance(cust_ys, Customer) and isinstance(con_ys, Contract)
    cust_ys.account_name = "苍松智算科技有限公司"
    con_ys.deleted_at = datetime(2026, 12, 21, 9, 0, 0)
    db.commit()

    renamed = svc.quick_search(db, team_id=1, current_user=admin, query="苍松")
    assert renamed.counts.customer == 1
    assert renamed.counts.contact == 2
    assert renamed.counts.contract == 0  # soft-deleted contract removed from index


def test_quick_search_permissions_and_collaborator_financial_privacy() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    owner_a = data["owner_a"]
    collab_u = data["collab_u"]
    outsider = data["outsider"]
    assert isinstance(owner_a, User) and isinstance(collab_u, User) and isinstance(outsider, User)
    svc = GlobalSearchService(embedding_service=_FakeEmbedding(), qdrant_index_service=_FakeQdrant(enabled=False))

    # owner_a sees own customer/contract WITH paid progress, CANNOT see admin's 华东重工
    own_res = svc.quick_search(db, team_id=1, current_user=owner_a, query="云杉")
    assert own_res.counts.customer == 1
    assert own_res.counts.contract == 1
    assert own_res.counts.invoice == 1
    contract_group = next(g for g in own_res.groups if g.entity_type == "contract")
    own_contract_text = " ".join(seg.text for seg in contract_group.items[0].subtitle_parts)
    assert "已回款 ¥225,000 (50%)" in own_contract_text

    hd_for_owner = svc.quick_search(db, team_id=1, current_user=owner_a, query="华东")
    assert hd_for_owner.counts.all == 0

    # collab_u (CustomerMember VIEW only) sees customer, contacts, opportunity, contract
    # BUT NEVER sees invoice AND NEVER sees paid amount/percentage on contract (T5)!
    collab_res = svc.quick_search(db, team_id=1, current_user=collab_u, query="云杉")
    assert collab_res.counts.customer == 1
    assert collab_res.counts.contact == 2
    assert collab_res.counts.opportunity == 1
    assert collab_res.counts.contract == 1
    assert collab_res.counts.invoice == 0
    collab_contract = next(g for g in collab_res.groups if g.entity_type == "contract").items[0]
    collab_contract_text = " ".join(seg.text for seg in collab_contract.subtitle_parts)
    assert "¥450,000" in collab_contract_text
    assert "已回款" not in collab_contract_text
    assert "225,000" not in collab_contract_text

    # outsider with zero permissions gets empty 200 payload, never leaks
    out_res = svc.quick_search(db, team_id=1, current_user=outsider, query="云杉")
    assert out_res.counts.all == 0
    assert out_res.groups == []


def test_tier2_activity_search_hybrid_visibility_and_degradation() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    owner_a = data["owner_a"]
    assert isinstance(owner_a, User)

    # Hybrid mode: Qdrant returns activity 902 (semantic-only match for owner_a) AND 903 (unauthorized 华东!)
    fake_qdrant = _FakeQdrant(
        enabled=True,
        hits=[
            CustomerEvidenceSearchResult(
                id="doc_901",
                score=0.88,
                tenant_id=1,
                team_id=1,
                customer_id=101,
                source_type="follow_up",
                source_object_id="901",
                business_object_type="customer_activity",
                business_object_id="901",
                title="私有化部署与预算评审",
                text="...",
            ),
            CustomerEvidenceSearchResult(
                id="doc_902",
                score=0.79,
                tenant_id=1,
                team_id=1,
                customer_id=101,
                source_type="follow_up",
                source_object_id="902",
                business_object_type="customer_activity",
                business_object_id="902",
                title="等保与内网隔离沟通",
                text="...",
            ),
            CustomerEvidenceSearchResult(
                id="doc_903",
                score=0.95,
                tenant_id=1,
                team_id=1,
                customer_id=102,
                source_type="follow_up",
                source_object_id="903",
                business_object_type="customer_activity",
                business_object_id="903",
                title="华东私有化预算交流",
                text="...",
            ),
        ],
    )
    svc = GlobalSearchService(embedding_service=_FakeEmbedding(), qdrant_index_service=fake_qdrant)

    # Multi-term AND query "私有化 预算"
    res = svc.search_activities(db, team_id=1, current_user=owner_a, query="私有化 预算")
    assert res.mode_used == "hybrid"
    assert res.degraded_reason is None
    assert res.scope_label == "仅含你有权查看的客户"
    # Activity 903 MUST be filtered out by visibility even though Qdrant returned it at 0.95!
    returned_ids = [item.activity_id for item in res.items]
    assert returned_ids == [901, 902]
    assert res.items[0].match_source == "hybrid"
    assert res.items[0].activity_kind_label == "会议纪要"
    assert res.items[0].is_meeting is True
    assert res.items[0].author_name == "王销售"
    assert "138****6621" in res.items[0].snippet
    assert "13812346621" not in res.items[0].snippet
    assert res.items[1].match_source == "semantic"
    assert res.items[1].activity_kind_label == "跟进记录"

    # Graceful degradation when embedding raises
    degraded_svc = GlobalSearchService(
        embedding_service=_FakeEmbedding(fail=True),
        qdrant_index_service=_FakeQdrant(enabled=True),
    )
    deg_res = degraded_svc.search_activities(db, team_id=1, current_user=owner_a, query="私有化 预算")
    assert deg_res.mode_used == "keyword"
    assert deg_res.degraded_reason is not None
    assert [item.activity_id for item in deg_res.items] == [901]
    assert deg_res.items[0].match_source == "keyword"


def test_recent_views_isolation_hydration_and_auto_hide_deleted_or_revoked() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    owner_a = data["owner_a"]
    collab_u = data["collab_u"]
    con_ys = data["con_ys"]
    assert isinstance(owner_a, User) and isinstance(collab_u, User) and isinstance(con_ys, Contract)
    svc = GlobalSearchService(embedding_service=_FakeEmbedding(), qdrant_index_service=_FakeQdrant(enabled=False))

    # owner_a records customer, contact, opportunity, contract, invoice, deal_journey
    assert svc.record_recent_view(
        db, team_id=1, current_user=owner_a, entity_type="customer", entity_id="cus_yunshan01"
    )
    assert svc.record_recent_view(db, team_id=1, current_user=owner_a, entity_type="contact", entity_id="301")
    assert svc.record_recent_view(
        db, team_id=1, current_user=owner_a, entity_type="opportunity", entity_id="opp_ys001"
    )
    assert svc.record_recent_view(db, team_id=1, current_user=owner_a, entity_type="contract", entity_id="601")
    assert svc.record_recent_view(db, team_id=1, current_user=owner_a, entity_type="invoice", entity_id="801")
    assert svc.record_recent_view(
        db, team_id=1, current_user=owner_a, entity_type="deal_journey", entity_id="djy_ys001"
    )

    # Unauthorized customer (华东) cannot be recorded by owner_a
    assert not svc.record_recent_view(
        db, team_id=1, current_user=owner_a, entity_type="customer", entity_id="cus_huadong02"
    )

    recent_a = svc.list_recent_views(db, team_id=1, current_user=owner_a)
    assert len(recent_a.items) == 6
    assert {item.entity_type for item in recent_a.items} == {
        "customer",
        "contact",
        "opportunity",
        "contract",
        "invoice",
        "deal_journey",
    }

    # Per-user isolation: collab_u sees none of owner_a's views
    assert svc.list_recent_views(db, team_id=1, current_user=collab_u).items == []

    # collab_u records customer view, then membership is deactivated -> auto-hidden!
    assert svc.record_recent_view(
        db, team_id=1, current_user=collab_u, entity_type="customer", entity_id="cus_yunshan01"
    )
    assert len(svc.list_recent_views(db, team_id=1, current_user=collab_u).items) == 1
    db.query(CustomerMember).filter(CustomerMember.user_id == str(collab_u.id)).update({"is_active": False})
    # Also soft-delete contract -> auto-hidden for owner_a!
    con_ys.deleted_at = datetime(2026, 12, 22, 9, 0, 0)
    db.commit()

    assert svc.list_recent_views(db, team_id=1, current_user=collab_u).items == []
    recent_a_after = svc.list_recent_views(db, team_id=1, current_user=owner_a)
    assert all(item.entity_type != "contract" for item in recent_a_after.items)


def test_migration_195_upgrade_backfill_and_downgrade_sqlite() -> None:
    migration_path = (
        Path(__file__).resolve().parents[2] / "migrations" / "versions" / "195_global_search.py"
    )
    spec = importlib.util.spec_from_file_location("migration_195_global_search", migration_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    base_tables = [
        Customer.__table__,
        Contact.__table__,
        CustomerFact.__table__,
        CustomerIdentityTerm.__table__,
        Opportunity.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        InvoiceApplication.__table__,
    ]
    with engine.begin() as conn:
        for table in base_tables:
            conn.execute(CreateTable(cast("Table", table)))
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    session.add(
        Customer(
            id=1,
            public_id="cus_mig01",
            team_id=1,
            account_name="迁移测试科技有限公司",
            city="杭州",
            owner_id="1",
            creator_id="1",
        )
    )
    session.commit()
    session.close()

    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            mod.op = Operations(ctx)  # type: ignore[attr-defined]
            mod.upgrade()
            insp = inspect(conn)
            assert insp.has_table(GlobalSearchEntry.__tablename__)
            assert insp.has_table(UserRecentView.__tablename__)
            count = conn.execute(GlobalSearchEntry.__table__.select()).fetchall()
            assert len(count) == 1
            assert count[0].entity_type == GlobalSearchEntityType.CUSTOMER
            assert count[0].primary_text == "迁移测试科技有限公司"

            mod.downgrade()
            insp_after = inspect(conn)
            assert not insp_after.has_table(GlobalSearchEntry.__tablename__)
            assert not insp_after.has_table(UserRecentView.__tablename__)


def test_formatted_mobile_multi_token_and_contract_rename_invoice_sync() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    admin = data["admin"]
    c_zw = data["c_zw"]
    con_ys = data["con_ys"]
    assert isinstance(admin, User) and isinstance(c_zw, Contact) and isinstance(con_ys, Contract)
    svc = GlobalSearchService(embedding_service=_FakeEmbedding(), qdrant_index_service=_FakeQdrant(enabled=False))

    # Formatted phone with hyphens must still index cleanly and match contiguous or multi-token digit queries
    c_zw.mobile = "138-1234-6621"
    con_ys.contract_name = "星河年度订阅协议"
    db.commit()

    phone_res = svc.quick_search(db, team_id=1, current_user=admin, query="1381234")
    assert phone_res.counts.contact == 1
    assert phone_res.groups[0].items[0].title == "张伟"

    multi_phone_res = svc.quick_search(db, team_id=1, current_user=admin, query="138 6621")
    assert multi_phone_res.counts.contact == 1
    contact_item = multi_phone_res.groups[0].items[0]
    phone_seg = next(seg for seg in contact_item.subtitle_parts if seg.text == "138****6621")
    assert [(r.start, r.end) for r in phone_seg.highlights] == [(0, 3), (7, 11)]

    # Renaming contract must cascade to linked invoice search index secondary_text
    inv_res = svc.quick_search(db, team_id=1, current_user=admin, query="星河年度订阅协议")
    assert inv_res.counts.contract == 1
    assert inv_res.counts.invoice == 1
    inv_group = next(g for g in inv_res.groups if g.entity_type == "invoice")
    assert inv_group.items[0].code == "FP-2026-0118"
