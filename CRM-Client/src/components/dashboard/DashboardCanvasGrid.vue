<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import DashboardWidgetCard from './DashboardWidgetCard.vue'
import type {
  ChartDrilldownPayload,
  DashboardSummaryResponse,
  DashboardWidgetResponse,
} from '@/schemas/dashboard'
import type { WidgetQueryState } from '@/stores/dashboard'
import {
  flattenRowsToLayoutItems,
  groupWidgetsIntoRows,
  moveWidgetInLayout,
  resizeAdjacentWidgetsInRow,
  type DashboardRowGroup,
} from '@/utils/dashboardLayout'
import type { DashboardLayoutItemPayload } from '@/api/dashboard'

interface Props {
  widgets: DashboardWidgetResponse[]
  widgetStates: Record<string, WidgetQueryState>
  canEdit: boolean
  fullscreen?: boolean
  otherEditableBoards?: DashboardSummaryResponse[]
  hasGlobalFilters?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  fullscreen: false,
  otherEditableBoards: () => [],
  hasGlobalFilters: false,
})

const emit = defineEmits<{
  'layout-change': [items: DashboardLayoutItemPayload[]]
  edit: [widget: DashboardWidgetResponse]
  delete: [widget: DashboardWidgetResponse]
  'copy-current': [widget: DashboardWidgetResponse]
  'copy-other': [widget: DashboardWidgetResponse, targetBoardId: string]
  retry: [widget: DashboardWidgetResponse]
  drilldown: [widget: DashboardWidgetResponse, payload: ChartDrilldownPayload]
  'clear-filters': []
  zoom: [widget: DashboardWidgetResponse]
}>()

// Local draft widgets during active resize/drag for instant zero-lag feedback
const draftWidgets = ref<DashboardWidgetResponse[] | null>(null)
const activeWidgets = computed<DashboardWidgetResponse[]>(() => draftWidgets.value ?? props.widgets)
const rows = computed<DashboardRowGroup[]>(() => groupWidgetsIntoRows(activeWidgets.value))

// ------------------------------------------------------------------ Drag Reorder

const draggingWidgetId = ref<string | null>(null)
const dropTarget = ref<{ widgetId: string; position: 'before' | 'after' | 'new-row-below' } | null>(null)

function handleDragStart(widget: DashboardWidgetResponse, event: DragEvent): void {
  draggingWidgetId.value = widget.public_id
  if (event.dataTransfer !== null) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', widget.public_id)
  }
}

function handleDragOverCard(targetWidget: DashboardWidgetResponse, event: DragEvent): void {
  if (!props.canEdit || props.fullscreen || draggingWidgetId.value === null) return
  if (draggingWidgetId.value === targetWidget.public_id) return
  event.preventDefault()
  const el = event.currentTarget as HTMLElement | null
  if (el === null) return
  const rect = el.getBoundingClientRect()
  const relX = (event.clientX - rect.left) / Math.max(1, rect.width)
  const relY = (event.clientY - rect.top) / Math.max(1, rect.height)
  const position: 'before' | 'after' | 'new-row-below' =
    relY > 0.82 ? 'new-row-below' : relX < 0.5 ? 'before' : 'after'
  dropTarget.value = { widgetId: targetWidget.public_id, position }
}

function handleDropOnCard(targetWidget: DashboardWidgetResponse, event: DragEvent): void {
  event.preventDefault()
  const draggedId = draggingWidgetId.value
  const target = dropTarget.value
  draggingWidgetId.value = null
  dropTarget.value = null
  if (draggedId === null || draggedId === targetWidget.public_id) return
  const pos = target?.widgetId === targetWidget.public_id ? target.position : 'after'
  const reordered = moveWidgetInLayout(props.widgets, draggedId, targetWidget.public_id, pos)
  const nextRows = groupWidgetsIntoRows(reordered)
  emit('layout-change', flattenRowsToLayoutItems(nextRows))
}

function handleDragEnd(): void {
  draggingWidgetId.value = null
  dropTarget.value = null
}

// ------------------------------------------------------------------ Inter-Card Divider Resize

interface ResizeSession {
  rowEl: HTMLElement
  leftId: string
  rightId: string
  startX: number
  baseWidgets: DashboardWidgetResponse[]
  lastDelta: number
}

const activeResize = ref<ResizeSession | null>(null)

function startDividerResize(
  leftWidget: DashboardWidgetResponse,
  rightWidget: DashboardWidgetResponse | undefined,
  event: PointerEvent,
): void {
  if (!props.canEdit || props.fullscreen || rightWidget === undefined) return
  const handleEl = event.currentTarget as HTMLElement | null
  const rowEl = handleEl?.closest('[data-dashboard-row]') as HTMLElement | null
  if (rowEl === null) return

  event.preventDefault()
  activeResize.value = {
    rowEl,
    leftId: leftWidget.public_id,
    rightId: rightWidget.public_id,
    startX: event.clientX,
    baseWidgets: props.widgets.map((w) => ({ ...w })),
    lastDelta: 0,
  }
  draftWidgets.value = activeResize.value.baseWidgets

  window.addEventListener('pointermove', handleResizeMove)
  window.addEventListener('pointerup', handleResizeEnd)
  window.addEventListener('pointercancel', handleResizeEnd)
}

function handleResizeMove(event: PointerEvent): void {
  const session = activeResize.value
  if (session === null) return
  const rowWidth = Math.max(360, session.rowEl.getBoundingClientRect().width)
  const colWidth = rowWidth / 12
  const deltaCols = Math.round((event.clientX - session.startX) / colWidth)
  if (deltaCols === session.lastDelta) return
  session.lastDelta = deltaCols
  draftWidgets.value = resizeAdjacentWidgetsInRow(
    session.baseWidgets,
    session.leftId,
    session.rightId,
    deltaCols,
  )
}

function handleResizeEnd(): void {
  window.removeEventListener('pointermove', handleResizeMove)
  window.removeEventListener('pointerup', handleResizeEnd)
  window.removeEventListener('pointercancel', handleResizeEnd)

  const session = activeResize.value
  const finalWidgets = draftWidgets.value
  activeResize.value = null
  draftWidgets.value = null

  if (session !== null && finalWidgets !== null && session.lastDelta !== 0) {
    const nextRows = groupWidgetsIntoRows(finalWidgets)
    emit('layout-change', flattenRowsToLayoutItems(nextRows))
  }
}
function handleDividerKeydown(
  leftWidget: DashboardWidgetResponse,
  rightWidget: DashboardWidgetResponse | undefined,
  event: KeyboardEvent,
): void {
  if (!props.canEdit || props.fullscreen || rightWidget === undefined) return
  let delta = 0
  if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') delta = -1
  else if (event.key === 'ArrowRight' || event.key === 'ArrowDown') delta = 1
  if (delta === 0) return
  event.preventDefault()
  const resized = resizeAdjacentWidgetsInRow(
    props.widgets.map((w) => ({ ...w })),
    leftWidget.public_id,
    rightWidget.public_id,
    delta,
  )
  const nextLeft = resized.find((w) => w.public_id === leftWidget.public_id)
  if (nextLeft === undefined || nextLeft.col_span === leftWidget.col_span) return
  const nextRows = groupWidgetsIntoRows(resized)
  emit('layout-change', flattenRowsToLayoutItems(nextRows))
}

onBeforeUnmount(() => {
  window.removeEventListener('pointermove', handleResizeMove)
  window.removeEventListener('pointerup', handleResizeEnd)
  window.removeEventListener('pointercancel', handleResizeEnd)
})

function stateOf(widgetId: string): WidgetQueryState {
  return props.widgetStates[widgetId] ?? { loading: false, error: null, data: null }
}
</script>

<template>
  <div class="flex flex-col gap-space-4" data-testid="dashboard-canvas-grid">
    <div
      v-for="row in rows"
      :key="row.rowIndex"
      data-dashboard-row
      class="dashboard-row grid grid-cols-1 gap-space-4 md:grid-cols-12"
    >
      <div
        v-for="(widget, wIdx) in row.widgets"
        :key="widget.public_id"
        class="relative min-w-0"
        :style="{ gridColumn: `span ${widget.col_span} / span ${widget.col_span}` }"
        :class="[
          draggingWidgetId === widget.public_id ? 'opacity-50' : '',
          dropTarget?.widgetId === widget.public_id && dropTarget.position === 'before'
            ? 'ring-2 ring-brand rounded-xl'
            : '',
          dropTarget?.widgetId === widget.public_id && dropTarget.position === 'after'
            ? 'ring-2 ring-brand rounded-xl'
            : '',
          dropTarget?.widgetId === widget.public_id && dropTarget.position === 'new-row-below'
            ? 'border-b-2 border-brand pb-1'
            : '',
        ]"
        @dragover="handleDragOverCard(widget, $event)"
        @drop="handleDropOnCard(widget, $event)"
      >
        <DashboardWidgetCard
          :widget="widget"
          :loading="stateOf(widget.public_id).loading"
          :error="stateOf(widget.public_id).error"
          :data="stateOf(widget.public_id).data"
          :can-edit="canEdit"
          :fullscreen="fullscreen"
          :other-editable-boards="otherEditableBoards"
          :has-global-filters="hasGlobalFilters"
          @edit="emit('edit', $event)"
          @delete="emit('delete', $event)"
          @copy-current="emit('copy-current', $event)"
          @copy-other="(w, boardId) => emit('copy-other', w, boardId)"
          @retry="emit('retry', $event)"
          @drilldown="(w, p) => emit('drilldown', w, p)"
          @clear-filters="emit('clear-filters')"
          @zoom="emit('zoom', $event)"
          @drag-start="handleDragStart"
          @drag-end="handleDragEnd"
        />

        <!-- Inter-card column width resize divider (desktop editable boards only) -->
        <Tooltip v-if="canEdit && !fullscreen && wIdx < row.widgets.length - 1">
          <TooltipTrigger as-child>
            <button
              type="button"
              tabindex="0"
              class="dashboard-resize-handle group/handle hidden md:flex"
              aria-label="拖拽或按方向键调整左右卡片宽度"
              data-testid="dashboard-resize-handle"
              @pointerdown="startDividerResize(widget, row.widgets[wIdx + 1], $event)"
              @keydown="handleDividerKeydown(widget, row.widgets[wIdx + 1], $event)"
            >
              <span class="h-10 w-1 rounded-pill bg-transparent transition-colors group-hover/handle:bg-brand group-focus-visible/handle:bg-brand" />
            </button>
          </TooltipTrigger>
          <TooltipContent>拖拽或按方向键调整左右卡片宽度</TooltipContent>
        </Tooltip>
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

@media (max-width: $bp-sm - 1) {
  .dashboard-row > div {
    grid-column: span 1 / span 1 !important;
  }
}

.dashboard-resize-handle {
  position: absolute;
  top: 12px;
  bottom: 12px;
  right: -12px;
  width: 12px;
  z-index: 5;
  align-items: center;
  justify-content: center;
  cursor: col-resize;
  background: transparent;
  border: 0;
  padding: 0;
}
</style>
