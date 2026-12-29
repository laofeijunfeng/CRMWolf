import MarkdownIt from 'markdown-it'
import type {
  CollaborationNoteContextSummary,
  CollaborationNoteResponse,
  CollaborationNoteSourceType,
} from '@/api/collaborationNote'

export type NoteBlockType = 'heading' | 'paragraph' | 'bullet' | 'checklist'

export interface NoteBlock {
  id: string
  type: NoteBlockType
  /** Markdown inline text (supports `**bold**`; never raw HTML). */
  text: string
  /** Only meaningful when `type === 'checklist'`. */
  checked: boolean
}

export interface CollaborationNotePaneHeaderRef {
  isDirty: boolean
  canEdit: boolean
  canSave: boolean
  saving: boolean
  headerTitle: string
  sharedScopeLabel: string
  versionStamp: string
  sourceVersionBadge: string
  updatedTimeStamp: string
  canRefine: boolean
  hasRefineContext: boolean
  isRefining: boolean
  showHistoryToggle: boolean
  historyExpanded: boolean
  isPreviewingSnapshot: boolean
  versionCount: number
  linkedJourneyPublicId: string | null
  guardDiscard: (kind?: 'close' | 'leave') => Promise<boolean>
  handleSave: () => Promise<void>
  handleCancel: () => Promise<void>
  handleRefine: () => Promise<void>
  toggleHistory: () => void
  openHistory: () => void
  handleViewJourney: () => Promise<void>
  refresh: () => Promise<void>
}

let blockCounter = 0
export function nextNoteBlockId(): string {
  blockCounter += 1
  return `nb_${blockCounter}`
}

const HEADING_RE = /^\s*#{1,6}\s+(.*)$/
const CHECKLIST_RE = /^\s*[-*+]\s+\[([ xX])\]\s*(.*)$/
const BULLET_RE = /^\s*[-*+]\s+(.*)$/

export function markdownToBlocks(markdown: string): NoteBlock[] {
  const normalized = markdown.replace(/\r\n/g, '\n').replace(/\r/g, '\n')
  const rawLines = normalized.split('\n')
  const blocks: NoteBlock[] = []

  for (const rawLine of rawLines) {
    const trimmed = rawLine.trim()
    if (trimmed === '') continue

    const headingMatch = rawLine.match(HEADING_RE)
    if (headingMatch !== null) {
      blocks.push({
        id: nextNoteBlockId(),
        type: 'heading',
        text: (headingMatch[1] ?? '').trim(),
        checked: false,
      })
      continue
    }

    const checklistMatch = rawLine.match(CHECKLIST_RE)
    if (checklistMatch !== null) {
      const mark = checklistMatch[1] ?? ' '
      blocks.push({
        id: nextNoteBlockId(),
        type: 'checklist',
        text: (checklistMatch[2] ?? '').trim(),
        checked: mark.toLowerCase() === 'x',
      })
      continue
    }

    const bulletMatch = rawLine.match(BULLET_RE)
    if (bulletMatch !== null) {
      blocks.push({
        id: nextNoteBlockId(),
        type: 'bullet',
        text: (bulletMatch[1] ?? '').trim(),
        checked: false,
      })
      continue
    }

    blocks.push({
      id: nextNoteBlockId(),
      type: 'paragraph',
      text: rawLine.trimEnd(),
      checked: false,
    })
  }

  if (blocks.length === 0) {
    blocks.push({
      id: nextNoteBlockId(),
      type: 'paragraph',
      text: '',
      checked: false,
    })
  }

  return blocks
}

export function blocksToMarkdown(blocks: readonly NoteBlock[]): string {
  const lines: string[] = []
  for (const block of blocks) {
    const text = block.text.replace(/\r?\n/g, ' ').trim()
    if (text === '' && block.type === 'paragraph') {
      continue
    }
    if (block.type === 'heading' && lines.length > 0 && lines[lines.length - 1] !== '') {
      lines.push('')
    }
    if (block.type === 'heading') {
      lines.push(`## ${text}`)
    } else if (block.type === 'checklist') {
      lines.push(`- [${block.checked ? 'x' : ' '}] ${text}`)
    } else if (block.type === 'bullet') {
      lines.push(`- ${text}`)
    } else {
      lines.push(text)
    }
  }
  return lines.join('\n').trim()
}

export function escapeHtml(input: string): string {
  return input
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

/**
 * Safely renders inline markdown (currently `**bold**` and `` `code` ``) into escaped HTML
 * with zero raw HTML injection.
 */
export function renderNoteInlineHtml(inlineMarkdown: string): string {
  const escaped = escapeHtml(inlineMarkdown)
  return escaped
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
}

/**
 * Converts a contenteditable DOM node containing text and `<strong>`/`<b>` back into
 * canonical inline markdown (`**bold**`), stripping any pasted tags safely.
 */
export function serializeEditableNodeToInlineMarkdown(root: Node): string {
  const walk = (node: Node, insideStrong: boolean): string => {
    if (node.nodeType === Node.TEXT_NODE) {
      return (node.textContent ?? '').replace(/\u00a0/g, ' ')
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return ''
    const el = node as HTMLElement
    const tag = el.tagName.toUpperCase()
    if (tag === 'BR') return ''
    const isStrongTag = tag === 'STRONG' || tag === 'B'
    const childText = Array.from(el.childNodes)
      .map((child) => walk(child, insideStrong || isStrongTag))
      .join('')
    if (isStrongTag && !insideStrong) {
      const trimmed = childText.trim()
      if (trimmed === '') return childText
      const leading = childText.slice(0, childText.indexOf(trimmed))
      const trailing = childText.slice(childText.indexOf(trimmed) + trimmed.length)
      return `${leading}**${trimmed}**${trailing}`
    }
    return childText
  }
  return walk(root, false).replace(/\*\*(\s*)\*\*/g, '$1')
}

const ALLOWED_PROTOCOLS: Record<string, true> = {
  'http:': true,
  'https:': true,
  'mailto:': true,
}

const readonlyMarkdown = new MarkdownIt({
  html: false,
  breaks: true,
  linkify: true,
})

readonlyMarkdown.validateLink = (url: string): boolean => {
  try {
    const parsed = new URL(url, 'https://example.invalid')
    return ALLOWED_PROTOCOLS[parsed.protocol] === true
  } catch {
    return false
  }
}

export function renderReadonlyMarkdown(markdown: string): string {
  return readonlyMarkdown.render(markdown)
}

export function stripMarkdownFormatting(line: string): string {
  return line
    .replace(/^\s*(?:#{1,6}\s+|[-*+]\s+\[[ xX]\]\s*|[-*+]\s+|>\s+)/, '')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .trim()
}

export function formatNoteRelativeTime(isoString: string | null | undefined, nowMs = Date.now()): string {
  if (isoString === null || isoString === undefined || isoString.trim() === '') return ''
  const parsed = new Date(isoString)
  if (Number.isNaN(parsed.getTime())) return ''
  const diffMs = Math.max(0, nowMs - parsed.getTime())
  const diffMin = Math.floor(diffMs / 60_000)
  if (diffMin < 1) return '刚刚'
  if (diffMin < 60) return `${diffMin} 分钟前`
  const diffHours = Math.floor(diffMin / 60)
  if (diffHours < 24) return `${diffHours} 小时前`
  const diffDays = Math.floor(diffHours / 24)
  if (diffDays <= 14) return `${diffDays} 天前`
  const year = parsed.getFullYear()
  const month = String(parsed.getMonth() + 1).padStart(2, '0')
  const day = String(parsed.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function formatNoteStamp(
  userName: string | null | undefined,
  roleLabel: string | null | undefined,
  updatedTime: string | null | undefined,
  style: 'header' | 'card' = 'header',
): string {
  const rel = formatNoteRelativeTime(updatedTime)
  const name = (userName ?? '').trim()
  const role = (roleLabel ?? '').trim()
  if (style === 'card') {
    const who = name !== '' && role !== '' ? `${name}（${role}）` : name || '团队成员'
    return rel !== '' ? `上次保存：${who} · ${rel}` : `上次保存：${who}`
  }
  const who = name || '团队成员'
  return rel !== '' ? `${who}更新于 ${rel}` : `${who}已保存`
}

export function formatNoteSourceLabel(
  sourceType: CollaborationNoteSourceType | null | undefined,
): string {
  if (sourceType === 'AI_AUTO' || sourceType === 'AI_MANUAL') return 'AI 提炼'
  if (sourceType === 'MANUAL') return '人工微调'
  if (sourceType === 'RESTORE') return '版本恢复'
  return ''
}

export function formatNoteSourceVersionBadge(
  note: Pick<CollaborationNoteResponse, 'exists' | 'version' | 'last_source_type'> | null,
): string {
  if (note === null || !note.exists) return '未创建'
  const source = formatNoteSourceLabel(note.last_source_type)
  return source !== '' ? `${source} · v${note.version}` : `v${note.version}`
}

export function formatNoteUpdatedTimeStamp(updatedTime: string | null | undefined): string {
  const rel = formatNoteRelativeTime(updatedTime)
  if (rel === '') return ''
  return rel === '刚刚' ? '刚刚更新' : `${rel}更新`
}

export function formatNoteFooterMetadata(note: CollaborationNoteResponse | null): string {
  if (note === null || !note.exists) return ''
  const rel = formatNoteRelativeTime(note.updated_time)
  const source = note.last_source_type
  const ctx = note.context_summary

  if (source === 'AI_AUTO' || source === 'AI_MANUAL') {
    const prefix = rel !== '' ? `AI 提炼于 ${rel}` : 'AI 提炼'
    if (ctx !== null && ctx !== undefined) {
      const parts: string[] = []
      if (ctx.activity_count > 0) parts.push(`${ctx.activity_count} 条跟进`)
      if (ctx.journey_count > 0) parts.push(`${ctx.journey_count} 条业务旅程`)
      if (parts.length > 0) {
        return `${prefix} · 融合 ${parts.join('与 ')}`
      }
    }
    return prefix
  }

  if (source === 'RESTORE') {
    const actorName = (note.updated_by?.name ?? '').trim()
    if (actorName !== '' && rel !== '') return `${actorName}恢复自历史版本 · ${rel}`
    return rel !== '' ? `恢复自历史版本 · ${rel}` : '恢复自历史版本'
  }

  const actorName = (note.updated_by?.name ?? '').trim()
  if (actorName !== '') {
    return rel !== '' ? `${actorName}微调于 ${rel}` : `${actorName}已保存`
  }
  return rel !== '' ? `更新于 ${rel}` : ''
}

export function formatNoteContextStrip(
  contextSummary: CollaborationNoteContextSummary | null | undefined,
): string {
  if (contextSummary !== null && contextSummary !== undefined) {
    return `综合客户档案、${contextSummary.activity_count} 条跟进、${contextSummary.journey_count} 条旅程与讨论提炼 · 已隐去合同与回款金额`
  }
  return '全客户唯一长期笔记 · 已隐去合同与回款金额'
}

export function formatNoteRefiningNotice(note: CollaborationNoteResponse | null): string {
  if (note === null || !note.exists) {
    return '正在后台首次提炼客户长期笔记，请稍候…'
  }
  const reason = (note.refine_trigger_reason ?? '').trim()
  if (reason.includes('跟进') || reason.includes('纪要')) {
    return `新跟进已保存，正在后台重新提炼客户长期笔记（当前先展示 v${note.version}）…`
  }
  return `正在后台重新提炼客户长期笔记（当前先展示 v${note.version}）…`
}

export function formatNoteRefineFailedNotice(note: CollaborationNoteResponse | null): string {
  if (note !== null && note.exists) {
    return `上次自动提炼未完成，原笔记 v${note.version} 已完整保留，不影响已保存的跟进。`
  }
  return '上次 AI 提炼未完成，不影响已保存的跟进。'
}

export interface NoteDiffLine {
  lineNumber: number
  text: string
  plainText: string
  kind: 'same' | 'added'
}

/**
 * Computes highlighted lines for the colleague's latest version compared against
 * the user's current draft (used in Q2=A conflict compare & merge dialog).
 */
export function computeColleagueDiffLines(
  colleagueMarkdown: string,
  myDraftMarkdown: string,
): NoteDiffLine[] {
  const draftSet = new Set(
    myDraftMarkdown
      .replace(/\r\n/g, '\n')
      .split('\n')
      .map((line) => line.trim())
      .filter((line) => line !== ''),
  )
  const lines = colleagueMarkdown.replace(/\r\n/g, '\n').split('\n')
  return lines.map((line, index) => {
    const trimmed = line.trim()
    const isAdded = trimmed !== '' && !draftSet.has(trimmed)
    return {
      lineNumber: index + 1,
      text: line,
      plainText: stripMarkdownFormatting(line) || line,
      kind: isAdded ? 'added' : 'same',
    }
  })
}

/**
 * Extracts paragraphs/lines present in colleague's latest version that are missing from my draft,
 * and appends them cleanly to the end of my draft without losing my edits.
 */
export function appendColleagueAdditions(
  myDraftMarkdown: string,
  colleagueMarkdown: string,
): string {
  const diffLines = computeColleagueDiffLines(colleagueMarkdown, myDraftMarkdown)
  const addedLines = diffLines
    .filter((entry) => entry.kind === 'added')
    .map((entry) => entry.text.trimEnd())
  if (addedLines.length === 0) return myDraftMarkdown
  const base = myDraftMarkdown.replace(/\r\n/g, '\n').trimEnd()
  const appendix = addedLines.join('\n')
  if (base === '') return appendix
  return `${base}\n\n${appendix}`
}
