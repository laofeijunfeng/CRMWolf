"""Server-enforced automation action risk catalogue (T5 / AD1).

Keys intentionally use colon-free snake_case so AST permission scanners never confuse action keys
with permission codes.
"""
# ruff: noqa: RUF001 -- Chinese user-facing descriptions use native punctuation.

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ActionLevel = Literal["auto", "confirm", "forbidden"]


@dataclass(frozen=True)
class AutomationActionSpec:
    key: str
    label: str
    level: ActionLevel
    description: str


AUTO_ACTIONS: tuple[AutomationActionSpec, ...] = (
    AutomationActionSpec(
        key="read_crm",
        label="读取 CRM 数据",
        level="auto",
        description="按自动化负责人权限调用已勾选的 7 个只读工具查询客户、商机、合同、回款与动态。",
    ),
    AutomationActionSpec(
        key="generate_draft",
        label="生成结论、证据与草稿",
        level="auto",
        description="基于工具查到的真实记录产出结论、依据与待确认草稿，不直接写 CRM。",
    ),
    AutomationActionSpec(
        key="send_feishu_notification",
        label="发送飞书卡片通知",
        level="auto",
        description="按配置的接收人发送飞书提醒卡片，并附查看运行详情或去确认链接。",
    ),
)

CONFIRM_WRITE_ACTIONS: tuple[AutomationActionSpec, ...] = (
    AutomationActionSpec(
        key="customer_activity",
        label="新增客户动态",
        level="confirm",
        description="经有写跟进权限的人确认后新增客户动态（走表单同路径保存原文并异步整理评分）。",
    ),
    AutomationActionSpec(
        key="follow_up_task",
        label="新建跟进任务",
        level="confirm",
        description="经有写跟进权限的人确认后在客户追踪下新建一条来源为自动化的跟进任务。",
    ),
    AutomationActionSpec(
        key="contact_supplement",
        label="补充联系人资料",
        level="confirm",
        description="经有联系人编辑权限的人确认后仅补全空缺字段或追加备注，不覆盖已有值。",
    ),
)

FORBIDDEN_ACTIONS: tuple[AutomationActionSpec, ...] = (
    AutomationActionSpec(
        key="mutate_contract_payment_invoice_approval",
        label="修改合同、回款、发票或审批状态",
        level="forbidden",
        description="财务与审批单据必须走既有审批流，自动化永不自动变更状态。",
    ),
    AutomationActionSpec(
        key="mutate_opportunity_stage_amount_score",
        label="修改商机金额、阶段或评分",
        level="forbidden",
        description="商机关键业务事实不可由自动化直接修改。",
    ),
    AutomationActionSpec(
        key="create_customer_or_delete_record",
        label="自动新建客户或删除业务数据",
        level="forbidden",
        description="自动化不自动新建客户、不创建线索，也绝不删除任何业务记录。",
    ),
)

ALL_ACTIONS: tuple[AutomationActionSpec, ...] = (
    *AUTO_ACTIONS,
    *CONFIRM_WRITE_ACTIONS,
    *FORBIDDEN_ACTIONS,
)

ACTION_BY_KEY: dict[str, AutomationActionSpec] = {spec.key: spec for spec in ALL_ACTIONS}
ALLOWED_CONFIRM_WRITE_KEYS: frozenset[str] = frozenset(spec.key for spec in CONFIRM_WRITE_ACTIONS)
FORBIDDEN_ACTION_KEYS: frozenset[str] = frozenset(spec.key for spec in FORBIDDEN_ACTIONS)


def is_confirm_write_allowed(write_key: str, configured_writes: list[str] | set[str]) -> bool:
    return write_key in ALLOWED_CONFIRM_WRITE_KEYS and write_key in configured_writes


def action_catalog_payload() -> dict[str, list[dict[str, str]]]:
    def _dump(items: tuple[AutomationActionSpec, ...]) -> list[dict[str, str]]:
        return [
            {
                "key": item.key,
                "label": item.label,
                "level": item.level,
                "description": item.description,
            }
            for item in items
        ]

    return {
        "auto": _dump(AUTO_ACTIONS),
        "confirm": _dump(CONFIRM_WRITE_ACTIONS),
        "forbidden": _dump(FORBIDDEN_ACTIONS),
    }
