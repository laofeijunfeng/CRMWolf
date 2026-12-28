import type { DiscussionEntityType, DiscussionMentionRef } from '@/api/internalDiscussion'

export interface DiscussionComposerSubmitPayload {
  entityType: DiscussionEntityType
  entityId: string
  content: string
  mentionedUserIds: number[]
  grantCollaboratorUserIds: number[]
}

export interface DiscussionComposerExpose {
  reset: () => void
  focus: () => void
}

export type DiscussionAvatarTone = 'brand' | 'success' | 'info' | 'warning'

const AVATAR_TONES: readonly DiscussionAvatarTone[] = ['brand', 'success', 'info', 'warning']

export function avatarToneForUser(userId: number): DiscussionAvatarTone {
  const index = Math.abs(Math.trunc(userId)) % AVATAR_TONES.length
  return AVATAR_TONES[index] ?? 'brand'
}

export function avatarInitialForName(name: string): string {
  const trimmed = name.trim()
  if (!trimmed) return '同'
  return trimmed.slice(0, 1)
}

export interface ContentSegment {
  text: string
  isMention: boolean
  userId?: number
}

/**
 * Split discussion content into plain text and @mention spans.
 * Matches longest mention name first so overlapping names (e.g. 陈思 vs 陈思远) highlight accurately.
 */
export function splitDiscussionContent(
  content: string,
  mentions: readonly DiscussionMentionRef[],
): ContentSegment[] {
  if (!content) return []
  const uniqueMentions = [...mentions]
    .filter(m => m.name.trim().length > 0)
    .sort((a, b) => b.name.length - a.name.length)

  if (uniqueMentions.length === 0) {
    return [{ text: content, isMention: false }]
  }

  const escaped = uniqueMentions.map(m =>
    `@${m.name}`.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'),
  )
  const mentionByToken = new Map<string, number>()
  for (const m of uniqueMentions) {
    mentionByToken.set(`@${m.name}`, m.user_id)
  }

  const pattern = new RegExp(`(${escaped.join('|')})`, 'g')
  const parts = content.split(pattern)
  const segments: ContentSegment[] = []

  for (const part of parts) {
    if (!part) continue
    const userId = mentionByToken.get(part)
    if (userId !== undefined) {
      segments.push({ text: part, isMention: true, userId })
    } else {
      segments.push({ text: part, isMention: false })
    }
  }
  return segments
}

export function formatDiscussionTime(iso: string, now: Date = new Date()): string {
  const parsed = new Date(iso)
  if (Number.isNaN(parsed.getTime())) return iso

  const diffMs = now.getTime() - parsed.getTime()
  const diffMin = Math.floor(diffMs / 60_000)
  if (diffMs >= 0 && diffMin < 1) return '刚刚'
  if (diffMs >= 0 && diffMin < 60) return `${diffMin} 分钟前`

  const hh = String(parsed.getHours()).padStart(2, '0')
  const mm = String(parsed.getMinutes()).padStart(2, '0')
  const timePart = `${hh}:${mm}`

  const sameDay =
    parsed.getFullYear() === now.getFullYear()
    && parsed.getMonth() === now.getMonth()
    && parsed.getDate() === now.getDate()
  if (sameDay) return `今天 ${timePart}`

  const yesterday = new Date(now)
  yesterday.setDate(now.getDate() - 1)
  const isYesterday =
    parsed.getFullYear() === yesterday.getFullYear()
    && parsed.getMonth() === yesterday.getMonth()
    && parsed.getDate() === yesterday.getDate()
  if (isYesterday) return `昨天 ${timePart}`

  const month = String(parsed.getMonth() + 1).padStart(2, '0')
  const day = String(parsed.getDate()).padStart(2, '0')
  if (parsed.getFullYear() === now.getFullYear()) {
    return `${month}-${day} ${timePart}`
  }
  return `${parsed.getFullYear()}-${month}-${day} ${timePart}`
}

export interface ActiveMentionTrigger {
  startIndex: number
  endIndex: number
  query: string
}

/**
 * Detect whether the cursor is currently typing an @mention token.
 */
export function detectMentionTrigger(text: string, caretPos: number): ActiveMentionTrigger | null {
  const safeCaret = Math.max(0, Math.min(caretPos, text.length))
  const before = text.slice(0, safeCaret)
  const lastAt = before.lastIndexOf('@')
  if (lastAt < 0) return null

  // '@' must be at start or preceded by whitespace / punctuation (not part of email)
  if (lastAt > 0) {
    const prevChar = before.charAt(lastAt - 1)
    if (/[A-Za-z0-9_.-]/.test(prevChar)) return null
  }

  const query = before.slice(lastAt + 1)
  if (/\s/.test(query) || query.length > 30) return null

  return {
    startIndex: lastAt,
    endIndex: safeCaret,
    query,
  }
}
