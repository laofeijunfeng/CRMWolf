"""Registration invariants: adding an object or a rule is one declaration plus tests (CRM-292)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.agent.bi.compiler import _base_rule_clause
from app.services.agent.bi.rule_registry import RULES, rule_clause, rule_definition, rules_for
from app.services.agent.bi.semantic_registry import (
    CATEGORY_OPERATORS,
    DimensionDefinition,
    FieldDefinition,
    MetricDefinition,
    SemanticRegistry,
    SemanticRegistryError,
    ThemeDefinition,
    ThemeQueryFields,
)
from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY, DATA_THEMES, DEFAULT_SEMANTIC_REGISTRY, LEAD_THEME
from app.services.agent.data.catalog import build_data_catalog
from app.services.agent.data.contracts import AggregateQuery, MeasureSpec
from app.services.agent.data.measures import MeasureEngine
from app.services.agent.query.executor import CRMQueryExecutionError
from tests.unit.test_data_measures import ALL, _ctx, _seed, _session


def test_default_and_data_registries_are_unified_with_all_six_themes() -> None:
    expected = [
        "customer",
        "opportunity",
        "contract",
        "payment_plan",
        "payment",
        "lead",
        "business_journey",
        "invoice",
        "customer_activity",
    ]
    assert [theme.key for theme in DEFAULT_SEMANTIC_REGISTRY.themes()] == expected
    assert [theme.key for theme in DATA_SEMANTIC_REGISTRY.themes()] == expected
    assert DEFAULT_SEMANTIC_REGISTRY is DATA_SEMANTIC_REGISTRY
    assert all(theme.fields for theme in DATA_THEMES), "every theme registers its fields"


def test_every_registered_field_is_a_model_column_or_a_declared_derived_column() -> None:
    for theme in DATA_SEMANTIC_REGISTRY.themes():
        columns = {column.name for column in theme.model.__table__.columns}
        for item in theme.fields:
            if item.source is not None:
                table = theme.source(item.source)
                assert table is not None and item.column in table.columns, (theme.key, item.key)
                assert item.aggregable, (theme.key, item.key)
                continue
            assert item.column in columns, (theme.key, item.key)




def test_registry_refuses_a_dimension_whose_column_is_not_registered() -> None:
    base = DATA_SEMANTIC_REGISTRY.get("lead")
    assert base is not None
    with pytest.raises(SemanticRegistryError, match="not a registered field"):
        SemanticRegistry(
            (
                ThemeDefinition(
                    key="lead",
                    label="线索",
                    model=base.model,
                    adapter_key="bi_compiler",
                    own_permission="lead:view:own",
                    all_permission="lead:view:all",
                    own_predicate="owner",
                    verify_route_name="Leads",
                    query=ThemeQueryFields.from_dimensions(base.dimensions),
                    dimensions=(*base.dimensions[:1], DimensionDefinition("phone", "手机", "contact_phone")),
                    metrics=base.metrics,
                    fields=(FieldDefinition("lead_name", "线索名称", "lead_name", "text", CATEGORY_OPERATORS),),
                ),
            )
        )


def test_registry_refuses_a_metric_whose_rule_does_not_apply_to_the_object() -> None:
    base = DATA_SEMANTIC_REGISTRY.get("contract")
    assert base is not None
    with pytest.raises(SemanticRegistryError, match="does not apply"):
        SemanticRegistry(
            (
                ThemeDefinition(
                    key="contract",
                    label="合同",
                    model=base.model,
                    adapter_key="bi_compiler",
                    own_permission="contract:view:own",
                    all_permission="contract:view:all",
                    own_predicate="owner",
                    verify_route_name="Contracts",
                    query=ThemeQueryFields.from_dimensions(()),
                    dimensions=(),
                    metrics=(MetricDefinition("x", "x", "count", "number", "x", base_rule="won_opportunity"),),
                ),
            )
        )


def test_rules_are_declared_once_and_the_compiler_reads_the_registry() -> None:
    assert set(RULES) == {
        "valid_contract",
        "won_opportunity",
        "non_revoked_contract",
        "revoked_contract",
        "unpaid_plan",
        "confirmed_payment",
        "overdue_plan",
        "stalled_opportunity",
    }
    assert [rule.key for rule in rules_for("contract")] == [
        "valid_contract",
        "non_revoked_contract",
        "revoked_contract",
    ]
    assert "crm_customer_activities" in str(rule_clause("stalled_opportunity"))
    assert str(_base_rule_clause("valid_contract")).startswith("(")
    assert _base_rule_clause(None) is None
    with pytest.raises(ValueError, match="unsupported metric base_rule"):
        rule_definition("nope")


def test_catalog_names_the_objects_a_user_cannot_read_instead_of_hiding_them() -> None:
    customer_only = build_data_catalog(frozenset({"customer:view:own"}))
    denied = {item.resource: item.label for item in customer_only.denied}
    assert "contract" not in {item.resource for item in customer_only.objects}
    assert set(denied) >= {"contract", "opportunity", "payment_plan", "payment"}
    assert denied["contract"] == "合同"
    assert "contract" not in {item.resource for item in build_data_catalog(ALL).denied}


def test_catalog_hands_over_the_closed_vocabulary_of_enum_filters() -> None:
    catalog = build_data_catalog(ALL)

    def values(resource: str, key: str) -> dict[str, str] | None:
        obj = next(item for item in catalog.objects if item.resource == resource)
        field = next(item for item in obj.fields if item.key == key)
        return {item.value: item.label for item in obj.fields and field.values} or None

    # The model picks 逾期 from the list instead of guessing an overdue filter that does not exist.
    assert values("follow_up_task", "due_window") == {
        "today": "今天到期",
        "tomorrow": "明天到期",
        "this_week": "本周到期",
        "next_week": "下周到期",
        "overdue": "已逾期",
    }
    assert set(values("approval", "tab") or {}) == {"pending", "processed", "submitted", "cc"}
    assert values("follow_up_task", "customer_name") is None  # a free-text filter has no closed list


def test_adding_an_object_is_one_declaration_no_engine_change() -> None:
    db = _session()
    _seed(db)

    # Reuse the lead theme as a stand-in "new object": the engine and catalog pick it up from the registry alone.
    registry = SemanticRegistry(DATA_THEMES)
    catalog = build_data_catalog(ALL)
    lead = next(item for item in catalog.objects if item.resource == "lead")
    assert lead.aggregable and lead.record_query and "created_time" in {f.key for f in lead.fields}

    result = MeasureEngine(registry=registry).run(
        AggregateQuery(resource="lead", measures=[MeasureSpec(key="lead_count", operator="count")]),
        _ctx(db),
    )
    assert result.series[0].buckets[0].value == Decimal(0)  # the seed has no leads; the path still computes


def test_a_ratio_over_two_objects_is_reflected_as_unsupported_rather_than_computed() -> None:
    db = _session()
    _seed(db)
    with pytest.raises(CRMQueryExecutionError):
        MeasureEngine().run(
            AggregateQuery(
                resource="contract", measures=[MeasureSpec(key="x", operator="sum", field="customer.account_name")]
            ),
            _ctx(db),
        )


def test_lead_theme_declares_its_own_permissions_and_business_date() -> None:
    assert LEAD_THEME.own_permission == "lead:view:own" and LEAD_THEME.business_date == "created_time"
