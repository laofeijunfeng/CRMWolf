import type { Component } from 'vue'
import {
  ArrowRight,
  BadgeCheck,
  CalendarClock,
  CircleCheck,
  CirclePlus,
  CircleX,
  FileCheck,
  FileText,
  FileX,
  Receipt,
  ReceiptText,
  Trophy,
  Wallet
} from 'lucide-vue-next'
import type { CustomerActivityResponse } from '@/api/customerActivity'
import type { CustomerTimelineItem } from '@/api/customerTimeline'
import { getActivityPrimaryContent, getText, isActivityFailed, isActivityProcessing } from '@/utils/activityPrimaryContent'

/** `neutral` matches no tone rule, so `[data-tone]` falls back to the neutral status color. */
export type TimelineTone = 'neutral' | 'brand' | 'info' | 'success' | 'warning' | 'danger'

export interface TimelinePill {
  label: string
  tone: TimelineTone
}

export interface TimelineScoreBadge extends TimelinePill {
  /** Hover text: the score, or the invalid reason when the AI gave one. */
  hint: string
}

export interface TimelineStatusNotice {
  state: 'pending' | 'failed'
  text: string
}

export interface TimelineMonthGroup {
  /** `YYYY-MM` */
  key: string
  /** `YYYY 年 M 月` */
  label: string
  items: CustomerTimelineItem[]
}

export const JOURNEY_EVENT_LABELS: Record<string, string> = {
  opportunity_created: '新建商机',
  opportunity_approved: '审批通过',
  opportunity_stage_changed: '阶段推进',
  opportunity_won: '赢单',
  opportunity_lost: '输单',
  contract_created: '新建合同',
  contract_signed: '合同签署',
  contract_revoked: '合同撤销',
  payment_plan_created: '回款计划',
  payment_received: '登记回款',
  payment_confirmed: '回款确认',
  invoice_applied: '申请开票',
  invoice_issued: '完成开票'
}

/** Rail node color by business area: opportunity orange, contract indigo, money green; outcomes override. */
export const JOURNEY_EVENT_TONES: Record<string, TimelineTone> = {
  opportunity_created: 'warning',
  opportunity_approved: 'warning',
  opportunity_stage_changed: 'warning',
  opportunity_won: 'success',
  opportunity_lost: 'danger',
  contract_created: 'info',
  contract_signed: 'info',
  contract_revoked: 'danger',
  payment_plan_created: 'success',
  payment_received: 'success',
  payment_confirmed: 'success',
  invoice_applied: 'success',
  invoice_issued: 'success'
}

/** Type pill color: neutral unless the event is money received or a terminal win/loss. */
export const JOURNEY_EVENT_PILL_TONES: Record<string, TimelineTone> = {
  opportunity_won: 'success',
  opportunity_lost: 'danger',
  contract_revoked: 'danger',
  payment_received: 'success',
  payment_confirmed: 'success'
}

export const JOURNEY_EVENT_ICONS: Record<string, Component> = {
  opportunity_created: CirclePlus,
  opportunity_approved: BadgeCheck,
  opportunity_stage_changed: ArrowRight,
  opportunity_won: Trophy,
  opportunity_lost: CircleX,
  contract_created: FileText,
  contract_signed: FileCheck,
  contract_revoked: FileX,
  payment_plan_created: CalendarClock,
  payment_received: Wallet,
  payment_confirmed: CircleCheck,
  invoice_applied: Receipt,
  invoice_issued: ReceiptText
}

/** Type pill of a timeline activity: processing state wins over the activity category. */
export const getActivityTypePill = (activity: CustomerActivityResponse): TimelinePill => {
  if (isActivityProcessing(activity)) return { label: '整理中', tone: 'warning' }
  if (activity.processing_status === 'FAILED') return { label: '整理失败', tone: 'danger' }
  return { label: activity.activity_category === 'MEETING' ? '会议纪要' : '客户跟进', tone: 'brand' }
}

/** Effectiveness badge; `null` while not evaluated, failed, or unscored. */
export const getActivityScoreBadge = (activity: CustomerActivityResponse): TimelineScoreBadge | null => {
  if (activity.effectiveness_status === 'GENERATING') {
    return { tone: 'neutral', label: '评估中', hint: '正在评估客户跟进有效性' }
  }
  const score = activity.effectiveness_score
  if (activity.effectiveness_status !== 'COMPLETED' || typeof score !== 'number') return null
  if (activity.effectiveness_is_valid === true) {
    return { tone: 'success', label: String(score), hint: `有效客户跟进：${score} 分` }
  }
  // Invalid keeps the word, so the verdict does not rest on color alone.
  const reason = getText(activity.effectiveness_reason)
  return { tone: 'danger', label: `无效 ${score}`, hint: reason !== '' ? reason : `无效客户跟进：${score} 分` }
}

/** AI processing notice shown above an activity body; `null` once processing and scoring succeeded. */
export const getActivityStatusNotice = (activity: CustomerActivityResponse): TimelineStatusNotice | null => {
  if (isActivityProcessing(activity)) return { state: 'pending', text: 'AI 正在整理与评分…' }
  if (!isActivityFailed(activity)) return null
  return {
    state: 'failed',
    text: activity.processing_status === 'FAILED' ? '整理失败，已保留原文' : 'AI 评分失败，可重新整理'
  }
}

const LONG_FORM_MAX_CHARS = 320
const LONG_FORM_MAX_LINES = 8

/**
 * Long-form bodies (meeting notes, > 8 non-empty lines, > 320 chars) open the reading dialog
 * instead of expanding inline, so the timeline never needs a nested scroll box.
 */
export const isActivityLongForm = (activity: CustomerActivityResponse): boolean => {
  if (activity.activity_category === 'MEETING') return true
  const content = getActivityPrimaryContent(activity, { markdown: true })
  if (content.length > LONG_FORM_MAX_CHARS) return true
  return content.split('\n').filter((line) => line.trim() !== '').length > LONG_FORM_MAX_LINES
}

/**
 * Groups newest-first items by calendar month. `occurred_at` is a naive business
 * datetime (`YYYY-MM-DDTHH:mm:ss`), so the month is read from the string, not via Date.
 */
export const groupTimelineByMonth = (items: CustomerTimelineItem[]): TimelineMonthGroup[] => {
  const groups: TimelineMonthGroup[] = []
  for (const item of items) {
    const key = item.occurred_at.slice(0, 7)
    const current = groups[groups.length - 1]
    if (current !== undefined && current.key === key) {
      current.items.push(item)
    } else {
      groups.push({ key, label: `${key.slice(0, 4)} 年 ${Number(key.slice(5, 7))} 月`, items: [item] })
    }
  }
  return groups
}

/** `MM-DD HH:mm` from a naive business datetime. */
export const formatTimelineTime = (occurredAt: string): string =>
  `${occurredAt.slice(5, 10)} ${occurredAt.slice(11, 16)}`

/** `YYYY-MM-DD HH:mm` from a naive business datetime. */
export const formatTimelineDateTime = (occurredAt: string): string =>
  `${occurredAt.slice(0, 10)} ${occurredAt.slice(11, 16)}`

/** Stable per-journey chart color: string hash of the public id onto `--chart-1…5`. */
export const getJourneyColorVar = (journeyPublicId: string): string => {
  let hash = 0
  for (let index = 0; index < journeyPublicId.length; index += 1) {
    hash = (hash * 31 + journeyPublicId.charCodeAt(index)) >>> 0
  }
  return `var(--chart-${(hash % 5) + 1})`
}
