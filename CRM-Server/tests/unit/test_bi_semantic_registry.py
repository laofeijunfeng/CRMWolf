"""Behavioral tests for the declarative BI semantic registry and display formatting."""

from decimal import Decimal

import pytest

from app.services.agent.bi.formatting import format_display
from app.services.agent.bi.semantic_registry import (
    DimensionDefinition,
    JoinDefinition,
    MetricDefinition,
    SemanticRegistry,
    SemanticRegistryError,
    ThemeDefinition,
    ThemeQueryFields,
)
from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY
from app.services.customer_analysis_rules import AMOUNT_BAND_SEGMENTS, amount_band_key


class _Row:
    id = 1
    parent_id = 1
    other_id = 1
    status = 1
    amount = 1
    account_name = 1


def _theme(
    key: str,
    *,
    joins: tuple[JoinDefinition, ...] = (),
    dimensions: tuple[DimensionDefinition, ...] = (DimensionDefinition("status", "状态", "status"),),
    metrics: tuple[MetricDefinition, ...] | None = None,
    own_permission: str = "customer:view:own",
) -> ThemeDefinition:
    return ThemeDefinition(
        key=key,  # type: ignore[arg-type]
        label=key,
        model=_Row,
        adapter_key="bi_compiler",
        own_permission=own_permission,
        all_permission="customer:view:all",
        own_predicate="owner",
        verify_route_name="Customers",
        query=ThemeQueryFields(
            default_projection=("status",),
            projection_fields=frozenset({"status"}),
            filterable_fields={},
            sortable_fields=frozenset(),
            relations=frozenset(),
        ),
        dimensions=dimensions,
        metrics=metrics if metrics is not None else (MetricDefinition(f"{key}_count", "数量", "count", "number", "条数"),),
        joins=joins,
    )


def _up(target: str) -> JoinDefinition:
    return JoinDefinition(target, "many_to_one", "parent_id", "id")  # type: ignore[arg-type]


def test_default_registry_declares_all_core_themes() -> None:
    keys = {theme.key for theme in DEFAULT_SEMANTIC_REGISTRY.themes()}

    assert keys == {"customer", "opportunity", "contract", "payment_plan", "payment", "lead"}


@pytest.mark.parametrize(
    ("origin", "path", "hops"),
    [
        ("opportunity", "customer.industry", ("customer",)),
        ("contract", "customer.industry", ("customer",)),
        ("payment", "customer.industry", ("payment_plan", "contract", "customer")),
    ],
)
def test_dotted_path_follows_the_unique_shortest_many_to_one_join(origin: str, path: str, hops: tuple[str, ...]) -> None:
    resolved = DEFAULT_SEMANTIC_REGISTRY.resolve_path(origin, path)  # type: ignore[arg-type]

    assert resolved is not None
    assert resolved.hops == hops
    assert resolved.target.key == path.split(".")[0]


@pytest.mark.parametrize(
    ("origin", "path"),
    [
        ("customer", "opportunity.status"),  # one_to_many fan-out is never traversed
        ("customer", "customer.industry"),
        ("opportunity", "invoice.status"),
        ("opportunity", "customer.owner.name"),
        ("opportunity", "industry"),
    ],
)
def test_dotted_path_outside_the_join_whitelist_does_not_resolve(origin: str, path: str) -> None:
    assert DEFAULT_SEMANTIC_REGISTRY.resolve_path(origin, path) is None  # type: ignore[arg-type]


def test_dotted_path_with_two_equally_short_joins_is_ambiguous() -> None:
    registry = SemanticRegistry(
        [
            _theme("payment", joins=(_up("contract"), _up("opportunity"))),
            _theme("contract", joins=(_up("customer"),)),
            _theme("opportunity", joins=(_up("customer"),)),
            _theme("customer"),
        ]
    )

    assert registry.resolve_path("payment", "contract.status") is not None
    assert registry.resolve_path("payment", "customer.status") is None


def test_dotted_path_longer_than_three_hops_does_not_resolve() -> None:
    registry = SemanticRegistry(
        [
            _theme("payment", joins=(_up("payment_plan"),)),
            _theme("payment_plan", joins=(_up("contract"),)),
            _theme("contract", joins=(_up("opportunity"),)),
            _theme("opportunity", joins=(_up("customer"),)),
            _theme("customer"),
        ]
    )

    assert registry.resolve_path("payment", "opportunity.status") is not None
    assert registry.resolve_path("payment", "customer.status") is None


@pytest.mark.parametrize(
    "themes",
    [
        pytest.param([_theme("customer"), _theme("customer")], id="duplicate-theme"),
        pytest.param(
            [_theme("customer", dimensions=(DimensionDefinition("account_name", "名称", "account_name"),))],
            id="high-cardinality-dimension",
        ),
        pytest.param(
            [_theme("customer", dimensions=(DimensionDefinition("region", "区域", "region"),))],
            id="unknown-column",
        ),
        pytest.param([_theme("customer", own_permission="customer:peek")], id="unknown-permission"),
        pytest.param([_theme("customer", metrics=())], id="no-metric"),
        pytest.param(
            [
                _theme("customer", metrics=(MetricDefinition("n", "数量", "count", "number", "条数"),)),
                _theme("contract", metrics=(MetricDefinition("n", "数量", "count", "number", "条数"),)),
            ],
            id="duplicate-metric-across-themes",
        ),
        pytest.param(
            [_theme("customer", metrics=(MetricDefinition("n", "数量", "count", "number", "去重", field="no_such"),))],
            id="count-with-unknown-column",
        ),
        pytest.param(
            [_theme("customer", metrics=(MetricDefinition("s", "合计", "sum", "money", "合计"),))],
            id="sum-without-field",
        ),
        pytest.param(
            [
                _theme(
                    "customer",
                    dimensions=(
                        DimensionDefinition(
                            "amount_band",
                            "金额段",
                            "amount",
                            segments=(("low", "低"), ("high", "高")),
                            upper_bounds=(Decimal(1), Decimal(2)),
                        ),
                    ),
                )
            ],
            id="bucket-bounds-mismatch",
        ),
        pytest.param([_theme("customer", joins=(_up("contract"),))], id="unregistered-join-target"),
    ],
)
def test_registry_refuses_to_build_from_an_invalid_declaration(themes: list[ThemeDefinition]) -> None:
    with pytest.raises(SemanticRegistryError):
        SemanticRegistry(themes)


def test_amount_band_upper_bounds_are_inclusive() -> None:
    keys = [key for key, _label in AMOUNT_BAND_SEGMENTS]

    assert amount_band_key(Decimal(100_000)) == keys[0]
    assert amount_band_key(Decimal("100000.01")) == keys[1]
    assert amount_band_key(Decimal(1_000_000)) == keys[2]
    assert amount_band_key(Decimal("1000000.01")) == keys[3]


@pytest.mark.parametrize(
    ("value", "value_format", "display"),
    [
        (Decimal("1234567.885"), "money", "¥1,234,567.89"),
        (Decimal("-1234.5"), "money", "-¥1,234.50"),
        (Decimal("-0.004"), "money", "¥0.00"),
        (Decimal("1234.5"), "number", "1,235"),
        (Decimal("0.1235"), "ratio", "12.4%"),
        (Decimal("-0.0004"), "ratio", "0.0%"),
        (Decimal("-0.25"), "ratio", "-25.0%"),
    ],
)
def test_display_is_rounded_half_up_and_never_shows_negative_zero(value: Decimal, value_format: str, display: str) -> None:
    assert format_display(value, value_format) == display  # type: ignore[arg-type]
