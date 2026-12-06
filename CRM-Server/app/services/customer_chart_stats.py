"""只读客户图表, 同一批可见客户的数量和占比."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from app.core.list_query.license_status import (
    LICENSE_STATUS_EXPIRED,
    LICENSE_STATUS_NONE,
    LICENSE_STATUS_OFFICIAL,
    LICENSE_STATUS_TRIAL,
    classify_license_status,
)
from app.crud.industry import industry_crud
from app.models.lead import CompanyScale
from app.models.user import User
from app.services.customer_analysis_rollup import (
    CustomerAnalysisRollup,
    load_customer_analysis_rollups,
)
from app.services.customer_analysis_rules import PaymentHealth
from app.services.customer_derived_status import (
    CUSTOMER_DERIVED_STATUS_LABELS,
    CustomerDerivedStatus,
    DerivedCustomerStatus,
    derive_customer_statuses_for_list,
)
from app.utils.time import business_now

CHART_KEYS = (
    "status",
    "license",
    "scale",
    "industry",
    "city",
    "created_month",
    "untouched_days",
    "touchpoint_freq_30d",
    "followup_compliance",
    "opportunity_coverage",
    "open_opportunity_stage",
    "license_renewal_window",
    "ltv_tier",
    "payment_health",
)
PREVIEW_LIMIT = 5
TOP_NAMED_LIMIT = 8
OTHER_KEY = "other"
BLANK_KEY = "blank"
OTHER_LABEL = "其他"
BLANK_LABEL = "未填写"

STATUS_ORDER = (
    CustomerDerivedStatus.NOT_STARTED,
    CustomerDerivedStatus.FOLLOWING,
    CustomerDerivedStatus.REPURCHASING,
    CustomerDerivedStatus.WON,
    CustomerDerivedStatus.LOST,
    CustomerDerivedStatus.PUBLIC_POOL,
)
LICENSE_ORDER = (
    (LICENSE_STATUS_NONE, "未授权"),
    (LICENSE_STATUS_EXPIRED, "已过期"),
    (LICENSE_STATUS_TRIAL, "试用"),
    (LICENSE_STATUS_OFFICIAL, "正式"),
)
SCALE_ORDER = tuple(item.value for item in CompanyScale)

UNTOUCHED_DAYS_ORDER = (
    ("within_7d", "7天内"),
    ("8_14d", "8–14天"),  # noqa: RUF001
    ("15_30d", "15–30天"),  # noqa: RUF001
    ("over_30d", "30天以上"),
    ("never", "从未触达"),
)
TOUCHPOINT_FREQ_ORDER = (
    ("0", "0次"),
    ("1_2", "1–2次"),  # noqa: RUF001
    ("3_5", "3–5次"),  # noqa: RUF001
    ("6_plus", "6次及以上"),
)
FOLLOWUP_COMPLIANCE_ORDER = (
    ("overdue", "已逾期"),
    ("due_7d", "7天内待办"),
    ("scheduled", "正常排期"),
    ("none", "未设下一步"),
)
OPPORTUNITY_COVERAGE_ORDER = (
    ("open", "有在途商机"),
    ("won_only", "仅历史赢单"),
    ("lost_only", "仅历史输单"),
    ("none", "无商机"),
)
LICENSE_RENEWAL_ORDER = (
    ("expired", "已过期"),
    ("within_30d", "30天内到期"),
    ("31_90d", "31–90天到期"),  # noqa: RUF001
    ("over_90d", "90天以上"),
    ("permanent", "永久授权"),
    ("none", "未授权"),
)
LTV_TIER_ORDER = (
    ("none", "未签约"),
    ("under_100k", "<10万"),
    ("100k_500k", "10–50万"),  # noqa: RUF001
    ("500k_1m", "50–100万"),  # noqa: RUF001
    ("over_1m", "100万+"),
)
PAYMENT_HEALTH_ORDER = (
    (PaymentHealth.OVERDUE, "有逾期回款"),
    (PaymentHealth.PENDING, "有待回款"),
    (PaymentHealth.COMPLETED, "已全部结清"),
    (PaymentHealth.NONE, "无有效合同"),
)
UNNAMED_STAGE_KEY = "unnamed"
UNNAMED_STAGE_LABEL = "未命名阶段"
NO_OPEN_STAGE_KEY = "none"
NO_OPEN_STAGE_LABEL = "无在途商机"

CARD_COPY = {
    "status": ("状态", "各状态有多少家、占多少。"),
    "license": ("授权状态", "正式、试用、已过期、未授权各有多少家。"),
    "scale": ("规模", "各规模档有多少家。"),
    "industry": ("行业", "数量最多的 8 个。第 9 名起并进其他。没填的单独列出。"),
    "city": ("城市", "数量最多的 8 个。第 9 名起并进其他。写法不同的城市不会合并。"),
    "created_month": ("创建月份", "最近 6 个月, 每个月新建了多少家."),
    "untouched_days": ("未触达天数分布", "按最近一次客户活动距今天数分档。"),
    "touchpoint_freq_30d": ("近30天触达频次", "近 30 天内客户活动次数分布。"),
    "followup_compliance": ("跟进计划合规度", "按未关闭跟进任务与下次跟进时间判断逾期与排期。"),
    "opportunity_coverage": ("商机覆盖分布", "有在途商机、仅历史赢单、仅历史输单与无商机占比。"),
    "open_opportunity_stage": ("在途商机最高阶段", "按在途商机最高胜率阶段分桶, 附带在途金额合计."),
    "license_renewal_window": ("授权到期窗口", "按授权剩余天数分档, 区分永久与未授权."),
    "ltv_tier": ("累计签约额分层 (LTV)", "按有效合同累计签约金额分档。"),
    "payment_health": ("回款健康状态", "按逾期回款、待回款、已结清与无有效合同分布。"),
}



@dataclass(frozen=True)
class ChartCustomer:
    customer_id: int
    public_id: str
    name: str
    owner_id: str | None
    industry_code: str | None
    city: str | None
    company_scale: str | None
    license_expiry_date: date | None
    license_type: str | None
    license_is_permanent: bool
    created_time: date
    derived: DerivedCustomerStatus | None
    rollup: CustomerAnalysisRollup = field(default_factory=CustomerAnalysisRollup)


ChartPreview = dict[str, str | None]
ChartBucket = dict[str, str | int | float | list[ChartPreview] | None]
ChartCard = dict[str, str | list[ChartBucket]]
ChartPayload = dict[str, int | list[ChartCard]]
Segment = tuple[str, str, list[ChartCustomer]]


def _resolve_reference_clock(today: date | None) -> tuple[date, datetime]:
    now = business_now()
    if today is None:
        return now.date(), now
    return today, datetime.combine(today, now.time())


def build_customer_chart(
    db: Session,
    team_id: int,
    customers: Sequence[Any],
    today: date | None = None,
) -> ChartPayload:
    current_day, current_now = _resolve_reference_clock(today)
    rows = _chart_rows(db, team_id, customers, current_now)
    owners = _owner_names(db, {row.owner_id for row in rows if row.owner_id})
    industry_names = _industry_names(db, [row.industry_code for row in rows])
    cards = [
        _fixed_card("status", rows, owners, _status_segments(rows)),
        _fixed_card("license", rows, owners, _license_segments(rows, current_day)),
        _scale_card(rows, owners),
        _named_card("industry", rows, owners, lambda row: _industry_label(row, industry_names)),
        _named_card("city", rows, owners, _city_label),
        _month_card(rows, owners, current_day),
        _fixed_card("untouched_days", rows, owners, _untouched_days_segments(rows)),
        _fixed_card("touchpoint_freq_30d", rows, owners, _touchpoint_freq_segments(rows)),
        _fixed_card("followup_compliance", rows, owners, _followup_compliance_segments(rows, current_now)),
        _fixed_card("opportunity_coverage", rows, owners, _opportunity_coverage_segments(rows)),
        _open_opportunity_stage_card(rows, owners),
        _fixed_card("license_renewal_window", rows, owners, _license_renewal_segments(rows)),
        _ltv_tier_card(rows, owners),
        _fixed_card("payment_health", rows, owners, _payment_health_segments(rows)),
    ]
    return {"population": len(rows), "cards": cards}


def _bucket_order(row: ChartCustomer) -> tuple[int, str, str]:
    created = row.created_time
    return (-created.toordinal(), row.name, row.public_id)


def list_chart_bucket_customers(
    db: Session,
    team_id: int,
    customers: Sequence[Any],
    chart_key: str,
    bucket_key: str,
    today: date | None = None,
    skip: int = 0,
    limit: int = 10,
) -> tuple[int, list[ChartPreview]]:
    if chart_key not in CHART_KEYS:
        raise ValueError("未知图表")
    current_day, current_now = _resolve_reference_clock(today)
    rows = _chart_rows(db, team_id, customers, current_now)
    owners = _owner_names(db, {row.owner_id for row in rows if row.owner_id})
    industry_names = _industry_names(db, [row.industry_code for row in rows])
    selected = [
        row
        for row in rows
        if _bucket_key(rows, row, chart_key, current_day, current_now, industry_names) == bucket_key
    ]
    ordered = sorted(selected, key=_bucket_order)
    window = ordered[skip:skip + limit]
    return len(ordered), [_preview(row, owners) for row in window]

def _chart_rows(
    db: Session,
    team_id: int,
    customers: Sequence[Any],
    now: datetime,
) -> list[ChartCustomer]:
    team_customers = [customer for customer in customers if int(customer.team_id) == int(team_id)]
    derived = derive_customer_statuses_for_list(db, team_id, team_customers)
    license_info = {
        int(customer.id): (customer.license_expiry_date, bool(customer.license_is_permanent))
        for customer in team_customers
    }
    rollups = load_customer_analysis_rollups(
        db,
        team_id,
        [int(customer.id) for customer in team_customers],
        now=now,
        license_info=license_info,
    )
    rows: list[ChartCustomer] = []
    for customer in team_customers:
        cid = int(customer.id)
        created = customer.created_time
        rows.append(ChartCustomer(
            customer_id=cid,
            public_id=str(customer.public_id),
            name=str(customer.account_name),
            owner_id=str(customer.owner_id) if customer.owner_id else None,
            industry_code=str(customer.industry).strip() if customer.industry else None,
            city=customer.city,
            company_scale=customer.company_scale,
            license_expiry_date=customer.license_expiry_date,
            license_type=customer.license_type,
            license_is_permanent=bool(customer.license_is_permanent),
            created_time=created.date() if hasattr(created, "date") else created,
            derived=derived.get(cid),
            rollup=rollups.get(cid) or CustomerAnalysisRollup(),
        ))
    return rows

def _status_segments(rows: Sequence[ChartCustomer]) -> list[tuple[str, str, list[ChartCustomer]]]:
    grouped: dict[str, list[ChartCustomer]] = defaultdict(list)
    for row in rows:
        status = row.derived.status if row.derived is not None else None
        key = status.value if status is not None else BLANK_KEY
        grouped[key].append(row)
    segments = [
        (status.value, CUSTOMER_DERIVED_STATUS_LABELS[status], grouped.get(status.value, []))
        for status in STATUS_ORDER
    ]
    segments.append((BLANK_KEY, BLANK_LABEL, grouped.get(BLANK_KEY, [])))
    return segments


def _license_segments(rows: Sequence[ChartCustomer], today: date) -> list[tuple[str, str, list[ChartCustomer]]]:
    grouped: dict[str, list[ChartCustomer]] = defaultdict(list)
    for row in rows:
        grouped[_license_status(row, today)].append(row)
    return [(key, label, grouped.get(key, [])) for key, label in LICENSE_ORDER]


def _license_status(row: ChartCustomer, today: date) -> str:
    return classify_license_status(
        row.license_expiry_date, row.license_type, today, is_permanent=row.license_is_permanent,
    )


def _scale_card(rows: Sequence[ChartCustomer], owners: dict[str, str]) -> ChartCard:
    known = set(SCALE_ORDER)
    grouped: dict[str, list[ChartCustomer]] = defaultdict(list)
    extras: dict[str, list[ChartCustomer]] = defaultdict(list)
    for row in rows:
        scale = (row.company_scale or "").strip()
        if scale == "":
            grouped[BLANK_KEY].append(row)
        elif scale in known:
            grouped[scale].append(row)
        else:
            extras[scale].append(row)
    segments = [(scale, scale, grouped.get(scale, [])) for scale in SCALE_ORDER]
    for label in sorted(extras):
        segments.append((f"raw:{label}", label, extras[label]))
    segments.append((BLANK_KEY, BLANK_LABEL, grouped.get(BLANK_KEY, [])))
    return _card("scale", segments, len(rows), owners)


def _named_card(
    chart_key: str,
    rows: Sequence[ChartCustomer],
    owners: dict[str, str],
    label_of: Callable[[ChartCustomer], str | None],
) -> ChartCard:
    grouped: dict[str, list[ChartCustomer]] = defaultdict(list)
    blank: list[ChartCustomer] = []
    for row in rows:
        label = label_of(row)
        if label is None:
            blank.append(row)
        else:
            grouped[label].append(row)
    ranked = sorted(grouped.items(), key=lambda item: (-len(item[1]), item[0]))
    kept = ranked[:TOP_NAMED_LIMIT]
    overflow = ranked[TOP_NAMED_LIMIT:]
    segments = [(label, label, members) for label, members in kept]
    other = [row for _, members in overflow for row in members]
    segments.append((OTHER_KEY, OTHER_LABEL, other))
    segments.append((BLANK_KEY, BLANK_LABEL, blank))
    return _card(chart_key, segments, len(rows), owners)

def _fixed_card(
    chart_key: str,
    rows: Sequence[ChartCustomer],
    owners: dict[str, str],
    segments: Sequence[Segment],
) -> ChartCard:
    return _card(chart_key, segments, len(rows), owners)


def _month_card(rows: Sequence[ChartCustomer], owners: dict[str, str], today: date) -> ChartCard:
    months = _recent_months(today, 6)
    grouped: dict[str, list[ChartCustomer]] = defaultdict(list)
    for row in rows:
        key = f"{row.created_time.year:04d}-{row.created_time.month:02d}"
        if key in set(months):
            grouped[key].append(row)
    segments = [(key, _month_label(key), grouped.get(key, [])) for key in months]
    return _card("created_month", segments, len(rows), owners)


def _untouched_days_bucket(row: ChartCustomer) -> str:
    days = row.rollup.days_since_last_touchpoint
    if days is None:
        return "never"
    if days <= 7:
        return "within_7d"
    if days <= 14:
        return "8_14d"
    if days <= 30:
        return "15_30d"
    return "over_30d"


def _untouched_days_segments(rows: Sequence[ChartCustomer]) -> list[Segment]:
    grouped: dict[str, list[ChartCustomer]] = defaultdict(list)
    for row in rows:
        grouped[_untouched_days_bucket(row)].append(row)
    return [(key, label, grouped.get(key, [])) for key, label in UNTOUCHED_DAYS_ORDER]


def _touchpoint_freq_bucket(row: ChartCustomer) -> str:
    cnt = row.rollup.touchpoint_count_30d
    if cnt <= 0:
        return "0"
    if cnt <= 2:
        return "1_2"
    if cnt <= 5:
        return "3_5"
    return "6_plus"


def _touchpoint_freq_segments(rows: Sequence[ChartCustomer]) -> list[Segment]:
    grouped: dict[str, list[ChartCustomer]] = defaultdict(list)
    for row in rows:
        grouped[_touchpoint_freq_bucket(row)].append(row)
    return [(key, label, grouped.get(key, [])) for key, label in TOUCHPOINT_FREQ_ORDER]


def _followup_compliance_bucket(row: ChartCustomer, now: datetime) -> str:
    nearest = row.rollup.nearest_followup_at
    if nearest is None:
        return "none"
    if nearest < now:
        return "overdue"
    if nearest <= now + timedelta(days=7):
        return "due_7d"
    return "scheduled"


def _followup_compliance_segments(rows: Sequence[ChartCustomer], now: datetime) -> list[Segment]:
    grouped: dict[str, list[ChartCustomer]] = defaultdict(list)
    for row in rows:
        grouped[_followup_compliance_bucket(row, now)].append(row)
    return [(key, label, grouped.get(key, [])) for key, label in FOLLOWUP_COMPLIANCE_ORDER]


def _opportunity_coverage_bucket(row: ChartCustomer) -> str:
    if row.rollup.open_opportunity_count > 0:
        return "open"
    if row.rollup.won_opportunity_count > 0:
        return "won_only"
    if row.rollup.lost_opportunity_count > 0:
        return "lost_only"
    return "none"


def _opportunity_coverage_segments(rows: Sequence[ChartCustomer]) -> list[Segment]:
    grouped: dict[str, list[ChartCustomer]] = defaultdict(list)
    for row in rows:
        grouped[_opportunity_coverage_bucket(row)].append(row)
    return [(key, label, grouped.get(key, [])) for key, label in OPPORTUNITY_COVERAGE_ORDER]


def _open_opportunity_stage_bucket(row: ChartCustomer) -> tuple[str, str]:
    if row.rollup.open_opportunity_count <= 0:
        return NO_OPEN_STAGE_KEY, NO_OPEN_STAGE_LABEL
    stage = (row.rollup.highest_opportunity_stage or "").strip()
    if not stage:
        return UNNAMED_STAGE_KEY, UNNAMED_STAGE_LABEL
    return stage, stage


def _open_opportunity_stage_card(rows: Sequence[ChartCustomer], owners: dict[str, str]) -> ChartCard:
    grouped: dict[str, list[ChartCustomer]] = defaultdict(list)
    labels: dict[str, str] = {}
    no_open: list[ChartCustomer] = []
    for row in rows:
        key, label = _open_opportunity_stage_bucket(row)
        if key == NO_OPEN_STAGE_KEY:
            no_open.append(row)
        else:
            grouped[key].append(row)
            labels[key] = label
    ranked = sorted(grouped.items(), key=lambda item: (-len(item[1]), item[0]))
    segments: list[Segment] = [(key, labels[key], members) for key, members in ranked]
    segments.append((NO_OPEN_STAGE_KEY, NO_OPEN_STAGE_LABEL, no_open))
    return _card(
        "open_opportunity_stage",
        segments,
        len(rows),
        owners,
        amount_of=lambda members: float(
            round(sum((m.rollup.open_opportunity_amount for m in members), Decimal("0")), 2)
        ),
    )


def _license_renewal_bucket(row: ChartCustomer) -> str:
    if row.license_is_permanent:
        return "permanent"
    days = row.rollup.days_until_license_expiry
    if days is None:
        return "none"
    if days < 0:
        return "expired"
    if days <= 30:
        return "within_30d"
    if days <= 90:
        return "31_90d"
    return "over_90d"


def _license_renewal_segments(rows: Sequence[ChartCustomer]) -> list[Segment]:
    grouped: dict[str, list[ChartCustomer]] = defaultdict(list)
    for row in rows:
        grouped[_license_renewal_bucket(row)].append(row)
    return [(key, label, grouped.get(key, [])) for key, label in LICENSE_RENEWAL_ORDER]


def _ltv_tier_bucket(row: ChartCustomer) -> str:
    if row.rollup.contract_count <= 0:
        return "none"
    amt = row.rollup.total_contract_amount
    if amt < Decimal("100000"):
        return "under_100k"
    if amt < Decimal("500000"):
        return "100k_500k"
    if amt < Decimal("1000000"):
        return "500k_1m"
    return "over_1m"


def _ltv_tier_card(rows: Sequence[ChartCustomer], owners: dict[str, str]) -> ChartCard:
    grouped: dict[str, list[ChartCustomer]] = defaultdict(list)
    for row in rows:
        grouped[_ltv_tier_bucket(row)].append(row)
    segments = [(key, label, grouped.get(key, [])) for key, label in LTV_TIER_ORDER]
    return _card(
        "ltv_tier",
        segments,
        len(rows),
        owners,
        amount_of=lambda members: float(
            round(sum((m.rollup.total_contract_amount for m in members), Decimal("0")), 2)
        ),
    )


def _payment_health_segments(rows: Sequence[ChartCustomer]) -> list[Segment]:
    grouped: dict[str, list[ChartCustomer]] = defaultdict(list)
    for row in rows:
        grouped[row.rollup.payment_health_status].append(row)
    return [(key, label, grouped.get(key, [])) for key, label in PAYMENT_HEALTH_ORDER]


def _card(
    chart_key: str,
    segments: Sequence[Segment],
    population: int,
    owners: dict[str, str],
    *,
    amount_of: Callable[[Sequence[ChartCustomer]], float] | None = None,
) -> ChartCard:
    title, description = CARD_COPY[chart_key]
    buckets: list[ChartBucket] = []
    for key, label, members in segments:
        ordered = sorted(members, key=lambda row: (row.name, row.public_id))
        count = len(ordered)
        bucket: ChartBucket = {
            "key": key,
            "label": label,
            "count": count,
            "ratio": _ratio(count, population),
            "preview": [_preview(row, owners) for row in ordered[:PREVIEW_LIMIT]],
            "preview_total": count,
        }
        if amount_of is not None:
            bucket["amount"] = amount_of(ordered)
        buckets.append(bucket)
    return {"key": chart_key, "title": title, "description": description, "buckets": buckets}


def _bucket_key(
    rows: Sequence[ChartCustomer],
    row: ChartCustomer,
    chart_key: str,
    today: date,
    now: datetime,
    industry_names: dict[str, str],
) -> str:
    if chart_key == "status":
        return row.derived.status.value if row.derived is not None else BLANK_KEY
    if chart_key == "license":
        return _license_status(row, today)
    if chart_key == "scale":
        scale = (row.company_scale or "").strip()
        if scale == "":
            return BLANK_KEY
        if scale in SCALE_ORDER:
            return scale
        return f"raw:{scale}"
    if chart_key == "industry":
        labels = [_industry_label(item, industry_names) for item in rows]
        return _named_membership(_industry_label(row, industry_names), labels)
    if chart_key == "city":
        return _named_membership(_city_label(row), [_city_label(item) for item in rows])
    if chart_key == "created_month":
        return f"{row.created_time.year:04d}-{row.created_time.month:02d}"
    if chart_key == "untouched_days":
        return _untouched_days_bucket(row)
    if chart_key == "touchpoint_freq_30d":
        return _touchpoint_freq_bucket(row)
    if chart_key == "followup_compliance":
        return _followup_compliance_bucket(row, now)
    if chart_key == "opportunity_coverage":
        return _opportunity_coverage_bucket(row)
    if chart_key == "open_opportunity_stage":
        return _open_opportunity_stage_bucket(row)[0]
    if chart_key == "license_renewal_window":
        return _license_renewal_bucket(row)
    if chart_key == "ltv_tier":
        return _ltv_tier_bucket(row)
    if chart_key == "payment_health":
        return row.rollup.payment_health_status
    raise ValueError("未知图表")


def _named_membership(label: str | None, labels: Sequence[str | None]) -> str:
    if label is None:
        return BLANK_KEY
    counts: dict[str, int] = defaultdict(int)
    for item in labels:
        if item is not None:
            counts[item] += 1
    ranked = sorted(counts, key=lambda item: (-counts[item], item))
    if label in ranked[:TOP_NAMED_LIMIT]:
        return label
    return OTHER_KEY


def _industry_label(row: ChartCustomer, industry_names: dict[str, str]) -> str | None:
    code = (row.industry_code or "").strip()
    if code == "":
        return None
    name = industry_names.get(code, "").strip()
    if name in ("", BLANK_LABEL, OTHER_LABEL):
        return None
    return name


def _city_label(row: ChartCustomer) -> str | None:
    city = row.city if isinstance(row.city, str) else ""
    if city.strip() == "":
        return None
    return city


def _industry_names(db: Session, codes: Iterable[str | None]) -> dict[str, str]:
    unique = sorted({code.strip() for code in codes if code and code.strip()})
    if not unique:
        return {}
    found = industry_crud.get_by_codes_with_parent(db, unique)
    names: dict[str, str] = {}
    for code in unique:
        industry = found.get(code)
        if industry is None:
            names[code] = code
            continue
        secondary = industry.name if getattr(industry, "level", None) == 2 else None
        label = str(secondary or industry.name or "").strip()
        names[code] = label or BLANK_LABEL
    return names


def _owner_names(db: Session, owner_ids: set[str]) -> dict[str, str]:
    numeric_ids = [int(owner_id) for owner_id in owner_ids if str(owner_id).isdigit()]
    if not numeric_ids:
        return {}
    return {str(user.id): str(user.name) for user in db.query(User).filter(User.id.in_(numeric_ids)).all()}


def _preview(row: ChartCustomer, owners: dict[str, str]) -> ChartPreview:
    return {
        "id": row.public_id,
        "name": row.name,
        "owner_name": owners.get(row.owner_id) if row.owner_id else None,
    }


def _ratio(count: int, population: int) -> int:
    if population <= 0:
        return 0
    return int((count * 100 + population / 2) // population)


def _recent_months(today: date, count: int) -> list[str]:
    year = today.year
    month = today.month
    keys: list[str] = []
    for _ in range(count):
        keys.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    return list(reversed(keys))


def _month_label(key: str) -> str:
    month = int(key.split("-")[1])
    return f"{month}月"


if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from sqlalchemy.orm import Session
