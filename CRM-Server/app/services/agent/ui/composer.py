"""Project typed CRM Query results into the CRM Agent UI protocol."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, cast

from pydantic import Field

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.services.agent.bi.orchestrator import BIOrchestrationResult
    from app.services.agent.orchestrator.contracts import AgentExecutionError
    from app.services.agent.query.agent import CRMQueryAgentResult
    from app.services.agent.query.registry import CustomerContextResult
    from app.services.agent.query.schemas import (
        AggregateSeries,
        CRMAnalyticsResult,
        CRMQueryResult,
        EntityRef,
    )

from app.services.agent.bi.attribution_evidence import (
    DELTA_COLUMN_LABEL,
    LATEST_ACTIVITY_COLUMN,
    LATEST_ACTIVITY_LABEL,
    trend_row_label,
)
from app.services.agent.ui._bi_evidence import (
    EvidenceShape,
    answer_notices,
    bi_block_id,
    bi_plain_content,
    bucket_to_ui_value,
    comparison_sources,
    delta_label,
    delta_to_ui_value,
    dimension_label,
    drilldown_action_id,
    empty_notice,
    evidence_delta_column,
    evidence_shape,
    has_numeric_prior,
    is_entity_grouped,
    normalize_point_date,
    overdue_evidence,
    rank_result,
    same_bucket,
    scalar_deltas,
    scope_notice,
    ui_provenance,
    unique_series,
    warning_notices,
)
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
    RetryAction,
    TableBlock,
    TableCell,
    TableColumn,
    TableRow,
    TextBlock,
    UIProvenanceMetadata,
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

    def compose_bi_clarification_failure(self, *, label: str, entry_id: str) -> AgentUIComposition:
        """A selected option whose query did not finish: the choice stands, only the query can be retried."""

        notice = NoticeBlock(
            id="b_notice_bi_retry_1", type="notice", tone="warning", title="查询没完成 · 可以重试",
            text=f"「{label}」这次没有查到结果。重试只重跑这项查询，不会再让你选口径。",  # noqa: RUF001
        )
        content = bi_plain_content([notice.model_dump(mode="json")])
        return AgentUIComposition(
            content=content,
            body=AgentUIMessageBody(
                state="final",
                blocks=[notice],
                suggested_actions=[RetryAction(type="retry", action_id=f"retry:{entry_id}", label="重试")],
                metadata=AgentUIMetadata(route="QUERY", accessibility_label=content),
            ),
        )

    def compose_bi_result(self, orchestration: BIOrchestrationResult) -> AgentUIComposition:
        """Deterministically project a BIAnalyticsOrchestrator result into crm.agent.ui.v1 blocks."""

        if orchestration.kind == "clarification" and orchestration.interaction_block is not None:
            return self.compose_bi_clarification(orchestration)

        blocks: list[AgentUIBlock] = []
        chips = list(orchestration.analysis_context.items) if orchestration.analysis_context is not None else None
        if orchestration.analysis_context is not None:
            blocks.append(orchestration.analysis_context.to_block())

        result = orchestration.analytics_result
        if result is not None:
            if result.status == "EMPTY":
                blocks.append(empty_notice(
                    result, bi_block_id("b_notice_1", "main"), overdue_evidence=overdue_evidence(orchestration, result),
                ))
            primary_block = self._bi_display_block(result, orchestration=orchestration)
            if primary_block is not None:
                blocks.append(primary_block)

        supplemental = orchestration.supplemental_result
        if supplemental is not None:
            if supplemental.status == "EMPTY":
                blocks.append(empty_notice(
                    supplemental, bi_block_id("b_notice_1", "supplement"),
                    overdue_evidence=overdue_evidence(orchestration, supplemental),
                ))
            block = self._bi_display_block(supplemental, orchestration=orchestration, supplemental=True)
            if block is not None:
                blocks.append(block)

        # S3 attribution: optional entity breakdown table + qualitative-only TextBlock.
        rank = rank_result(orchestration)
        if rank is not None and any(s.role == "primary" and s.buckets for s in rank.series):
            blocks.append(
                self._bi_entity_table_block(
                    rank,
                    ui_provenance(rank),
                    block_id=bi_block_id("b_table_1", "rank"),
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

        for source, slot in ((result, "main"), (supplemental, "supplement")):
            if (source is not None and (notice := scope_notice(source, slot)) is not None
                    and not any(notice.text in text for text in orchestration.limitations)):
                blocks.append(notice)

        # Requested items the server did not answer stay separate from the answered result.
        blocks.extend(answer_notices(orchestration))
        blocks.extend(warning_notices(orchestration.limitations))
        content = bi_plain_content([block.model_dump(mode="json") for block in blocks])
        return AgentUIComposition(
            content=content,
            body=AgentUIMessageBody(
                state="final",
                blocks=blocks,
                suggested_actions=list(orchestration.suggested_actions),
                metadata=AgentUIMetadata(
                    route="QUERY",
                    accessibility_label=content[:10000],
                    analysis_context_chips=chips,
                ),
            ),
        )

    def _bi_display_block(
        self,
        result: CRMAnalyticsResult,
        *,
        orchestration: BIOrchestrationResult | None = None,
        supplemental: bool = False,
    ) -> AgentUIBlock | None:
        if result.status == "EMPTY" and not has_numeric_prior(result):
            return None
        if not any(s.role == "primary" and s.buckets for s in result.series):
            return None  # SUCCESS without evidence is not EMPTY; the wire audit discloses the gap.
        shape = evidence_shape(result, orchestration) if orchestration is not None else None
        provenance = ui_provenance(result, as_of=shape is not None and shape.kind == "overdue")
        spec = result.executed_query
        primary_count = sum(s.role == "primary" and bool(s.buckets) for s in result.series)
        scalar = spec.time_grain is None and not spec.group_by
        if shape is not None:
            # The evidence pack tabulates: every number stays in a row the audit can rebuild.
            block = self._bi_entity_table_block(
                result, provenance, block_id="b_table_1", shape=shape,
                row_notes=orchestration.row_notes if orchestration is not None else None,
            )
        elif (scalar and spec.compare_period is not None) or (not scalar and primary_count > 1):
            block = self._bi_entity_table_block(result, provenance, block_id="b_table_1")
        elif scalar:
            block = self._bi_metric_group_block(result, provenance)
        elif spec.time_grain is not None:
            block = self._bi_line_chart_or_table(result, provenance)
        elif is_entity_grouped(result):
            block = self._bi_entity_table_block(result, provenance, block_id="b_table_1")
        else:
            block = self._bi_category_chart_or_table(result, provenance, orchestration)
        return block.model_copy(update={"id": bi_block_id(block.id, "supplement")}) if supplemental else block

    def compose_bi_clarification(self, orchestration: BIOrchestrationResult) -> AgentUIComposition:
        """Project an S5 BI ambiguity clarification into crm.agent.ui.v1 blocks."""

        interaction = orchestration.interaction_block
        if interaction is None:
            return self.compose_bi_result(orchestration)
        # The card executes each option's own spec, so prior-round conditions are not shown.
        blocks: list[AgentUIBlock] = [interaction]
        blocks.extend(answer_notices(orchestration))
        blocks.extend(warning_notices(orchestration.limitations))
        content = bi_plain_content([block.model_dump(mode="json") for block in blocks])
        return AgentUIComposition(
            content=content,
            body=AgentUIMessageBody(
                state="final",
                blocks=blocks,
                suggested_actions=[],
                metadata=AgentUIMetadata(
                    route="CLARIFY",
                    accessibility_label=content[:10000],
                    analysis_context_chips=None,
                ),
            ),
        )

    def _bi_metric_group_block(
        self,
        result: CRMAnalyticsResult,
        provenance: UIProvenanceMetadata,
    ) -> MetricGroupBlock:
        metrics: list[AgentUIMetric] = []
        for series in result.series:
            if series.role != "primary" or not series.buckets:
                continue
            bucket = series.buckets[0]
            metrics.append(
                AgentUIMetric(
                    key=series.key,
                    label=series.label,
                    value=bucket_to_ui_value(bucket, series.value_format),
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
    def _select_chart_series(result: CRMAnalyticsResult) -> list[AggregateSeries]:
        """ChartBlock requires exactly one primary series at index 0 plus that metric's comparison series."""

        sources = unique_series(result)
        primary = next((s for s in sources.values() if s.role == "primary" and s.buckets), None)
        if primary is None:
            return []
        prior = comparison_sources(result, sources).get(primary.key)
        selected = [primary]
        if prior is not None and len(prior.buckets) == len(primary.buckets) and all(
            same_bucket(current, previous)
            for current, previous in zip(primary.buckets, prior.buckets, strict=True)
        ):
            selected.append(prior)
        # The chart renderer plots null at zero; use the table to preserve unknown values.
        return [] if any(bucket.value is None for series in selected for bucket in series.buckets) else selected

    def _bi_line_chart_or_table(
        self,
        result: CRMAnalyticsResult,
        provenance: UIProvenanceMetadata,
    ) -> ChartBlock | TableBlock:
        selected = self._select_chart_series(result)
        if not selected or (result.status == "EMPTY" and len(selected) == 1):
            return self._bi_entity_table_block(result, provenance, block_id="b_table_1")
        indexed_points: list[tuple[str, int, str]] = []
        seen_dates: set[str] = set()
        for idx, bucket in enumerate(selected[0].buckets):
            iso = normalize_point_date(bucket.key)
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
                values=[bucket_to_ui_value(s.buckets[idx], s.value_format) for idx in order],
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

    def _bi_entity_table_block(
        self,
        result: CRMAnalyticsResult,
        provenance: UIProvenanceMetadata,
        *,
        block_id: str,
        shape: EvidenceShape | None = None,
        row_notes: Mapping[str, str] | None = None,
    ) -> TableBlock:
        sources = unique_series(result)
        pairs = comparison_sources(result, sources)
        prior_owners = {prior.key: sources[key] for key, prior in pairs.items()}
        series_columns = [
            s for s in sources.values() if s.key != "dim" and (s.role == "primary" or s.key in prior_owners)
        ]
        deltas = scalar_deltas(result, sources, pairs)
        primary = next((s for s in result.series if s.role == "primary" and s.buckets), None)
        trend = shape is not None and shape.kind == "trend"
        trend_delta = evidence_delta_column(result) if trend else None
        heading_label = shape.dim_label if shape is not None else dimension_label(result)
        columns: list[TableColumn] = [TableColumn(key="dim", label=heading_label, align="left")]
        for series in series_columns:
            label = shape.labels.get(series.key, series.label) if shape is not None else series.label
            columns.append(TableColumn(key=series.key, label=label, align="right"))
        for key, (metric, _) in deltas.items():
            columns.append(TableColumn(key=key, label=delta_label(sources[metric]), align="right"))
        if trend_delta is not None:
            columns.append(TableColumn(key=trend_delta[0], label=DELTA_COLUMN_LABEL, align="right"))
        if shape is not None and shape.kind == "overdue":
            columns.append(TableColumn(key=LATEST_ACTIVITY_COLUMN, label=LATEST_ACTIVITY_LABEL))
        rows: list[TableRow] = []
        primary_buckets = primary.buckets if primary is not None else []
        for idx, bucket in enumerate(primary_buckets[:100]):
            heading = trend_row_label(result, idx) if trend else bucket.label
            cells: list[TableCell] = [
                TableCell(
                    column_key="dim",
                    value=AgentUIValue(kind="text", value=heading, display=heading),
                    entity_ref=bucket.entity_ref,
                )
            ]
            for series in series_columns:
                if idx >= len(series.buckets):
                    continue
                s_bucket = series.buckets[idx]
                if not same_bucket(s_bucket, bucket):
                    continue
                owner = prior_owners.get(series.key)
                if owner is not None and (idx >= len(owner.buckets) or not same_bucket(owner.buckets[idx], bucket)):
                    continue
                cells.append(
                    TableCell(
                        column_key=series.key,
                        value=bucket_to_ui_value(s_bucket, series.value_format),
                    )
                )
            for key, (metric, delta) in deltas.items():
                if idx == 0 and same_bucket(sources[metric].buckets[0], bucket):
                    cells.append(TableCell(column_key=key, value=delta_to_ui_value(delta)))
            if trend_delta is not None and idx < len(trend_delta[1]):
                change = trend_delta[1][idx]
                if change is not None:
                    cells.append(TableCell(column_key=trend_delta[0], value=change))
            note = (
                row_notes.get(bucket.entity_ref.public_id)
                if shape is not None and shape.kind == "overdue" and bucket.entity_ref is not None and row_notes
                else None
            )
            if note is not None:
                cells.append(
                    TableCell(
                        column_key=LATEST_ACTIVITY_COLUMN, value=AgentUIValue(kind="text", value=note, display=note),
                    )
                )
            rows.append(TableRow(id=f"row_{idx + 1}", cells=cells))
        caption = shape.caption if shape is not None else (primary.label if primary is not None else None)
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
        orchestration: BIOrchestrationResult | None,
    ) -> ChartBlock | TableBlock:
        selected = self._select_chart_series(result)
        if not selected or (result.status == "EMPTY" and len(selected) == 1):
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
        template = orchestration.drilldown_template if orchestration is not None else None
        categories = [
            ChartCategory(
                key=bucket.key,
                label=bucket.label,
                drilldown_action_id=(
                    drilldown_action_id(orchestration, result, template, bucket.key)
                    if orchestration is not None and template is not None else None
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
                values=[bucket_to_ui_value(b, s.value_format) for b in s.buckets],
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
            drilldown_action_template=template if any(item.drilldown_action_id for item in categories) else None,
            provenance=provenance,
        )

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
