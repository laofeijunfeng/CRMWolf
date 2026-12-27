import type {
  DashboardSummaryTableColumn,
  DashboardSummaryTableRow,
  DashboardWidgetConfig,
  DashboardWidgetResponse,
} from '@/schemas/dashboard'
import type { DashboardLayoutItemPayload } from '@/api/dashboard'

/**
 * Safe deep-clone for reactive Vue/Pinia DashboardWidgetConfig objects
 * (avoids DataCloneError thrown by structuredClone on Vue Proxies).
 */
export function cloneWidgetConfig(config: DashboardWidgetConfig): DashboardWidgetConfig {
  return JSON.parse(JSON.stringify(config)) as DashboardWidgetConfig
}
export interface DashboardRowGroup {
  rowIndex: number
  kind: 'kpi' | 'chart' | 'mixed'
  widgets: DashboardWidgetResponse[]
}

export const MAX_KPI_PER_ROW = 4
export const MAX_CHART_PER_ROW = 3
export const MIN_COL_SPAN = 3
export const GRID_COLUMNS = 12

export function maxWidgetsForRowKind(widgets: DashboardWidgetResponse[]): number {
  const allKpi = widgets.length > 0 && widgets.every((w) => w.widget_kind === 'kpi')
  return allKpi ? MAX_KPI_PER_ROW : MAX_CHART_PER_ROW
}

/**
 * Normalize a single row's column spans so they strictly sum to 12 with no empty gaps
 * and each card has at least MIN_COL_SPAN (3).
 */
export function normalizeRowSpans(widgets: DashboardWidgetResponse[]): DashboardWidgetResponse[] {
  if (widgets.length === 0) return []
  if (widgets.length === 1) {
    const first = widgets[0]
    return first !== undefined ? [{ ...first, col_order: 0, col_span: GRID_COLUMNS }] : []
  }

  const clamped = widgets.map((w) => Math.max(MIN_COL_SPAN, Math.min(GRID_COLUMNS, Math.round(w.col_span))))
  let sum = clamped.reduce((acc, v) => acc + v, 0)

  if (sum !== GRID_COLUMNS) {
    // Proportional redistribution preserving relative ratios while guaranteeing min 3 each
    const exact = clamped.map((s) => Math.max(MIN_COL_SPAN, Math.round((s / Math.max(sum, 1)) * GRID_COLUMNS)))
    sum = exact.reduce((acc, v) => acc + v, 0)
    let cursor = exact.length - 1
    while (sum > GRID_COLUMNS && cursor >= 0) {
      const current = exact[cursor] ?? MIN_COL_SPAN
      if (current > MIN_COL_SPAN) {
        exact[cursor] = current - 1
        sum -= 1
      } else {
        cursor -= 1
      }
    }
    cursor = 0
    while (sum < GRID_COLUMNS && exact.length > 0) {
      const idx = cursor % exact.length
      exact[idx] = (exact[idx] ?? MIN_COL_SPAN) + 1
      sum += 1
      cursor += 1
    }
    return widgets.map((w, idx) => ({
      ...w,
      col_order: idx,
      col_span: exact[idx] ?? Math.floor(GRID_COLUMNS / widgets.length),
    }))
  }

  return widgets.map((w, idx) => ({
    ...w,
    col_order: idx,
    col_span: clamped[idx] ?? MIN_COL_SPAN,
  }))
}

/**
 * Group widgets into ordered rows, enforcing row capacity caps (KPI <= 4, charts <= 3)
 * and exact 12-column row fill with zero empty columns.
 */
export function groupWidgetsIntoRows(widgets: DashboardWidgetResponse[]): DashboardRowGroup[] {
  const byRow = new Map<number, DashboardWidgetResponse[]>()
  for (const w of widgets) {
    const list = byRow.get(w.row_index) ?? []
    list.push({ ...w })
    byRow.set(w.row_index, list)
  }

  const sortedRowKeys = Array.from(byRow.keys()).sort((a, b) => a - b)
  const packedRows: DashboardWidgetResponse[][] = []

  for (const rowKey of sortedRowKeys) {
    const rowItems = (byRow.get(rowKey) ?? []).sort((a, b) => a.col_order - b.col_order)
    let currentBucket: DashboardWidgetResponse[] = []
    for (const item of rowItems) {
      const tentative = [...currentBucket, item]
      const cap = maxWidgetsForRowKind(tentative)
      if (currentBucket.length > 0 && tentative.length > cap) {
        packedRows.push(currentBucket)
        currentBucket = [item]
      } else {
        currentBucket = tentative
      }
    }
    if (currentBucket.length > 0) {
      packedRows.push(currentBucket)
    }
  }

  return packedRows.map((rowItems, idx) => {
    const normalized = normalizeRowSpans(rowItems).map((w) => ({
      ...w,
      row_index: idx,
    }))
    const allKpi = normalized.every((w) => w.widget_kind === 'kpi')
    const allChart = normalized.every((w) => w.widget_kind === 'chart')
    return {
      rowIndex: idx,
      kind: allKpi ? 'kpi' : allChart ? 'chart' : 'mixed',
      widgets: normalized,
    }
  })
}

export function flattenRowsToLayoutItems(rows: DashboardRowGroup[]): DashboardLayoutItemPayload[] {
  const items: DashboardLayoutItemPayload[] = []
  for (const row of rows) {
    for (const w of row.widgets) {
      items.push({
        public_id: w.public_id,
        row_index: row.rowIndex,
        col_order: w.col_order,
        col_span: w.col_span,
      })
    }
  }
  return items
}

export function flattenRowsToWidgets(rows: DashboardRowGroup[]): DashboardWidgetResponse[] {
  const result: DashboardWidgetResponse[] = []
  for (const row of rows) {
    for (const w of row.widgets) {
      result.push(w)
    }
  }
  return result
}

/**
 * Reorder a dragged widget before/after a target widget (or into a new row when the target row is full).
 */
export function moveWidgetInLayout(
  widgets: DashboardWidgetResponse[],
  draggedId: string,
  targetId: string,
  position: 'before' | 'after' | 'new-row-below',
): DashboardWidgetResponse[] {
  if (draggedId === targetId) return widgets

  const rows = groupWidgetsIntoRows(widgets)
  let draggedWidget: DashboardWidgetResponse | null = null

  const strippedRows: DashboardWidgetResponse[][] = []
  for (const row of rows) {
    const remaining: DashboardWidgetResponse[] = []
    for (const w of row.widgets) {
      if (w.public_id === draggedId) {
        draggedWidget = { ...w }
      } else {
        remaining.push({ ...w })
      }
    }
    if (remaining.length > 0) {
      strippedRows.push(remaining)
    }
  }

  if (draggedWidget === null) return widgets

  let inserted = false
  const nextRows: DashboardWidgetResponse[][] = []

  for (const row of strippedRows) {
    const targetIdx = row.findIndex((w) => w.public_id === targetId)
    if (targetIdx === -1) {
      nextRows.push(row)
      continue
    }

    inserted = true
    if (position === 'new-row-below') {
      nextRows.push(row)
      nextRows.push([{ ...draggedWidget, col_span: GRID_COLUMNS }])
      continue
    }

    const tentative = [...row]
    const insertAt = position === 'before' ? targetIdx : targetIdx + 1
    tentative.splice(insertAt, 0, { ...draggedWidget })
    const cap = maxWidgetsForRowKind(tentative)

    if (tentative.length <= cap) {
      // Equalize slightly when joining a new row so all items fit cleanly
      const evenSpan = Math.max(MIN_COL_SPAN, Math.floor(GRID_COLUMNS / tentative.length))
      nextRows.push(tentative.map((w) => ({ ...w, col_span: evenSpan })))
    } else {
      // Row is full -> insert dragged widget in its own row above or below
      if (position === 'before') {
        nextRows.push([{ ...draggedWidget, col_span: GRID_COLUMNS }])
        nextRows.push(row)
      } else {
        nextRows.push(row)
        nextRows.push([{ ...draggedWidget, col_span: GRID_COLUMNS }])
      }
    }
  }

  if (!inserted) {
    nextRows.push([{ ...draggedWidget, col_span: GRID_COLUMNS }])
  }

  const reindexed: DashboardWidgetResponse[] = []
  nextRows.forEach((row, rIdx) => {
    normalizeRowSpans(row).forEach((w, cIdx) => {
      reindexed.push({ ...w, row_index: rIdx, col_order: cIdx })
    })
  })
  return reindexed
}

/**
 * Resize two adjacent cards inside a row by delta columns while maintaining their sum and min span (3).
 */
export function resizeAdjacentWidgetsInRow(
  widgets: DashboardWidgetResponse[],
  leftWidgetId: string,
  rightWidgetId: string,
  deltaCols: number,
): DashboardWidgetResponse[] {
  if (deltaCols === 0) return widgets
  const rows = groupWidgetsIntoRows(widgets)
  const updatedRows = rows.map((row) => {
    const leftIdx = row.widgets.findIndex((w) => w.public_id === leftWidgetId)
    const rightIdx = row.widgets.findIndex((w) => w.public_id === rightWidgetId)
    if (leftIdx === -1 || rightIdx === -1 || rightIdx !== leftIdx + 1) {
      return row
    }
    const left = row.widgets[leftIdx]
    const right = row.widgets[rightIdx]
    if (left === undefined || right === undefined) return row

    const combined = left.col_span + right.col_span
    const nextLeft = Math.max(MIN_COL_SPAN, Math.min(combined - MIN_COL_SPAN, left.col_span + deltaCols))
    const nextRight = combined - nextLeft
    if (nextLeft === left.col_span && nextRight === right.col_span) return row

    const nextWidgets = row.widgets.map((w, idx) => {
      if (idx === leftIdx) return { ...w, col_span: nextLeft }
      if (idx === rightIdx) return { ...w, col_span: nextRight }
      return w
    })
    return { ...row, widgets: normalizeRowSpans(nextWidgets) }
  })
  return flattenRowsToWidgets(updatedRows)
}

// ------------------------------------------------------------------ CSV & PNG Export Helpers

function sanitizeCsvCell(value: string): string {
  const trimmed = value.trimStart()
  const safe =
    trimmed.length > 0 && ['=', '+', '-', '@', '\t', '\r'].includes(trimmed[0] ?? '')
      ? `'${value}`
      : value
  if (safe.includes(',') || safe.includes('"') || safe.includes('\n') || safe.includes('\r')) {
    return `"${safe.replace(/"/g, '""')}"`
  }
  return safe
}

export function buildSummaryCsvBlob(
  columns: DashboardSummaryTableColumn[],
  rows: DashboardSummaryTableRow[],
): Blob {
  const lines: string[] = []
  lines.push(columns.map((c) => sanitizeCsvCell(c.label)).join(','))
  for (const row of rows) {
    const cells = columns.map((col) => sanitizeCsvCell(row.cells[col.key] ?? '—'))
    lines.push(cells.join(','))
  }
  // UTF-8 BOM for Excel Chinese display
  return new Blob(['\uFEFF' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' })
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/**
 * Collect computed CSS variables from :root so detached SVG exported to Canvas PNG retains
 * exact CRMWolf semantic colors (fixes CSS custom property loss in standalone SVG blobs).
 */
function buildInlineRootVariablesCss(): string {
  const computed = window.getComputedStyle(document.documentElement)
  const keys = [
    '--background',
    '--foreground',
    '--card',
    '--card-foreground',
    '--muted',
    '--muted-foreground',
    '--border',
    '--primary',
    '--primary-foreground',
    '--brand',
    '--brand-indicator',
    '--status-success',
    '--status-success-indicator',
    '--status-warning',
    '--status-warning-indicator',
    '--status-danger',
    '--status-danger-indicator',
    '--status-info',
    '--status-info-indicator',
    '--status-neutral',
    '--status-bg-mix',
    '--status-fg-mix',
    '--surface-inset',
    '--surface-segmented',
    '--chart-1',
    '--chart-2',
    '--chart-3',
    '--chart-4',
    '--chart-5',
    '--hairline',
    '--font-sans',
    '--font-display',
  ]
  const decls: string[] = []
  for (const key of keys) {
    const val = computed.getPropertyValue(key).trim()
    if (val !== '') {
      decls.push(`${key}: ${val};`)
    }
  }
  return `:root, svg { ${decls.join(' ')} font-family: var(--font-sans); }`
}

/**
 * Export a chart card's rendered SVG (plus title header) to a crisp 2x Retina PNG download.
 */
export async function exportChartElementToPng(
  containerEl: HTMLElement,
  title: string,
  subtitle?: string | null,
): Promise<boolean> {
  const chartRoot = containerEl.querySelector('[data-dashboard-chart-body]') ?? containerEl
  const candidateSvgs = Array.from(chartRoot.querySelectorAll('svg')).filter(
    (el) => !el.classList.contains('lucide'),
  )
  let svgEl: SVGSVGElement | null = null
  let bestArea = 0
  for (const el of candidateSvgs) {
    const r = el.getBoundingClientRect()
    const area = r.width * r.height
    if (r.width >= 100 && r.height >= 80 && area > bestArea) {
      bestArea = area
      svgEl = el
    }
  }
  const rect = containerEl.getBoundingClientRect()
  const width = Math.max(480, Math.round(rect.width))
  const headerH = subtitle !== undefined && subtitle !== null && subtitle !== '' ? 64 : 46
  const scale = 2

  const computedRoot = window.getComputedStyle(document.documentElement)
  const cardBg = `hsl(${computedRoot.getPropertyValue('--card').trim() || '0 0% 100%'})`
  const fgColor = `hsl(${computedRoot.getPropertyValue('--foreground').trim() || '240 3.3% 11.8%'})`
  const mutedColor = `hsl(${computedRoot.getPropertyValue('--muted-foreground').trim() || '240 2.1% 39.2%'})`
  const fontFamily = computedRoot.getPropertyValue('--font-sans').trim() || 'sans-serif'

  if (svgEl === null) {
    // Fallback for text/DOM-only charts (e.g. KPI or horizontal bar cards): draw clean card summary to canvas
    const height = Math.max(220, Math.round(rect.height))
    const canvas = document.createElement('canvas')
    canvas.width = width * scale
    canvas.height = height * scale
    const ctx = canvas.getContext('2d')
    if (ctx === null) return false
    ctx.scale(scale, scale)
    ctx.fillStyle = cardBg
    ctx.fillRect(0, 0, width, height)
    ctx.fillStyle = fgColor
    ctx.font = `600 16px ${fontFamily}`
    ctx.fillText(title, 24, 34)
    const textLines = (containerEl.innerText || '')
      .split('\n')
      .map((l) => l.trim())
      .filter((l) => l.length > 0 && l !== title)
      .slice(0, 10)
    ctx.font = `400 13px ${fontFamily}`
    ctx.fillStyle = mutedColor
    textLines.forEach((line, idx) => {
      ctx.fillText(line.slice(0, 80), 24, 68 + idx * 22)
    })
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
    if (blob === null) return false
    triggerBlobDownload(blob, `${title.replace(/[\\/:*?"<>|]/g, '_')}.png`)
    return true
  }

  const svgRect = svgEl.getBoundingClientRect()
  const svgW = Math.max(320, Math.round(svgRect.width || width - 48))
  const svgH = Math.max(180, Math.round(svgRect.height || 260))

  const cloned = svgEl.cloneNode(true) as SVGSVGElement
  cloned.setAttribute('xmlns', 'http://www.w3.org/2000/svg')
  cloned.setAttribute('width', String(svgW))
  cloned.setAttribute('height', String(svgH))

  // Inline computed styles on graphic primitives so CSS classes survive detachment
  const origNodes = svgEl.querySelectorAll('*')
  const cloneNodes = cloned.querySelectorAll('*')
  origNodes.forEach((orig, idx) => {
    const target = cloneNodes[idx]
    if (target === undefined) return
    const cs = window.getComputedStyle(orig)
    const fill = cs.fill
    const stroke = cs.stroke
    const strokeWidth = cs.strokeWidth
    const strokeDasharray = cs.strokeDasharray
    const opacity = cs.opacity
    const fontSize = cs.fontSize
    const fontWeight = cs.fontWeight
    if (fill !== '' && fill !== 'none') (target as SVGElement).style.fill = fill
    if (fill === 'none') (target as SVGElement).style.fill = 'none'
    if (stroke !== '' && stroke !== 'none') (target as SVGElement).style.stroke = stroke
    if (strokeWidth !== '') (target as SVGElement).style.strokeWidth = strokeWidth
    if (strokeDasharray !== '' && strokeDasharray !== 'none') {
      (target as SVGElement).style.strokeDasharray = strokeDasharray
    }
    if (opacity !== '' && opacity !== '1') (target as SVGElement).style.opacity = opacity
    if (orig.tagName.toLowerCase() === 'text' || orig.tagName.toLowerCase() === 'tspan') {
      (target as SVGElement).style.fontSize = fontSize
      ;(target as SVGElement).style.fontWeight = fontWeight
      ;(target as SVGElement).style.fontFamily = fontFamily
    }
  })

  const styleEl = document.createElementNS('http://www.w3.org/2000/svg', 'style')
  styleEl.textContent = buildInlineRootVariablesCss()
  cloned.insertBefore(styleEl, cloned.firstChild)

  const serialized = new XMLSerializer().serializeToString(cloned)
  const svgBlob = new Blob([serialized], { type: 'image/svg+xml;charset=utf-8' })
  const svgUrl = URL.createObjectURL(svgBlob)

  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const image = new Image()
      image.onload = (): void => resolve(image)
      image.onerror = (err): void => reject(err)
      image.src = svgUrl
    })

    const padX = 24
    const padBottom = 20
    const canvasW = Math.max(width, svgW + padX * 2)
    const canvasH = headerH + svgH + padBottom
    const canvas = document.createElement('canvas')
    canvas.width = canvasW * scale
    canvas.height = canvasH * scale
    const ctx = canvas.getContext('2d')
    if (ctx === null) return false

    ctx.scale(scale, scale)
    ctx.fillStyle = cardBg
    ctx.fillRect(0, 0, canvasW, canvasH)

    ctx.fillStyle = fgColor
    ctx.font = `600 16px ${fontFamily}`
    ctx.fillText(title, padX, 32)
    if (subtitle !== undefined && subtitle !== null && subtitle !== '') {
      ctx.fillStyle = mutedColor
      ctx.font = `400 12px ${fontFamily}`
      ctx.fillText(subtitle, padX, 52)
    }

    ctx.drawImage(img, padX, headerH, svgW, svgH)
    const pngBlob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
    if (pngBlob === null) return false
    triggerBlobDownload(pngBlob, `${title.replace(/[\\/:*?"<>|]/g, '_')}.png`)
    return true
  } finally {
    URL.revokeObjectURL(svgUrl)
  }
}
