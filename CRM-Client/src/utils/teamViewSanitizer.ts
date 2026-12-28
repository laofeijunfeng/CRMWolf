import type { ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'

export interface SanitizeTeamViewFiltersOptions {
  /** Visible & permitted field definitions for the current user */
  fields: readonly ListFieldDefinition[]
  /** Whether current user has `:view:all` for this module */
  hasViewAll: boolean
  /** Current logged-in user id (as number or string) */
  currentUserId: number | string | null | undefined
  /** API field key for owner filter (default: 'owner_id') */
  ownerFieldKey?: string
}

export interface SanitizeTeamViewFiltersResult {
  filters: ListFilterCondition[]
  trimmedReasons: string[]
}

const OWNER_RESTRICTED_OPS: Record<string, true> = {
  eq: true,
  in: true,
  contains: true,
}

function collectAllowedFilterKeys(fields: readonly ListFieldDefinition[]): Set<string> {
  const keys = new Set<string>()
  for (const field of fields) {
    if (field.filter === false) continue
    keys.add(field.key)
    if (typeof field.filter === 'object' && field.filter !== null && field.filter.apiKey !== undefined) {
      keys.add(field.filter.apiKey)
    }
  }
  return keys
}

function isCurrentUserToken(value: unknown, currentUserIdText: string): boolean {
  if (value === null || value === undefined) return false
  const text = String(value).trim()
  if (text === '') return false
  const lower = text.toLowerCase()
  return lower === 'me' || lower === 'my' || text === currentUserIdText
}

/**
 * Q1=A: Sanitize team shared view filters against the current user's visibility permissions
 * before applying them on the client, avoiding 403 rejections while keeping backend enforcement strict.
 */
export function sanitizeTeamViewFiltersByPermission(
  filters: readonly ListFilterCondition[],
  options: SanitizeTeamViewFiltersOptions,
): SanitizeTeamViewFiltersResult {
  if (filters.length === 0) {
    return { filters: [], trimmedReasons: [] }
  }

  const allowedKeys = collectAllowedFilterKeys(options.fields)
  const ownerFieldKey = options.ownerFieldKey ?? 'owner_id'
  const currentUserIdText =
    options.currentUserId !== null && options.currentUserId !== undefined
      ? String(options.currentUserId)
      : ''

  let droppedUnauthorizedField = false
  let adjustedOwnerScope = false
  const nextFilters: ListFilterCondition[] = []

  for (const condition of filters) {
    if (!allowedKeys.has(condition.field)) {
      droppedUnauthorizedField = true
      continue
    }

    const isOwnerFilter =
      !options.hasViewAll &&
      (condition.field === ownerFieldKey || condition.field === 'owner') &&
      OWNER_RESTRICTED_OPS[String(condition.op)] === true

    if (!isOwnerFilter) {
      nextFilters.push({
        ...condition,
        ...(Array.isArray(condition.value) ? { value: [...condition.value] } : {}),
      })
      continue
    }

    const rawValues = Array.isArray(condition.value) ? condition.value : [condition.value]
    const nonBlankValues = rawValues.filter(
      (item): item is string | number => (typeof item === 'string' && item !== '') || typeof item === 'number',
    )
    if (nonBlankValues.length === 0) {
      nextFilters.push({ ...condition })
      continue
    }

    if (currentUserIdText === '') {
      adjustedOwnerScope = true
      continue
    }

    const allowedValues = nonBlankValues.filter((item) => isCurrentUserToken(item, currentUserIdText))
    if (allowedValues.length === nonBlankValues.length) {
      nextFilters.push({
        ...condition,
        ...(Array.isArray(condition.value) ? { value: [...condition.value] } : {}),
      })
      continue
    }

    adjustedOwnerScope = true
    if (allowedValues.length > 0) {
      const firstAllowed = allowedValues[0]
      nextFilters.push({
        ...condition,
        value: Array.isArray(condition.value) ? allowedValues : (firstAllowed ?? null),
      })
    }
    // When zero overlap with current user, omit the restricted owner filter so backend
    // enforces view:own cleanly without throwing 403.
  }

  const trimmedReasons: string[] = []
  if (droppedUnauthorizedField) {
    trimmedReasons.push('已跳过无权查看的字段筛选条件')
  }
  if (adjustedOwnerScope) {
    trimmedReasons.push('已按本人可见范围调整负责人筛选条件')
  }

  return {
    filters: nextFilters,
    trimmedReasons,
  }
}
