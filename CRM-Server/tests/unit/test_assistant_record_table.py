"""How a record list reads in the assistant table (CRM-305): by registered field kind, in Chinese, with provenance."""

from __future__ import annotations

from datetime import date

from app.services.agent.query.schemas import AnalyticsTimeWindow, CRMQueryResult, ProvenanceMetadata, VerifyRoute
from app.services.assistant.loop.composer import compose_records_blocks
from app.services.agent.ui.schemas import TableBlock


def _result(rows: list[dict[str, object]]) -> CRMQueryResult:
    return CRMQueryResult(
        query_id="qry_1",
        resource="business_journey",
        status="SUCCESS",
        rows=rows,  # type: ignore[arg-type]
        total=len(rows),
        provenance=ProvenanceMetadata(
            metric_definition="合同金额：旅程下未删除、未撤销的合同金额合计（含草稿）；没有合同时为空",
            time_window=AnalyticsTimeWindow(
                start=date(2026, 12, 24), end=date(2026, 12, 24), grain="day", label="截至 2026-12-24"
            ),
            scope_label="团队全部数据",
            scope_clipped=False,
            verify_route=VerifyRoute(name="BusinessJourneys", query={"scope": "team"}),
        ),
    )


def test_record_cells_read_like_the_page_by_registered_kind() -> None:
    table = compose_records_blocks(
        _result(
            [
                {
                    "name": "宁德时代新能源科技股份有限公司-300人-Apifox+Hifox联合采购",
                    "owner": {"id": "1", "name": "Eddie", "avatar_url": None},
                    "amount": 480000.0,
                    "contract_amount": 548000.0,
                    "payment_remaining_amount": None,
                    "payment_progress": 65,
                    "status": "WON",
                }
            ]
        )
    )[0]
    assert isinstance(table, TableBlock)
    assert [(column.key, column.label) for column in table.columns] == [
        ("name", "旅程名称"),
        ("owner", "负责人"),
        ("amount", "商机金额"),
        ("contract_amount", "合同金额"),
        ("payment_remaining_amount", "待回款金额"),
        ("payment_progress", "回款进度"),
        ("status", "状态"),
    ]
    cells = {cell.column_key: cell.value for cell in table.rows[0].cells}
    # A person arrives as a mapping: the table shows the name, never the mapping's repr.
    assert (cells["owner"].kind, cells["owner"].display) == ("text", "Eddie")
    # Amounts are money with two decimals; a blank stays 「—」; a plain number keeps its thousands separator.
    assert (cells["contract_amount"].kind, cells["contract_amount"].display, cells["contract_amount"].currency) == (
        "money",
        "¥548,000.00",
        "CNY",
    )
    assert (cells["amount"].kind, cells["amount"].display) == ("money", "¥480,000.00")
    assert (cells["payment_remaining_amount"].kind, cells["payment_remaining_amount"].display) == ("text", "—")
    assert (cells["payment_progress"].kind, cells["payment_progress"].display) == ("number", "65")
    assert cells["status"].display == "WON"
    assert table.caption == "来源：业务旅程；共 1 条。"
    assert table.provenance is not None
    assert table.provenance.verify_route.name == "BusinessJourneys"
    assert table.provenance.scope_label == "团队全部数据"


def test_a_hidden_metric_group_is_explained_under_the_table_not_left_blank() -> None:
    from app.services.agent.query.schemas import QueryWarning

    result = _result([{"name": "宁德时代", "payment_remaining_amount": None, "payment_progress": None}])
    result = result.model_copy(
        update={
            "warnings": [
                QueryWarning(
                    code="PARTIAL_RESULT",
                    message="没有回款查看权限，待回款金额、回款进度不显示",
                    resource="business_journey",
                )
            ]
        }
    )
    blocks = compose_records_blocks(result)
    assert [block.type for block in blocks] == ["table", "notice"]
    notice = blocks[1]
    assert getattr(notice, "title") == "数据范围说明"
    assert getattr(notice, "text") == "没有回款查看权限，待回款金额、回款进度不显示"


def test_record_cells_never_show_a_python_repr_or_a_negative_zero() -> None:
    from app.services.assistant.loop.composer import _record_value

    # Mappings and lists without a name fall back to readable JSON, never "None" or a dict repr.
    assert _record_value("business_journey", "owner", {"id": 7}).display == '{"id": 7}'
    assert _record_value("business_journey", "modules", [{"id": 1}, {"id": 2}]).display == '[{"id": 1}, {"id": 2}]'
    assert _record_value("business_journey", "tags", ["a", "b"]).display == "a、b"
    # Zero stays zero whichever side of it the value came from.
    assert _record_value("business_journey", "amount", -0.0).display == "¥0.00"
    assert _record_value("business_journey", "payment_progress", -0.0).display == "0"
    assert _record_value("business_journey", "payment_progress", 1234567.0).display == "1,234,567"
