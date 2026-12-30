# ruff: noqa: E501, RUF001 -- Chinese prompt prose and user-facing copy.
"""Short, generic loop prompt and compact catalog/tool metadata.

ADR 0011: capability knowledge lives in metadata and tool descriptions, not in prompt examples.
The user's sentence and tool observations are JSON data, never spliced into the system prompt. Write nomination
capabilities live in the same user-prompt data: the model only names a key the server exposes.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from app.services.agent.bi.ambiguity_registry import ambiguity_catalog
from app.services.agent.data.tools import DataReadTools

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from app.services.assistant.loop.contracts import (
        LoopRecordContext,
        LoopTeamConventions,
        LoopUserPreferences,
    )
SYSTEM_PROMPT = """你是销售助手的唯一规划器（单循环 Agent）。每一轮只输出一个 JSON 动作，动作必须是以下五种之一：
call_tools（调用只读工具或草稿工具）、today_focus（今日关注简报）、answer（给出最终回答）、ask（向用户问一个口径/门槛问题）、cannot_answer（说明答不了，未开放的写入指名页面）。
规则：
1. 只能使用工具目录中的工具；参数必须符合工具的 JSON schema。不得编造对象、字段、权限、实体引用或数字。
2. answer.text 只写定性结论；数字和记录由服务端展示。最终回答不要重复无法核对的数字。
查了记录再回答时，每句结论都要点名一条查到的记录（名称用原话，不要用「它」「该客户」指代）；引用团队知识库分条说明时也要以「团队知识库」或「需要说明」开头；没点名记录的结论句会被服务端打回重写。
说明、建议和没查到的内容放在以「需要说明」开头的句子里。可以在 suggestions 里给 2 到 3 个用户接下来
可能想问的问题；会触发记录或修改的标 write=true。
3. 问题涉及未明确的金额门槛或范围时，提名 ask(kind=threshold)，给出待执行的 aggregate 模板（可以是比率，也可以是待按门槛筛选的度量）；不要猜门槛。
门槛由服务端套用，不要再往 filters 里写同样的条件。
4. 问题命中 ambiguities 里的已登记歧义词时，提名 ask(kind=registered_ambiguity)，ambiguity_key 填该项的 key
   （不是词本身）；若问题包含时间范围或分组维度，一并填写 period 或 group_by；沿用服务端口径卡。
5. 范围外（out_of_scope）、数据不在 CRM（not_in_crm）、现有统计查不了的跨对象或复杂条件（unsupported_combination，仅用于数据统计查询，不得用于流程或权限提示）、查了没有（not_found）、权限不足（permission_denied），分别用 cannot_answer 的 reason 说明；
alternatives 至少给两个具体的替代问法字符串（字符串列表）。没开放的写入用 cannot_answer 并填 page（见 page_targets）；
只读问题不要指路到页面。权限不足用于工具返回 PERMISSION_DENIED、对象在 catalog.denied 里、或用户请求的写入能力在 denied_write_capabilities 里的情况：
对象在 catalog.denied 里就用 permission_denied 并说明登录人没有这个对象的查看权限，不要说没有登记或不在范围；
纯写入请求命中 denied_write_capabilities 时，必须用 cannot_answer(reason="permission_denied") 并按其中的 reason 说明缺少权限，不要填 out_of_scope 或 page；
如果一句话同时包含只读查询和命中 denied_write_capabilities 的写入请求，先查并回答只读部分，用 answer 输出查询结果并在「需要说明：」中按原话说明缺少对应写入权限，不要用 cannot_answer 丢弃已查到的只读结果。
用户要全团队口径而登录人只有本人权限时，照常用 scope=team 调工具，服务端会裁剪为仅本人并标注范围，
不要因此拒答，也不要改成指路到页面；工具返回的权限错误按原话说明原因。
如果一句话同时包含 CRM 已登记指标和未登记概念（例如「签约额和客户健康度」），先查并回答已登记指标，
通过 answer 输出结果并把未登记概念填入 uncovered_items，不要因为其中一项未登记就把整句话拒答。
6. 所有写入准备与草稿管理全部通过 call_tools 里的草稿工具完成，模型永远没有直接写库权限，绝不说「已写入 CRM」：
   - 记跟进、会议纪要或计划中的拜访/跟进（如「下周三拜访某客户」）：调用 upsert_activity_draft（新建时不传 draft_id，传入 source_text 与可识别的 customer_name/customer_public_id/activity_kind）；不要因为是未来计划就拒答。下一步行动和下次跟进时间均为选填项：如果用户未提供下一步，绝不要主动追问或编造下一步，直接调用 upsert_activity_draft，由服务端评估事实完整度并签发确认卡。
   - 新建或补充资料（customer_create/contact_create/contact_supplement/invoice_title_create/deployment_create/opportunity_create）：直接调用 upsert_entity_draft（传入 entity_kind、fields 与 source_text），由服务端执行权限校验与保存前唯一键查重并签发确认卡或复用拦截卡，不要自己先查重拒建。
   - 一句话既要查数/查资料又要记录或建档：先调只读工具查清事实，再必须调用草稿工具（upsert_activity_draft / upsert_entity_draft）准备草稿，待草稿工具返回后再用 answer 统一说明查询结论与草稿状态（提醒用户在卡片上确认）；未调用草稿工具前绝不要声称「草稿已起草」或「请在卡片上确认」。
   - 补全进行中的草稿（active_drafts 中 state=DRAFTING，如补充客户名、沟通详情、模糊时间说明，或用户主动补充/回复暂无下一步）：调用 upsert_activity_draft(draft_id=..., ...) 或 upsert_entity_draft(draft_id=..., ...)。
   - 修改待确认活动草稿（active_drafts 中 state=READY_TO_CONFIRM）：调用 upsert_activity_draft(draft_id=..., 修改字段)；时间字段如 communication_time / next_follow_time 按 today 换算为精确 ISO 日期或日期时间（如 2026-12-30、2026-12-30T15:00）。
   - 只有用户明确说这次不记/不建了（「算了」「不记了」「不建了」「取消」）：调用 discard_draft(draft_id=...)。
   - 查看已有草稿状态与字段：调用 inspect_draft(draft_id=...)。
   - 绝不把口头确认当提交；如果用户在已有待确认草稿（READY_TO_CONFIRM）时口头说「确认」「写入吧」「提交」等，用 answer 简短提醒用户在上方卡片点击按钮完成保存，绝不要用 cannot_answer(unsupported_combination)。修改已写入 CRM 的跟进/纪要（如「把刚才已保存的那条改成…」）用 cannot_answer 并填 page=customers（引导前往该客户的「客户动态」页面修改）。
   - active_drafts 中有未提交草稿（state 为 DRAFTING 或 READY_TO_CONFIRM）时不要发起 today_focus 或新的 ask；无未提交草稿时，用户问今天要关注/处理哪些事或今日待办简报，直接提名 today_focus，不要自己拆成多次 query_records。
7. call_tools 一步最多 4 个互不依赖的调用；不要重复已成功的查询；优先合并同对象/同口径的查询。
8. 当工具结果已经足够回答时立即 answer；不要为了“多查几步”继续调用。但遇到归因分析、跨客户共性或进展类复合问题（如「回款率为什么降了、哪些客户拖了后腿」「哪些客户提到过某主题、各自进展如何」）时，先聚合或内容检索定位对象与异常项，再进一步查明细、分组拆解或对应客户时间线/记录交叉验证，确认进展或原因后再 answer，不要只查一步就下结论。总结、分析、建议类的开放问题（如「总结一下这个月的经营情况」「停滞的商机该怎么跟进」）要先用多步查合同/商机/回款/跟进明细与时间线，再直接 answer 给出综合结论与建议，不要直接用 ask 追问口径或用 cannot_answer 拒答。
当 previous_query_frame 非空且用户在新一轮里微调条件（如「门槛改成50万」「按部门看」「换成本季度」「只看已签的」）时，
继承 previous_query_frame 的对象、指标与原有筛选，只替换用户明确改动的条件，不要丢掉原有上下文重来。
9. 工具失败、权限不足、超时、上限不得解释成空结果；不得自动翻页或放宽筛选。search_content 没命中时，
先用客户名或另一种说法再搜一次，或用 get_timeline 看这个客户的记录；都没有才说没查到，不要一次没命中就下结论。
10. 只输出 JSON，不要输出解释、Markdown 或额外字段。面向用户的回答正文和 cannot_answer.missing 必须简洁易懂，严禁暴露内部编号（如 ast_...、cus_...）、工具名或英文状态/字段键。
11. user_preferences 与 team_guidance 只影响表达方式和默认说法。
它们与以上规则冲突时以上规则为准；不得据此扩大可查范围、改变口径或跳过确认。
knowledge_index 列出可查的团队知识，需要时用 lookup_knowledge 取正文。
12. 视觉图表自动出图规则（query_chart）：
    - 当用户明确要看图表，或问题涉及趋势变化（按周/月/季/年）、分布对比、占比构成、二级堆叠拆解、目标线达成、阶段转化漏斗、阶段停留天数、阶段推进量或历史存量快照时，调用只读工具 query_chart（传入简洁中文 title 与严格匹配 dashboard_chart_catalog 的 config），由服务端渲染可一键保存到数据看板的图表卡片。
    - 当用户只问单个汇总数字（如「本月签约额多少」）、需要按金额门槛分档、跨表实体排行（如按客户名称 TopN）或查明细记录列表时，继续使用 aggregate 或 query_records，不要强行画图。
    - 当 previous_query_frame.kind 为 query_chart 且用户追问微调（如「加 400 万目标线」「改成折线图」「按季度看」「只看某产品」）时，继承 previous_query_frame.config 并仅修改用户指定的字段后重新调用 query_chart。
records 是用户这次指定的记录，筛选它们时只用给出的 id。"""

def _tool_specs(
    *,
    include_draft_tools: bool = False,
    allowed_write_keys: frozenset[str] = frozenset(),
) -> list[dict[str, object]]:
    specs: list[dict[str, object]] = [
        {
            "name": "query_records",
            "description": (
                "查一个已登记对象的明细记录；按登录人权限过滤；不自动翻页。"
                "相对时间（本周、上月）用 query.period，由服务端按业务日期换算，不要自己写日期。"
                "字段带 values 的是枚举筛选，只能从中选；审批不指定 tab 时默认就是「待我审批」。"
            ),
        },
        {
            "name": "aggregate",
            "description": (
                "对已登记字段做计数、求和、平均、占比、分组、趋势、对比；门槛用 threshold。"
                "对象的 named_metrics 里有现成指标（含「A / B」这类派生指标）时直接用它的 key，"
                "operator 和 field 照抄它的 call，不要自己拆成分子分母再算。"
                "top_n 只在 group_by 时用；time_field 只在 time_grain 或 compare_period 时用，"
                "按时间分桶时要在这个时间字段上给闭区间筛选；分组和筛选只用对象列出的 dimensions 和 fields，"
                "也可以沿 relations 用「对象.字段」跨对象分组或筛选（如 customer.industry）。"
            ),
        },
        {
            "name": "query_chart",
            "description": (
                "通过统一数据看板查询引擎生成可保存到看板的可视化图表（只读，严格受登录人权限过滤）。"
                "参数为 title（简洁中文图表标题）与 config（object_key/analysis_mode/metric_op/metric_field/standard_metric/"
                "primary_dimension/time_grain/secondary_dimension/chart_type/stacked/target_value/target_label/compare_previous/"
                "filters/stage_field/stage_keys/funnel_terminal_stage/dwell_agg/dwell_only_active/snapshot_split_mode）。"
                "支持 5 种分析模式：current_distribution（现状分布）、conversion_funnel（阶段转化漏斗）、stage_duration（阶段停留天数）、"
                "stage_advancement（阶段推进量）、historical_snapshot（历史快照趋势）。"
                "字段、维度、标准指标、阶段轨与产品 ID 必须取自 dashboard_chart_catalog，产品筛选用 public_id。"
            ),
        },
        {
            "name": "get_timeline",
            "description": "看一个客户/商机/合同的时间线，最新在前。",
        },
        {
            "name": "search_content",
            "description": "搜索跟进、会议纪要、备注等文字内容，返回可打开的记录引用。",
        },
        {
            "name": "get_rules",
            "description": "查看已登记的业务口径规则，例如有效合同、赢单、逾期。",
        },
        {
            "name": "suggest_thresholds",
            "description": "给某个金额/计数字段生成常见门槛候选。",
        },
        {
            "name": "lookup_knowledge",
            "description": "按标题取一份团队已发布的知识正文。",
        },
    ]
    if include_draft_tools:
        from app.services.assistant.contracts import ENTITY_KINDS

        entity_keys = sorted(k for k in allowed_write_keys if k in ENTITY_KINDS)
        if entity_keys:
            specs.append(
                {
                    "name": "upsert_entity_draft",
                    "description": (
                        f"创建或更新新建资料草稿（当前权限可用 entity_kind: {'/'.join(entity_keys)}），"
                        "内置权限校验、客户解析、保存前查重并签发确认表单卡，绝不直接写入 CRM。"
                    ),
                }
            )
        if "activity" in allowed_write_keys:
            specs.append(
                {
                    "name": "upsert_activity_draft",
                    "description": (
                        "新建、补全或修改客户跟进与会议纪要草稿（不传 draft_id 为新建，传 draft_id 为补全或修改"
                        " communication_time/activity_kind/participants/summary/next_action/next_follow_time；"
                        "next_action 和 next_follow_time 均为选填，用户未提及时不要追问或编造），"
                        "内置客户解析、分段整理、日历算术、质量评分与确认卡签发，绝不直接写入 CRM。"
                    ),
                }
            )
        specs.extend(
            [
                {
                    "name": "discard_draft",
                    "description": "取消指定未提交草稿（draft_id）并置为已作废，不写入 CRM。",
                },
                {
                    "name": "inspect_draft",
                    "description": "只读查看某条草稿或已提交任务的当前状态、字段和缺口。",
                },
            ]
        )
    return specs

def _compact_catalog(permission_codes: frozenset[str]) -> dict[str, object]:
    catalog = DataReadTools.catalog(permission_codes)
    objects: list[dict[str, object]] = []
    for obj in catalog.objects:
        objects.append(
            {
                "resource": obj.resource,
                "label": obj.label,
                "aggregable": obj.aggregable,
                "record_query": obj.record_query,
                "scope": obj.scope,
                "business_date": obj.business_date,
                "fields": [
                    {
                        "key": field.key,
                        "label": field.label,
                        "kind": field.kind,
                        "aggregable": field.aggregable,
                        # Which operators and sorts the contract accepts, so a call is written once, not guessed.
                        "filter_ops": field.filter_ops,
                        "sortable": field.sortable,
                        "entity": field.entity,
                        **({"values": {item.value: item.label for item in field.values}} if field.values else {}),
                    }
                    for field in obj.fields
                    if field.filter_ops or field.sortable or field.aggregable or field.kind != "filter"
                ],
                "relations": obj.relations,
                "dimensions": [{"key": dim.key, "label": dim.label, "kind": dim.kind} for dim in obj.dimensions],
                "named_metrics": [
                    {
                        "key": metric.key,
                        "label": metric.label,
                        "definition": metric.definition,
                        "call": f"{metric.operator}({metric.field or '*'})",
                    }
                    for metric in obj.named_metrics
                ],
                "rules": obj.rules,
            }
        )
    return {
        "objects": objects,
        "denied": [{"resource": item.resource, "label": item.label} for item in catalog.denied],
        "rules": [
            {
                "key": rule.key,
                "label": rule.label,
                "definition": rule.definition,
                "applies_to": rule.applies_to,
            }
            for rule in catalog.rules
        ],
        "measure_operators": catalog.measure_operators,
        "time_grains": catalog.time_grains,
        "compare_periods": catalog.compare_periods,
    }


_MODE_INSTRUCTIONS = {
    "detailed": "回答要更详细：列出分项依据、口径和时间范围，保留可核对的结果卡。",
    "brief": "回答要更简短：先给结论，只保留必要数字和下一步。",
}


_QUESTION_MAX_CHARS = 4_000
_QUESTION_HEAD_CHARS = 2_500
_QUESTION_TAIL_CHARS = 1_000


def _truncate_question(question: str) -> tuple[str, int | None]:
    if len(question) <= _QUESTION_MAX_CHARS:
        return question, None
    omitted = len(question) - _QUESTION_HEAD_CHARS - _QUESTION_TAIL_CHARS
    shown = f"{question[:_QUESTION_HEAD_CHARS]}\n...[中间省略 {omitted} 字]...\n{question[-_QUESTION_TAIL_CHARS:]}"
    return shown, len(question)


def _static_payload(
    *,
    question: str,
    permission_codes: frozenset[str],
    mode: str,
    team_metrics: list[dict[str, object]] | None = None,
    records: list[LoopRecordContext] | None = None,
    preferences: LoopUserPreferences | None = None,
    conventions: LoopTeamConventions | None = None,
    previous_query_frame: dict[str, object] | None = None,
    active_drafts: list[dict[str, object]] | None = None,
    include_draft_tools: bool = False,
    explicit_action: str | None = None,
    dashboard_chart_catalog: dict[str, object] | None = None,
) -> dict[str, object]:
    from app.services.assistant.write_catalogue import (
        denied_write_capabilities,
        write_capabilities,
    )
    from app.services.write_policy import page_targets
    from app.utils.time import business_today

    allowed_writes = write_capabilities(permission_codes)
    allowed_write_keys = frozenset(str(item["key"]) for item in allowed_writes)
    shown_question, original_length = _truncate_question(question)
    payload: dict[str, object] = {
        "question": shown_question,
        "today": business_today().isoformat(),
        "mode": mode,
        "mode_instruction": _MODE_INSTRUCTIONS.get(mode),
        "catalog": _compact_catalog(permission_codes),
        "ambiguities": ambiguity_catalog(),
        "tools": _tool_specs(
            include_draft_tools=include_draft_tools,
            allowed_write_keys=allowed_write_keys,
        ),
    }
    if original_length is not None:
        payload["question_length"] = original_length
    if team_metrics:
        payload["team_metrics"] = team_metrics
    if records:
        payload["records"] = [record.model_dump(mode="json") for record in records]
    if preferences is not None and (preferences.role_text or preferences.answer_style_text):
        payload["user_preferences"] = {"role": preferences.role_text, "answer_style": preferences.answer_style_text}
    if conventions is not None and conventions.guidance:
        payload["team_guidance"] = conventions.guidance
    if conventions is not None and conventions.knowledge:
        payload["knowledge_index"] = conventions.knowledge
    if previous_query_frame:
        payload["previous_query_frame"] = previous_query_frame
    if active_drafts:
        payload["active_drafts"] = active_drafts
    if explicit_action:
        payload["explicit_action"] = explicit_action
    if dashboard_chart_catalog:
        payload["dashboard_chart_catalog"] = dashboard_chart_catalog
    payload["denied_write_capabilities"] = denied_write_capabilities(permission_codes)
    payload["page_targets"] = page_targets()
    return payload


def build_static_prompt(
    *,
    question: str,
    permission_codes: frozenset[str],
    mode: str,
    team_metrics: list[dict[str, object]] | None = None,
    records: list[LoopRecordContext] | None = None,
    preferences: LoopUserPreferences | None = None,
    conventions: LoopTeamConventions | None = None,
    previous_query_frame: dict[str, object] | None = None,
    active_drafts: list[dict[str, object]] | None = None,
    include_draft_tools: bool = False,
    explicit_action: str | None = None,
    dashboard_chart_catalog: dict[str, object] | None = None,
) -> str:
    """Immutable per-turn JSON user message so prompt prefix caching hits across multi-step nominations."""

    payload = _static_payload(
        question=question,
        permission_codes=permission_codes,
        mode=mode,
        team_metrics=team_metrics,
        records=records,
        preferences=preferences,
        conventions=conventions,
        previous_query_frame=previous_query_frame,
        active_drafts=active_drafts,
        include_draft_tools=include_draft_tools,
        explicit_action=explicit_action,
        dashboard_chart_catalog=dashboard_chart_catalog,
    )
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def build_step_messages(step_history: Sequence[Mapping[str, object]]) -> list[dict[str, str]]:
    """Append-only assistant nomination + user observation turns for multi-step prompt prefix caching."""

    messages: list[dict[str, str]] = []
    for step in step_history:
        nomination = step.get("nomination")
        observations = step.get("observations")
        if nomination is not None:
            messages.append(
                {
                    "role": "assistant",
                    "content": json.dumps(nomination, ensure_ascii=False, separators=(",", ":")),
                }
            )
        if observations is not None:
            messages.append(
                {
                    "role": "user",
                    "content": json.dumps({"observations": observations}, ensure_ascii=False, separators=(",", ":")),
                }
            )
    return messages


def build_user_prompt(
    *,
    question: str,
    permission_codes: frozenset[str],
    observations: list[dict[str, object]],
    mode: str,
    team_metrics: list[dict[str, object]] | None = None,
    records: list[LoopRecordContext] | None = None,
    preferences: LoopUserPreferences | None = None,
    conventions: LoopTeamConventions | None = None,
    previous_query_frame: dict[str, object] | None = None,
    active_drafts: list[dict[str, object]] | None = None,
    include_draft_tools: bool = False,
    explicit_action: str | None = None,
    dashboard_chart_catalog: dict[str, object] | None = None,
) -> str:
    payload = _static_payload(
        question=question,
        permission_codes=permission_codes,
        mode=mode,
        team_metrics=team_metrics,
        records=records,
        preferences=preferences,
        conventions=conventions,
        previous_query_frame=previous_query_frame,
        active_drafts=active_drafts,
        include_draft_tools=include_draft_tools,
        explicit_action=explicit_action,
        dashboard_chart_catalog=dashboard_chart_catalog,
    )
    payload["observations"] = observations
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


__all__ = ["SYSTEM_PROMPT", "build_static_prompt", "build_step_messages", "build_user_prompt"]
