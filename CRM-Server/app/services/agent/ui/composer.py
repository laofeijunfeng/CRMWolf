"""Project typed CRM Query results into the CRM Agent UI protocol."""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Literal, cast

from pydantic import Field

if TYPE_CHECKING:
    from app.services.agent.bi.orchestrator import BIOrchestrationResult
    from app.services.agent.orchestrator.contracts import AgentExecutionError
    from app.services.agent.query.agent import CRMQueryAgentResult
    from app.services.agent.query.registry import CustomerContextResult
    from app.services.agent.query.schemas import (
        AggregateBucket,
        AggregateSeries,
        ComparisonDelta,
        CRMAnalyticsResult,
        CRMQueryResult,
        EntityRef,
    )

from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY
from app.services.agent.ui.markdown import (
    normalize_agent_markdown_for_ui,
    project_agent_markdown_to_plain_text,
)
from app.services.agent.ui.schemas import (
    AgentErrorCode,
    AgentUIAction,
    AgentUIBlock,
    AgentUIContractModel,
    AgentUIMetadata,
    AgentUIMetric,
    AgentUIValue,
    ChartBlock,
    ChartCategory,
    ChartPoint,
    ChartSeries,
    EntityListBlock,
    EntityListItem,
    ErrorBlock,
    MetricGroupBlock,
    NoticeBlock,
    TableBlock,
    TableCell,
    TableColumn,
    TableRow,
    TextBlock,
    UIAnalyticsTimeWindow,
    UIProvenanceMetadata,
    UIVerifyRoute,
)
from app.services.assistant.failure_contract import root_failure_code, root_failure_presentation

AgentUIRoute = Literal["QUERY", "WORKFLOW", "CLARIFY"]
_UI_ERROR_CODE_BY_INTERNAL_CODE = {
    "ROOT_DECISION_MODEL_TIMEOUT": "UPSTREAM_TIMEOUT",
    "ROOT_DECISION_MODEL_UNAVAILABLE": "UPSTREAM_UNAVAILABLE",
    "ROOT_DECISION_INVALID_OUTPUT": "MODEL_OUTPUT_INVALID",
    "ROOT_CONTEXT_UNAVAILABLE": "CHECKPOINT_UNAVAILABLE",
    "WORKFLOW_CHECKPOINT_UNAVAILABLE": "CHECKPOINT_UNAVAILABLE",
    "INTERACTION_RESOLUTION_UNAVAILABLE": "ACTION_INVALID",
    "QUERY_SEMANTIC_INTENT_UNAVAILABLE": "UPSTREAM_UNAVAILABLE",
    "QUERY_IDENTITY_UNAVAILABLE": "UPSTREAM_UNAVAILABLE",
    "QUERY_EXECUTION_FAILED": "UPSTREAM_UNAVAILABLE",
    "WORKFLOW_EXECUTION_FAILED": "UPSTREAM_UNAVAILABLE",
}

_QUERY_FAILURE_TITLE = "查询没完成"

_ALLOWED_ERROR_CODES = {
    "ROUTE_AMBIGUOUS",
    "ENTITY_AMBIGUOUS",
    "QUERY_INVALID",
    "QUERY_UNSUPPORTED",
    "QUERY_EMPTY",
    "PERMISSION_DENIED",
    "QUERY_LIMIT_EXCEEDED",
    "UPSTREAM_TIMEOUT",
    "UPSTREAM_UNAVAILABLE",
    "CHECKPOINT_UNAVAILABLE",
    "MODEL_OUTPUT_INVALID",
    "RESULT_SET_EXPIRED",
    "ACTION_ALREADY_CONSUMED",
    "ACTION_EXPIRED",
    "ACTION_INVALID",
    "TURN_IN_PROGRESS",
    "IDEMPOTENCY_KEY_REUSED",
    "INTERNAL_ERROR",
    "AI_UNAVAILABLE",
    "QUALITY_NOT_PASSED",
    "CUSTOMER_NOT_FOUND",
    "CRM_WRITE_REJECTED",
    "UNKNOWN_ACTION_NOMINATED",
    "UNKNOWN_COMMIT_RESULT",
    "CONFIGURATION_ERROR",
    "REQUEST_PROTOCOL_ERROR",
    "AUTHENTICATION_ERROR",
    "STATE_CONFLICT",
    "RETRYABLE_DEPENDENCY_FAILURE",
    "STRUCTURING_UNAVAILABLE",
    "QUALITY_GATE_UNAVAILABLE",
}


class AgentUIMessageBody(AgentUIContractModel):
    """Validated UI payload composed for a query response."""

    state: Literal["final"] = "final"
    blocks: list[AgentUIBlock] = Field(default_factory=list)
    suggested_actions: list[AgentUIAction] = Field(default_factory=list)
    metadata: AgentUIMetadata


@dataclass(frozen=True)
class AgentUIComposition:
    """Pure-text projection and validated UI body for a query response."""

    content: str
    body: AgentUIMessageBody


class AgentUIComposer:
    """Project typed CRM Query results into Agent UI blocks."""

    def compose_query_result(self, query_result: CRMQueryAgentResult) -> AgentUIComposition:
        response = query_result.response
        text = response.answer or response.clarification_question
        if text is None:
            raise ValueError("Query result has no user-visible response")

        query_projection = self._query_block(query_result.query_results)
        if query_projection is not None:
            return self._query_list_composition(text, query_projection)
        context_projection = self._authoritative_entity_block(
            query_result.authoritative_entity_refs
        ) or self._customer_context_block(query_result.customer_context_results)
        if context_projection is None:
            return self._composition(text=text, route="QUERY")
        return self._composition(
            text=text,
            route="QUERY",
            blocks=(context_projection,),
            result_set_id=context_projection.result_set_id,
        )

    def compose_query_text(self, text: str) -> AgentUIComposition:
        """Answer a query turn with server-decided text and no engine result."""

        return self._composition(text=text, route="QUERY")

    def compose_query_page(self, result: CRMQueryResult, *, text: str) -> AgentUIComposition:
        """Project one deterministic re-run page of an already-answered query."""

        block = self._query_block([result])
        if block is None:
            return self._composition(text=text, route="QUERY")
        return self._query_list_composition(text, block)

    def compose_query_failure(self, error: AgentExecutionError) -> AgentUIComposition:
        return self._error_composition(
            text=error.message,
            route="QUERY",
            block=self._error_block(
                code=error.code,
                title=_QUERY_FAILURE_TITLE,
                message=error.message,
                retryable=error.retryable,
            ),
        )

    def compose_bi_result(self, orchestration: BIOrchestrationResult) -> AgentUIComposition:
        """Deterministically project a BIAnalyticsOrchestrator result into crm.agent.ui.v1 blocks."""

        if orchestration.kind == "clarification":
            return self.compose_bi_clarification(orchestration)
        result = orchestration.analytics_result
        if result is None:
            raise ValueError("BI analytics orchestration result requires analytics_result")

        blocks: list[AgentUIBlock] = []
        chips = list(orchestration.analysis_context.items) if orchestration.analysis_context is not None else None
        if orchestration.analysis_context is not None:
            blocks.append(orchestration.analysis_context.to_block())

        provenance = self._ui_provenance(result)
        spec = result.executed_query
        has_data = result.status != "EMPTY" and any(series.buckets for series in result.series)

        primary_block: AgentUIBlock
        if not has_data:
            empty_text = "当前筛选条件与权限范围内暂无符合条件的数据。"
            if result.provenance.scope_clipped and result.provenance.scope_clip_reason:
                empty_text = f"{empty_text}（{result.provenance.scope_clip_reason}）"
            primary_block = NoticeBlock(
                id="b_notice_1",
                type="notice",
                tone="info",
                title="暂无符合条件的数据",
                text=empty_text,
            )
        elif spec.time_grain is None and not spec.group_by:
            primary_block = self._bi_metric_group_block(result, provenance)
        elif spec.time_grain is not None:
            primary_block = self._bi_line_chart_or_table(result, provenance)
        elif self._is_entity_grouped(result):
            primary_block = self._bi_entity_table_block(result, provenance, block_id="b_table_1")
        else:
            primary_block = self._bi_category_chart_or_table(result, provenance, orchestration)

        blocks.append(primary_block)

        # S3 attribution: optional entity breakdown table + qualitative-only TextBlock.
        if (
            orchestration.attribution_entities is not None
            and orchestration.attribution_entities.status != "EMPTY"
            and any(s.buckets for s in orchestration.attribution_entities.series)
            and not isinstance(primary_block, TableBlock)
        ):
            attr_provenance = self._ui_provenance(orchestration.attribution_entities)
            blocks.append(
                self._bi_entity_table_block(
                    orchestration.attribution_entities,
                    attr_provenance,
                    block_id="b_table_attr_1",
                )
            )

        if orchestration.attribution_text:
            safe_text, text_format = normalize_agent_markdown_for_ui(orchestration.attribution_text)
            blocks.append(
                TextBlock(
                    id="b_text_1",
                    type="text",
                    format=text_format,
                    text=safe_text,
                )
            )

        if result.provenance.scope_clipped and result.provenance.scope_clip_reason and has_data:
            blocks.append(
                NoticeBlock(
                    id="b_notice_scope_1",
                    type="notice",
                    tone="info",
                    title="数据范围说明",
                    text=result.provenance.scope_clip_reason,
                )
            )

        content = self._bi_plain_summary(result, orchestration.attribution_text)
        return AgentUIComposition(
            content=content,
            body=AgentUIMessageBody(
                state="final",
                blocks=blocks,
                suggested_actions=list(orchestration.suggested_actions),
                metadata=AgentUIMetadata(
                    route="QUERY",
                    accessibility_label=content,
                    analysis_context_chips=chips,
                ),
            ),
        )

    def compose_bi_clarification(self, orchestration: BIOrchestrationResult) -> AgentUIComposition:
        """Project an S5 BI ambiguity clarification into crm.agent.ui.v1 blocks."""

        interaction = orchestration.interaction_block
        if interaction is None:
            raise ValueError("BI clarification orchestration result requires interaction_block")
        blocks: list[AgentUIBlock] = []
        chips = list(orchestration.analysis_context.items) if orchestration.analysis_context is not None else None
        if orchestration.analysis_context is not None:
            blocks.append(orchestration.analysis_context.to_block())
        blocks.append(interaction)
        content = project_agent_markdown_to_plain_text(interaction.prompt)
        return AgentUIComposition(
            content=content,
            body=AgentUIMessageBody(
                state="final",
                blocks=blocks,
                suggested_actions=[],
                metadata=AgentUIMetadata(
                    route="CLARIFY",
                    accessibility_label=content,
                    analysis_context_chips=chips,
                ),
            ),
        )

    @staticmethod
    def _ui_provenance(result: CRMAnalyticsResult) -> UIProvenanceMetadata:
        prov = result.provenance
        if prov.time_window is not None:
            tw = UIAnalyticsTimeWindow(
                start=prov.time_window.start.isoformat(),
                end=prov.time_window.end.isoformat(),
                grain=prov.time_window.grain,
                label=prov.time_window.label,
            )
        else:
            today = date.today().isoformat()
            tw = UIAnalyticsTimeWindow(start=today, end=today, grain="day", label="全部时间")
        return UIProvenanceMetadata(
            metric_definition=prov.metric_definition,
            time_window=tw,
            scope_label=prov.scope_label,
            scope_clipped=prov.scope_clipped,
            scope_clip_reason=prov.scope_clip_reason,
            verify_route=UIVerifyRoute(
                name=prov.verify_route.name,
                query=dict(prov.verify_route.query),
            ),
        )

    @staticmethod
    def _bucket_to_ui_value(bucket: AggregateBucket, value_format: Literal["money", "number", "ratio"]) -> AgentUIValue:
        numeric = float(bucket.value) if bucket.value is not None else None
        if value_format == "money":
            return AgentUIValue(kind="money", value=numeric, display=bucket.display, currency="CNY")
        return AgentUIValue(kind="number", value=numeric, display=bucket.display)

    @staticmethod
    def _delta_to_ui_value(delta: ComparisonDelta) -> AgentUIValue:
        text = delta.ratio_display or delta.absolute_display
        return AgentUIValue(kind="text", value=text, display=text)

    def _bi_metric_group_block(
        self,
        result: CRMAnalyticsResult,
        provenance: UIProvenanceMetadata,
    ) -> MetricGroupBlock:
        deltas_by_metric = {delta.metric_key: delta for delta in result.comparisons}
        metrics: list[AgentUIMetric] = []
        for series in result.series:
            if series.role != "primary" or not series.buckets:
                continue
            bucket = series.buckets[0]
            delta = deltas_by_metric.get(series.metric_key)
            metrics.append(
                AgentUIMetric(
                    key=series.key,
                    label=series.label,
                    value=self._bucket_to_ui_value(bucket, series.value_format),
                    change=self._delta_to_ui_value(delta) if delta is not None else None,
                )
            )
            if len(metrics) == 12:
                break
        return MetricGroupBlock(
            id="b_metric_group_1",
            type="metric_group",
            metrics=metrics,
            provenance=provenance,
        )

    @staticmethod
    def _normalize_point_date(raw_key: str) -> str | None:
        key = raw_key.strip()
        if len(key) == 10 and key[4] == "-" and key[7] == "-":
            try:
                date.fromisoformat(key)
                return key
            except ValueError:
                return None
        if len(key) == 7 and key[4] == "-":
            candidate = f"{key}-01"
            try:
                date.fromisoformat(candidate)
                return candidate
            except ValueError:
                return None
        if len(key) == 7 and key[4:6] == "-Q" and key[6] in {"1", "2", "3", "4"}:
            month = (int(key[6]) - 1) * 3 + 1
            candidate = f"{key[:4]}-{month:02d}-01"
            try:
                date.fromisoformat(candidate)
                return candidate
            except ValueError:
                return None
        if len(key) == 4 and key.isdigit():
            return f"{key}-01-01"
        return None

    def _select_chart_series(self, result: CRMAnalyticsResult) -> list[AggregateSeries]:
        """ChartBlock requires exactly one primary series at index 0 plus optional comparison series."""
        primary = next((s for s in result.series if s.role == "primary"), None)
        if primary is None:
            return []
        selected = [primary]
        for series in result.series:
            if series.role == "comparison" and len(selected) < 5:
                selected.append(series)
        return selected

    def _bi_line_chart_or_table(
        self,
        result: CRMAnalyticsResult,
        provenance: UIProvenanceMetadata,
    ) -> ChartBlock | TableBlock:
        selected = self._select_chart_series(result)
        if not selected or not selected[0].buckets:
            return self._bi_entity_table_block(result, provenance, block_id="b_table_1")
        indexed_points: list[tuple[str, int, str]] = []
        seen_dates: set[str] = set()
        for idx, bucket in enumerate(selected[0].buckets):
            iso = self._normalize_point_date(bucket.key)
            if iso is None or iso in seen_dates:
                return self._bi_entity_table_block(result, provenance, block_id="b_table_1")
            seen_dates.add(iso)
            indexed_points.append((iso, idx, bucket.label[:50]))
        indexed_points.sort(key=lambda item: item[0])
        indexed_points = indexed_points[:100]
        order = [idx for _, idx, _ in indexed_points]
        points = [ChartPoint(key=iso, label=label) for iso, _, label in indexed_points]
        chart_series = [
            ChartSeries(
                key=s.key,
                label=s.label,
                role=s.role,
                comparison_kind=s.comparison_kind,
                values=[self._bucket_to_ui_value(s.buckets[idx], s.value_format) for idx in order],
            )
            for s in selected
        ]
        unit = "CNY" if selected[0].value_format == "money" else None
        return ChartBlock(
            id="b_chart_1",
            type="chart",
            chart_type="line",
            title=selected[0].label,
            unit=unit,
            series=chart_series,
            points=points,
            provenance=provenance,
        )

    @staticmethod
    def _is_entity_grouped(result: CRMAnalyticsResult) -> bool:
        if result.series and any(b.entity_ref is not None for b in result.series[0].buckets):
            return True
        theme = DEFAULT_SEMANTIC_REGISTRY.get(result.resource)
        if theme is not None and result.executed_query.group_by:
            dim = theme.dimension(result.executed_query.group_by[0])
            if dim is not None and dim.kind == "entity":
                return True
        return False

    def _bi_entity_table_block(
        self,
        result: CRMAnalyticsResult,
        provenance: UIProvenanceMetadata,
        *,
        block_id: str,
    ) -> TableBlock:
        theme = DEFAULT_SEMANTIC_REGISTRY.get(result.resource)
        dim_label = "分组"
        if theme is not None and result.executed_query.group_by:
            dim = theme.dimension(result.executed_query.group_by[0])
            if dim is not None:
                dim_label = dim.label
        columns: list[TableColumn] = [TableColumn(key="dim", label=dim_label, align="left")]
        for series in result.series[:19]:
            columns.append(TableColumn(key=series.key, label=series.label, align="right"))
        rows: list[TableRow] = []
        primary_buckets = result.series[0].buckets if result.series else []
        for idx, bucket in enumerate(primary_buckets[:100]):
            cells: list[TableCell] = [
                TableCell(
                    column_key="dim",
                    value=AgentUIValue(kind="text", value=bucket.label, display=bucket.label),
                    entity_ref=bucket.entity_ref,
                )
            ]
            for series in result.series[:19]:
                s_bucket = series.buckets[idx]
                cells.append(
                    TableCell(
                        column_key=series.key,
                        value=self._bucket_to_ui_value(s_bucket, series.value_format),
                    )
                )
            rows.append(TableRow(id=f"row_{idx + 1}", cells=cells))
        caption = result.series[0].label if result.series else None
        return TableBlock(
            id=block_id,
            type="table",
            columns=columns,
            rows=rows,
            caption=caption,
            provenance=provenance,
        )

    def _bi_category_chart_or_table(
        self,
        result: CRMAnalyticsResult,
        provenance: UIProvenanceMetadata,
        orchestration: BIOrchestrationResult,
    ) -> ChartBlock | TableBlock:
        selected = self._select_chart_series(result)
        if not selected or not selected[0].buckets:
            return self._bi_entity_table_block(result, provenance, block_id="b_table_1")
        buckets = selected[0].buckets
        hint = result.executed_query.chart_hint
        chart_type: Literal["bar", "donut", "funnel"] = "bar"
        if hint == "donut" and len(selected) == 1 and len(buckets) <= 6:
            chart_type = "donut"
        elif hint == "funnel" and len(selected) == 1 and len(buckets) <= 8:
            chart_type = "funnel"
        if len(buckets) > 50:
            return self._bi_entity_table_block(result, provenance, block_id="b_table_1")
        template = orchestration.drilldown_template
        categories = [
            ChartCategory(
                key=bucket.key,
                label=bucket.label,
                drilldown_action_id=(
                    orchestration.drilldown_action_ids.get(bucket.key) if template is not None else None
                ),
            )
            for bucket in buckets
        ]
        chart_series = [
            ChartSeries(
                key=s.key,
                label=s.label,
                role=s.role,
                comparison_kind=s.comparison_kind,
                values=[self._bucket_to_ui_value(b, s.value_format) for b in s.buckets],
            )
            for s in selected
        ]
        unit = "CNY" if selected[0].value_format == "money" else None
        return ChartBlock(
            id="b_chart_1",
            type="chart",
            chart_type=chart_type,
            title=selected[0].label,
            unit=unit,
            series=chart_series,
            categories=categories,
            drilldown_action_template=template,
            provenance=provenance,
        )

    @staticmethod
    def _bi_plain_summary(result: CRMAnalyticsResult, attribution_text: str | None) -> str:
        if attribution_text:
            return project_agent_markdown_to_plain_text(attribution_text)
        if result.status == "EMPTY" or not result.series or not result.series[0].buckets:
            return "当前筛选条件与权限范围内暂无符合条件的数据。"
        primary = result.series[0]
        if len(primary.buckets) == 1 and primary.buckets[0].display:
            return f"{primary.label}：{primary.buckets[0].display}"
        return f"{primary.label}（共 {len(primary.buckets)} 项）"

    def _query_list_composition(self, text: str, block: EntityListBlock) -> AgentUIComposition:
        if block.entity_type == "customer":
            text = f"共找到 {block.total} 家公司。"
        return self._composition(
            text=text,
            route="QUERY",
            blocks=(block,),
            result_set_id=block.result_set_id,
        )

    @staticmethod
    def _error_composition(
        *,
        text: str,
        route: AgentUIRoute | None,
        block: ErrorBlock,
        blocks: tuple[AgentUIBlock, ...] = (),
    ) -> AgentUIComposition:
        if block.code in {"REQUEST_PROTOCOL_ERROR", "AUTHENTICATION_ERROR"}:
            text = block.message
        projected_content = project_agent_markdown_to_plain_text(text)
        return AgentUIComposition(
            content=projected_content,
            body=AgentUIMessageBody(
                state="final",
                blocks=[*blocks, block],
                suggested_actions=[],
                metadata=AgentUIMetadata(
                    route=route,
                    accessibility_label=projected_content,
                ),
            ),
        )

    @staticmethod
    def _composition(
        *,
        text: str,
        route: AgentUIRoute | None,
        leading_blocks: tuple[AgentUIBlock, ...] = (),
        blocks: tuple[AgentUIBlock, ...] = (),
        result_set_id: str | None = None,
        include_text_block: bool = True,
    ) -> AgentUIComposition:
        projected_content = project_agent_markdown_to_plain_text(text)
        safe_text, text_format = normalize_agent_markdown_for_ui(text)
        text_blocks: tuple[AgentUIBlock, ...] = ()
        if include_text_block:
            text_blocks = (
                TextBlock(
                    id="b_text_1",
                    type="text",
                    format=text_format,
                    text=safe_text,
                ),
            )
        return AgentUIComposition(
            content=projected_content,
            body=AgentUIMessageBody(
                state="final",
                blocks=[*leading_blocks, *text_blocks, *blocks],
                suggested_actions=[],
                metadata=AgentUIMetadata(
                    route=route,
                    result_set_id=result_set_id,
                    accessibility_label=projected_content,
                ),
            ),
        )

    def _query_block(
        self,
        query_results: list[CRMQueryResult],
    ) -> EntityListBlock | None:
        result = next((item for item in query_results if item.rows or item.status == "EMPTY"), None)
        if result is None:
            return None

        if not result.entity_refs:
            return None
        if len(result.entity_refs) != len(result.rows):
            raise ValueError("Query entity list rows require authoritative entity references")

        items = [EntityListItem(entity_ref=ref) for ref in result.entity_refs]
        return EntityListBlock(
            id="b_entity_list_1",
            type="entity_list",
            entity_type=result.resource,
            items=items,
            total=result.total if result.total is not None else len(items),
            result_set_id=result.result_set_id,
        )

    @staticmethod
    def _authoritative_entity_block(
        refs: list[EntityRef],
    ) -> EntityListBlock | None:
        if not refs:
            return None
        resources = {ref.resource for ref in refs}
        if len(resources) != 1:
            return None
        unique_refs = []
        seen: set[tuple[str, str]] = set()
        for ref in refs:
            key = (ref.resource, ref.public_id)
            if key not in seen:
                seen.add(key)
                unique_refs.append(ref)
        result_set_id = unique_refs[0].result_set_id
        if any(ref.result_set_id != result_set_id for ref in unique_refs):
            result_set_id = None
            unique_refs = [
                ref.model_copy(update={"result_set_id": None}) for ref in unique_refs
            ]
        return EntityListBlock(
            id="b_entity_list_1",
            type="entity_list",
            entity_type=unique_refs[0].resource,
            items=[EntityListItem(entity_ref=ref) for ref in unique_refs],
            total=len(unique_refs),
            result_set_id=result_set_id,
        )

    @classmethod
    def _customer_context_block(
        cls,
        context_results: list[CustomerContextResult],
    ) -> EntityListBlock | None:
        """Expose customer-context targets as clickable entity references."""

        return cls._authoritative_entity_block(
            [result.customer_ref for result in context_results]
        )

    @staticmethod
    def _error_block(
        *,
        code: str,
        title: str,
        message: str,
        retryable: bool,
    ) -> ErrorBlock:
        normalized_code = _UI_ERROR_CODE_BY_INTERNAL_CODE.get(code, code)
        normalized = cast(
            "AgentErrorCode",
            normalized_code if normalized_code in _ALLOWED_ERROR_CODES else "INTERNAL_ERROR",
        )
        if normalized in {"REQUEST_PROTOCOL_ERROR", "AUTHENTICATION_ERROR"}:
            presentation = root_failure_presentation(root_failure_code(normalized))
            title = presentation.title
            message = presentation.message
            retryable = False
        return ErrorBlock(
            id="b_error_1",
            type="error",
            code=normalized,
            title=title,
            message=message,
            retryable=retryable,
        )
