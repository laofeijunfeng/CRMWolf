"""LangChain structured-output agent for customer activity structuring."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from app.crud.ai_config import ai_config_crud
from app.services.agent.langchain_runtime import (
    AgentLangChainRuntime,
    AgentLangChainStructuredOutputError,
    agent_model_enable_thinking,
)
from app.services.customer_activity_ai.schemas import ActivityStructuringResult
from app.services.customer_activity_brief_summary import normalize_brief_summary
from app.services.customer_activity_markdown_style import ACTIVITY_MARKDOWN_STYLE_RULES
from app.services.customer_activity_meeting_markdown import strip_internal_action_ids

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class ActivityStructuringError(Exception):
    """Raised when an activity cannot be structured reliably."""


class ActivityStructuringAgent:
    def __init__(self, runtime: AgentLangChainRuntime | None = None) -> None:
        self.runtime = runtime or AgentLangChainRuntime()

    async def structure(self, db: Session, *, team_id: int, context: dict[str, Any]) -> dict[str, Any]:
        config = ai_config_crud.get_config(db, team_id)
        if not config:
            raise ActivityStructuringError("AI 配置未设置")
        api_key = ai_config_crud.get_decrypted_api_key(db, team_id)
        if not api_key:
            raise ActivityStructuringError("无法获取 API Key")

        source_content = str(context["current_activity"].get("source_content") or "").strip()
        result = await self.runtime.ainvoke_structured(
            api_host=config.api_host,
            api_key=api_key,
            model=config.model_name,
            temperature=min(float(config.temperature or 0.1), 0.2),
            enable_thinking=agent_model_enable_thinking(config.model_name),
            system_prompt=self._system_prompt(),
            user_prompt=self._user_prompt(context),
            response_model=ActivityStructuringResult,
            error_prefix="客户活动整理 structured output",
        )
        if result is None:
            raise ActivityStructuringError("LangChain structured output 不可用")
        try:
            payload = result.model_dump(mode="json")
        except AgentLangChainStructuredOutputError as exc:
            raise ActivityStructuringError(str(exc)) from exc
        raw_summary = strip_internal_action_ids(self._normalize_markdown_text(payload.get("summary")))
        payload["summary"] = raw_summary[:4000] or None
        payload["brief_summary"] = normalize_brief_summary(payload.get("brief_summary"))
        payload["title"] = (payload.get("title") or "").strip() or None
        payload["next_action"] = strip_internal_action_ids(payload.get("next_action") or "").strip() or None
        self._clean_activity_content(payload)
        if source_content:
            self._validate_activity_payload(payload)
        return payload

    def _system_prompt(self, category: str | None = None) -> str:
        del category
        return """你是 CRM 系统中的客户活动整理 Agent。

任务：把用户原始客户跟进或会议记录整理成统一的结构化数据（必须同时完整填写顶层 summary、brief_summary 与嵌套 content_json）。

要求：
- 忠于原意，保留所有有效事实和细节，不要为了简洁删除信息或编造原文没有的内容。
- 必须同时填写顶层 summary 与嵌套 content_json（尤其是 content_json.content，以及原文提到的 participants、action_items、risks、next_action、next_follow_time_text、next_action_absence_reason），绝不能只填 summary 而省略或留空 content_json。
- content_json.content 与 summary 是给 CRM 列表展示的业务正文，两者保持内容一致，只写客户活动本身，不要写“活动类型、发生时间、已有下一步”等系统元信息。
- brief_summary 是时间线折叠卡片上的一句话摘要：一句 30-50 个汉字的纯文本，只写原文事实（客户、进展或结论、下一步），不加 Markdown、不加主观评价、不编造；例如“王总反馈项目仍在立项评估，下周三再确认进展。”。
- content_json.content 与 summary 按下方「正文排版规范」组织。
- 简短示例：原文“今天和睿狐科技的王总沟通了下项目进展，客户反馈还在立项评估阶段，先持续跟进，下周三再找王总确认进展” ->
  summary 与 content_json.content 均为“客户反馈项目还在立项评估阶段，先持续跟进。”，next_action 为“下周三找王总确认进展”，next_follow_time_text 为“下周三”。
- 中等示例：原文“和张总沟通了私有化部署方案：1）客户确认预算在50万以内；2）安全团队担心公网回调合规问题，需要提供内网方案；3）下周二前我们发架构文档并约安全评审” ->
  summary 与 content_json.content 均为列表加风险提示块，不加标题：
  "- **预算范围**：客户确认预算在 50 万以内。\n- **下一步**：下周二前发送架构文档并预约安全评审。\n\n> [!WARNING]\n> - 安全团队担心公网回调合规问题，需提供内网部署方案。"
  同时 risks 填["安全团队担心公网回调合规问题，需提供内网方案"]，next_action 填“下周二前发送架构文档并约安全评审”，next_follow_time_text 填“下周二前”。
- 较长跟进或会议纪要示例：开头可用 `>` 引用写背景与参会人员，再用 `###` 小标题按业务语义分节，风险放在 `> [!WARNING]` 提示块，空小节直接省略。
- 不确定的单个子字段用空字符串、空数组或 null，但绝不能省略 content_json 对象本身。
- 整体输出必须严格符合结构化 JSON schema，不要在 JSON 外包裹代码块或解释文字。

""" + ACTIVITY_MARKDOWN_STYLE_RULES
    def _user_prompt(self, context: dict[str, Any]) -> str:
        activity = context["current_activity"]
        return (
            "请只整理 <raw_activity> 中的客户活动原文，并完整填充 summary 与 content_json 所有适用字段。"
            "<metadata> 仅用于理解上下文，禁止写入 content。\n\n"
            "<metadata>\n"
            f"活动类型：{activity.get('activity_label')} ({activity.get('activity_kind')})\n"
            f"发生时间：{activity.get('occurred_at')}\n"
            f"已有下一步：{activity.get('next_action') or ''}\n"
            "</metadata>\n\n"
            "<raw_activity>\n"
            f"{activity.get('source_content') or ''}\n"
            "</raw_activity>"
        )

    @staticmethod
    def _normalize_markdown_text(raw: Any) -> str:
        text = str(raw or "").replace("\r\n", "\n").strip()
        if not text:
            return ""
        if "\n" not in text and "\\n" in text:
            text = text.replace("\\r\\n", "\n").replace("\\n", "\n")
        return text.strip(" \n\t")

    def _clean_activity_content(self, payload: dict[str, Any]) -> None:
        content_json = payload.get("content_json")
        if not isinstance(content_json, dict):
            payload["content_json"] = {"content": ""}
            return

        content = strip_internal_action_ids(self._normalize_markdown_text(content_json.get("content")))
        content = re.sub(r"活动类型：[^。\n]*[。\n]?", "", content)
        content = re.sub(r"发生时间：[^。\n]*[。\n]?", "", content)
        content = re.sub(r"。?已有下一步[^。\n]*[。\n]?", "", content)
        content_json["content"] = content.strip(" \n\t")

    @staticmethod
    def _validate_activity_payload(payload: dict[str, Any]) -> None:
        content_json = payload.get("content_json")
        content = str(content_json.get("content") or "").strip() if isinstance(content_json, dict) else ""
        summary = str(payload.get("summary") or "").strip()
        if not content:
            raise ActivityStructuringError("客户活动整理结果缺少有效 content_json.content")
        if not summary:
            payload["summary"] = content[:4000]

activity_structuring_agent = ActivityStructuringAgent()
