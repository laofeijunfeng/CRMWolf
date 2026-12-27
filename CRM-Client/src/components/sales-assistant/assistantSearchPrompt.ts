/**
 * One-shot sessionStorage handoff for「去销售助手问」from global quick search (CRM-316, Q2=A).
 *
 * The search modal stashes the user's raw query before creating/opening a fresh assistant
 * conversation; SalesAssistantChat consumes and removes it once, prefills the composer input,
 * and focuses at the end without auto-sending.
 */

export const ASSISTANT_SEARCH_PROMPT_KEY = 'crmwolf.assistant.search-prompt'
const SEARCH_PROMPT_TTL_MS = 5 * 60 * 1000

interface StoredSearchPrompt {
  text: string
  at: number
}

export function stashAssistantSearchPrompt(text: string): void {
  const trimmed = text.trim()
  if (trimmed === '' || typeof window === 'undefined') return
  try {
    const payload: StoredSearchPrompt = { text: trimmed, at: Date.now() }
    window.sessionStorage.setItem(ASSISTANT_SEARCH_PROMPT_KEY, JSON.stringify(payload))
  } catch {
    // Ignore storage quota or private-mode errors.
  }
}

export function takeAssistantSearchPrompt(): string | null {
  if (typeof window === 'undefined') return null
  try {
    const raw = window.sessionStorage.getItem(ASSISTANT_SEARCH_PROMPT_KEY)
    if (raw === null) return null
    window.sessionStorage.removeItem(ASSISTANT_SEARCH_PROMPT_KEY)
    const parsed: unknown = JSON.parse(raw)
    if (typeof parsed !== 'object' || parsed === null) return null
    const record = parsed as Record<string, unknown>
    const text = record['text']
    const at = record['at']
    if (typeof text !== 'string' || typeof at !== 'number') return null
    const trimmed = text.trim()
    if (trimmed === '' || Date.now() - at > SEARCH_PROMPT_TTL_MS) return null
    return trimmed
  } catch {
    return null
  }
}
