"""Typed list summary request and response schemas shared across all 9 list resources."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.list_query.types import FilterCondition

SummaryColumnKind = Literal["currency", "number", "percent", "date", "text", "enum"]
MAX_SUMMARY_FILTERS = 50
MAX_SUMMARY_FILTER_LIST_LEN = 200
MAX_SUMMARY_FILTER_STR_LEN = 500


class ColumnSummaryStats(BaseModel):
    kind: SummaryColumnKind
    sum: float | None = None
    avg: float | None = None
    max: float | None = None
    min: float | None = None
    empty_count: int = 0
    filled_count: int = 0


class ListSummaryResponse(BaseModel):
    total: int
    columns: dict[str, ColumnSummaryStats] = Field(default_factory=dict)
    hidden_columns: list[str] = Field(default_factory=list)


class BaseListSummaryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    search: str | None = Field(default=None, max_length=200)
    filters: list[FilterCondition] = Field(default_factory=list, max_length=MAX_SUMMARY_FILTERS)

    @field_validator("filters")
    @classmethod
    def _validate_filter_values(cls, filters: list[FilterCondition]) -> list[FilterCondition]:
        for condition in filters:
            val = condition.value
            if isinstance(val, list):
                if len(val) > MAX_SUMMARY_FILTER_LIST_LEN:
                    raise ValueError(
                        f"筛选条件 {condition.field} 的值列表长度不能超过 {MAX_SUMMARY_FILTER_LIST_LEN}"
                    )
                for element in val:
                    if isinstance(element, str) and len(element) > MAX_SUMMARY_FILTER_STR_LEN:
                        raise ValueError(
                            f"筛选条件 {condition.field} 的单个文本值长度不能超过 {MAX_SUMMARY_FILTER_STR_LEN}"
                        )
            elif isinstance(val, str) and len(val) > MAX_SUMMARY_FILTER_STR_LEN:
                raise ValueError(
                    f"筛选条件 {condition.field} 的文本值长度不能超过 {MAX_SUMMARY_FILTER_STR_LEN}"
                )
        return filters


class OpportunityListSummaryRequest(BaseListSummaryRequest):
    tab: Literal["all", "active", "won", "lost"] = "all"


class BusinessJourneyListSummaryRequest(BaseListSummaryRequest):
    tab: Literal["all", "active", "completed", "lost", "approval_rejected"] = "all"


class CustomerListSummaryRequest(BaseListSummaryRequest):
    tab: Literal["all", "collaborated", "public"] = "all"


class ContractListSummaryRequest(BaseListSummaryRequest):
    tab: Literal["all", "DRAFT", "PENDING_REVIEW", "SIGNED"] = "all"


class PaymentPlanListSummaryRequest(BaseListSummaryRequest):
    tab: Literal["all", "pending", "partial", "completed"] = "all"


class PaymentRecordListSummaryRequest(BaseListSummaryRequest):
    tab: Literal["all", "pending_submit", "pending_approval", "rejected", "confirmed"] = "all"


class InvoiceListSummaryRequest(BaseListSummaryRequest):
    tab: Literal["all", "pending", "approved", "invoiced"] = "all"


class LeadListSummaryRequest(BaseListSummaryRequest):
    tab: Literal["all", "public"] = "all"


class FollowUpTaskListSummaryRequest(BaseListSummaryRequest):
    tab: Literal["all", "open", "needs_confirm", "assigned_by_me", "completed", "cancelled"] = "open"
    task_kind: Literal["all", "follow_up", "collaboration"] = "all"
    business_type: str | None = Field(default=None, max_length=32)
    customer_id: str | None = Field(default=None, max_length=64)
    due_window: str | None = Field(default=None, max_length=32)
