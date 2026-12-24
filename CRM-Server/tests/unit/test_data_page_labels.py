# ruff: noqa: RUF001 -- Chinese copy and fixtures use native punctuation.
"""One registration, one name (CRM-305): registry integrity and page-column name consistency.

The backend registration is the single source of object and field names for the assistant. These tests
read the frontend list-field definitions and fail when a shared field key carries a different Chinese
name on the page and in the assistant, unless the difference is listed below with its reason.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest

from app.services.agent.data.labels import all_record_objects, field_label, object_label
from app.services.agent.data.objects import _F, validate_record_registry
from app.services.agent.data.record_meta import ObjectAccess, RecordRegistryError
from app.services.agent.data.records import ALL_RECORD_OBJECTS

CLIENT = Path(__file__).resolve().parents[3] / "CRM-Client" / "src"
# resource -> the frontend file that owns its list columns (design-system P4: one field registry per list).
PAGE_FIELDS = {
    "contract": "views/Contracts.vue",
    "opportunity": "views/Opportunities.vue",
    "payment_plan": "views/PaymentPlans.vue",
    "payment": "views/PaymentRecords.vue",
    "invoice": "views/Invoices.vue",
    "lead": "views/Leads.vue",
    "customer": "views/Customers.vue",
    "follow_up_task": "views/CustomerTracking.vue",
    "approval": "views/ApprovalCenter.vue",
    "business_journey": "components/business-journey/businessJourneyListFields.ts",
    "product": "views/settings/SettingsProductsPage.vue",
}
# (resource, field key, page label): intentional differences, each with the reason the assistant keeps its own name.
ALLOWED_DIFFERENCES = {
    ("contract", "contract_number", "合同"): "页面首列把编号和名称合在一起简写成「合同」，助手分两列显示",
    ("contract", "customer_name", "客户 / 商机"): "页面一列同时展示客户与商机，助手分别登记",
    ("payment", "record_number", "回款 / 合同"): "页面一列同时展示回款编号与合同，助手分别登记",
    ("payment", "customer_name", "客户 / 付款方"): "页面一列同时展示客户与付款方，助手分别登记",
    ("invoice", "customer_name", "客户 / 抬头"): "页面一列同时展示客户与开票抬头，助手分别登记",
    ("follow_up_task", "title", "追踪内容"): "页面列叫「追踪内容」，助手登记的是记录标题字段",
    ("customer", "license_expiry_date", "授权"): "客户列表把授权到期日期简写成「授权」，助手写明是到期日",
}


def _top_level_pairs(body: str) -> dict[str, str]:
    """``key: 'value'`` pairs written directly in an object literal (depth 0), ignoring nested objects."""

    pairs: dict[str, str] = {}
    depth = 0
    i = 0
    quote = ""
    while i < len(body):
        ch = body[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "'\"`":
            quote = ch
        elif ch in "{[(":
            depth += 1
        elif ch in "}])":
            depth -= 1
        elif depth == 0 and (
            body.startswith("key:", i) or body.startswith("label:", i) or body.startswith("apiKey:", i)
        ):
            name = body[i : body.index(":", i)]
            m = re.match(r"\s*('([^']*)'|\"([^\"]*)\"|`([^`]*)`)", body[i + len(name) + 1 :])
            if m:
                pairs[name] = next(group for group in m.groups()[1:] if group is not None)
            i += len(name) + 1
            continue
        i += 1
    return pairs


def _parse_field_objects(text: str) -> list[dict[str, str]]:
    """Every object literal that declares a list column: ``key``, ``label`` and a column/filter/sort marker.

    The scanner walks brace depth and skips string literals, so multi-line definitions and nested
    ``column`` / ``filter`` objects parse the same way as one-liners (edge case 22 of the idea).
    """

    results: list[dict[str, str]] = []
    stack: list[int] = []
    i = 0
    quote = ""
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in "'\"`":
            quote = ch
        elif ch == "{":
            stack.append(i)
        elif ch == "}" and stack:
            start = stack.pop()
            body = text[start + 1 : i]
            if re.search(r"\b(key|label|apiKey):", body):
                pairs = _top_level_pairs(body)
                is_column = re.search(r"\btype:\s*'(text|enum|number|date)'", body) or re.search(
                    r"\b(column|filter|sort|export|role):", body
                )
                if "key" in pairs and "label" in pairs and is_column and "value:" not in pairs:
                    results.append({"key": pairs["key"], "label": pairs["label"], "apiKey": pairs.get("apiKey", "")})
        i += 1
    return results


def _page_fields(resource: str) -> list[dict[str, str]]:
    """The page's list columns; a key declared for several tabs keeps the first (main list) definition."""
    seen: set[str] = set()
    fields: list[dict[str, str]] = []
    for item in _parse_field_objects((CLIENT / PAGE_FIELDS[resource]).read_text(encoding="utf-8")):
        key = item["apiKey"] or item["key"]
        if key not in seen:
            seen.add(key)
            fields.append(item)
    return fields


def test_every_object_is_registered_once_with_chinese_names_types_dates_and_rules() -> None:
    assert len(ALL_RECORD_OBJECTS) == 16
    for obj in all_record_objects():
        assert obj.label != obj.resource, obj.resource
        assert object_label(obj.resource) == obj.label
        assert obj.business_date in obj.projection, obj.resource
        assert obj.field(obj.business_date) is not None and obj.field(obj.business_date).temporal, obj.resource  # type: ignore[union-attr]
        assert obj.projection == {item.key for item in obj.fields}, obj.resource
        assert isinstance(obj.access, ObjectAccess)
        for item in obj.fields:
            assert item.label != item.key and item.label.strip(), (obj.resource, item.key)
            assert item.kind in {
                "amount", "count", "date", "datetime", "status", "owner", "category", "relation", "text", "boolean"
            }
            if item.kind == "relation":
                assert item.entity is not None, (obj.resource, item.key)
            assert field_label(obj.resource, item.key) == item.label


def test_the_registration_names_the_page_columns() -> None:
    checked = 0
    for resource in PAGE_FIELDS:
        for page in _page_fields(resource):
            key = page["apiKey"] or page["key"]
            registered = _registered_label(resource, key)
            if registered is None:
                continue  # a page-only column the assistant does not expose
            checked += 1
            allowed = ALLOWED_DIFFERENCES.get((resource, key, page["label"]))
            if allowed is not None:
                assert registered != page["label"], (resource, key, "allowed difference no longer differs")
                continue
            assert registered == page["label"], (resource, key, registered, page["label"])
    assert checked >= 60


def _registered_label(resource: str, key: str) -> str | None:
    """The assistant's name for a page column key: record field (by key or list-catalog alias), else theme field."""
    obj = ALL_RECORD_OBJECTS.get(resource)
    if obj is not None:
        item = obj.field(key) or next((f for f in obj.fields if f.query_key == key), None)
        if item is not None:
            return item.label
    from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY

    theme = DATA_SEMANTIC_REGISTRY.get(resource)
    if theme is not None:
        if theme.field(key) is not None:
            return theme.field(key).label  # type: ignore[union-attr]
        if theme.dimension(key) is not None:
            return theme.dimension(key).label  # type: ignore[union-attr]
    return None


def test_record_fields_and_theme_fields_never_disagree_on_a_name() -> None:
    from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY

    for obj in all_record_objects():
        theme = DATA_SEMANTIC_REGISTRY.get(obj.resource)
        if theme is None:
            continue
        theme_labels = {item.key: item.label for item in theme.fields}
        for item in obj.fields:
            if item.key in theme_labels:
                assert theme_labels[item.key] == item.label, (obj.resource, item.key)


def test_business_journey_projects_the_four_metrics_with_the_page_names() -> None:
    journey = ALL_RECORD_OBJECTS["business_journey"]
    labels = {item.key: item.label for item in journey.fields}
    assert labels["amount"] == "商机金额"
    assert labels["contract_amount"] == "合同金额"
    assert labels["payment_remaining_amount"] == "待回款金额"
    assert labels["payment_progress"] == "回款进度"
    assert journey.verify_route == "BusinessJourneys"
    guarded = {item.key: item.view_codes for item in journey.fields if item.view_codes}
    assert guarded == {
        "contract_amount": frozenset({"contract:view:own", "contract:view:all"}),
        "payment_remaining_amount": frozenset({"payment:view:own", "payment:view:all"}),
        "payment_progress": frozenset({"payment:view:own", "payment:view:all"}),
    }


def test_a_bad_registration_fails_the_startup_check() -> None:
    good = ALL_RECORD_OBJECTS["invoice"]
    with pytest.raises(RecordRegistryError, match="Chinese label"):
        validate_record_registry([replace(good, label="invoice")])
    with pytest.raises(RecordRegistryError, match="Chinese label"):
        first = replace(good.specs[0], label=good.specs[0].key)
        validate_record_registry([replace(good, specs=(first, *good.specs[1:]))])
    with pytest.raises(RecordRegistryError, match="visibility rule"):
        validate_record_registry([replace(good, access=ObjectAccess())])
    with pytest.raises(RecordRegistryError, match="business_date"):
        validate_record_registry([replace(good, business_date="not_registered")])


@pytest.mark.parametrize(
    ("broken", "message"),
    [
        pytest.param(
            lambda good: replace(good, specs=(*good.specs, good.specs[0])),
            "duplicate field key",
            id="duplicate-field-key",
        ),
        pytest.param(
            lambda good: replace(
                good, specs=(*good.specs, _F("bank_account", "银行账户", "text"))
            ),
            "sensitive fields must never be registered",
            id="sensitive-field",
        ),
        pytest.param(lambda good: replace(good, id_field="not_registered"), "id_field and display_field", id="id-field"),
        pytest.param(
            lambda good: replace(good, display_field="not_registered"),
            "id_field and display_field",
            id="display-field",
        ),
        pytest.param(
            lambda good: replace(good, business_date=good.display_field),
            "business_date must be a date field",
            id="business-date-not-a-date",
        ),
        pytest.param(
            lambda good: replace(
                good, access=replace(good.access, view_codes=good.access.view_codes | {"invoice:peek"})
            ),
            "unknown permission code",
            id="unknown-permission-code",
        ),
        pytest.param(lambda good: replace(good, verify_route=" "), "verify_route is required", id="no-verify-route"),
    ],
)
def test_every_startup_check_refuses_its_own_bad_registration(broken, message: str) -> None:
    """Each branch of the import-time check fails on its own, so a later registration cannot slip past it."""

    good = ALL_RECORD_OBJECTS["invoice"]
    with pytest.raises(RecordRegistryError, match=message):
        validate_record_registry([broken(good)])


