# ruff: noqa: RUF001 -- Chinese labels, redaction patterns, and context headers.
"""Financial-redacted whole-customer context builder for AI customer long-term note refinement (CRM-329).

Hard security boundary:
- NEVER queries or serializes financial amount columns (Opportunity.total_amount / actual_amount / unit_price,
  Contract.total_amount / standard_unit_price / total_paid_amount, PaymentPlan.planned_amount,
  PaymentRecord.actual_amount, InvoiceApplication.amount).
- Fulfillment records contribute ONLY business status (e.g., 已签约, 回款中, 已回款完成, 已开票).
- Free-text sources (activities, discussions, notes, contact remarks) pass through deterministic
  financial-amount redaction that strips currency/money figures while preserving non-monetary business
  metrics (headcounts, durations, percentages, installment ratios, document numbers, scores, versions).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

from app.crud.collaboration_note import collaboration_note_crud
from app.models.collaboration_note import CollaborationNote
from app.models.contract import Contract, ContractStatus, PaymentStatus
from app.models.customer import Contact, Customer
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import (
    CustomerDealJourney,
    CustomerDealJourneyEvent,
    DealJourneyStatus,
)
from app.models.internal_discussion import InternalDiscussion
from app.models.invoice import InvoiceApplication, InvoiceApplicationStatus
from app.models.opportunity import Opportunity
from app.models.sales_commitment import (
    FollowUpTask,
    FollowUpTaskBusinessType,
    FollowUpTaskCompletionMode,
    FollowUpTaskStatus,
)
from app.models.user import User
from app.services.customer_activity_kinds import get_activity_kind_meta
from app.services.customer_activity_meeting_markdown import strip_internal_action_ids
from app.services.industry_display_service import industry_display_service

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

REDACTED_AMOUNT_TOKEN = "（具体金额已隐去）"

_MAX_CONTACTS = 30
_MAX_JOURNEYS = 20
_MAX_JOURNEY_EVENTS = 10
_MAX_ACTIVITIES = 50
_MAX_DISCUSSIONS = 30
_MAX_ITEM_CHARS = 1200

_CUSTOMER_STATUS_LABELS: dict[int, str] = {
    0: "跟进中",
    1: "已赢单",
    2: "已输单",
    3: "已失效",
}
_JOURNEY_STATUS_LABELS: dict[str, str] = {
    DealJourneyStatus.ACTIVE: "推进中",
    DealJourneyStatus.WON: "已赢单",
    DealJourneyStatus.LOST: "已输单",
    DealJourneyStatus.COMPLETED: "已完成（回款闭环）",
    DealJourneyStatus.ARCHIVED: "已归档",
}
_CONTRACT_STATUS_LABELS: dict[str, str] = {
    ContractStatus.DRAFT: "草稿",
    ContractStatus.PENDING_REVIEW: "审批中",
    ContractStatus.SIGNED: "已签约",
    ContractStatus.EFFECTIVE: "已生效",
    ContractStatus.EXPIRED: "已过期",
    ContractStatus.TERMINATED: "已终止",
    ContractStatus.REVOKED: "已撤销",
}
_PAYMENT_STATUS_LABELS: dict[str, str] = {
    PaymentStatus.UNPAID: "未回款",
    PaymentStatus.PARTIAL: "回款中",
    PaymentStatus.COMPLETED: "已回款完成",
    PaymentStatus.OVERDUE: "存在逾期回款",
}
_PURCHASE_TYPE_LABELS: dict[str, str] = {
    "NEW": "新购",
    "RENEWAL": "续购",
    "EXPANSION": "增购",
}
_LICENSE_TYPE_LABELS: dict[str, str] = {
    "SUBSCRIPTION": "订阅制",
    "PERPETUAL": "买断制",
    "TRIAL": "试用版",
    "OFFICIAL": "正式版",
}
_ENTITY_TYPE_LABELS: dict[str, str] = {
    "CUSTOMER": "客户讨论",
    "DEAL_JOURNEY": "旅程讨论",
    "OPPORTUNITY": "商机讨论",
    "CONTRACT": "合同讨论",
}

# ---------------------------------------------------------------------------
# Deterministic financial-amount detection & redaction
# ---------------------------------------------------------------------------

_NUM_RANGE = r"\d[\d,]*(?:\.\d+)?(?:\s*[-~～至到]\s*\d[\d,]*(?:\.\d+)?)?"
_NON_MONEY_UNIT_AFTER_WAN = (
    r"(?:人|用户|名|位|条|次|并发|QPS|日活|月活|DAU|MAU|台|套|件|吨|"
    r"平米|平方米|公里|米|小时|天|个|份|家|所|座|辆|字|行|帧|像素|倍|分)"
)
_NON_MONEY_SUFFIX = (
    r"(?:%|％|月|日|号|天|周|年|期|笔|次|个|人|户|台|套|条|项|分|级|%|[-~～]\d)"
)

# 1. Explicit currency symbol/code + number (e.g. ¥860,000, ￥86万, $120k, RMB 50万, 人民币30万元)
_CURRENCY_PREFIX_RE = re.compile(
    rf"(?:¥|￥|\$|RMB|CNY|USD|人民币)\s*{_NUM_RANGE}"
    r"\s*(?:亿元|亿|万元|万|千元|千|元|块钱|块|[kKwWmM])?(?:/[人年套台月天次户])?",
    re.IGNORECASE,
)

# 2. Financial keyword + connector + amount with currency/unit OR >=3-digit/comma/decimal figure
_FIN_KEYWORD = (
    r"(?:合同总金额|合同金额|合同总价|成交金额|成交总价|成交价|预计成交金额|预计总金额|预计金额|"
    r"总金额|总价|最终报价|报价金额|报价|标准单价|单价|均价|客单价|"
    r"回款金额|累计回款|已回款|待回款|回款|尾款|首付款|首款|欠款|未收款|"
    r"开票金额|发票金额|开票|预算金额|年度预算|预算|年费|服务费|实施费|授权费|采购费|"
    r"折扣价|底价|费用|价格|毛利|违约金金额)"
)
_FIN_CONN = r"\s*(?:为|是|约计|约为|约合|约|大约|大概|达|达到|在|[:：=])?\s*"
_FIN_KEYWORD_WITH_UNIT_RE = re.compile(
    rf"({_FIN_KEYWORD}){_FIN_CONN}"
    rf"(?:¥|￥|\$|RMB|CNY|USD|人民币)?\s*{_NUM_RANGE}"
    r"\s*(?:亿元|亿|万元|万|千元|千|元|块钱|块|[kKwWmM])(?:/[人年套台月天次户])?"
    rf"(?!{_NON_MONEY_UNIT_AFTER_WAN})",
)
_FIN_KEYWORD_BARE_NUM_RE = re.compile(
    rf"({_FIN_KEYWORD}){_FIN_CONN}"
    r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{3,}(?:\.\d+)?|\d+\.\d+)"
    rf"(?!\s*{_NON_MONEY_SUFFIX})",
)

# 3. Standalone number + unambiguous currency unit (万元/元/人民币/美元/块钱/亿元)
_MONEY_UNIT_RE = re.compile(
    rf"(?<![A-Za-z0-9_.]){_NUM_RANGE}"
    r"\s*(?:万元|万人民币|元人民币|亿元|人民币|美元|美金|块钱|元(?:/[人年套台月天次户])?)",
)

# 4. Standalone number + 万 (not followed by non-monetary quantity nouns like 万人/万条/万并发)
_WAN_MONEY_RE = re.compile(
    rf"(?<![A-Za-z0-9_.]){_NUM_RANGE}\s*万(?!{_NON_MONEY_UNIT_AFTER_WAN})",
)

# 5. Standalone number + w/W currency slang in Chinese context (e.g. 报价86w, 约50W)
_W_SLANG_RE = re.compile(
    rf"(?<=[\u4e00-\u9fff\s（(：:,，]){_NUM_RANGE}\s*[wW](?![A-Za-z0-9_瓦])",
)

# Collapse repeated placeholders.
_MULTI_REDACT_RE = re.compile(rf"(?:{re.escape(REDACTED_AMOUNT_TOKEN)}\s*){{2,}}")


def redact_financial_amounts(text: str | None) -> tuple[str, int]:
    """Deterministically redact financial amount expressions while keeping normal business metrics.

    Returns ``(sanitized_text, redaction_count)``.
    """
    if not text:
        return "", 0
    result = text
    total = 0

    result, n = _CURRENCY_PREFIX_RE.subn(REDACTED_AMOUNT_TOKEN, result)
    total += n

    result, n = _FIN_KEYWORD_WITH_UNIT_RE.subn(rf"\1{REDACTED_AMOUNT_TOKEN}", result)
    total += n

    result, n = _FIN_KEYWORD_BARE_NUM_RE.subn(rf"\1{REDACTED_AMOUNT_TOKEN}", result)
    total += n

    result, n = _MONEY_UNIT_RE.subn(REDACTED_AMOUNT_TOKEN, result)
    total += n

    result, n = _WAN_MONEY_RE.subn(REDACTED_AMOUNT_TOKEN, result)
    total += n

    result, n = _W_SLANG_RE.subn(REDACTED_AMOUNT_TOKEN, result)
    total += n

    if total > 0:
        result = _MULTI_REDACT_RE.sub(REDACTED_AMOUNT_TOKEN, result)
    return result, total


def contains_financial_amount(text: str | None) -> bool:
    if not text:
        return False
    _, count = redact_financial_amounts(text)
    return count > 0


def _clip(text: str, max_chars: int = _MAX_ITEM_CHARS) -> str:
    cleaned = text.strip()
    if len(cleaned) <= max_chars:
        return cleaned
    return f"{cleaned[: max_chars - 1].rstrip()}…"


@dataclass(frozen=True)
class CustomerNoteContextStats:
    activity_count: int = 0
    journey_count: int = 0
    discussion_count: int = 0
    absorbed_legacy_deal_note_ids: tuple[int, ...] = ()
    absorbed_manual_version: int | None = None

    def to_json(self) -> str:
        return json.dumps(
            {
                "activity_count": self.activity_count,
                "journey_count": self.journey_count,
                "discussion_count": self.discussion_count,
                "absorbed_legacy_deal_note_ids": list(self.absorbed_legacy_deal_note_ids),
                "absorbed_manual_version": self.absorbed_manual_version,
            },
            ensure_ascii=False,
        )


@dataclass(frozen=True)
class CustomerLongTermNoteContext:
    team_id: int
    customer_id: int
    customer_name: str
    rendered_prompt_context: str
    stats: CustomerNoteContextStats
    has_substantive_context: bool
    current_note_version: int = 0
    current_note_title: str = ""
    current_note_content: str = ""
    latest_manual_version: int | None = None
    legacy_deal_note_ids: tuple[int, ...] = field(default_factory=tuple)


class CollaborationNoteAIContextService:
    """Assembles a complete, bounded, strictly amount-free customer snapshot for AI note refinement."""

    def has_refine_context(self, db: Session, *, team_id: int, customer_id: int) -> bool:
        """True iff customer has >=1 activity, journey, discussion, legacy deal note, or existing note content."""
        if (
            db.query(CustomerActivity.id)
            .filter(
                CustomerActivity.team_id == team_id,
                CustomerActivity.customer_id == customer_id,
            )
            .limit(1)
            .first()
            is not None
        ):
            return True
        if (
            db.query(CustomerDealJourney.id)
            .filter(
                CustomerDealJourney.team_id == team_id,
                CustomerDealJourney.customer_id == customer_id,
            )
            .limit(1)
            .first()
            is not None
        ):
            return True
        if (
            db.query(InternalDiscussion.id)
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.customer_id == customer_id,
                InternalDiscussion.deleted_at.is_(None),
            )
            .limit(1)
            .first()
            is not None
        ):
            return True
        existing_notes = (
            db.query(CollaborationNote.content)
            .filter(
                CollaborationNote.team_id == team_id,
                CollaborationNote.customer_id == customer_id,
            )
            .all()
        )
        return any(bool((row[0] or "").strip()) for row in existing_notes)

    def build_context(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
    ) -> CustomerLongTermNoteContext:
        customer = (
            db.query(Customer)
            .filter(Customer.team_id == team_id, Customer.id == customer_id)
            .first()
        )
        if customer is None:
            raise ValueError("客户不存在")

        customer_name = str(customer.account_name or f"客户#{customer_id}")

        # 1. Customer profile (non-financial columns only)
        owner_name = self._resolve_user_name(db, customer.owner_id)
        profile_lines = [
            f"- 客户名称：{customer_name}",
            f"- 客户状态：{_CUSTOMER_STATUS_LABELS.get(int(customer.status or 0), '跟进中')}",
        ]
        if customer.industry:
            industry_label = industry_display_service.display_name(db, str(customer.industry))
            if industry_label:
                profile_lines.append(f"- 所属行业：{industry_label}")
        if customer.city:
            profile_lines.append(f"- 所在城市：{customer.city}")
        if customer.company_scale:
            profile_lines.append(f"- 公司规模：{customer.company_scale}")
        if customer.source:
            profile_lines.append(f"- 客户来源：{customer.source}")
        if owner_name:
            profile_lines.append(f"- 客户负责人：{owner_name}")
        if customer.license_type:
            lic_label = _LICENSE_TYPE_LABELS.get(str(customer.license_type), str(customer.license_type))
            lic_detail = f"{lic_label}"
            if customer.license_authorized_users:
                lic_detail += f"（授权 {customer.license_authorized_users} 人）"
            if customer.license_is_permanent:
                lic_detail += "，永久授权"
            elif customer.license_expiry_date:
                lic_detail += f"，到期日 {customer.license_expiry_date}"
            profile_lines.append(f"- 当前授权状态：{lic_detail}")
        if customer.loss_reason:
            safe_loss, _ = redact_financial_amounts(str(customer.loss_reason))
            profile_lines.append(f"- 历史输单原因：{safe_loss}")

        # 2. Contacts & decision chain
        contacts = (
            db.query(Contact)
            .filter(Contact.team_id == team_id, Contact.customer_id == customer_id)
            .order_by(Contact.is_decision_maker.desc(), Contact.is_primary.desc(), Contact.id.asc())
            .limit(_MAX_CONTACTS)
            .all()
        )
        contact_id_to_name = {int(c.id): str(c.name) for c in contacts}
        contact_lines: list[str] = []
        for c in contacts:
            tags: list[str] = []
            if c.position:
                tags.append(str(c.position))
            if int(c.is_decision_maker or 0) == 1:
                tags.append("关键决策人")
            if int(c.is_primary or 0) == 1:
                tags.append("主联系人")
            if c.reports_to and int(c.reports_to) in contact_id_to_name:
                tags.append(f"汇报给 {contact_id_to_name[int(c.reports_to)]}")
            tag_str = f"（{' / '.join(tags)}）" if tags else ""
            remark_str = ""
            if c.remark:
                safe_remark, _ = redact_financial_amounts(str(c.remark))
                remark_str = f"：{_clip(safe_remark, 200)}"
            contact_lines.append(f"- {c.name}{tag_str}{remark_str}")

        # 3. Deal Journeys + non-financial Opportunity & Contract/Payment/Invoice statuses
        journeys = (
            db.query(CustomerDealJourney)
            .filter(
                CustomerDealJourney.team_id == team_id,
                CustomerDealJourney.customer_id == customer_id,
            )
            .order_by(CustomerDealJourney.last_event_at.desc(), CustomerDealJourney.id.desc())
            .limit(_MAX_JOURNEYS)
            .all()
        )
        total_journey_count = (
            db.query(CustomerDealJourney.id)
            .filter(
                CustomerDealJourney.team_id == team_id,
                CustomerDealJourney.customer_id == customer_id,
            )
            .count()
        )
        journey_lines = self._build_journey_lines(db, team_id=team_id, customer_id=customer_id, journeys=journeys)

        # 4. Formal Customer Activities (latest 50, ordered chronologically for narrative)
        total_activity_count = (
            db.query(CustomerActivity.id)
            .filter(
                CustomerActivity.team_id == team_id,
                CustomerActivity.customer_id == customer_id,
            )
            .count()
        )
        activities_desc = (
            db.query(CustomerActivity)
            .filter(
                CustomerActivity.team_id == team_id,
                CustomerActivity.customer_id == customer_id,
            )
            .order_by(CustomerActivity.occurred_at.desc(), CustomerActivity.id.desc())
            .limit(_MAX_ACTIVITIES)
            .all()
        )
        activities = list(reversed(activities_desc))
        journey_name_by_id = {int(j.id): str(j.name) for j in journeys}
        activity_lines = self._build_activity_lines(db, activities=activities, journey_name_by_id=journey_name_by_id)

        # 5. Internal Discussions (latest 30 non-deleted across customer & sub-entities)
        total_discussion_count = (
            db.query(InternalDiscussion.id)
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.customer_id == customer_id,
                InternalDiscussion.deleted_at.is_(None),
            )
            .count()
        )
        discussions_desc = (
            db.query(InternalDiscussion)
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.customer_id == customer_id,
                InternalDiscussion.deleted_at.is_(None),
            )
            .order_by(InternalDiscussion.created_time.desc(), InternalDiscussion.id.desc())
            .limit(_MAX_DISCUSSIONS)
            .all()
        )
        discussions = list(reversed(discussions_desc))
        discussion_lines = self._build_discussion_lines(db, discussions=discussions)

        # 5b. Completed Path-2 internal collaboration todo notes (strictly financial-redacted)
        completed_todo_lines = self._build_completed_todo_note_lines(
            db, team_id=team_id, customer_id=customer_id
        )

        # 6. Current customer note + latest MANUAL version (to preserve manual insights)
        current_note = collaboration_note_crud.get_customer_note(
            db, team_id=team_id, customer_id=customer_id
        )
        current_version = int(current_note.version) if current_note is not None else 0
        current_title = str(current_note.title or "") if current_note is not None else ""
        current_content = str(current_note.content or "") if current_note is not None else ""
        safe_current_content, _ = redact_financial_amounts(current_content)

        latest_manual_version_num: int | None = None
        manual_note_block = ""
        if current_note is not None:
            latest_manual = collaboration_note_crud.get_latest_manual_version(
                db, team_id=team_id, note_id=int(current_note.id)
            )
            if latest_manual is not None:
                latest_manual_version_num = int(latest_manual.version)
                safe_manual_content, _ = redact_financial_amounts(str(latest_manual.content or ""))
                if safe_manual_content.strip():
                    manual_note_block = (
                        f"（最近人工微调版本 v{latest_manual_version_num}，请优先保留其中合理的人工补充要点，"
                        "除非已被更新的客观业务事实明确推翻）：\n"
                        f"{_clip(safe_manual_content, 4000)}"
                    )

        # 7. Legacy DEAL_JOURNEY notes (absorbed once on first AI refine, never re-injected afterwards)
        legacy_deal_note_ids: list[int] = []
        legacy_note_lines: list[str] = []
        should_absorb_legacy = current_note is None or current_note.legacy_deal_notes_absorbed_at is None
        if should_absorb_legacy:
            legacy_rows = collaboration_note_crud.list_deal_notes_by_customer(
                db, team_id=team_id, customer_id=customer_id
            )
            for row in legacy_rows:
                raw = (row.content or "").strip()
                if not raw:
                    continue
                legacy_deal_note_ids.append(int(row.id))
                j_name = (
                    journey_name_by_id.get(int(row.deal_journey_id), f"旅程#{row.deal_journey_id}")
                    if row.deal_journey_id is not None
                    else "历史旅程"
                )
                safe_legacy, _ = redact_financial_amounts(raw)
                legacy_note_lines.append(
                    f"#### 历史大单协作笔记（{j_name} · {row.title or '无标题'}）\n"
                    f"{_clip(safe_legacy, 2000)}"
                )

        sections: list[str] = [
            "## 客户基础档案（已隐去所有财务金额）\n" + "\n".join(profile_lines),
        ]
        if contact_lines:
            sections.append("## 联系人与决策链\n" + "\n".join(contact_lines))
        if journey_lines:
            sections.append(
                f"## 业务旅程与商机/履约进展（共 {total_journey_count} 条，仅含业务状态，不含任何金额）\n"
                + "\n".join(journey_lines)
            )
        if activity_lines:
            sections.append(
                f"## 正式客户跟进与会议纪要（共 {total_activity_count} 条，展示最近 {len(activity_lines)} 条）\n"
                + "\n".join(activity_lines)
            )
        if discussion_lines:
            sections.append(
                f"## 内部讨论记录（共 {total_discussion_count} 条，展示最近 {len(discussion_lines)} 条）\n"
                + "\n".join(discussion_lines)
            )
        if completed_todo_lines:
            sections.append(
                f"## 跨角色协作完成备注（最近 {len(completed_todo_lines)} 条，已隐去所有财务金额）\n"
                + "\n".join(completed_todo_lines)
            )
        if safe_current_content.strip():
            sections.append(
                f"## 当前客户长期笔记（v{current_version}，标题：{current_title or '未命名'}）\n"
                f"{_clip(safe_current_content, 5000)}"
            )
        if manual_note_block and (
            latest_manual_version_num != current_version or not safe_current_content.strip()
        ):
            sections.append(f"## 最近人工补充记录\n{manual_note_block}")
        if legacy_note_lines:
            sections.append(
                "## 待首次融合的历史「大单协作笔记」（请提炼有价值的事实融入唯一长期笔记，切勿机械拼接）\n"
                + "\n\n".join(legacy_note_lines)
            )

        has_substantive = bool(
            total_activity_count > 0
            or total_journey_count > 0
            or total_discussion_count > 0
            or completed_todo_lines
            or legacy_deal_note_ids
            or safe_current_content.strip()
        )
        stats = CustomerNoteContextStats(
            activity_count=total_activity_count,
            journey_count=total_journey_count,
            discussion_count=total_discussion_count,
            absorbed_legacy_deal_note_ids=tuple(legacy_deal_note_ids),
            absorbed_manual_version=latest_manual_version_num,
        )
        return CustomerLongTermNoteContext(
            team_id=team_id,
            customer_id=customer_id,
            customer_name=customer_name,
            rendered_prompt_context="\n\n".join(sections),
            stats=stats,
            has_substantive_context=has_substantive,
            current_note_version=current_version,
            current_note_title=current_title,
            current_note_content=current_content,
            latest_manual_version=latest_manual_version_num,
            legacy_deal_note_ids=tuple(legacy_deal_note_ids),
        )

    def _resolve_user_name(self, db: Session, user_id_raw: str | int | None) -> str | None:
        if user_id_raw is None or not str(user_id_raw).isdigit():
            return None
        row = db.query(User.name).filter(User.id == int(user_id_raw)).first()
        return str(row[0]) if row and row[0] else None

    def _build_completed_todo_note_lines(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
    ) -> list[str]:
        from sqlalchemy import inspect as sa_inspect

        if not sa_inspect(db.connection()).has_table("crm_follow_up_tasks"):
            return []
        rows = (
            db.query(FollowUpTask)
            .filter(
                FollowUpTask.team_id == team_id,
                FollowUpTask.customer_id == customer_id,
                FollowUpTask.status == FollowUpTaskStatus.COMPLETED,
                FollowUpTask.completion_mode == FollowUpTaskCompletionMode.INTERNAL_NOTE,
                FollowUpTask.completion_note.isnot(None),
            )
            .order_by(FollowUpTask.completed_at.desc(), FollowUpTask.id.desc())
            .limit(20)
            .all()
        )
        lines: list[str] = []
        for row in reversed(rows):
            raw_note = (row.completion_note or "").strip()
            if not raw_note:
                continue
            safe_title, _ = redact_financial_amounts(str(row.title or ""))
            safe_note, _ = redact_financial_amounts(raw_note)
            biz_label = FollowUpTaskBusinessType.LABELS.get(str(row.business_type or ""), "协作待办")
            actor_name = self._resolve_user_name(db, row.completed_by or row.owner_id) or "同事"
            when = row.completed_at.strftime("%Y-%m-%d") if row.completed_at else ""
            lines.append(
                f"- [{when}] {biz_label} · {actor_name} 完成「{_clip(safe_title, 80)}」：{_clip(safe_note, 300)}"
            )
        return lines

    def _build_journey_lines(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        journeys: list[CustomerDealJourney],
    ) -> list[str]:
        if not journeys:
            return []

        journey_ids = [int(j.id) for j in journeys]
        opp_ids = [int(j.primary_opportunity_id) for j in journeys if j.primary_opportunity_id is not None]

        # Query ONLY non-financial columns of Opportunity (never total_amount / actual_amount / unit_price).
        opp_map: dict[int, tuple[object, ...]] = {}
        if opp_ids:
            opp_rows = (
                db.query(
                    Opportunity.id,
                    Opportunity.opportunity_number,
                    Opportunity.opportunity_name,
                    Opportunity.current_stage_name,
                    Opportunity.current_win_probability,
                    Opportunity.purchase_type,
                    Opportunity.license_type,
                    Opportunity.user_count,
                    Opportunity.expected_closing_date,
                    Opportunity.status,
                    Opportunity.loss_reason,
                )
                .filter(Opportunity.team_id == team_id, Opportunity.id.in_(opp_ids))
                .all()
            )
            for r in opp_rows:
                opp_map[int(r[0])] = tuple(r)

        # Query ONLY non-financial columns of Contract (never total_amount / standard_unit_price / total_paid_amount).
        contract_rows = (
            db.query(
                Contract.id,
                Contract.deal_journey_id,
                Contract.opportunity_id,
                Contract.contract_number,
                Contract.contract_name,
                Contract.status,
                Contract.payment_status,
                Contract.signing_date,
                Contract.effective_date,
                Contract.expiry_date,
            )
            .filter(
                Contract.team_id == team_id,
                Contract.customer_id == customer_id,
                Contract.deleted_at.is_(None),
            )
            .all()
        )
        contracts_by_journey: dict[int, list[tuple[object, ...]]] = {}
        opp_to_journey = {
            int(j.primary_opportunity_id): int(j.id)
            for j in journeys
            if j.primary_opportunity_id is not None
        }
        contract_ids: list[int] = []
        for c in contract_rows:
            cid = int(c[0])
            contract_ids.append(cid)
            jid = int(c[1]) if c[1] is not None else opp_to_journey.get(int(c[2]))
            if jid is not None:
                contracts_by_journey.setdefault(jid, []).append(tuple(c))

        # Query ONLY invoice status existence (never amount).
        issued_invoice_contract_ids: set[int] = set()
        if contract_ids:
            inv_rows = (
                db.query(InvoiceApplication.contract_id)
                .filter(
                    InvoiceApplication.team_id == team_id,
                    InvoiceApplication.contract_id.in_(contract_ids),
                    InvoiceApplication.status == InvoiceApplicationStatus.ISSUED,
                )
                .distinct()
                .all()
            )
            issued_invoice_contract_ids = {int(r[0]) for r in inv_rows if r[0] is not None}

        # Recent non-financial journey events.
        event_rows = (
            db.query(
                CustomerDealJourneyEvent.deal_journey_id,
                CustomerDealJourneyEvent.event_type,
                CustomerDealJourneyEvent.event_time,
                CustomerDealJourneyEvent.summary,
            )
            .filter(
                CustomerDealJourneyEvent.team_id == team_id,
                CustomerDealJourneyEvent.deal_journey_id.in_(journey_ids),
            )
            .order_by(CustomerDealJourneyEvent.event_time.desc(), CustomerDealJourneyEvent.id.desc())
            .all()
        )
        events_by_journey: dict[int, list[str]] = {}
        for jid_raw, ev_type, ev_time, ev_summary in event_rows:
            jid = int(jid_raw)
            bucket = events_by_journey.setdefault(jid, [])
            if len(bucket) >= _MAX_JOURNEY_EVENTS:
                continue
            safe_sum, _ = redact_financial_amounts(str(ev_summary or ev_type))
            dt_label = ev_time.strftime("%Y-%m-%d") if ev_time is not None else ""
            bucket.append(f"{dt_label} {safe_sum}".strip())

        lines: list[str] = []
        for j in journeys:
            jid = int(j.id)
            j_status = _JOURNEY_STATUS_LABELS.get(str(j.status), str(j.status))
            parts = [f"状态：{j_status}"]
            if j.primary_opportunity_id is not None and int(j.primary_opportunity_id) in opp_map:
                opp = opp_map[int(j.primary_opportunity_id)]
                _, opp_num, _opp_name, stage_name, win_prob, p_type, l_type, user_cnt, close_dt, _o_st, loss_rsn = opp
                if stage_name:
                    stage_desc = f"{stage_name}"
                    if win_prob is not None:
                        stage_desc += f"（赢率 {win_prob}%）"
                    parts.append(f"商机阶段：{stage_desc}")
                if opp_num:
                    parts.append(f"主商机：{opp_num}")
                meta_bits: list[str] = []
                if p_type:
                    meta_bits.append(_PURCHASE_TYPE_LABELS.get(str(p_type), str(p_type)))
                if l_type:
                    meta_bits.append(_LICENSE_TYPE_LABELS.get(str(l_type), str(l_type)))
                if user_cnt:
                    meta_bits.append(f"{user_cnt}人规模")
                if meta_bits:
                    parts.append("采购形态：" + "/".join(meta_bits))
                if close_dt:
                    parts.append(f"预计节点：{close_dt}")
                if loss_rsn:
                    safe_loss, _ = redact_financial_amounts(str(loss_rsn))
                    parts.append(f"输单原因：{safe_loss}")

            j_contracts = contracts_by_journey.get(jid, [])
            if j_contracts:
                c_summaries: list[str] = []
                for c in j_contracts:
                    c_id_raw, _, _, c_num, _c_name, c_st, pay_st, sign_dt, _eff_dt, _exp_dt = c
                    c_id = int(cast("int", c_id_raw))
                    c_label = _CONTRACT_STATUS_LABELS.get(str(c_st), str(c_st))
                    p_label = _PAYMENT_STATUS_LABELS.get(str(pay_st), str(pay_st))
                    inv_label = "、已开票" if c_id in issued_invoice_contract_ids else ""
                    sign_label = f"（签署日 {sign_dt}）" if sign_dt else ""
                    c_summaries.append(f"{c_num}：{c_label} / {p_label}{inv_label}{sign_label}")
                parts.append("履约状态：" + "；".join(c_summaries))

            j_events = events_by_journey.get(jid, [])
            if j_events:
                parts.append("关键节点：" + "；".join(reversed(j_events[:5])))

            lines.append(f"- **旅程「{j.name}」**：" + " | ".join(parts))
        return lines

    def _build_activity_lines(
        self,
        db: Session,
        *,
        activities: list[CustomerActivity],
        journey_name_by_id: dict[int, str],
    ) -> list[str]:
        if not activities:
            return []
        owner_ids = {int(a.owner_id) for a in activities if str(a.owner_id).isdigit()}
        owner_map: dict[str, str] = {}
        if owner_ids:
            for uid, uname in db.query(User.id, User.name).filter(User.id.in_(sorted(owner_ids))).all():
                owner_map[str(uid)] = str(uname)

        lines: list[str] = []
        for a in activities:
            kind_val = str(a.activity_kind)
            kind_label = get_activity_kind_meta(kind_val).get("label", kind_val)
            dt_label = a.occurred_at.strftime("%Y-%m-%d %H:%M") if a.occurred_at is not None else ""
            owner_label = owner_map.get(str(a.owner_id), "")
            journey_label = (
                f" · 旅程「{journey_name_by_id[int(a.deal_journey_id)]}」"
                if a.deal_journey_id is not None and int(a.deal_journey_id) in journey_name_by_id
                else ""
            )
            title_raw = cast("str | None", a.title) or ""
            summary_raw = cast("str | None", a.summary) or ""
            source_raw = cast("str | None", a.source_content) or ""
            body_raw = strip_internal_action_ids(summary_raw.strip() or source_raw.strip())
            safe_title, _ = redact_financial_amounts(title_raw.strip())
            safe_body, _ = redact_financial_amounts(body_raw)
            if not safe_title and not safe_body:
                continue
            header = f"[{dt_label}] {kind_label}"
            if owner_label:
                header += f"（{owner_label}）"
            header += journey_label
            if safe_title and safe_title != kind_label:
                header += f" · {safe_title}"
            lines.append(f"- {header}：{_clip(safe_body, _MAX_ITEM_CHARS)}")
        return lines

    def _build_discussion_lines(
        self,
        db: Session,
        *,
        discussions: list[InternalDiscussion],
    ) -> list[str]:
        if not discussions:
            return []
        author_ids = {int(d.author_id) for d in discussions}
        author_map: dict[int, str] = {}
        if author_ids:
            for uid, uname in db.query(User.id, User.name).filter(User.id.in_(sorted(author_ids))).all():
                author_map[int(uid)] = str(uname)

        lines: list[str] = []
        for d in discussions:
            safe_content, _ = redact_financial_amounts(str(d.content or ""))
            if not safe_content.strip():
                continue
            dt_label = d.created_time.strftime("%Y-%m-%d %H:%M") if d.created_time is not None else ""
            author = author_map.get(int(d.author_id), "团队成员")
            scope_lbl = _ENTITY_TYPE_LABELS.get(str(d.entity_type), "内部讨论")
            lines.append(f"- [{dt_label}] {author}（{scope_lbl}）：{_clip(safe_content, 600)}")
        return lines


collaboration_note_ai_context_service = CollaborationNoteAIContextService()
