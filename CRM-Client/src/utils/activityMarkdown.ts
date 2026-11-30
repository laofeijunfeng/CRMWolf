import MarkdownIt from 'markdown-it'

const ALLOWED_PROTOCOLS: Record<string, true> = {
  'http:': true,
  'https:': true,
  'mailto:': true,
}
const ACTION_ID_CORE = '(?<![A-Za-z0-9_])act_[0-9a-fA-F]{6,}(?![A-Za-z0-9_])'
const BRACKETED_ACTION_ID_RE = new RegExp(`[（(\\[\\u3010][ \\t]*${ACTION_ID_CORE}[ \\t]*[）)\\]\\u3011]`, 'g')
const TRAILING_SEP_ACTION_ID_RE = new RegExp(`${ACTION_ID_CORE}[ \\t]*[：:；;，,、|/][ \\t]*`, 'g')
const LEADING_SEP_ACTION_ID_RE = new RegExp(`[ \\t]*[：:；;，,、|/][ \\t]*${ACTION_ID_CORE}`, 'g')
const BARE_ACTION_ID_RE = new RegExp(ACTION_ID_CORE, 'g')
const MARKDOWN_LINE_RE = /^\s*(?:#{1,6}\s+|[-*+]\s+|\d+\.\s+|>\s+)/m

const SHORT_MEETING_MAX_CHARS = 80
const SHORT_MEETING_MAX_MINUTES = 2

export function stripInternalActionIds(raw: string | null | undefined): string {
  if (raw === null || raw === undefined || raw.length === 0) return ''
  const normalized = raw.replace(/\r\n/g, '\n').replace(/\r/g, '\n')
  if (!normalized.includes('act_')) return normalized
  const cleaned = normalized
    .replace(BRACKETED_ACTION_ID_RE, '')
    .replace(TRAILING_SEP_ACTION_ID_RE, '')
    .replace(LEADING_SEP_ACTION_ID_RE, '')
    .replace(BARE_ACTION_ID_RE, '')
  return cleaned
    .split('\n')
    .map((line) => {
      const trimmedStart = line.replace(/^ +/, '')
      const indent = line.slice(0, line.length - trimmedStart.length)
      const collapsed = trimmedStart.replace(/[ \t]{2,}/g, ' ').replace(/[ \t]+$/, '')
      return collapsed.length > 0 ? `${indent}${collapsed}` : ''
    })
    .join('\n')
    .trim()
}

function cleanText(value: unknown): string {
  if (typeof value !== 'string') return ''
  return stripInternalActionIds(value).trim()
}

function cleanStringList(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  const result: string[] = []
  for (const entry of value) {
    if (typeof entry === 'string') {
      const text = cleanText(entry)
      if (text !== '') result.push(text)
    }
  }
  return result
}

function dedupePreserveOrder(items: string[]): string[] {
  const result: string[] = []
  const seen = new Set<string>()
  for (const item of items) {
    const key = item.trim()
    if (key === '' || seen.has(key)) continue
    seen.add(key)
    result.push(key)
  }
  return result
}

export function formatMeetingParticipants(
  contentJson: Record<string, unknown> | null | undefined,
): string {
  if (contentJson === null || contentJson === undefined) return ''
  const raw = contentJson['participants']
  if (raw === null || raw === undefined || typeof raw !== 'object' || Array.isArray(raw)) return ''
  const participants = raw as Record<string, unknown>
  const parts: string[] = []
  const groups: [string, string][] = [
    ['internal', '我方'],
    ['customer', '客户方'],
  ]
  for (const [key, label] of groups) {
    const names = dedupePreserveOrder(cleanStringList(participants[key]))
    if (names.length > 0) parts.push(`${label}：${names.join('、')}`)
  }
  return parts.join('；')
}

export function formatMeetingActionItem(item: unknown): string {
  if (typeof item === 'string') return cleanText(item)
  if (item === null || item === undefined || typeof item !== 'object' || Array.isArray(item)) return ''
  const record = item as Record<string, unknown>
  const action = cleanText(record['action'])
  if (action === '') return ''
  const owner = cleanText(record['owner'])
  const dueDate = cleanText(record['due_date'])
  if (owner !== '' && dueDate !== '') return `**${owner}**（${dueDate}）：${action}`
  if (owner !== '') return `**${owner}**：${action}`
  if (dueDate !== '') return `${action}（${dueDate}）`
  return action
}

function formatMeetingQaItems(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  const result: string[] = []
  for (const entry of value) {
    if (typeof entry === 'string') {
      const text = cleanText(entry)
      if (text !== '') result.push(text)
      continue
    }
    if (entry === null || entry === undefined || typeof entry !== 'object' || Array.isArray(entry)) continue
    const record = entry as Record<string, unknown>
    const question = cleanText(record['question'])
    const answer = cleanText(record['answer'])
    if (question !== '' && answer !== '') result.push(`**问**：${question} / **答**：${answer}`)
    else if (question !== '') result.push(`**问**：${question}`)
    else if (answer !== '') result.push(`**答**：${answer}`)
  }
  return dedupePreserveOrder(result)
}

function countMeetingSections(contentJson: Record<string, unknown>): { sections: number; items: number } {
  let sections = 0
  let items = 0

  const minuteCount =
    cleanStringList(contentJson['key_minutes']).length + (cleanText(contentJson['meeting_background']) !== '' ? 1 : 0)
  if (minuteCount > 0) {
    sections += 1
    items += minuteCount
  }

  for (const key of ['requirements', 'decisions_or_commitments'] as const) {
    const count = cleanStringList(contentJson[key]).length
    if (count > 0) {
      sections += 1
      items += count
    }
  }

  const qaCount = formatMeetingQaItems(contentJson['qa_items']).length
  if (qaCount > 0) {
    sections += 1
    items += qaCount
  }

  const riskCount = dedupePreserveOrder([
    ...cleanStringList(contentJson['risks']),
    ...cleanStringList(contentJson['concerns_or_objections']),
  ]).length
  if (riskCount > 0) {
    sections += 1
    items += riskCount
  }

  const rawActions = contentJson['action_items']
  const actionCount = Array.isArray(rawActions)
    ? rawActions.map((item) => formatMeetingActionItem(item)).filter((item) => item !== '').length
    : 0
  if (actionCount > 0) {
    sections += 1
    items += actionCount
  }

  return { sections, items }
}

export function isDegradedMeetingSummary(
  summary: string | null | undefined,
  contentJson: Record<string, unknown> | null | undefined,
): boolean {
  const cleaned = stripInternalActionIds(summary).trim()
  if (cleaned === '') return true
  if (contentJson === null || contentJson === undefined) return false
  if (cleaned.includes('\n')) return false
  const { sections, items } = countMeetingSections(contentJson)
  return sections >= 2 || items >= 2
}

export function buildMeetingMarkdownFromContentJson(
  contentJson: Record<string, unknown> | null | undefined,
  sourceContent?: string | null,
): string {
  if (contentJson === null || contentJson === undefined) {
    return stripInternalActionIds(sourceContent).trim()
  }

  const participantsLine = formatMeetingParticipants(contentJson)
  const background = cleanText(contentJson['meeting_background'])
  const keyMinutes = dedupePreserveOrder(cleanStringList(contentJson['key_minutes']))
  const requirements = dedupePreserveOrder(cleanStringList(contentJson['requirements']))
  const qaItems = formatMeetingQaItems(contentJson['qa_items'])
  const decisions = dedupePreserveOrder(cleanStringList(contentJson['decisions_or_commitments']))
  const risks = dedupePreserveOrder([
    ...cleanStringList(contentJson['risks']),
    ...cleanStringList(contentJson['concerns_or_objections']),
  ])
  const rawActions = contentJson['action_items']
  const actionItems = Array.isArray(rawActions)
    ? dedupePreserveOrder(rawActions.map((item) => formatMeetingActionItem(item)).filter((item) => item !== ''))
    : []

  const hasSecondarySections =
    background !== '' ||
    requirements.length > 0 ||
    qaItems.length > 0 ||
    decisions.length > 0 ||
    risks.length > 0 ||
    actionItems.length > 0

  const totalMinutesLength = keyMinutes.reduce((acc, item) => acc + item.length, 0)
  if (
    !hasSecondarySections &&
    keyMinutes.length > 0 &&
    keyMinutes.length <= SHORT_MEETING_MAX_MINUTES &&
    totalMinutesLength <= SHORT_MEETING_MAX_CHARS &&
    !keyMinutes.some((item) => MARKDOWN_LINE_RE.test(item))
  ) {
    const parts: string[] = []
    if (participantsLine !== '') parts.push(`**参会人员**：${participantsLine}`)
    parts.push(keyMinutes.join('\n'))
    return stripInternalActionIds(parts.join('\n\n'))
  }

  const blocks: string[] = []
  if (participantsLine !== '') blocks.push(`**参会人员**：${participantsLine}`)

  const minuteBullets: string[] = []
  if (background !== '') minuteBullets.push(`- **会议背景**：${background}`)
  for (const minute of keyMinutes) minuteBullets.push(`- ${minute}`)
  if (minuteBullets.length > 0) blocks.push(`### 会议要点\n${minuteBullets.join('\n')}`)

  if (requirements.length > 0) {
    blocks.push(`### 客户诉求\n${requirements.map((item) => `- ${item}`).join('\n')}`)
  }
  if (qaItems.length > 0) {
    blocks.push(`### 关键问答\n${qaItems.map((item) => `- ${item}`).join('\n')}`)
  }
  if (decisions.length > 0) {
    blocks.push(`### 核心结论\n${decisions.map((item) => `- ${item}`).join('\n')}`)
  }
  if (risks.length > 0) {
    blocks.push(`### 风险与关注点\n${risks.map((item) => `- ${item}`).join('\n')}`)
  }
  if (actionItems.length > 0) {
    blocks.push(`### 行动计划\n${actionItems.map((item) => `- ${item}`).join('\n')}`)
  }

  if (blocks.length > 0) return stripInternalActionIds(blocks.join('\n\n'))

  const subject = cleanText(contentJson['meeting_subject'])
  return stripInternalActionIds(cleanText(sourceContent) || subject)
}

export function isSafeActivityLink(rawUrl: string): boolean {
  const trimmed = rawUrl.trim()
  if (trimmed.length === 0) return false
  // Reject control characters before or within scheme
  for (let idx = 0; idx < trimmed.length; idx += 1) {
    const code = trimmed.charCodeAt(idx)
    if (code <= 0x1f || code === 0x7f) return false
  }
  try {
    const parsed = new URL(trimmed)
    return ALLOWED_PROTOCOLS[parsed.protocol.toLowerCase()] === true
  } catch {
    return false
  }
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function createActivityMarkdownRenderer(): MarkdownIt {
  const md = new MarkdownIt({
    html: false,
    breaks: true,
    linkify: true,
  })

  md.validateLink = (url: string): boolean => isSafeActivityLink(url)

  const defaultLinkOpen =
    md.renderer.rules['link_open'] ??
    ((tokens, idx, options, _env, self): string => self.renderToken(tokens, idx, options))

  md.renderer.rules['link_open'] = (tokens, idx, options, env, self): string => {
    const token = tokens[idx]
    if (token !== undefined) {
      const href = token.attrGet('href') ?? ''
      if (/^https?:/i.test(href.trim())) {
        token.attrSet('target', '_blank')
        token.attrSet('rel', 'noopener noreferrer')
      }
    }
    return defaultLinkOpen(tokens, idx, options, env, self)
  }
  return md
}

const activityMarkdown = createActivityMarkdownRenderer()

export function renderActivityMarkdown(raw: string | null | undefined): string {
  if (raw === null || raw === undefined || raw.length === 0) return ''
  const normalized = stripInternalActionIds(raw).trim()
  if (normalized.length === 0) return ''
  try {
    return activityMarkdown.render(normalized)
  } catch {
    return `<p>${escapeHtml(normalized).replace(/\n/g, '<br>')}</p>`
  }
}
