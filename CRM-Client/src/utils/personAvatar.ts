export type PersonAvatarTone = 'brand' | 'info' | 'success' | 'warning' | 'neutral'

const AVATAR_TONES: readonly Exclude<PersonAvatarTone, 'neutral'>[] = [
  'brand',
  'info',
  'success',
  'warning',
]

const EMPTY_PLACEHOLDERS: Record<string, true> = {
  '-': true,
  '—': true,
  '未分配': true,
  '待分配': true,
}

const CJK_CHAR_RE = /[\u4e00-\u9fff]/g

export function normalizePersonAvatarName(name?: string | null): string {
  const trimmed = (name ?? '').trim()
  if (trimmed === '' || EMPTY_PLACEHOLDERS[trimmed] === true) {
    return ''
  }
  return trimmed
}

export function getPersonAvatarMonogram(name?: string | null): string {
  const normalized = normalizePersonAvatarName(name)
  if (normalized === '') return ''

  const cjkChars = normalized.match(CJK_CHAR_RE)
  if (cjkChars !== null && cjkChars.length > 0) {
    if (cjkChars.length >= 3) {
      return cjkChars.slice(-2).join('')
    }
    return cjkChars.join('')
  }

  const parts = normalized.split(/[\s\-_.]+/).filter((part) => part.length > 0)
  if (parts.length >= 2) {
    const first = Array.from(parts[0] ?? '')[0] ?? ''
    const second = Array.from(parts[1] ?? '')[0] ?? ''
    return `${first}${second}`.toUpperCase()
  }

  const singleChars = Array.from(parts[0] ?? normalized)
  return singleChars.slice(0, 2).join('').toUpperCase()
}

export function getPersonAvatarTone(seed?: string | number | null): PersonAvatarTone {
  if (seed === null || seed === undefined) return 'neutral'
  const normalized = String(seed).trim()
  if (normalized === '' || EMPTY_PLACEHOLDERS[normalized] === true) return 'neutral'

  let hash = 0x811c9dc5
  for (let i = 0; i < normalized.length; i += 1) {
    hash ^= normalized.charCodeAt(i)
    hash = Math.imul(hash, 0x01000193) >>> 0
  }

  return AVATAR_TONES[hash % AVATAR_TONES.length] ?? 'brand'
}
