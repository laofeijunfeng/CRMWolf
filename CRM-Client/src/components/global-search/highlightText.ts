import type { HighlightRange } from '@/schemas/globalSearch'

export interface TextHighlightChunk {
  text: string
  highlighted: boolean
}

function normalizeRanges(textLength: number, ranges: readonly HighlightRange[]): HighlightRange[] {
  const valid = ranges
    .map(r => ({
      start: Math.max(0, Math.min(textLength, r.start)),
      end: Math.max(0, Math.min(textLength, r.end)),
    }))
    .filter(r => r.end > r.start)
    .sort((a, b) => a.start - b.start || a.end - b.end)

  const merged: HighlightRange[] = []
  for (const range of valid) {
    const prev = merged[merged.length - 1]
    if (prev !== undefined && range.start <= prev.end) {
      prev.end = Math.max(prev.end, range.end)
    } else {
      merged.push({ ...range })
    }
  }
  return merged
}

/**
 * Split text into plain/highlighted chunks using server-provided character spans.
 * Always produces plain string pieces so templates render safe Vue text nodes (never v-html).
 */
export function splitTextByRanges(
  text: string,
  ranges: readonly HighlightRange[] | undefined,
): TextHighlightChunk[] {
  if (!text) return []
  if (ranges === undefined || ranges.length === 0) {
    return [{ text, highlighted: false }]
  }
  const merged = normalizeRanges(text.length, ranges)
  if (merged.length === 0) {
    return [{ text, highlighted: false }]
  }

  const chunks: TextHighlightChunk[] = []
  let cursor = 0
  for (const range of merged) {
    if (range.start > cursor) {
      chunks.push({ text: text.slice(cursor, range.start), highlighted: false })
    }
    chunks.push({ text: text.slice(range.start, range.end), highlighted: true })
    cursor = range.end
  }
  if (cursor < text.length) {
    chunks.push({ text: text.slice(cursor), highlighted: false })
  }
  return chunks
}

/**
 * Highlight one or more keyword tokens case-insensitively inside a snippet (Tier-2 follow-up search).
 */
export function splitTextByTerms(
  text: string,
  terms: readonly string[] | undefined,
): TextHighlightChunk[] {
  if (!text) return []
  const cleaned = (terms ?? [])
    .map(term => term.trim())
    .filter(term => term.length > 0)
  if (cleaned.length === 0) {
    return [{ text, highlighted: false }]
  }

  const lowerText = text.toLowerCase()
  const ranges: HighlightRange[] = []
  for (const term of cleaned) {
    const needle = term.toLowerCase()
    let from = 0
    while (from < lowerText.length) {
      const idx = lowerText.indexOf(needle, from)
      if (idx < 0) break
      ranges.push({ start: idx, end: idx + needle.length })
      from = idx + needle.length
    }
  }
  return splitTextByRanges(text, ranges)
}

/**
 * Format an ISO timestamp as compact Chinese relative time for「最近看过」rows.
 */
export function formatRelativeRecentTime(isoString: string, nowMs: number = Date.now()): string {
  const parsed = Date.parse(isoString)
  if (Number.isNaN(parsed)) return ''
  const diffSec = Math.max(0, Math.floor((nowMs - parsed) / 1000))
  if (diffSec < 60) return '刚刚'
  const diffMin = Math.floor(diffSec / 60)
  if (diffMin < 60) return `${diffMin} 分钟前`
  const diffHour = Math.floor(diffMin / 60)
  if (diffHour < 24) return `${diffHour} 小时前`
  const diffDay = Math.floor(diffHour / 24)
  if (diffDay === 1) return '昨天'
  if (diffDay < 7) return `${diffDay} 天前`
  const date = new Date(parsed)
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${month}-${day}`
}
