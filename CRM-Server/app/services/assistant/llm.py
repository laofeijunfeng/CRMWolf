# ruff: noqa: E501 -- Chinese prompt prose lines.
"""Reading a logged communication (its kind and its three times) and structuring its content."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, TypeVar

from pydantic import BaseModel, ValidationError

from app.services.assistant.llm_contracts import (
    ActivityReading,
    ChangeJudgment,
    CustomerMention,
    DraftCorrectionExtraction,
    OpportunityRank,
    StructuredActivity,
    StructureDraftResult,
)
from app.services.assistant.model_transport import AssistantLLMError as AssistantLLMError
from app.services.assistant.model_transport import (
    AssistantModelTransport,
    team_disable_thinking,
    team_model_credentials,
    team_output_mode,
)
from app.services.customer_activity_ai.schemas import ActivityActionItem, ActivityContent
from app.services.customer_activity_brief_summary import normalize_brief_summary
from app.services.customer_activity_markdown_style import ACTIVITY_MARKDOWN_STYLE_RULES
from app.utils import time as business_time

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.orm import Session

    from app.services.assistant.next_step import ProposalBrief

# ruff: noqa: RUF001
_ModelT = TypeVar("_ModelT", bound=BaseModel)

DRAFT_CORRECTION_SYSTEM_PROMPT = """你是 CRM 销售助手的草稿纠错提取器。根据用户发来的修改指令、当前草稿事实 current_facts 和今天日期 today_iso，只提取用户明确要求修改的字段。

允许修改的白名单字段（仅限以下 6 项）：
- communication_time：沟通发生时间。把相对日期（如「昨天」「上周五」「今天上午」）按 today_iso 换算为 ISO 格式 YYYY-MM-DD（有明确时刻时为 YYYY-MM-DD HH:MM）。
- activity_kind：活动类型。优先输出标准值（PHONE_FOLLOW_UP、WECHAT_FOLLOW_UP、EMAIL_FOLLOW_UP、VISIT_FOLLOW_UP、OTHER_FOLLOW_UP、ONLINE_MEETING、OFFLINE_MEETING）或用户明确指定的渠道名称。
- contact_name：客户方联系人或参与人姓名。
- summary：需要修改后的沟通正文/摘要内容。
- next_action：下一步行动内容。
- next_follow_time：下次跟进时间。把相对日期（如「周四」「下周一」「明天下午3点」）按 today_iso 换算为 ISO 格式 YYYY-MM-DD（有明确时刻时为 YYYY-MM-DD HH:MM）。

规则：
- edits 仅包含用户明确要求改动且属于上述 6 项白名单的字段（最多 6 项）；未要求改动的字段不要输出，禁止编造。
- 每条 edit 的 quote 必须是 user_text 中的连续原文片段，逐字照抄。
- 若用户要求修改白名单以外的字段（如客户名称、公司、商机、金额、阶段等），不要放进 edits，而是把该字段名写入 unsupported_fields（最多 4 项）。
- 只输出结构化结果。"""


STRUCTURE_ACTIVITY_PROMPT = """你是 CRM 销售助手的客户活动整理器。把用户的原话整理成一条统一的客户跟进或会议纪要记录。

规则：
- 顶层 content、next_action、next_follow_time_text 一律留空 ""，
  所有正文与下一步统一填写在 content_json 中，不要重复输出。
- customer_name 只填原文明确出现的客户（公司）名称，没有则留空。
- meeting_subject 填会议或活动主题（普通跟进无明确主题则留空）。
- brief_summary 填一句 30-50 个汉字的纯文本摘要，只写原文事实（客户、进展或结论、下一步），不加 Markdown、不加主观评价、不编造。
- participants 简明写出我方与客户方参与人员摘要（没有则留空），同时在 content_json.participants.internal / customer 中结构化填写。
- content_json 必须完整填写 content（覆盖原文全部事实点：客户反馈、进展、技术排查步骤与解决方案、会议关键讨论、决策、风险、承诺；可调整语序、去重，不得删减事实；排版遵循下方「正文排版规范」）、
  participants（internal/customer）、action_items（每项含 owner、action、due_date，保留原文所有明确行动项，不可只保留首条）、
  risks、next_action（忠于原文的首要下一步动作，含待客户验证/试用/反馈的具体事项，没有则留空）、
  next_follow_time_text、next_action_absence_reason；没有对应事实的字段也必须返回空值，不得省略。
- next_action_absence_reason 只记录用户明确暂无下一步的原因或复查条件；未明确表示暂无下一步时留空，
  不得把缺少行动推断成暂无行动。
- 不确定的信息一律留空，禁止编造。
- 时间一律照原话写（如「下周三」「周五前」「12月29号前」），不要换算成日期；具体日期由另一步读取。
- 会议转写或聊天记录里，客户方发言人说的「我们」「我们这边」指客户自己。
- actions 保留每一个动作，字段只有 action_ref、owner_role、owner_text、action_text、
  action_status、due、evidence_quote（quote_start、quote_end 留 null）。
  owner_role 只能是 CUSTOMER、SALES、INTERNAL、OTHER。action_status 只能是 PLANNED、
  COMPLETED、COMMITTED、UNKNOWN。客户承诺和销售下次联系必须分成两条，不能并进一个 next_action。
  due 填这个动作的日期，一律 ISO（如 2026-12-30、2026-12-30T15:00），相对时间按今天换算；没有日期留空。
- evidence_quote 必须是用户原文里的连续原话；
  不要计算字符位置，quote_start 与 quote_end 一律填 null（由服务端自动定位）。
""" + ACTIVITY_MARKDOWN_STYLE_RULES + """
只输出结构化结果。"""


READ_ACTIVITY_SYSTEM_PROMPT = """你是 CRM 销售助手的读取器。读销售记录一次客户沟通时说的话，
一次判断两件事：这是什么活动，以及三类时间各是哪天。

活动类型
- 只输出一种 kind：PHONE_FOLLOW_UP、WECHAT_FOLLOW_UP、EMAIL_FOLLOW_UP、
  VISIT_FOLLOW_UP、OTHER_FOLLOW_UP、ONLINE_MEETING、OFFLINE_MEETING、UNCLEAR。
- 电话、微信、邮件、拜访各自对应前面的跟进类型。普通拜访没有会议结构时用 VISIT_FOLLOW_UP。
  不要输出 FOLLOW_UP，也不要把明确渠道写成 OTHER_FOLLOW_UP。
- ONLINE_MEETING 是线上会议。OFFLINE_MEETING 是线下会议。
- confidence 取 0 到 1。只有一种渠道且原文明确时才高于或等于 0.8。
- evidence_quote 必须是用户原文里的连续片段，不能改写。
- 看得出是一次跟进、但没说用什么渠道时，kind 用 OTHER_FOLLOW_UP，confidence 取 0.8，
  evidence_quote 摘一句能看出这次沟通或下一步的原话。
- channels 列出这次沟通和销售下一步使用的渠道；同时有电话和微信时都要列出，不能只留一个。
  跟进里销售自己写的联系方式（如「明天电话跟进」「再电话确认」）照常算渠道。
  会议纪要或会议转写里提到的电话、微信、邮件，以及「之前主要靠邮件沟通」这类过往习惯，不算渠道。
- 多个渠道，或会议和跟进分不清时，kind 用 UNCLEAR，confidence 低于 0.8。
- noise_spans 标出不属于沟通内容的片段，每项字段只有 kind、raw_text
  （quote_start、quote_end 留 null，由服务端自动定位）。
  kind 只能是 SPEAKER_TIMESTAMP 或 CHANNEL_MENTION。
  SPEAKER_TIMESTAMP 是会议转写、聊天记录里发言人旁边的发言时间或录音时间戳，
  如「13:45 张总：」里的「13:45」、「[00:12:33]」、「说话人1 00:03」里的「00:03」、
  「张总 下午1:45」里的「下午1:45」；只标时间本身，不标发言人。
  CHANNEL_MENTION 是按上一条不算渠道的渠道词，只标渠道词本身（如「邮件」），不标整句。
  约定时间、截止时间、下次联系时间和本次实际使用的渠道不能标。拿不准就不标；没有就返回空列表。
  raw_text 必须是原文连续片段；不要计算字符位置。

三类时间（每类最多填一个；客户承诺可以有几条）
- communication_time：这次沟通本身发生在哪天，是已经发生的事。原话像「刚才」「刚刚」「今天上午」
  「昨天」「上周五」「12月20日」。原话完全没说这次沟通发生在哪天，就留空。
- next_follow_time：销售自己下一步要动手的日子，或者是已经约好的下一次会面；有多个时取最早的一个。
  原话像「下周三再报价」「周五前发方案」「约了周五见面」「明天开复盘会」。
- customer_commitment_time：客户答应要做的事，每一件一条。原话像「客户承诺周五前反馈」
  「对方 12月29号前打款」「他们下周三来人」。

每一类这样填
- raw_text：原话里的连续片段，照抄，不改写。留空表示原话没有这类时间。
- action_text：这个时间对应的是哪件事，照原话简短写（如「再发报价」「给反馈」「可以完成付款」）；沟通时间不需要填。
- owner_text：客户承诺里是谁答应的，照原话写（如「左总」「对方」「客户」）；沟通时间和销售自己的事不填。
- year、year_offset、month、month_offset、day、week_offset、weekday、day_offset、segment、clock、vague：
  只照原话填，不要自己推日历。
  今年 0、明年 1、后年 2、去年 -1；本月 0、下个月 1；今天 0、明天 1、后天 2、三天后 3；
  本周 0、下周 1、下下周 2，配 weekday（周一 1 到周日 7）。
  「周一」这种不带「这周」「下周」的星期，按本周填：week_offset 0 加 weekday；那天已经过了也照填。
  明确的日子填 year、month、day；月初、月中、月末、月底填 segment（EARLY、MID、LATE）。
  clock 只在说了具体时刻时填 24 小时制 HH:MM（「周一上午九点」填 09:00）；「上午」「下午」「下班前」不算时刻，不要填。
  「X天内」「X周内」把 day_offset 或 week_offset 填成 X。
  「周末」指周六（weekday 6）：这周末 week_offset 0，下周末 1，上周末 -1。
- 「X之前」「X前」是截止到那一天，按那一天填，不要 vague。
  只有落不到具体某一天的才 vague（下周、月底前、过阵子、近期、春节后、年内、下周内、周二或周三、
  上周一到周三这种跨几天），这时 vague 设为 true，其余字段留空。
- 电话号、金额、人数、时长、录音时间戳、发言人旁边的时间、早已过去的事（去年参展），都不是这三类时间，不要填。
- 「第二天」「隔天」跟着前面某个日子说的，算不出具体哪天就 vague。
- 销售说了「暂无下一步」「暂时不用跟进」这类话时，顺带提到的时间不算下一步：next_follow_time 留空。
- 用户消息里写了「销售刚才被问」时，这次读的是销售对那个问题的回答：回答里说的时间只填进被问的那一类
  （问下次跟进时间填 next_follow_time，问客户承诺填 customer_commitment_time，问沟通时间填 communication_time），
  其余留空；回答里没有可用的时间就都留空。
  销售的意思是「还没定」「不确定」「不知道」时，把 undated 设为 true，时间都留空。

只输出结构化结果。"""

_WEEKDAY_NAMES = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
READING_INPUT_LIMIT = 20_000


def reading_user_prompt(user_text: str, *, question: str | None = None) -> str:
    """The sentence with the one fact the model cannot know: today's date, in the business calendar.

    With ``question`` the sentence is the owner's answer to that question, and the model reads it as an answer.
    """

    today = business_time.business_today()
    quoted = user_text[:READING_INPUT_LIMIT]
    head = f"今天是 {today.strftime('%Y年%m月%d日')}（{_WEEKDAY_NAMES[today.weekday()]}）。\n"
    if question:
        return f"{head}销售刚才被问：「{question}」\n销售回答的原话：\n{quoted}"
    return f"{head}销售说的原话：\n{quoted}"


def _dated_source(user_text: str) -> str:
    """The source with the one fact the model cannot know: today's date, for typing a relative due date."""

    today = business_time.business_today()
    return f"今天是 {today.strftime('%Y年%m月%d日')}（{_WEEKDAY_NAMES[today.weekday()]}）。\n{user_text}"



PROPOSAL_ORDER_SYSTEM_PROMPT = """你是 CRM 销售助手的记录员。销售刚记完一条客户沟通，服务端算出了几条可以接着做的事。
你只决定一件事：先提哪一件。

输入
- source：销售说过的原话。
- candidates：可以提的事。index 是它的编号，kind 是种类，label 是提的是什么，
  target 是针对哪个商机或哪条行动。

输出一个 JSON 对象：
- order：把 candidates 的 index 按你建议提出的先后排列，每个编号恰好出现一次，不增不减。

对销售眼下最要紧、最顺的排在前面。"""


def proposal_order_user_prompt(*, candidates: Sequence[ProposalBrief], source: str) -> str:
    """What could follow the record, as typed data, and the owner's own words."""

    return json.dumps(
        {
            "candidates": [
                {"index": item.index, "kind": item.kind, "label": item.label, "target": item.target}
                for item in candidates
            ],
            "source": source[:READING_INPUT_LIMIT],
        },
        ensure_ascii=False,
    )


def _require_complete_content(content: ActivityContent | None) -> None:
    if content is None:
        raise AssistantLLMError("活动整理：缺少完整类型化正文")
    expected = set(type(content).model_fields)
    if not expected.issubset(content.model_fields_set):
        raise AssistantLLMError("活动正文结构不完整")
    if set(type(content.participants).model_fields) - content.participants.model_fields_set:
        raise AssistantLLMError("参会角色结构不完整")
    for item in content.action_items:
        missing = set(type(item).model_fields) - item.model_fields_set
        # item_id is assigned by the server when merging, never by the model.
        if isinstance(item, ActivityActionItem):
            missing.discard("item_id")
        if missing:
            raise AssistantLLMError("行动项结构不完整")

class AssistantLLM:
    """Two bounded structured calls: kind classification and full draft."""

    def __init__(self, runtime: object | None = None) -> None:
        self.runtime = runtime or AssistantModelTransport()

    async def _invoke_with_model(
        self,
        db: Session,
        team_id: int,
        prompt: str,
        text: str,
        model: type[_ModelT],
        label: str,
        timeout_seconds: float = 120,
        *,
        stream: bool = False,
        retry_timeouts: bool = False,
        stage: str | None = None,
    ) -> tuple[_ModelT, str]:
        host, key, name = team_model_credentials(db, team_id)
        try:
            result = await self.runtime.ainvoke_structured(
                api_host=host,
                api_key=key,
                model=name,
                output_mode=team_output_mode(db, team_id),
                disable_thinking=team_disable_thinking(db, team_id),
                temperature=0.0,
                system_prompt=prompt,
                user_prompt=text,
                response_model=model,
                error_prefix=label,
                timeout_seconds=timeout_seconds,
                stream=stream,
                retry_timeouts=retry_timeouts,
                stage=stage,
            )
            if result is None:
                raise AssistantLLMError(f"{label}：结构化输出不可用")
            parsed = result if isinstance(result, model) else model.model_validate(result)
            return parsed, name
        except AssistantLLMError:
            raise
        except (RuntimeError, ValueError, TypeError, ValidationError) as exc:
            raise AssistantLLMError(f"{label}：结构化输出无效") from exc

    async def _invoke(
        self,
        db: Session,
        team_id: int,
        prompt: str,
        text: str,
        model: type[_ModelT],
        label: str,
        timeout_seconds: float = 120,
        *,
        stream: bool = False,
        retry_timeouts: bool = False,
        stage: str | None = None,
    ) -> _ModelT:
        parsed, _ = await self._invoke_with_model(
            db,
            team_id,
            prompt,
            text,
            model,
            label,
            timeout_seconds=timeout_seconds,
            stream=stream,
            retry_timeouts=retry_timeouts,
            stage=stage,
        )
        return parsed

    async def read_activity(
        self,
        db: Session,
        *,
        team_id: int,
        user_text: str,
        question: str | None = None,
        timeout_seconds: float = 60.0,
    ) -> ActivityReading:
        """One call for what the communication is and when its three times are.

        The model quotes each time and states its calendar parts; the server verifies the quotes and computes
        the dates. Nothing re-reads the sentence afterwards. With ``question`` the sentence is the owner's
        answer to a time question and only the asked time is read off it.
        """

        reading = await self._invoke(
            db,
            team_id,
            READ_ACTIVITY_SYSTEM_PROMPT,
            reading_user_prompt(user_text, question=question),
            ActivityReading,
            "活动读取",
            timeout_seconds=timeout_seconds,
            stream=True,
            stage="classify",
        )
        if "kind" not in reading.model_fields_set:
            raise AssistantLLMError("活动读取：缺少活动类型")
        return reading

    async def structure_draft(
        self,
        db: Session,
        *,
        team_id: int,
        kind: str,
        user_text: str,
    ) -> StructureDraftResult:
        from app.services.assistant.activity_channel import structuring_kind

        kind = structuring_kind(kind)
        if kind not in {"FOLLOW_UP", "ONLINE_MEETING", "OFFLINE_MEETING"}:
            raise AssistantLLMError("未知活动类型")
        meeting = kind != "FOLLOW_UP"
        response, model_name = await self._invoke_with_model(
            db,
            team_id,
            STRUCTURE_ACTIVITY_PROMPT,
            _dated_source(user_text),
            StructuredActivity,
            "会议纪要整理" if meeting else "跟进整理",
            timeout_seconds=150,
            stream=True,
            retry_timeouts=True,
        )
        _require_complete_content(response.content_json)
        assert response.content_json is not None
        from app.services.assistant.temporal_evidence import bind_action_quotes

        bound_actions = bind_action_quotes(user_text, response.actions)
        participants_text = response.participants.strip()
        if not participants_text:
            parts = [*response.content_json.participants.internal, *response.content_json.participants.customer]
            participants_text = "、".join(p.strip() for p in parts if p.strip())
        return StructureDraftResult(
            kind_confirmed=kind,
            content=response.content_json.content or response.content,
            customer_name=response.customer_name,
            next_action=response.content_json.next_action or response.next_action,
            next_follow_time_text=response.content_json.next_follow_time_text or response.next_follow_time_text,
            meeting_subject=response.meeting_subject,
            brief_summary=normalize_brief_summary(response.brief_summary) or "",
            participants=participants_text,
            content_json=response.content_json.model_dump(mode="json"),
            actions=bound_actions,
            structuring_model=model_name,
        )

    async def extract_draft_correction(
        self,
        db: Session,
        *,
        team_id: int,
        user_text: str,
        current_facts: dict[str, str],
        today_iso: str,
        timeout_seconds: float = 20.0,
    ) -> DraftCorrectionExtraction:
        return await self._invoke(
            db,
            team_id,
            DRAFT_CORRECTION_SYSTEM_PROMPT,
            json.dumps(
                {
                    "today_iso": today_iso,
                    "current_facts": current_facts,
                    "user_text": user_text,
                },
                ensure_ascii=False,
            ),
            DraftCorrectionExtraction,
            "草稿纠错",
            timeout_seconds=timeout_seconds,
            stage="edit",
        )

    async def locate_customer(self, db: Session, *, team_id: int, user_text: str) -> CustomerMention:
        return await self._invoke(
            db,
            team_id,
            "你从用户原文分别摘录客户公司名称（customer_name）和客户方联系人姓名（contact_name）。"
            "没有明确写出公司或客户名称时 customer_name 返回空字符串；不要把“他”“客户”或人名当成公司名称，不要根据常识补全。"
            "若原文提到了具体的客户方联系人姓名或称呼（如“帮周航那家记跟进”里的“周航”、“和张工聊了报价”里的“张工”），"
            "填入 contact_name；没有具体联系人姓名时 contact_name 返回空字符串。只输出结构化结果。",
            user_text,
            CustomerMention,
            "客户名称定位",
            timeout_seconds=30,
        )
    async def rank_opportunities(
        self,
        db: Session,
        *,
        team_id: int,
        user_text: str,
        candidates: list[dict[str, object]],
    ) -> OpportunityRank:
        return await self._invoke(
            db,
            team_id,
            "你只在给定序号里为这次跟进排序进行中商机。返回序号和 0 到 1 的置信度。"
            "不得输出商机编号或数据库标识。不确定时让置信度接近。只输出结构化结果。",
            json.dumps({"follow_up": user_text, "candidates": candidates}, ensure_ascii=False),
            OpportunityRank,
            "商机排序",
            timeout_seconds=30,
        )

    async def judge_change(
        self,
        db: Session,
        *,
        team_id: int,
        source_records: list[dict[str, object]],
        action_evidence: object,
        evidence: list[dict[str, object]],
        opportunity_name: str | None,
        opportunity_stage: str | None,
    ) -> ChangeJudgment:
        return await self._invoke(
            db,
            team_id,
            "你只提名一个可核实的历史差异，明确延期优先。classification 为 CUSTOMER_COMMITMENT（客户新增确认或承诺）、"
            "SALES_ACTION（销售自己的行动）、RESCHEDULE（同一客户事项明确延期）、NO_CHANGE 或 INSUFFICIENT_EVIDENCE。"
            "仅销售回访、发资料不能成为客户进展。不得判断输单、阶段回退或意愿。"
            "candidate 只能绑定给定 temporal_evidence 的 ACTIVE、CUSTOMER、COMMITTED 动作 action_id；"
            "subject 必须是当前动作、本次原话、历史摘要三者都包含的同一具体事项原文。"
            "current 用 source_records 的 segment_id 和该段原文精确 quote_start/quote_end；"
            "previous 用 evidence 的 ref 和 summary 内的精确区间（左闭右开）。历史摘要不是客户原话。"
            "不得用本次原话作为历史。无历史或引用不够就 candidate=null。"
            "新增客户确认只有历史明确尚未确认而本次确认才有增量，increment=NEW_CUSTOMER_CONFIRMATION。"
            "延期 increment=DATE_CHANGED，必须同一事项有明确改期词，previous_date/current_date 逐字来自两侧引用，"
            "并与已接受的动作日期一致。历史80字摘要缺日期就放弃。"
            "已在正文/客户承诺/下一步表达的行动不再复述；没有历史增量用 NONE 或 candidate=null。"
            "不输出自由结论或抽象推进/持平/放缓标签，只输出结构化结果。",
            json.dumps(
                {
                    "source_records": source_records,
                    "temporal_evidence": action_evidence,
                    "evidence": evidence,
                    "opportunity_name": opportunity_name,
                    "opportunity_stage": opportunity_stage,
                },
                ensure_ascii=False,
            ),
            ChangeJudgment,
            "变化判断",
            timeout_seconds=30,
        )
