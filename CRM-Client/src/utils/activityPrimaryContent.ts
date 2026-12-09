import type { Component } from 'vue'
import { Mail, MessageCircle, MessageSquare, Phone, Users } from 'lucide-vue-next'
import { buildMeetingMarkdownFromContentJson, stripInternalActionIds } from '@/utils/activityMarkdown'

/** Structural subset of a customer/lead activity needed to derive its display content. */
export interface ActivityContentSource {
  activity_kind?: string
  activity_category?: string
  activity_label?: string
  title?: string | null
  source_content?: string
  content_json?: Record<string, unknown> | null
  summary?: string | null
  content: string
  method: string
}

export interface ActivityStatusSource {
  processing_status?: string | null
  effectiveness_status?: string | null
}

export const getText = (value: unknown): string => {
  return typeof value === 'string' ? value.trim() : ''
}

const asStringList = (value: unknown): string[] => {
  if (!Array.isArray(value)) return []
  return value
    .map((item) => (typeof item === 'string' ? stripInternalActionIds(item) : ''))
    .filter((item) => item.trim() !== '')
}

const uniqueTextParts = (parts: string[]): string[] => {
  const result: string[] = []
  for (const part of parts.map((item) => item.trim()).filter(Boolean)) {
    if (result.some((existing) => existing.includes(part) || part.includes(existing))) continue
    result.push(part)
  }
  return result
}

const isGenericActivityTitle = (activity: ActivityContentSource, value: string): boolean => {
  return value === activity.method ||
    value === activity.activity_label ||
    value === activity.activity_kind
}

const getStructuredPrimaryContent = (activity: ActivityContentSource, markdown: boolean): string => {
  const content = activity.content_json
  if (content === undefined || content === null) return ''

  const primaryContent = getText(content['content'])
  if (primaryContent !== '') return primaryContent

  if (activity.activity_category === 'MEETING') {
    if (markdown) {
      const fallback = buildMeetingMarkdownFromContentJson(content, activity.source_content)
      if (fallback !== '') return fallback
    }
    const subject = getText(content['meeting_subject'])
    const minutes = asStringList(content['key_minutes'])
    const firstMinute = minutes[0] ?? ''
    if (subject !== '' && firstMinute !== '') return `${subject}：${firstMinute}`
    if (firstMinute !== '') return firstMinute
    return subject
  }

  return uniqueTextParts([
    getText(content['customer_feedback']),
    getText(content['current_progress']),
    ...asStringList(content['risks'])
  ]).join('；')
}

/**
 * Full display body of an activity: AI summary first, then structured content,
 * then the raw source, then legacy content/title. `markdown` renders meeting
 * minutes as Markdown instead of a one-line digest.
 */
export const getActivityPrimaryContent = (
  activity: ActivityContentSource,
  options: { markdown?: boolean } = {}
): string => {
  const summary = stripInternalActionIds(getText(activity.summary))
  if (summary !== '') return summary

  const structuredContent = stripInternalActionIds(getStructuredPrimaryContent(activity, options.markdown === true))
  if (structuredContent !== '') return structuredContent

  const sourceContent = stripInternalActionIds(getText(activity.source_content))
  if (sourceContent !== '') return sourceContent

  const legacyContent = stripInternalActionIds(getText(activity.content))
  if (legacyContent !== '' && !isGenericActivityTitle(activity, legacyContent)) return legacyContent

  const title = stripInternalActionIds(getText(activity.title))
  if (title !== '' && !isGenericActivityTitle(activity, title)) return title

  return legacyContent !== '' ? legacyContent : title
}

export const isActivityProcessing = (activity: ActivityStatusSource): boolean => {
  return activity.processing_status === 'PENDING' || activity.processing_status === 'PROCESSING'
}

export const isActivityFailed = (activity: ActivityStatusSource): boolean => {
  return activity.processing_status === 'FAILED' || activity.effectiveness_status === 'FAILED'
}

const METHOD_ICONS: Record<string, Component> = {
  PHONE_FOLLOW_UP: Phone,
  WECHAT_FOLLOW_UP: MessageCircle,
  EMAIL_FOLLOW_UP: Mail,
  VISIT_FOLLOW_UP: Users,
  ONLINE_MEETING: Users,
  OFFLINE_MEETING: Users,
  OTHER_FOLLOW_UP: MessageSquare,
  电话: Phone,
  电话跟进: Phone,
  微信: MessageCircle,
  微信跟进: MessageCircle,
  邮件: Mail,
  邮件跟进: Mail,
  拜访: Users,
  拜访跟进: Users,
  面谈: Users,
  会议: Users,
  线上会议: Users,
  线下会议: Users
}

export const getActivityMethodIcon = (
  activity: Pick<ActivityContentSource, 'activity_kind' | 'activity_label' | 'method'>
): Component => {
  const iconKey = getText(activity.activity_kind) ||
    getText(activity.activity_label) ||
    getText(activity.method)
  return METHOD_ICONS[iconKey] ?? MessageSquare
}
