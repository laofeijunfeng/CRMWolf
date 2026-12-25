"""Automation templates, 7-object condition catalog, read-only tools and sentence generator."""
# ruff: noqa: RUF001 -- Chinese UI labels and rule sentences use native punctuation.

from __future__ import annotations

import re
from typing import Any

from app.models.deal_journey import DealJourneyStatus
from app.services.automation.actions import ALLOWED_CONFIRM_WRITE_KEYS, action_catalog_payload

TEMPLATE_KEYS = (
    "opportunity_stage_stagnant",
    "payment_overdue_collection",
    "contract_approval_notify",
    "weekly_customer_brief",
    "scheduled_reminder",
)

READ_ONLY_TOOLS: tuple[dict[str, str], ...] = (
    {
        "key": "query_records",
        "label": "查询业务记录",
        "description": "按权限查询客户、商机、合同、回款、跟进任务等明细",
    },
    {"key": "aggregate", "label": "统计汇总", "description": "按已登记口径统计金额、笔数或两期对比"},
    {"key": "get_timeline", "label": "查看客户时间线", "description": "查看客户近期跟进动态、商机推进、合同与回款轨迹"},
    {"key": "search_content", "label": "搜索跟进内容", "description": "检索客户跟进记录和会议纪要中的关键内容"},
    {"key": "get_rules", "label": "查询口径规则", "description": "读取系统已登记的业务口径定义"},
    {"key": "suggest_thresholds", "label": "查询门槛参考", "description": "读取大单/高风险等门槛候选值"},
    {"key": "lookup_knowledge", "label": "查阅团队约定", "description": "按标题读取团队已发布的销售知识与跟进规范"},
)
READ_ONLY_TOOL_KEYS: frozenset[str] = frozenset(item["key"] for item in READ_ONLY_TOOLS)

CRM_EVENT_TYPES: tuple[dict[str, str], ...] = (
    {"key": "approval_approved", "label": "审批通过", "object_type": "approval"},
    {"key": "approval_rejected", "label": "审批驳回", "object_type": "approval"},
    {"key": "approval_cancelled", "label": "审批撤回", "object_type": "approval"},
    {"key": "opportunity_stage_changed", "label": "商机阶段变更", "object_type": "opportunity"},
    {"key": "opportunity_won", "label": "商机赢单", "object_type": "opportunity"},
    {"key": "opportunity_lost", "label": "商机输单", "object_type": "opportunity"},
    {"key": "contract_created", "label": "新建合同", "object_type": "contract"},
    {"key": "contract_signed", "label": "合同签署", "object_type": "contract"},
    {"key": "payment_confirmed", "label": "回款确认入账", "object_type": "payment_plan"},
    {"key": "activity_added", "label": "新增客户动态", "object_type": "customer"},
)
CRM_EVENT_LABELS: dict[str, str] = {item["key"]: item["label"] for item in CRM_EVENT_TYPES}

# Inherited 7-object catalog from legacy reminder_rule_dsl.py for scheduled_reminder & conditions.
OBJECTS: dict[str, dict[str, Any]] = {
    "business_journey": {
        "label": "业务旅程",
        "statuses": {
            DealJourneyStatus.ACTIVE: "进行中",
            DealJourneyStatus.WON: "已赢单但未完成",
            DealJourneyStatus.LOST: "已输单",
            DealJourneyStatus.COMPLETED: "已完成",
            DealJourneyStatus.ARCHIVED: "已归档",
        },
        "recipients": {
            "primary_opportunity_owner": "主商机负责人",
            "customer_owner": "客户负责人",
            "customer_members": "客户协作成员",
        },
        "fields": {"业务旅程名称", "客户名称", "静默天数", "最近动态摘要", "最近业务动态时间"},
    },
    "opportunity": {
        "label": "商机",
        "statuses": {"FOLLOWING": "跟进中"},
        "recipients": {"owner": "商机负责人", "customer_members": "客户协作成员"},
        "fields": {"商机名称", "当前阶段", "天数"},
    },
    "customer": {
        "label": "客户",
        "statuses": {"FOLLOWING": "跟进中"},
        "recipients": {"owner": "客户负责人", "customer_members": "客户协作成员"},
        "fields": {"客户名称", "天数", "产品名称", "到期日期"},
    },
    "lead": {
        "label": "线索",
        "statuses": {"FOLLOWING": "跟进中"},
        "recipients": {"owner": "线索负责人"},
        "fields": {"线索名称", "天数"},
    },
    "follow_up_task": {
        "label": "跟进任务",
        "statuses": {"OPEN": "待处理"},
        "recipients": {"owner": "任务负责人", "customer_members": "客户协作成员"},
        "fields": {"任务标题", "天数"},
    },
    "approval": {
        "label": "审批",
        "statuses": {"PENDING": "待处理", "APPROVED": "已通过", "REJECTED": "已驳回", "CANCELLED": "已取消"},
        "recipients": {"submitter": "提交人", "contract_owner": "合同负责人"},
        "fields": {"单据名称", "天数"},
    },
    "payment_plan": {
        "label": "回款计划",
        "statuses": {"PENDING": "待回款", "OVERDUE": "已逾期", "PARTIAL": "部分回款", "COMPLETED": "已完成"},
        "recipients": {"contract_owner": "合同负责人", "customer_members": "客户协作成员"},
        "fields": {"回款计划", "天数"},
    },
}

V2_STATUSES: dict[str, dict[str, str]] = {
    "business_journey": {
        "ACTIVE": "进行中",
        "WON": "已赢单",
        "LOST": "已输单",
        "COMPLETED": "已完成",
        "ARCHIVED": "已归档",
    },
    "opportunity": {"FOLLOWING": "跟进中", "WON": "已赢单", "LOST": "已输单"},
    "customer": {"FOLLOWING": "跟进中", "WON": "已赢单", "LOST": "已输单", "INACTIVE": "沉寂"},
    "lead": {"NEW": "新线索", "FOLLOWING": "跟进中", "CONVERTED": "已转化", "INVALID": "无效"},
    "follow_up_task": {"OPEN": "待处理", "COMPLETED": "已完成", "CANCELLED": "已取消"},
    "approval": {"PENDING": "待处理", "APPROVED": "已通过", "REJECTED": "已驳回", "CANCELLED": "已取消"},
    "payment_plan": {"PENDING": "待回款", "OVERDUE": "已逾期", "PARTIAL": "部分回款", "COMPLETED": "已完成"},
}

V2_DATE_FIELDS: dict[str, dict[str, str]] = {
    "business_journey": {
        "last_effective_event_at": "最近有效业务动态",
        "started_at": "开始时间",
        "closed_at": "结束时间",
        "created_time": "创建时间",
    },
    "opportunity": {
        "current_stage_entered_at": "当前阶段进入时间",
        "expected_closing_date": "预计成交日期",
        "created_time": "创建时间",
        "actual_closing_date": "实际成交日期",
    },
    "customer": {
        "last_activity_at": "最近客户活动",
        "created_time": "创建时间",
        "license_expiry_date": "License 到期日期",
    },
    "lead": {"created_time": "创建时间", "last_modified_time": "最后修改时间"},
    "follow_up_task": {"due_at": "到期时间", "created_time": "创建时间", "completed_at": "完成时间"},
    "approval": {"created_time": "创建时间", "updated_time": "更新时间"},
    "payment_plan": {"due_date": "到期日期", "created_time": "创建时间"},
}

V2_DEADLINE_FIELDS: frozenset[str] = frozenset({"expected_closing_date", "license_expiry_date", "due_at", "due_date"})

V2_OWNER_FIELDS: dict[str, dict[str, str]] = {
    "business_journey": {"primary_opportunity_owner": "主商机负责人", "customer_owner": "客户负责人"},
    "opportunity": {"owner": "负责人"},
    "customer": {"owner": "负责人"},
    "lead": {"owner": "负责人"},
    "follow_up_task": {"owner": "负责人"},
    "approval": {"submitter": "提交人"},
    "payment_plan": {"contract_owner": "合同负责人"},
}

V2_EXTRA_FIELDS: dict[str, dict[str, dict[str, Any]]] = {
    "opportunity": {
        "last_effective_activity_at": {
            "label": "最近有效活动",
            "operators": ["is_empty", "older_than_days"],
        },
    },
    "approval": {
        "business_type": {
            "label": "审批业务类型",
            "operators": ["in"],
            "options": [
                {"value": "CONTRACT", "label": "合同审批"},
                {"value": "CONTRACT_CHANGE", "label": "合同变更审批"},
                {"value": "CONTRACT_REVOKE", "label": "合同撤销审批"},
                {"value": "PAYMENT", "label": "回款审批"},
                {"value": "INVOICE", "label": "发票审批"},
                {"value": "OPPORTUNITY", "label": "商机审批"},
            ],
        },
    },
}

OPERATORS: dict[str, str] = {
    "in": "属于",
    "not_empty": "不为空",
    "is_empty": "为空",
    "older_than_days": "已过去至少 N 天",
    "due_in_days": "到期前 N 天起（含逾期）",
}

RECIPIENT_TOKENS: tuple[dict[str, str], ...] = (
    {"value": "owner", "label": "对象负责人"},
    {"value": "customer_members", "label": "客户协作成员"},
    {"value": "contract_owner", "label": "合同负责人"},
    {"value": "customer_owner", "label": "客户负责人"},
    {"value": "primary_opportunity_owner", "label": "主商机负责人"},
    {"value": "submitter", "label": "审批提交人"},
    {"value": "manager", "label": "销售经理"},
    {"value": "finance", "label": "财务"},
)
RECIPIENT_LABELS: dict[str, str] = {item["value"]: item["label"] for item in RECIPIENT_TOKENS}

VALID_SCHEDULE_TIMES: frozenset[str] = frozenset(
    f"{hour:02d}:{minute:02d}" for hour in range(0, 24) for minute in (0, 30)
)
WEEKDAY_LABELS: dict[int, str] = {
    0: "周一",
    1: "周二",
    2: "周三",
    3: "周四",
    4: "周五",
    5: "周六",
    6: "周日",
}

_TEMPLATE_VAR_RE = re.compile(r"\{([^{}]+)\}")


def object_condition_catalog() -> list[dict[str, Any]]:
    catalog: list[dict[str, Any]] = []
    for object_type, statuses in V2_STATUSES.items():
        fields: list[dict[str, Any]] = [
            {
                "value": "status",
                "label": "状态",
                "operators": [{"value": "in", "label": OPERATORS["in"]}],
                "options": [{"value": k, "label": v} for k, v in statuses.items()],
            }
        ]
        for field_key, label in V2_DATE_FIELDS[object_type].items():
            ops = ["older_than_days"] + (["due_in_days"] if field_key in V2_DEADLINE_FIELDS else [])
            fields.append(
                {
                    "value": field_key,
                    "label": label,
                    "operators": [{"value": op, "label": OPERATORS[op]} for op in ops],
                    "options": [],
                }
            )
        for field_key, label in V2_OWNER_FIELDS[object_type].items():
            fields.append(
                {
                    "value": field_key,
                    "label": label,
                    "operators": [{"value": "not_empty", "label": OPERATORS["not_empty"]}],
                    "options": [],
                }
            )
        for field_key, meta in V2_EXTRA_FIELDS.get(object_type, {}).items():
            fields.append(
                {
                    "value": field_key,
                    "label": meta["label"],
                    "operators": [{"value": op, "label": OPERATORS[op]} for op in meta["operators"]],
                    "options": meta.get("options", []),
                }
            )
        catalog.append(
            {
                "object_type": object_type,
                "label": OBJECTS[object_type]["label"],
                "fields": fields,
                "recipients": [{"value": k, "label": v} for k, v in OBJECTS[object_type]["recipients"].items()],
                "variables": sorted(OBJECTS[object_type]["fields"]),
            }
        )
    return catalog


def list_templates() -> list[dict[str, Any]]:
    return [
        {
            "key": "opportunity_stage_stagnant",
            "category": "business",
            "name": "商机阶段停留提醒",
            "summary": "每天扫描在当前阶段停留超时且无近期跟进的商机，由 Agent 生成跟进建议与待确认任务草稿。",
            "trigger_summary": "每天 09:00 · 定时扫描",
            "action_summary": "Agent 分析 · 飞书通知 · 经确认新建跟进任务/新增客户动态",
            "default_name": "商机阶段停留提醒",
            "default_config": {
                "schema_version": 1,
                "object_type": "opportunity",
                "trigger": {"kind": "schedule", "frequency": "daily", "time": "09:00"},
                "conditions": [
                    {"object_type": "opportunity", "field": "status", "operator": "in", "value": ["FOLLOWING"]},
                    {
                        "object_type": "opportunity",
                        "field": "current_stage_entered_at",
                        "operator": "older_than_days",
                        "value": 3,
                    },
                    {
                        "object_type": "opportunity",
                        "field": "last_effective_activity_at",
                        "operator": "is_empty",
                        "value": None,
                    },
                ],
                "steps": [
                    {
                        "key": "agent_analyze",
                        "kind": "agent",
                        "title": "Agent 分析停留原因并起草跟进",
                        "goal": (
                            "查看该商机近 30 天客户时间线、历史跟进与合同记录，"
                            "总结停留风险并生成一条下一步跟进任务草稿和跟进提醒草稿。"
                        ),
                        "tools": ["query_records", "get_timeline", "search_content"],
                        "output_type": "conclusion_evidence_draft",
                        "max_steps": 6,
                        "cost_limit": 0.50,
                    }
                ],
                "recipients": ["owner", "customer_members"],
                "confirmers": ["owner"],
                "allowed_writes": ["follow_up_task", "customer_activity"],
            },
        },
        {
            "key": "payment_overdue_collection",
            "category": "business",
            "name": "回款逾期提醒与催收草稿",
            "summary": "每天按到期日现判未收齐的回款计划，由 Agent 核对合同与历史跟进并起草催收跟进任务。",
            "trigger_summary": "每天 09:30 · 按到期日现判",
            "action_summary": "Agent 分析 · 飞书通知 · 经确认新建跟进任务",
            "default_name": "回款逾期提醒与催收草稿",
            "default_config": {
                "schema_version": 1,
                "object_type": "payment_plan",
                "trigger": {"kind": "schedule", "frequency": "daily", "time": "09:30"},
                "conditions": [
                    {
                        "object_type": "payment_plan",
                        "field": "status",
                        "operator": "in",
                        "value": ["PENDING", "PARTIAL", "OVERDUE"],
                    },
                    {"object_type": "payment_plan", "field": "due_date", "operator": "older_than_days", "value": 1},
                ],
                "steps": [
                    {
                        "key": "agent_collect",
                        "kind": "agent",
                        "title": "Agent 核对回款并起草催收跟进",
                        "goal": (
                            "查询该回款计划所属合同、已入账回款与近期客户沟通，"
                            "给出催收要点、依据与待确认的催收跟进任务草稿。"
                        ),
                        "tools": ["query_records", "get_timeline", "search_content"],
                        "output_type": "conclusion_evidence_draft",
                        "max_steps": 6,
                        "cost_limit": 0.50,
                    }
                ],
                "recipients": ["contract_owner", "customer_members"],
                "confirmers": ["contract_owner"],
                "allowed_writes": ["follow_up_task"],
            },
        },
        {
            "key": "contract_approval_notify",
            "category": "business",
            "name": "合同审批通过通知",
            "summary": "合同审批终审通过后自动触发，秒级发送飞书卡片通知财务与合同负责人，留存完整运行记录。",
            "trigger_summary": "CRM 业务事件 · 审批通过",
            "action_summary": "固定通知 · 飞书通知财务与合同负责人",
            "default_name": "合同审批通过通知",
            "default_config": {
                "schema_version": 1,
                "object_type": "approval",
                "trigger": {"kind": "event", "event_types": ["approval_approved"]},
                "conditions": [
                    {"object_type": "approval", "field": "business_type", "operator": "in", "value": ["CONTRACT"]},
                ],
                "steps": [
                    {
                        "key": "fixed_notify",
                        "kind": "fixed_notify",
                        "title": "发送合同审批通过通知",
                        "message_template": "合同审批已通过，请财务与合同负责人跟进后续签署及回款计划安排。",
                    }
                ],
                "recipients": ["finance", "contract_owner"],
                "confirmers": [],
                "allowed_writes": [],
            },
        },
        {
            "key": "weekly_customer_brief",
            "category": "business",
            "name": "周度客户简报",
            "summary": "每周一按负责人汇总其名下有在谈商机、逾期回款或本周有跟进的客户，每人发送 1 条结构化周报卡片。",
            "trigger_summary": "每周一 09:00 · 按负责人汇总",
            "action_summary": "Agent 分析 · 每位负责人 1 条飞书周报卡片",
            "default_name": "周度客户简报",
            "default_config": {
                "schema_version": 1,
                "object_type": "customer",
                "trigger": {"kind": "schedule", "frequency": "weekly", "weekday": 0, "time": "09:00"},
                "conditions": [
                    {"object_type": "customer", "field": "status", "operator": "in", "value": ["FOLLOWING", "WON"]},
                ],
                "steps": [
                    {
                        "key": "agent_brief",
                        "kind": "agent",
                        "title": "Agent 汇总本周重点客户进展",
                        "goal": (
                            "按负责人汇总其名下本周有动态、有跟进中商机或有逾期回款的"
                            "客户进展与风险，输出精炼周度简报与依据。"
                        ),
                        "tools": ["query_records", "aggregate", "get_timeline"],
                        "output_type": "conclusion_evidence_draft",
                        "max_steps": 6,
                        "cost_limit": 0.50,
                    }
                ],
                "recipients": ["owner"],
                "confirmers": [],
                "allowed_writes": [],
            },
        },
        {
            "key": "scheduled_reminder",
            "category": "base",
            "name": "定时提醒（基础配置）",
            "summary": (
                "承接 7 类业务对象（业务旅程、商机、客户、线索、跟进任务、审批、回款计划）"
                "的按条件定时飞书提醒。"
            ),
            "trigger_summary": "每天定时 · 7 类对象可选",
            "action_summary": "固定通知 · 飞书提醒 · 日期锚点去重",
            "default_name": "定时提醒",
            "default_config": {
                "schema_version": 1,
                "object_type": "opportunity",
                "trigger": {"kind": "schedule", "frequency": "daily", "time": "09:00"},
                "conditions": [
                    {"object_type": "opportunity", "field": "status", "operator": "in", "value": ["FOLLOWING"]},
                    {
                        "object_type": "opportunity",
                        "field": "current_stage_entered_at",
                        "operator": "older_than_days",
                        "value": 7,
                    },
                ],
                "steps": [
                    {
                        "key": "notify_step",
                        "kind": "fixed_notify",
                        "title": "定时提醒通知",
                        "message_template": "{商机名称}在{当前阶段}已停留 {天数} 天，请及时跟进。",
                    }
                ],
                "recipients": ["owner"],
                "confirmers": [],
                "allowed_writes": [],
            },
        },
    ]


def get_template(template_key: str) -> dict[str, Any] | None:
    for item in list_templates():
        if item["key"] == template_key:
            return item
    return None


def automation_catalog_payload() -> dict[str, Any]:
    return {
        "objects": object_condition_catalog(),
        "events": list(CRM_EVENT_TYPES),
        "tools": list(READ_ONLY_TOOLS),
        "recipients": list(RECIPIENT_TOKENS),
        "actions": action_catalog_payload(),
        "schedule_times": sorted(VALID_SCHEDULE_TIMES),
        "weekdays": [{"value": k, "label": v} for k, v in WEEKDAY_LABELS.items()],
    }


def _valid_recipient_token(token: str) -> bool:
    if token in RECIPIENT_LABELS:
        return True
    return (token.startswith("user:") and token[5:].isdigit()) or (token.startswith("role:") and token[5:].isdigit())


def validate_automation_config(template_key: str, config: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if template_key not in TEMPLATE_KEYS:
        errors.append(f"未知自动化模板：{template_key}")
    if not isinstance(config, dict):
        return ["配置必须是对象"]

    object_type = str(config.get("object_type") or "")
    if object_type not in OBJECTS:
        errors.append("请选择有效的业务对象类型")

    trigger = config.get("trigger")
    if not isinstance(trigger, dict):
        errors.append("缺少触发配置")
    else:
        kind = str(trigger.get("kind") or "")
        if kind == "schedule":
            freq = str(trigger.get("frequency") or "daily")
            if freq not in {"daily", "weekly"}:
                errors.append("定时频率仅支持每日或每周")
            if freq == "weekly":
                weekday = trigger.get("weekday")
                if not isinstance(weekday, int) or weekday not in WEEKDAY_LABELS:
                    errors.append("每周定时必须选择周一至周日")
            time_str = str(trigger.get("time") or "")
            if time_str not in VALID_SCHEDULE_TIMES:
                errors.append("执行时间须为整点或半点（00:00–23:30）")
        elif kind == "event":
            event_types = trigger.get("event_types")
            if not isinstance(event_types, list) or not event_types:
                errors.append("业务事件触发至少选择一项 CRM 事件")
            elif any(str(et) not in CRM_EVENT_LABELS for et in event_types):
                errors.append("包含不支持的 CRM 事件类型")
        elif kind == "manual":
            pass
        else:
            errors.append("触发方式仅支持定时、CRM 事件或手动")

    conditions = config.get("conditions")
    if conditions is not None:
        if not isinstance(conditions, list):
            errors.append("条件必须是列表")
        else:
            for idx, cond in enumerate(conditions):
                if not isinstance(cond, dict):
                    errors.append(f"第 {idx + 1} 条条件格式无效")
                    continue
                op = str(cond.get("operator") or "")
                if op not in OPERATORS:
                    errors.append(f"第 {idx + 1} 条条件操作符不受支持")
                if op in {"older_than_days", "due_in_days"}:
                    val = cond.get("value")
                    if not isinstance(val, int) or val < 0 or val > 3650:
                        errors.append(f"第 {idx + 1} 条日期条件天数须在 0–3650 之间")

    steps = config.get("steps")
    if not isinstance(steps, list) or not (1 <= len(steps) <= 3):
        errors.append("执行步骤需配置 1 到 3 步")
    else:
        for idx, step in enumerate(steps):
            if not isinstance(step, dict):
                errors.append(f"第 {idx + 1} 步格式无效")
                continue
            skind = str(step.get("kind") or "")
            if skind == "agent":
                goal = str(step.get("goal") or "").strip()
                if not goal:
                    errors.append(f"第 {idx + 1} 步 Agent 目标说明不能为空")
                tools = step.get("tools")
                if not isinstance(tools, list) or not tools:
                    errors.append("至少选一个只读工具")
                elif any(str(t) not in READ_ONLY_TOOL_KEYS for t in tools):
                    errors.append("包含未开放的工具（Agent 步骤仅允许 7 个只读工具）")
                max_steps = step.get("max_steps", 6)
                if not isinstance(max_steps, int) or not (1 <= max_steps <= 12):
                    errors.append("单次最大步数须在 1–12 之间")
                cost_limit = step.get("cost_limit", 0.50)
                if not isinstance(cost_limit, (int, float)) or cost_limit <= 0 or cost_limit > 50:
                    errors.append("单次成本上限须大于 0 且不超过 50 元")
            elif skind == "fixed_notify":
                tpl = str(step.get("message_template") or "")
                if template_key == "scheduled_reminder" and object_type in OBJECTS and tpl:
                    allowed_vars = OBJECTS[object_type]["fields"]
                    unknown = [v for v in _TEMPLATE_VAR_RE.findall(tpl) if v not in allowed_vars]
                    if unknown:
                        errors.append(f"消息模板包含未知变量：{'、'.join(unknown)}")
            else:
                errors.append(f"第 {idx + 1} 步类型仅支持固定通知或 Agent 分析")

    recipients = config.get("recipients")
    if not isinstance(recipients, list) or not recipients:
        errors.append("至少选择一位通知接收人")
    elif any(not isinstance(item, str) or not _valid_recipient_token(item) for item in recipients):
        errors.append("包含无效的通知接收人配置")

    confirmers = config.get("confirmers", [])
    if not isinstance(confirmers, list):
        errors.append("确认人必须是列表")
    elif any(not isinstance(item, str) or not _valid_recipient_token(item) for item in confirmers):
        errors.append("包含无效的确认人配置")

    allowed_writes = config.get("allowed_writes", [])
    if not isinstance(allowed_writes, list):
        errors.append("允许确认写入动作必须是列表")
    else:
        for wkey in allowed_writes:
            if str(wkey) not in ALLOWED_CONFIRM_WRITE_KEYS:
                errors.append(f"动作「{wkey}」不在首版允许确认写入范围内")
        if allowed_writes and not confirmers:
            errors.append("勾选了需要确认的写入动作时，必须配置确认人")

    return errors


def _format_recipient_token(token: str) -> str:
    if token in RECIPIENT_LABELS:
        return RECIPIENT_LABELS[token]
    if token.startswith("role:"):
        return f"指定角色(#{token[5:]})"
    if token.startswith("user:"):
        return f"指定成员(#{token[5:]})"
    return token


def describe_automation_config(config: dict[str, Any]) -> str:
    """Build deterministic one-sentence Chinese rule description from config_json."""
    object_type = str(config.get("object_type") or "")
    obj_label = OBJECTS.get(object_type, {}).get("label", object_type or "业务对象")
    trigger = config.get("trigger") or {}
    tkind = str(trigger.get("kind") or "schedule")
    if tkind == "schedule":
        freq = str(trigger.get("frequency") or "daily")
        time_str = str(trigger.get("time") or "09:00")
        if freq == "weekly":
            day = WEEKDAY_LABELS.get(int(trigger.get("weekday") or 0), "周一")
            trigger_text = f"当每{day} {time_str} 到达时"
        else:
            trigger_text = f"当每天 {time_str} 到达时"
    elif tkind == "event":
        ev_names = [CRM_EVENT_LABELS.get(str(e), str(e)) for e in (trigger.get("event_types") or [])]
        trigger_text = f"当发生「{'/'.join(ev_names) or 'CRM 事件'}」时"
    else:
        trigger_text = "当手动触发运行时"

    cond_parts: list[str] = []
    status_labels = V2_STATUSES.get(object_type, {})
    date_labels = V2_DATE_FIELDS.get(object_type, {})
    owner_labels = V2_OWNER_FIELDS.get(object_type, {})
    extra_meta = V2_EXTRA_FIELDS.get(object_type, {})
    for cond in config.get("conditions") or []:
        if not isinstance(cond, dict):
            continue
        field = str(cond.get("field") or "")
        op = str(cond.get("operator") or "")
        val = cond.get("value")
        if field == "status" and isinstance(val, list):
            names = [status_labels.get(str(v), str(v)) for v in val]
            cond_parts.append(f"{obj_label}状态属于{'/'.join(names)}")
        elif field in extra_meta and op == "in" and isinstance(val, list):
            opt_map = {o["value"]: o["label"] for o in extra_meta[field].get("options", [])}
            names = [opt_map.get(str(v), str(v)) for v in val]
            cond_parts.append(f"{extra_meta[field]['label']}为{'/'.join(names)}")
        elif op == "older_than_days":
            flabel = date_labels.get(field) or extra_meta.get(field, {}).get("label", field)
            cond_parts.append(f"{flabel}已过去至少 {val} 天")
        elif op == "due_in_days":
            flabel = date_labels.get(field, field)
            cond_parts.append(f"{flabel}到期前 {val} 天起（含逾期）")
        elif op == "is_empty":
            flabel = extra_meta.get(field, {}).get("label", field)
            cond_parts.append(f"{flabel}为空")
        elif op == "not_empty":
            flabel = owner_labels.get(field, field)
            cond_parts.append(f"{flabel}不为空")

    steps = config.get("steps") or []
    has_agent = any(isinstance(s, dict) and s.get("kind") == "agent" for s in steps)
    rec_names = [_format_recipient_token(str(r)) for r in (config.get("recipients") or [])]
    action_text = f"{'由 Agent 分析并' if has_agent else ''}通知{'、'.join(rec_names) or '相关人员'}"

    write_labels = {
        "customer_activity": "新增客户动态",
        "follow_up_task": "新建跟进任务",
        "contact_supplement": "补充联系人资料",
    }
    writes = [write_labels[w] for w in (config.get("allowed_writes") or []) if w in write_labels]
    if writes:
        action_text += f"，经确认后{'、'.join(writes)}"

    if cond_parts:
        return f"{trigger_text}，如果{'且'.join(cond_parts)}，那么{action_text}。"[:500]
    return f"{trigger_text}，{action_text}。"[:500]
