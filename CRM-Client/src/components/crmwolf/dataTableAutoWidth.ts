import type { DataTableColumn } from './listFieldCatalog'

/**
 * 行内可编辑单元格悬停出现铅笔图标的额外宽度预留（ml-1 4px + w-3 12px + 2px 安全裕量）。
 */
export const INLINE_EDIT_HOVER_RESERVE_PX = 18

export interface MeasuredColumnMetrics {
  key: string
  /** 表头文本 + 图标 + 水平内边距的自然像素宽 */
  headerWidth: number
  /** 当前页数据单元格的最大自然像素宽（含水平内边距与边框） */
  contentWidth: number
  /** 汇总行对应列自然像素宽（无汇总时为 0） */
  summaryWidth?: number
  /** 渲染 DOM 中检测到行内编辑单元格 */
  hasInlineEdit?: boolean
}

export interface AdaptiveColumnBounds {
  minWidth: number
  softMaxWidth: number
  expandMaxWidth: number
  surplusWeight: number
  fixed: boolean
}

export interface AdaptiveColumnWidthInput {
  columns: readonly DataTableColumn[]
  measuredByKey: Readonly<Record<string, MeasuredColumnMetrics | undefined>>
  containerWidth: number
  selectionWidth?: number
  actionsWidth?: number
  density?: 'default' | 'compact'
}

export interface AdaptiveColumnWidthResult {
  widthsByKey: Record<string, number>
  orderedWidths: number[]
  totalTableWidth: number
  isOverflowing: boolean
  clippedKeys: string[]
}

const PROGRESS_KEY_PATTERN = /(^|_)progress$/i
const COMPOUND_STATUS_KEYS: Record<string, true> = {
  status: true,
  license_expiry_date: true,
  license_expiry: true,
  stage: true,
  stage_win: true,
  linked_entity_type: true,
}
const LONG_TEXT_KEY_PATTERN = /(name|title|summary|content|detail|description|note|remark|resolution|definition|address|reason|subject|sentence|flow_name|stage_name|entity_name)$/i
const COMPACT_NUMERIC_DATE_PATTERN = /(amount|price|count|days|date|time|_at|probability|sort_order|headcount|rate|total|users|quota)$/i

export function parseWidthPx(value?: string | number | null): number | null {
  if (typeof value === 'number') {
    return Number.isFinite(value) && value > 0 ? Math.round(value) : null
  }
  if (typeof value !== 'string') return null
  const trimmed = value.trim()
  if (trimmed === '') return null
  const match = /^(\d+(?:\.\d+)?)px$/i.exec(trimmed)
  if (match === null) return null
  const parsed = Number.parseFloat(match[1] ?? '')
  return Number.isFinite(parsed) && parsed > 0 ? Math.round(parsed) : null
}

export function inferAdaptiveColumnBounds(
  column: DataTableColumn,
  options: {
    density?: 'default' | 'compact'
    isFirstDataColumn?: boolean
    hasInlineEdit?: boolean
  } = {},
): AdaptiveColumnBounds {
  const density = options.density ?? 'default'
  const isFirst = options.isFirstDataColumn === true
  const hasInlineEdit = column.inlineEditable === true || options.hasInlineEdit === true

  const explicitMin = parseWidthPx(column.minWidth)
  const explicitMax = parseWidthPx(column.maxWidth)
  const fallbackWidth = parseWidthPx(column.width)

  if (column.widthBehavior === 'fixed') {
    const locked = explicitMin ?? fallbackWidth ?? 120
    return {
      minWidth: locked,
      softMaxWidth: locked,
      expandMaxWidth: locked,
      surplusWeight: 0,
      fixed: true,
    }
  }

  let minWidth = 72
  let softMaxWidth = 220
  let expandMaxWidth = 300
  let surplusWeight = 0.6

  if (PROGRESS_KEY_PATTERN.test(column.key)) {
    minWidth = 108
    softMaxWidth = 152
    expandMaxWidth = 184
    surplusWeight = 0.2
  } else if (column.multiline === true) {
    minWidth = 180
    softMaxWidth = density === 'compact' ? 300 : 320
    expandMaxWidth = 480
    surplusWeight = 2.5
  } else if (column.fixed === 'left' || isFirst) {
    minWidth = density === 'compact' ? 140 : 168
    softMaxWidth = density === 'compact' ? 232 : 240
    expandMaxWidth = 420
    surplusWeight = 3.0
  } else if (COMPOUND_STATUS_KEYS[column.key] === true) {
    minWidth = 96
    softMaxWidth = 268
    expandMaxWidth = 330
    surplusWeight = 0.5
  } else if (LONG_TEXT_KEY_PATTERN.test(column.key)) {
    minWidth = 120
    softMaxWidth = 260
    expandMaxWidth = 440
    surplusWeight = 2.4
  } else if (
    column.align === 'right'
    || column.summary?.kind === 'currency'
    || column.summary?.kind === 'number'
    || column.summary?.kind === 'date'
    || COMPACT_NUMERIC_DATE_PATTERN.test(column.key)
  ) {
    minWidth = 72
    softMaxWidth = 220
    expandMaxWidth = 260
    surplusWeight = 0.25
  } else if (hasInlineEdit) {
    minWidth = 76
    softMaxWidth = 210
    expandMaxWidth = 280
    surplusWeight = 0.3
  }

  if (explicitMin !== null) {
    minWidth = explicitMin
  }
  if (explicitMax !== null) {
    softMaxWidth = Math.max(minWidth, explicitMax)
    expandMaxWidth = Math.max(minWidth, explicitMax)
  } else {
    softMaxWidth = Math.max(minWidth, softMaxWidth)
    expandMaxWidth = Math.max(softMaxWidth, expandMaxWidth)
  }

  if (column.widthBehavior === 'grow') {
    surplusWeight = Math.max(surplusWeight, 2.5)
  }

  return {
    minWidth,
    softMaxWidth,
    expandMaxWidth,
    surplusWeight,
    fixed: false,
  }
}

function distributeIntegerBudget(
  budget: number,
  capacities: readonly number[],
  weights: readonly number[],
): number[] {
  const allocations = new Array<number>(capacities.length).fill(0)
  let remaining = Math.floor(budget)
  if (remaining <= 0) return allocations

  const active = new Set<number>()
  for (let i = 0; i < capacities.length; i++) {
    if ((capacities[i] ?? 0) > 0 && (weights[i] ?? 0) > 0) {
      active.add(i)
    }
  }

  while (remaining > 0 && active.size > 0) {
    let totalWeight = 0
    for (const idx of active) {
      totalWeight += weights[idx] ?? 0
    }
    if (totalWeight <= 0) break

    let allocatedInRound = 0
    const fractions: { idx: number; frac: number; capLeft: number }[] = []

    for (const idx of Array.from(active)) {
      const capLeft = (capacities[idx] ?? 0) - (allocations[idx] ?? 0)
      if (capLeft <= 0) {
        active.delete(idx)
        continue
      }
      const share = (remaining * (weights[idx] ?? 0)) / totalWeight
      const whole = Math.min(capLeft, Math.floor(share))
      if (whole > 0) {
        allocations[idx] = (allocations[idx] ?? 0) + whole
        allocatedInRound += whole
      }
      const afterCap = (capacities[idx] ?? 0) - (allocations[idx] ?? 0)
      if (afterCap <= 0) {
        active.delete(idx)
      } else {
        fractions.push({ idx, frac: share - Math.floor(share), capLeft: afterCap })
      }
    }

    remaining -= allocatedInRound
    if (remaining <= 0) break

    if (allocatedInRound === 0) {
      fractions.sort((a, b) => b.frac - a.frac || a.idx - b.idx)
      let progressed = false
      for (const item of fractions) {
        if (remaining <= 0) break
        if (item.capLeft <= 0) continue
        allocations[item.idx] = (allocations[item.idx] ?? 0) + 1
        remaining -= 1
        progressed = true
        if ((capacities[item.idx] ?? 0) - (allocations[item.idx] ?? 0) <= 0) {
          active.delete(item.idx)
        }
      }
      if (!progressed) break
    }
  }

  return allocations
}

export function resolveAdaptiveColumnWidths(
  input: AdaptiveColumnWidthInput,
): AdaptiveColumnWidthResult {
  const selectionWidth = Math.max(0, Math.round(input.selectionWidth ?? 0))
  const actionsWidth = Math.max(0, Math.round(input.actionsWidth ?? 0))
  const containerWidth = Math.max(0, Math.floor(input.containerWidth))
  const availableDataWidth = Math.max(0, containerWidth - selectionWidth - actionsWidth)
  const density = input.density ?? 'default'

  const firstBusinessIndex = input.columns.findIndex((col) => col.role === undefined)

  interface WorkingCol {
    key: string
    bounds: AdaptiveColumnBounds
    desired: number
    width: number
    expandLimit: number
  }

  const working: WorkingCol[] = input.columns.map((col, idx) => {
    const measured = input.measuredByKey[col.key]
    const hasInlineEdit = col.inlineEditable === true || measured?.hasInlineEdit === true
    const bounds = inferAdaptiveColumnBounds(col, {
      density,
      isFirstDataColumn: idx === (firstBusinessIndex >= 0 ? firstBusinessIndex : 0),
      hasInlineEdit,
    })

    if (bounds.fixed) {
      return {
        key: col.key,
        bounds,
        desired: bounds.minWidth,
        width: bounds.minWidth,
        expandLimit: bounds.minWidth,
      }
    }

    const headerWidth = Math.max(0, Math.ceil(measured?.headerWidth ?? 0))
    const rawContentWidth = Math.max(0, Math.ceil(measured?.contentWidth ?? 0))
    const summaryWidth = Math.max(0, Math.ceil(measured?.summaryWidth ?? 0))
    const inlineReserve = hasInlineEdit && rawContentWidth > 0 ? INLINE_EDIT_HOVER_RESERVE_PX : 0

    const fallbackPx = parseWidthPx(col.width)
    const measuredMax = Math.max(headerWidth, rawContentWidth + inlineReserve, summaryWidth)
    const effectiveMin = Math.max(bounds.minWidth, headerWidth)
    const desired = measuredMax > 0
      ? Math.max(effectiveMin, measuredMax)
      : Math.max(effectiveMin, fallbackPx ?? bounds.minWidth)

    const effectiveSoftMax = Math.max(effectiveMin, bounds.softMaxWidth)
    const effectiveExpandMax = Math.max(effectiveSoftMax, bounds.expandMaxWidth)
    const baseWidth = Math.min(desired, effectiveSoftMax)

    return {
      key: col.key,
      bounds,
      desired,
      width: baseWidth,
      expandLimit: Math.min(desired, effectiveExpandMax),
    }
  })

  const baseSum = working.reduce((sum, item) => sum + item.width, 0)
  let surplus = availableDataWidth - baseSum

  // Pass 2a (Q2=A): 宽屏富余宽度优先补给被 softMaxWidth 截断的长文本列，减少省略号
  if (surplus > 0) {
    const clippedDeficits = working.map((item) => Math.max(0, item.expandLimit - item.width))
    const totalDeficit = clippedDeficits.reduce((sum, value) => sum + value, 0)
    if (totalDeficit > 0) {
      const relief = distributeIntegerBudget(surplus, clippedDeficits, clippedDeficits)
      for (let i = 0; i < working.length; i++) {
        const add = relief[i] ?? 0
        const target = working[i]
        if (target !== undefined && add > 0) {
          target.width += add
          surplus -= add
        }
      }
    }
  }

  // Pass 2b (Q2=A): 仍有富余时按列权重轻柔铺满整行，短列克制不拉出大片空白
  if (surplus > 0 && working.length > 0) {
    const weights = working.map((item) => (item.bounds.fixed ? 0 : item.bounds.surplusWeight))
    const hasPositiveWeight = weights.some((w) => w > 0)
    const effectiveWeights = hasPositiveWeight
      ? weights
      : working.map((item) => (item.bounds.fixed ? 0 : 1))
    const capacities = working.map((item) => (item.bounds.fixed ? 0 : surplus))
    const fill = distributeIntegerBudget(surplus, capacities, effectiveWeights)
    for (let i = 0; i < working.length; i++) {
      const add = fill[i] ?? 0
      const target = working[i]
      if (target !== undefined && add > 0) {
        target.width += add
        surplus -= add
      }
    }
  }

  const widthsByKey: Record<string, number> = {}
  const orderedWidths: number[] = []
  const clippedKeys: string[] = []
  let dataWidthSum = 0

  for (const item of working) {
    widthsByKey[item.key] = item.width
    orderedWidths.push(item.width)
    dataWidthSum += item.width
    if (item.desired > item.width + 1) {
      clippedKeys.push(item.key)
    }
  }

  const totalTableWidth = selectionWidth + dataWidthSum + actionsWidth
  const isOverflowing = containerWidth > 0 && totalTableWidth > containerWidth + 1

  return {
    widthsByKey,
    orderedWidths,
    totalTableWidth,
    isOverflowing,
    clippedKeys,
  }
}
