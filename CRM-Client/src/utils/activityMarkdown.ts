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

const DEDUPE_TRAILING_PUNCTUATION_RE = /[。；;，,.!！]+$/
const REQUIREMENT_LABEL_MAX_CHARS = 12

function codePointLength(text: string): number {
  return Array.from(text).length
}

/** Comparison key shared with the backend builder: width-folded, whitespace-free, no trailing punctuation. */
function dedupeKey(text: string): string {
  let folded = ''
  for (const ch of text) {
    const code = ch.codePointAt(0) ?? 0
    if (code === 0x3000) folded += ' '
    else if (code >= 0xff01 && code <= 0xff5e) folded += String.fromCodePoint(code - 0xfee0)
    else folded += ch
  }
  return folded.replace(/\s+/g, '').replace(DEDUPE_TRAILING_PUNCTUATION_RE, '')
}

function dedupePreserveOrder(items: string[], excludeKeys?: Set<string>): string[] {
  const result: string[] = []
  const seen = new Set<string>(excludeKeys)
  for (const item of items) {
    const text = item.trim()
    const key = dedupeKey(text)
    if (key === '' || seen.has(key)) continue
    seen.add(key)
    result.push(text)
  }
  return result
}

function escapeTableCell(text: string): string {
  return text.replace(/\|/g, '\\|').replace(/\n/g, ' ').trim() || '—'
}

function markdownTable(header: string[], rows: string[][]): string {
  const lines = [`| ${header.join(' | ')} |`, `| ${header.map(() => '---').join(' | ')} |`]
  for (const row of rows) lines.push(`| ${row.map(escapeTableCell).join(' | ')} |`)
  return lines.join('\n')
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
    if (question !== '' && answer !== '') result.push(`**Q：${question}**\n  - **A**：${answer}`)
    else if (question !== '') result.push(`**Q：${question}**`)
    else if (answer !== '') result.push(`**A**：${answer}`)
  }
  return dedupePreserveOrder(result)
}

function splitRequirement(item: string): [string, string] | null {
  const sep = item.indexOf('：')
  if (sep < 0) return null
  const label = item.slice(0, sep).trim()
  const description = item.slice(sep + 1).trim()
  const labelLength = codePointLength(label)
  if (description === '' || labelLength < 1 || labelLength > REQUIREMENT_LABEL_MAX_CHARS) return null
  return [label, description]
}

function renderRequirements(requirements: string[]): string {
  const pairs: [string, string][] = []
  for (const item of requirements) {
    const pair = splitRequirement(item)
    if (pair === null) return requirements.map((entry) => `- ${entry}`).join('\n')
    pairs.push(pair)
  }
  return markdownTable(['诉求项', '具体要求'], pairs)
}

function renderActionItems(rawActions: unknown): string {
  if (!Array.isArray(rawActions)) return ''
  const rows: [string, string, string][] = []
  const bullets: string[] = []
  const seen = new Set<string>()
  for (const item of rawActions) {
    const formatted = formatMeetingActionItem(item)
    const key = dedupeKey(formatted)
    if (key === '' || seen.has(key)) continue
    seen.add(key)
    bullets.push(formatted)
    if (item !== null && typeof item === 'object' && !Array.isArray(item)) {
      const record = item as Record<string, unknown>
      rows.push([cleanText(record['owner']), cleanText(record['action']), cleanText(record['due_date'])])
    } else {
      rows.push(['', formatted, ''])
    }
  }
  if (rows.some(([owner, , due]) => owner !== '' || due !== '')) {
    return markdownTable(['负责人', '事项', '截止时间'], rows)
  }
  return bullets.map((bullet) => `- ${bullet}`).join('\n')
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
  const requirements = dedupePreserveOrder(cleanStringList(contentJson['requirements']))
  const qaItems = formatMeetingQaItems(contentJson['qa_items'])
  const decisions = dedupePreserveOrder(cleanStringList(contentJson['decisions_or_commitments']))
  const risks = dedupePreserveOrder([
    ...cleanStringList(contentJson['risks']),
    ...cleanStringList(contentJson['concerns_or_objections']),
  ])
  const keyMinutes = dedupePreserveOrder(
    cleanStringList(contentJson['key_minutes']),
    new Set([...requirements, ...decisions, ...risks].map(dedupeKey)),
  )
  const actionsBlock = renderActionItems(contentJson['action_items'])

  const leadLines: string[] = []
  if (background !== '') leadLines.push(`> **会议背景**：${background}`)
  if (participantsLine !== '') leadLines.push(`> **参会人员**：${participantsLine}`)

  const hasSecondarySections =
    background !== '' ||
    requirements.length > 0 ||
    qaItems.length > 0 ||
    decisions.length > 0 ||
    risks.length > 0 ||
    actionsBlock !== ''

  const totalMinutesLength = keyMinutes.reduce((acc, item) => acc + codePointLength(item), 0)
  if (
    !hasSecondarySections &&
    keyMinutes.length > 0 &&
    keyMinutes.length <= SHORT_MEETING_MAX_MINUTES &&
    totalMinutesLength <= SHORT_MEETING_MAX_CHARS &&
    !keyMinutes.some((item) => MARKDOWN_LINE_RE.test(item))
  ) {
    const parts = leadLines.length > 0 ? [...leadLines, ''] : []
    return stripInternalActionIds([...parts, ...keyMinutes].join('\n'))
  }

  const bulletList = (items: string[]): string => items.map((item) => `- ${item}`).join('\n')
  const blocks: string[] = []
  if (leadLines.length > 0) blocks.push(leadLines.join('\n'))
  if (decisions.length > 0) blocks.push(`### 核心结论\n${bulletList(decisions)}`)
  if (keyMinutes.length > 0) blocks.push(`### 会议要点\n${bulletList(keyMinutes)}`)
  if (requirements.length > 0) blocks.push(`### 客户诉求\n${renderRequirements(requirements)}`)
  if (actionsBlock !== '') blocks.push(`### 行动计划\n${actionsBlock}`)
  if (qaItems.length > 0) blocks.push(`### 关键问答\n${bulletList(qaItems)}`)
  if (risks.length > 0) blocks.push(`> [!WARNING]\n${risks.map((item) => `> - ${item}`).join('\n')}`)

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

const CALLOUT_MARKER_RE = /^\[!(WARNING|NOTE|TIP)\][ \t]*\n?/i
const CALLOUT_TYPES: Record<string, { kind: 'warning' | 'info'; title: string } | undefined> = {
  WARNING: { kind: 'warning', title: '风险与关注点' },
  NOTE: { kind: 'info', title: '补充说明' },
  TIP: { kind: 'info', title: '提示' },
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

  md.core.ruler.before('inline', 'activity_callout', (state) => {
    const tokens = state.tokens
    for (let idx = 0; idx < tokens.length; idx += 1) {
      const open = tokens[idx]
      const paragraph = tokens[idx + 1]
      const inline = tokens[idx + 2]
      if (open?.type !== 'blockquote_open' || paragraph?.type !== 'paragraph_open' || inline?.type !== 'inline') continue
      const match = CALLOUT_MARKER_RE.exec(inline.content)
      const markerName = match?.[1]
      if (match === null || markerName === undefined) continue
      const callout = CALLOUT_TYPES[markerName.toUpperCase()]
      if (callout === undefined) continue
      open.attrSet('class', 'activity-callout')
      open.attrSet('data-callout', callout.kind)
      inline.content = inline.content.slice(match[0].length)
      if (inline.content.trim() === '') tokens.splice(idx + 1, 3)
      const title = new state.Token('activity_callout_title', 'p', 0)
      title.content = callout.title
      tokens.splice(idx + 1, 0, title)
    }
    return true
  })
  md.renderer.rules['activity_callout_title'] = (tokens, idx): string =>
    `<p class="activity-callout-title">${escapeHtml(tokens[idx]?.content ?? '')}</p>\n`
  md.renderer.rules['table_open'] = (): string => '<div class="activity-markdown-table"><table>\n'
  md.renderer.rules['table_close'] = (): string => '</table></div>\n'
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

const FENCE_LINE_RE = /^\s*(?:```+|~~~+).*$/
const HR_LINE_RE = /^\s*(?:[-*_]\s*){3,}$/
const TABLE_SEPARATOR_RE = /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/
const CALLOUT_ONLY_RE = /^\[!(?:WARNING|NOTE|TIP|IMPORTANT|CAUTION)\]\s*$/i
const CALLOUT_PREFIX_RE = /^\[!(?:WARNING|NOTE|TIP|IMPORTANT|CAUTION)\]\s*/i
const HEADING_PREFIX_RE = /^\s*#{1,6}\s+/
const HEADING_SUFFIX_RE = /\s+#+\s*$/
const LIST_PREFIX_RE = /^\s*(?:[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)/
const BLOCKQUOTE_PREFIX_RE = /^(?:\s*>\s*)+/
const MARKDOWN_IMAGE_RE = /!\[([^\]]*)\]\([^)]*\)/g
const MARKDOWN_LINK_RE = /\[([^\]]+)\]\([^)]*\)/g
const INLINE_CODE_RE = /`([^`]+)`/g
const BOLD_STAR_RE = /\*\*([^*]+)\*\*/g
const BOLD_UNDER_RE = /__([^_]+)__/g
const STRIKE_RE = /~~([^~]+)~~/g
const ITALIC_STAR_RE = /(?<!\*)\*([^*\n]+)\*(?!\*)/g
const ITALIC_UNDER_RE = /(?<!\w)_([^_\n]+)_(?!\w)/g
const ESCAPED_MD_CHAR_RE = /\\([\\`*_{}[\]()#+\-.!|>~])/g

export function normalizeActivityTextForDedup(raw: string | null | undefined): string {
  if (raw === null || raw === undefined || raw.length === 0) return ''
  return stripInternalActionIds(raw).replace(/\r\n/g, '\n').replace(/\r/g, '\n').trim()
}

export function isDuplicateTrackingDescription(
  description: string | null | undefined,
  sourceBody: string | null | undefined,
): boolean {
  const normalizedDescription = normalizeActivityTextForDedup(description)
  const normalizedSource = normalizeActivityTextForDedup(sourceBody)
  return normalizedDescription.length > 0 && normalizedSource.length > 0 && normalizedDescription === normalizedSource
}

export function stripActivityMarkdownToPlainText(raw: string | null | undefined): string {
  if (raw === null || raw === undefined || raw.length === 0) return ''
  const normalized = stripInternalActionIds(raw).replace(/\r\n/g, '\n').replace(/\r/g, '\n')
  const outputLines: string[] = []

  for (const originalLine of normalized.split('\n')) {
    if (FENCE_LINE_RE.test(originalLine)) continue
    if (HR_LINE_RE.test(originalLine)) continue
    if (TABLE_SEPARATOR_RE.test(originalLine)) continue

    let line = originalLine.replace(BLOCKQUOTE_PREFIX_RE, '').trim()
    if (line.length === 0) continue
    if (CALLOUT_ONLY_RE.test(line)) continue
    line = line.replace(CALLOUT_PREFIX_RE, '')

    line = line
      .replace(HEADING_PREFIX_RE, '')
      .replace(HEADING_SUFFIX_RE, '')
      .replace(LIST_PREFIX_RE, '')

    if (line.includes('|')) {
      line = line
        .replace(/^\s*\|/, '')
        .replace(/(?<!\\)\|\s*$/, '')
        .replace(/\s*(?<!\\)\|\s*/g, ' ')
    }

    line = line
      .replace(MARKDOWN_IMAGE_RE, '$1')
      .replace(MARKDOWN_LINK_RE, '$1')
      .replace(INLINE_CODE_RE, '$1')
      .replace(BOLD_STAR_RE, '$1')
      .replace(BOLD_UNDER_RE, '$1')
      .replace(STRIKE_RE, '$1')
      .replace(ITALIC_STAR_RE, '$1')
      .replace(ITALIC_UNDER_RE, '$1')
      .replace(ESCAPED_MD_CHAR_RE, '$1')
      .replace(/\s+/g, ' ')
      .trim()

    if (line.length > 0) outputLines.push(line)
  }

  return outputLines.join(' ').replace(/\s+/g, ' ').trim()
}
