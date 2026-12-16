"""客户授权:每个产品一条当前授权,客户汇总列是「最紧急的一条」的投影(CRM-298)。

- 签发的 License 申请按产品落成 APPLICATION 行;
- 编辑客户里手填的授权是该客户唯一的一条 MANUAL 行;
- 同一产品(含未指定产品)手填与签发并存时后写的为准;
- 客户表四个汇总列永远等于当前授权里最紧急的一条。
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import func

from app.models.customer import Customer, CustomerProduct
from app.models.customer_license import LICENSE_SOURCE_APPLICATION, LICENSE_SOURCE_MANUAL, CustomerLicense
from app.models.deployment import DeploymentInfo
from app.models.license_application import LicenseApplication
from app.models.opportunity import Opportunity, OpportunityStatus, PurchaseType
from app.models.product import Product
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from sqlalchemy.orm import Session


LICENSE_TYPE_LABELS = {"TRIAL": "试用", "OFFICIAL": "正式"}
UNSPECIFIED_PRODUCT_NAME = "未指定产品"
LICENSE_PRODUCT_REQUIRED_MESSAGE = "手填授权需要选择产品"

_GROUP_EXPIRED, _GROUP_DATED, _GROUP_PERMANENT, _GROUP_NONE = 0, 1, 2, 3
_UNSPECIFIED_SORT_NAME = "\ufffd"


@dataclass(frozen=True)
class CustomerLicenseCards:
    """一个客户的授权卡(按紧急度排好)和全部产品名(按产品固定顺序)。"""

    items: list[dict[str, object]]
    product_names: list[str]


@dataclass
class _Entry:
    key: int | None
    product: Product | None
    row: CustomerLicense | None = None
    application_count: int = 0


def urgency_key(is_permanent: bool, expiry_date: date | None, today: date, name: str = "") -> tuple[int, int, str]:
    """已过期 → 有到期日 → 永久 → 未授权;已过期和未过期两组内按剩余天数从少到多。"""
    if is_permanent:
        return (_GROUP_PERMANENT, 0, name)
    if expiry_date is None:
        return (_GROUP_NONE, 0, name)
    return (_GROUP_EXPIRED if expiry_date < today else _GROUP_DATED, (expiry_date - today).days, name)


def _recency(row: CustomerLicense) -> tuple[datetime | None, bool]:
    stamps = [stamp for stamp in (row.last_modified_time, row.created_time) if isinstance(stamp, datetime)]
    return (max(stamps) if stamps else None, row.source == LICENSE_SOURCE_APPLICATION)


def _is_newer(candidate: CustomerLicense, held: CustomerLicense) -> bool:
    """后写的为准;同一时间戳时签发行优先。"""
    candidate_stamp, candidate_issued = _recency(candidate)
    held_stamp, held_issued = _recency(held)
    if candidate_stamp is not None and held_stamp is not None and candidate_stamp != held_stamp:
        return candidate_stamp > held_stamp
    if (candidate_stamp is None) != (held_stamp is None):
        return held_stamp is None
    return candidate_issued and not held_issued


def current_rows(rows: Iterable[CustomerLicense]) -> list[CustomerLicense]:
    """同一产品(含未指定产品)只留后写的一条。"""
    winners: dict[int | None, CustomerLicense] = {}
    for row in rows:
        held = winners.get(row.product_id)
        if held is None or _is_newer(row, held):
            winners[row.product_id] = row
    return list(winners.values())


def _row_sort_name(row: CustomerLicense) -> str:
    return str(row.product_id) if row.product_id is not None else _UNSPECIFIED_SORT_NAME


def project_customer_license(
    customer: Customer, rows: Iterable[CustomerLicense], today: date
) -> CustomerLicense | None:
    """把客户四个汇总列重算成最紧急的一条;返回代表授权,没有授权时为 None。"""
    candidates = current_rows(rows)
    winner = (
        min(candidates, key=lambda row: urgency_key(row.is_permanent, row.expiry_date, today, _row_sort_name(row)))
        if candidates
        else None
    )
    if winner is None:
        customer.license_type = None
        customer.license_is_permanent = False
        customer.license_expiry_date = None
        customer.license_authorized_users = None
    else:
        customer.license_type = winner.license_type
        customer.license_is_permanent = bool(winner.is_permanent)
        customer.license_expiry_date = None if winner.is_permanent else winner.expiry_date
        customer.license_authorized_users = winner.authorized_users
    return winner


def reload_and_project(db: Session, team_id: int, customer: Customer, today: date) -> list[CustomerLicense]:
    with db.no_autoflush:
        rows = (
            db.query(CustomerLicense)
            .filter(CustomerLicense.team_id == team_id, CustomerLicense.customer_id == customer.id)
            .populate_existing()
            .all()
        )
    project_customer_license(customer, rows, today)
    return list(rows)


def _summary(customer: Customer) -> tuple[object, bool, object, object]:
    return (
        customer.license_type,
        bool(customer.license_is_permanent),
        customer.license_expiry_date,
        customer.license_authorized_users,
    )


def sync_application_license(
    db: Session,
    team_id: int,
    customer: Customer,
    application: LicenseApplication,
    *,
    today: date,
    commit: bool = True,
) -> bool:
    """签发后把申请写成该产品的当前授权行并重算投影。调用方已持有客户行锁。返回投影是否变化。"""
    before = _summary(customer)
    with db.no_autoflush:
        row = (
            db.query(CustomerLicense)
            .filter(
                CustomerLicense.team_id == team_id,
                CustomerLicense.customer_id == customer.id,
                CustomerLicense.product_id == application.product_id,
                CustomerLicense.source == LICENSE_SOURCE_APPLICATION,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
    if row is None:
        row = CustomerLicense(
            team_id=team_id,
            customer_id=customer.id,
            product_id=application.product_id,
            source=LICENSE_SOURCE_APPLICATION,
        )
        db.add(row)
    row.license_type = application.license_type
    row.is_permanent = bool(application.is_permanent)
    row.expiry_date = None if application.is_permanent else application.expiry_date
    row.authorized_users = application.authorized_users
    row.issued_on = application.approved_time.date() if application.approved_time is not None else None
    row.deployment_info_id = application.deployment_info_id
    row.source_application_id = application.id
    row.last_modified_time = business_now()
    db.flush([row])
    reload_and_project(db, team_id, customer, today)
    changed = _summary(customer) != before
    if commit and changed:
        db.commit()
    return changed


def load_manual_license(db: Session, team_id: int, customer_id: int) -> CustomerLicense | None:
    with db.no_autoflush:
        return (
            db.query(CustomerLicense)
            .filter(
                CustomerLicense.team_id == team_id,
                CustomerLicense.customer_id == customer_id,
                CustomerLicense.source == LICENSE_SOURCE_MANUAL,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )


def write_manual_license(
    db: Session,
    team_id: int,
    customer: Customer,
    *,
    license_type: str | None,
    is_permanent: bool,
    expiry_date: date | None,
    authorized_users: int | None,
    users_provided: bool,
    product_id: int | None,
    today: date,
) -> CustomerLicense | None:
    """写、覆盖或清空该客户唯一的手填授权行,并重算投影。调用方已持有客户行锁。

    没有授权类型视为清空;新建或改动手填授权时必须指定产品。
    """
    row = load_manual_license(db, team_id, int(customer.id))
    if license_type is None:
        if row is not None:
            db.delete(row)
            db.flush([row])
        reload_and_project(db, team_id, customer, today)
        return None
    if product_id is None:
        unchanged = (
            row is not None
            and row.product_id is None
            and row.license_type == license_type
            and bool(row.is_permanent) == bool(is_permanent)
            and row.expiry_date == expiry_date
            and (not users_provided or row.authorized_users == authorized_users)
        )
        if not unchanged:
            raise ValueError(LICENSE_PRODUCT_REQUIRED_MESSAGE)
        return row
    if row is None:
        row = CustomerLicense(team_id=team_id, customer_id=int(customer.id), source=LICENSE_SOURCE_MANUAL)
        db.add(row)
    row.product_id = product_id
    row.license_type = license_type
    row.is_permanent = bool(is_permanent)
    row.expiry_date = expiry_date
    if users_provided or row.authorized_users is None:
        row.authorized_users = authorized_users
    row.last_modified_time = business_now()
    db.flush([row])
    reload_and_project(db, team_id, customer, today)
    return row


def format_license_details(items: Sequence[dict[str, object]]) -> str:
    """导出用:每个产品按紧急度写成一段,例如「协同办公 试用 2026-12-28 到期 10 人」。"""
    parts: list[str] = []
    for item in items:
        name = str(item.get("product_name") or UNSPECIFIED_PRODUCT_NAME)
        license_type = item.get("license_type")
        if license_type is None:
            parts.append(f"{name} 未授权")
            continue
        users = item.get("authorized_users")
        users_text = f" {users} 人" if users is not None else ""
        type_text = LICENSE_TYPE_LABELS.get(str(license_type), str(license_type))
        if item.get("is_permanent"):
            parts.append(f"{name} {type_text} 永久{users_text}")
            continue
        expiry = item.get("expiry_date")
        expiry_text = expiry.isoformat() if isinstance(expiry, date) else "-"
        parts.append(f"{name} {type_text} {expiry_text} 到期{users_text}")
    return "；".join(parts)  # noqa: RUF001


def _renewal_opportunities(
    db: Session, team_id: int, customer_ids: Sequence[int]
) -> dict[tuple[int, int], dict[str, object]]:
    """每个产品在途且采购类型为续购的最新商机。"""
    rows = (
        db.query(
            Opportunity.customer_id,
            Opportunity.product_id,
            Opportunity.public_id,
            Opportunity.opportunity_name,
            Opportunity.current_stage_name,
        )
        .filter(
            Opportunity.team_id == team_id,
            Opportunity.customer_id.in_(list(customer_ids)),
            Opportunity.status == OpportunityStatus.FOLLOWING.value,
            Opportunity.purchase_type == PurchaseType.RENEWAL.value,
            Opportunity.product_id.isnot(None),
        )
        .order_by(
            Opportunity.customer_id.asc(),
            Opportunity.product_id.asc(),
            Opportunity.created_time.desc(),
            Opportunity.id.desc(),
        )
        .all()
    )
    latest: dict[tuple[int, int], dict[str, object]] = {}
    for customer_id, product_id, public_id, name, stage_name in rows:
        latest.setdefault(
            (int(customer_id), int(product_id)),
            {"id": public_id, "name": name, "stage_name": stage_name},
        )
    return latest


def _deployment_names(db: Session, team_id: int, deployment_ids: set[int]) -> dict[int, str]:
    if not deployment_ids:
        return {}
    rows = (
        db.query(DeploymentInfo.id, DeploymentInfo.deployment_name)
        .filter(DeploymentInfo.team_id == team_id, DeploymentInfo.id.in_(list(deployment_ids)))
        .all()
    )
    return {int(row_id): str(name) for row_id, name in rows}


def _touch_entries(entries: dict[int | None, _Entry], products: dict[int, Product], key: int | None) -> _Entry:
    return entries.setdefault(key, _Entry(key=key, product=products.get(key) if key is not None else None))


def _entry_sort_key(entry: _Entry, today: date) -> tuple[int, int, str]:
    name = entry.product.name if entry.product is not None else _UNSPECIFIED_SORT_NAME
    if entry.row is None:
        return (_GROUP_NONE, 0, name)
    group, days, _ = urgency_key(entry.row.is_permanent, entry.row.expiry_date, today, name)
    return (group, days, name)


def _entry_item(
    entry: _Entry,
    customer_id: int,
    renewals: dict[tuple[int, int], dict[str, object]],
    deployments: dict[int, str],
    include_detail: bool,
) -> dict[str, object]:
    row = entry.row
    item: dict[str, object] = {
        "product_public_id": entry.product.public_id if entry.product is not None else None,
        "product_name": entry.product.name if entry.product is not None else None,
        "license_type": row.license_type if row is not None else None,
        "is_permanent": bool(row.is_permanent) if row is not None else False,
        "expiry_date": (None if row.is_permanent else row.expiry_date) if row is not None else None,
        "authorized_users": row.authorized_users if row is not None else None,
        "issued_on": row.issued_on if row is not None else None,
        "source": row.source if row is not None else None,
        "application_count": entry.application_count,
    }
    if include_detail:
        item["deployment_name"] = (
            deployments.get(int(row.deployment_info_id))
            if row is not None and row.deployment_info_id is not None
            else None
        )
        item["product_is_active"] = bool(entry.product.is_active) if entry.product is not None else False
        item["renewal_opportunity"] = (
            renewals.get((customer_id, entry.key)) if row is not None and entry.key is not None else None
        )
    return item


def load_customer_license_cards(
    db: Session,
    team_id: int,
    customer_ids: Sequence[int],
    *,
    today: date,
    include_detail: bool = False,
) -> dict[int, CustomerLicenseCards]:
    """按当页客户批量装配授权卡(列表与详情共用)。"""
    ids = [int(customer_id) for customer_id in customer_ids]
    if not ids:
        return {}

    links = (
        db.query(CustomerProduct.customer_id, CustomerProduct.product_id)
        .filter(CustomerProduct.team_id == team_id, CustomerProduct.customer_id.in_(ids))
        .all()
    )
    license_rows = (
        db.query(CustomerLicense).filter(CustomerLicense.team_id == team_id, CustomerLicense.customer_id.in_(ids)).all()
    )
    application_counts = (
        db.query(LicenseApplication.customer_id, LicenseApplication.product_id, func.count(LicenseApplication.id))
        .filter(LicenseApplication.team_id == team_id, LicenseApplication.customer_id.in_(ids))
        .group_by(LicenseApplication.customer_id, LicenseApplication.product_id)
        .all()
    )
    product_ids = {int(product_id) for _, product_id in links if product_id is not None}
    product_ids.update(int(row.product_id) for row in license_rows if row.product_id is not None)
    product_ids.update(int(product_id) for _, product_id, _ in application_counts if product_id is not None)
    products: dict[int, Product] = (
        {
            int(product.id): product
            for product in db.query(Product).filter(Product.team_id == team_id, Product.id.in_(list(product_ids))).all()
        }
        if product_ids
        else {}
    )
    renewals = _renewal_opportunities(db, team_id, ids) if include_detail else {}
    deployments = (
        _deployment_names(
            db, team_id, {int(row.deployment_info_id) for row in license_rows if row.deployment_info_id is not None}
        )
        if include_detail
        else {}
    )

    links_by_customer: dict[int, set[int]] = defaultdict(set)
    for customer_id, product_id in links:
        if product_id is not None:
            links_by_customer[int(customer_id)].add(int(product_id))
    rows_by_customer: dict[int, list[CustomerLicense]] = defaultdict(list)
    for row in license_rows:
        rows_by_customer[int(row.customer_id)].append(row)
    counts_by_customer: dict[int, dict[int | None, int]] = defaultdict(lambda: defaultdict(int))
    for customer_id, product_id, count in application_counts:
        counts_by_customer[int(customer_id)][int(product_id) if product_id is not None else None] += int(count)

    cards: dict[int, CustomerLicenseCards] = {}
    for customer_id in ids:
        entries: dict[int | None, _Entry] = {}
        for product_id in sorted(links_by_customer.get(customer_id, set())):
            _touch_entries(entries, products, product_id)
        for key, count in counts_by_customer.get(customer_id, {}).items():
            _touch_entries(entries, products, key).application_count += count
        for row in current_rows(rows_by_customer.get(customer_id, [])):
            _touch_entries(entries, products, row.product_id).row = row

        ordered = sorted(entries.values(), key=lambda entry: _entry_sort_key(entry, today))
        named: list[_Entry] = []
        for product_id in sorted(key for key in entries if key is not None):
            entry = entries[product_id]
            if entry.product is not None:
                named.append(entry)
        cards[customer_id] = CustomerLicenseCards(
            items=[_entry_item(entry, customer_id, renewals, deployments, include_detail) for entry in ordered],
            product_names=[str(entry.product.name) if entry.product is not None else "" for entry in named],
        )
    return cards
