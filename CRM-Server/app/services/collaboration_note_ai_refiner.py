# ruff: noqa: RUF001 -- Chinese prompt templates and output labels.
"""AI refiner that synthesizes the single 5-section customer long-term note with hard financial redaction (CRM-329)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.services.assistant.model_transport import (
    AssistantModelTransport,
    OutputMode,
    team_disable_thinking,
    team_model_credentials,
    team_output_mode,
)
from app.services.collaboration_note_ai_context import (
    CustomerLongTermNoteContext,
    redact_financial_amounts,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
_SYSTEM_PROMPT = """你是 CRMWolf 的 B2B 客户协作知识提炼专家。
你的任务是综合客户的全部客观上下文，将整份「客户长期笔记」进行全局精准提炼与全篇重整，
帮助销售、售前、交付、法务和管理者 30 秒掌握客户全貌。

必须严格遵守以下规则：
1. **全局重整，拒绝流水账**：重新组织并提炼整篇笔记，不要在旧笔记末尾机械追加流水账；
   过时且已被后续客观事实取代的旧进展要合并更新。
2. **默认 5 大结构化板块**（使用 `###` 标题与 `- ` 列表项；若某板块完全没有客观事实依据，
   直接省略该板块，绝不编造或写“暂无信息”）：
   - `### 一、客户核心判断与业务诉求`
   - `### 二、关键联系人与决策链`
   - `### 三、业务旅程当前进展与卡点（按旅程收拢）`（当客户有多条业务旅程时，按旅程分条收拢进展、阶段与卡点）
   - `### 四、跨交易采购习惯与合作雷区`
   - `### 五、待关注风险与近期变化`
3. **财务敏感数据零泄露红线**：
   - 该笔记对有该客户查看权限的所有团队成员开放。
   - 在签约、交付、回款、开票等履约环节，**只写业务状态**（如已签约、部署验收中、回款中、回款完成、已开票），
     **严禁输出任何合同金额、报价金额、单价、回款金额、欠款数字、开票金额或具体预算金额**。
   - 允许保留正常非金额业务指标：公司人数规模（如 500-1000 人）、授权人数、压测/交付周期（如 30 天）、
     资质要求（如等保三级）、SLA 违约金封顶比例（如 10%）、分期节奏比例（如 4-4-2 分期）。
4. **尊重并吸收人工微调**：
   - 如果输入中包含「当前客户长期笔记」或「最近人工补充记录」，务必优先吸收并保留其中合理的人工补充要点
     （如内部合作雷区、领导提醒、沟通禁忌、未写在跟进里的经验判断），除非已被最新客观事实明确推翻。
   - 如果输入中包含「历史大单协作笔记」，提炼其中仍有效的决策链、旅程卡点与合作雷区融入唯一长期笔记，不要简单堆砌粘贴。
5. **纯中文、客观克制、信息高密度**：
   - 全篇使用中文，不使用表情符号（emoji），不编造任何未出现在输入中的联系人、承诺、阶段或时间。
   - `title` 简洁明了（推荐格式：`{客户简称或全称} · 客户全貌与协作纪要`）。
   - `change_summary` 用一句话（不超过 60 字）概括本次提炼的主要变化或人工补充吸收情况
     （例如：`已吸收 v7 人工补充并结合最新电话跟进重整`）。
"""

class RefinedCustomerNotePayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=200, description="客户长期笔记标题")
    content: str = Field(..., min_length=1, max_length=60_000, description="5 大板块标准轻量 Markdown 正文")
    change_summary: str = Field("", max_length=255, description="本次提炼的变化与人工补充吸收摘要")


@dataclass(frozen=True)
class TeamAIRuntimeConfig:
    api_host: str
    api_key: str
    model: str
    output_mode: OutputMode
    disable_thinking: bool


@dataclass(frozen=True)
class RefinedCustomerNoteResult:
    title: str
    content: str
    change_summary: str
    redacted_output_count: int


class CollaborationNoteAIRefiner:
    """Calls team-configured LLM via AssistantModelTransport and enforces output-side financial redaction."""

    def __init__(self, *, transport: AssistantModelTransport | None = None) -> None:
        self._transport = transport or AssistantModelTransport()

    @staticmethod
    def load_team_runtime(db: Session, team_id: int) -> TeamAIRuntimeConfig:
        api_host, api_key, model = team_model_credentials(db, team_id)
        return TeamAIRuntimeConfig(
            api_host=api_host,
            api_key=api_key,
            model=model,
            output_mode=team_output_mode(db, team_id),
            disable_thinking=team_disable_thinking(db, team_id),
        )

    async def refine(
        self,
        *,
        context: CustomerLongTermNoteContext,
        runtime: TeamAIRuntimeConfig,
        trigger_reason: str | None = None,
    ) -> RefinedCustomerNoteResult:
        timeout_seconds = float(get_settings().COLLABORATION_NOTE_REFINE_CALL_TIMEOUT_SECONDS)

        trigger_line = f"本次触发原因：{trigger_reason}\n\n" if trigger_reason else ""
        user_prompt = (
            f"{trigger_line}"
            f"请基于以下客户「{context.customer_name}」的完整客观上下文，提炼并重整唯一的「客户长期笔记」：\n\n"
            f"{context.rendered_prompt_context}"
        )

        payload = await self._transport.ainvoke_structured(
            api_host=runtime.api_host,
            api_key=runtime.api_key,
            model=runtime.model,
            temperature=0.2,
            system_prompt=_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=RefinedCustomerNotePayload,
            error_prefix="客户长期笔记 AI 提炼",
            timeout_seconds=timeout_seconds,
            output_mode=runtime.output_mode,
            stage="structure",
            disable_thinking=runtime.disable_thinking,
        )

        # Output-side hard financial redaction guard (double insurance).
        safe_title, title_redacted = redact_financial_amounts(payload.title.strip())
        safe_content, content_redacted = redact_financial_amounts(
            payload.content.replace("\r\n", "\n").replace("\r", "\n").strip()
        )
        safe_change, change_redacted = redact_financial_amounts(payload.change_summary.strip())
        redacted_total = title_redacted + content_redacted + change_redacted
        if redacted_total > 0:
            logger.warning(
                "collaboration_note_ai_financial_redacted team_id=%s customer_id=%s count=%s",
                context.team_id,
                context.customer_id,
                redacted_total,
            )

        final_title = (safe_title or f"{context.customer_name} · 客户全貌与协作纪要")[:200]
        final_content = safe_content.rstrip()
        if not final_content:
            raise ValueError("AI 提炼返回空正文")

        final_change = self._normalize_change_summary(
            safe_change,
            absorbed_manual_version=context.latest_manual_version,
            absorbed_legacy_count=len(context.legacy_deal_note_ids),
        )

        return RefinedCustomerNoteResult(
            title=final_title,
            content=final_content,
            change_summary=final_change,
            redacted_output_count=redacted_total,
        )

    @staticmethod
    def _normalize_change_summary(
        raw_summary: str,
        *,
        absorbed_manual_version: int | None,
        absorbed_legacy_count: int,
    ) -> str:
        summary = raw_summary.strip()
        if not summary:
            parts: list[str] = []
            if absorbed_manual_version is not None:
                parts.append(f"已吸收 v{absorbed_manual_version} 人工补充并重整")
            if absorbed_legacy_count > 0:
                parts.append(f"已融合 {absorbed_legacy_count} 份历史大单笔记")
            summary = "，".join(parts) if parts else "基于客户与旅程全貌提炼重整"
        elif (
            absorbed_manual_version is not None
            and f"v{absorbed_manual_version}" not in summary
            and "人工" not in summary
        ):
            summary = f"已吸收 v{absorbed_manual_version} 人工补充；{summary}"
        return summary[:255]


collaboration_note_ai_refiner = CollaborationNoteAIRefiner()
