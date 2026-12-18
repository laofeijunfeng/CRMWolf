export type AssistantRecordKind = 'customer' | 'opportunity' | 'contract'

/** A record as the detail page names it in the address bar: no name travels in the URL. */
export interface AssistantContextRecordRef {
  kind: AssistantRecordKind
  id: string
}

/** A record carried in from the page the rep came from (customer, opportunity or contract detail). */
export interface AssistantContextRecord extends AssistantContextRecordRef {
  name: string
}

/** sessionStorage key the detail pages write right before opening the assistant; read once, then dropped. */
export const ASSISTANT_CONTEXT_RECORD_KEY = 'crmwolf.assistant.context-record'

const RECORD_KINDS: readonly string[] = ['customer', 'opportunity', 'contract']

/** Validate an unknown value as a context record; anything malformed yields null. */
export const parseContextRecord = (value: unknown): AssistantContextRecord | null => {
  if (typeof value !== 'object' || value === null) return null
  const record = value as Record<string, unknown>
  const kind = record['kind']
  if (typeof kind !== 'string' || !RECORD_KINDS.includes(kind)) return null
  if (typeof record['id'] !== 'string' || typeof record['name'] !== 'string') return null
  return { kind: kind as AssistantContextRecord['kind'], id: record['id'], name: record['name'] }
}
