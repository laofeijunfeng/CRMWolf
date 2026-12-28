<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import {
  ChevronLeft,
  ChevronRight,
  Clock,
  Download,
  Info,
  Table2,
} from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { ScrollArea } from '@/components/ui/scroll-area'
import {
  DetailInfoStrip,
  DetailSheetHead,
  DetailSheetSkeleton,
  DetailSheetSurface,
  MobileDetailBar,
  PaperList,
  type DetailInfoItem,
  type DetailInfoTone,
  type PaperColumn,
} from '@/components/ui/detail-sheet'
import StatusBadge, { type StatusType } from '@/components/crmwolf/StatusBadge.vue'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import DashboardEntityDetailHost from './DashboardEntityDetailHost.vue'
import { dashboardApi } from '@/api/dashboard'
import type {
  DashboardDrilldownResponse,
  DashboardDrilldownRow,
  DashboardGlobalFilters,
} from '@/schemas/dashboard'
import type { DrilldownContext } from '@/stores/dashboard'
import { triggerBlobDownload } from '@/utils/dashboardLayout'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { toast } from 'vue-sonner'

interface Props {
  open: boolean
  context: DrilldownContext | null
  globalFilters: DashboardGlobalFilters
}

const props = defineProps<Props>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  'entity-updated': []
}>()

const PAGE_SIZE = 20

const loading = ref(false)
const exporting = ref(false)
const errorMessage = ref<string | null>(null)
const data = ref<DashboardDrilldownResponse | null>(null)
const page = ref(1)
const selectedRow = ref<DashboardDrilldownRow | null>(null)
const isMobile = useMobileViewport()

let activeAbort: AbortController | null = null

const openModel = computed<boolean>({
  get: () => props.open,
  set: (v) => {
    // Guard against Reka interact-outside dismissing the drilldown drawer while a child entity DetailSheet is active
    if (!v && selectedRow.value !== null) return
    emit('update:open', v)
  },
})

const totalPages = computed<number>(() => {
  const total = data.value?.total ?? 0
  return Math.max(1, Math.ceil(total / PAGE_SIZE))
})

const rangeLabel = computed<string>(() => {
  const d = data.value
  if (d === null || d.total === 0) return '共 0 条'
  const start = d.skip + 1
  const end = Math.min(d.skip + d.items.length, d.total)
  return `第 ${start}–${end} 条 / 共 ${d.total} 条`
})

function mapTone(tone: string): DetailInfoTone | undefined {
  if (tone === 'brand' || tone === 'success' || tone === 'warning' || tone === 'danger') {
    return tone
  }
  return undefined
}

const stripItems = computed<DetailInfoItem[]>(() => {
  const cells = data.value?.summary_cells ?? []
  return cells.map((cell) => ({
    key: cell.key,
    label: cell.label,
    value: cell.value,
    sub: cell.sub ?? undefined,
    tone: mapTone(cell.tone),
  }))
})

interface PaperRowItem {
  id: string
  raw: DashboardDrilldownRow
}

const mobilePrimaryColKey = computed<string | null>(() => {
  const cols = data.value?.columns ?? []
  const dwellCol = cols.find((c) => c.key === 'dwell_days')
  if (dwellCol !== undefined) return dwellCol.key
  const amountCol = cols.find((c) => c.align === 'right')
  if (amountCol !== undefined) return amountCol.key
  const statusCol = cols.find((c) => c.key === 'status')
  if (statusCol !== undefined) return statusCol.key
  const second = cols.find((c) => c.key !== 'title')
  return second?.key ?? null
})

const isDwellDrilldown = computed<boolean>(
  () => props.context?.config.analysis_mode === 'stage_duration',
)
const paperColumns = computed<PaperColumn[]>(() => {
  const cols = data.value?.columns ?? []
  if (isMobile.value) {
    const firstCol = cols[0]
    const rightCol = cols.find((c) => c.key === mobilePrimaryColKey.value)
    return [
      { key: 'title', label: firstCol?.label ?? '记录', width: 'minmax(0, 1fr)' },
      { key: '__mobile_right__', label: rightCol?.label ?? '', width: 'auto' },
    ]
  }
  return [
    ...cols.map((col) => ({
      key: col.key,
      label: col.label,
      width: col.width,
    })),
    { key: '__action__', label: '', width: '64px' },
  ]
})

const paperItems = computed<PaperRowItem[]>(() =>
  (data.value?.items ?? []).map((row) => ({
    id: row.row_id,
    raw: row,
  })),
)

const VALID_STATUS_DOMAINS = new Set<string>([
  'lead',
  'customer',
  'customerDerived',
  'opportunity',
  'businessJourney',
  'contract',
  'invoice',
  'invoiceApplication',
  'paymentPlan',
  'paymentRecord',
  'generic',
])

function resolveStatusDomain(raw: string | null | undefined): StatusType | null {
  if (raw === null || raw === undefined || !VALID_STATUS_DOMAINS.has(raw)) return null
  return raw as StatusType
}

async function fetchDrilldown(): Promise<void> {
  if (!props.open || props.context === null) return
  if (activeAbort !== null) {
    activeAbort.abort()
  }
  const controller = new AbortController()
  activeAbort = controller
  loading.value = true
  errorMessage.value = null
  try {
    const res = await dashboardApi.drilldown(
      {
        config: props.context.config,
        global_filters: props.globalFilters,
        bucket_key: props.context.bucketKey,
        bucket_label: props.context.bucketLabel,
        series_key: props.context.seriesKey,
        series_label: props.context.seriesLabel,
        skip: (page.value - 1) * PAGE_SIZE,
        limit: PAGE_SIZE,
      },
      { signal: controller.signal, skipErrorNotification: true },
    )
    if (controller.signal.aborted) return
    data.value = res
  } catch (err: unknown) {
    if (controller.signal.aborted) return
    errorMessage.value = err instanceof Error ? err.message : '加载下钻明细失败，请稍后重试'
  } finally {
    if (activeAbort === controller) {
      loading.value = false
    }
  }
}

watch(
  [(): boolean => props.open, (): DrilldownContext | null => props.context],
  ([isOpen]) => {
    if (isOpen) {
      selectedRow.value = null
      if (page.value !== 1) {
        page.value = 1
        return
      }
      void fetchDrilldown()
    } else {
      selectedRow.value = null
      if (activeAbort !== null) {
        activeAbort.abort()
        activeAbort = null
      }
      loading.value = false
    }
  },
  { immediate: true },
)

watch(page, () => {
  if (props.open && props.context !== null) {
    void fetchDrilldown()
  }
})

watch(
  () => JSON.stringify(props.globalFilters),
  () => {
    if (!props.open || props.context === null) return
    if (page.value !== 1) {
      page.value = 1
      return
    }
    void fetchDrilldown()
  },
)

onBeforeUnmount(() => {
  if (activeAbort !== null) {
    activeAbort.abort()
    activeAbort = null
  }
})

async function handleExportCsv(): Promise<void> {
  if (props.context === null || exporting.value) return
  exporting.value = true
  try {
    const blob = await dashboardApi.exportDrilldownCsv({
      config: props.context.config,
      global_filters: props.globalFilters,
      bucket_key: props.context.bucketKey,
      bucket_label: props.context.bucketLabel,
      series_key: props.context.seriesKey,
      series_label: props.context.seriesLabel,
    })
    const safeTitle = (data.value?.title ?? props.context.widgetTitle ?? '明细数据')
      .replace(/[\\/:*?"<>|]/g, '_')
    triggerBlobDownload(blob, `${safeTitle}.csv`)
    toast.success('已导出 CSV 明细')
  } catch {
    toast.error('导出 CSV 失败，请重试')
  } finally {
    exporting.value = false
  }
}

function handleOpenRow(item: PaperRowItem): void {
  const row = item.raw
  if (row.entity_type === 'customer_activity' && (row.customer_id === null || row.customer_id === '')) {
    toast.info('该活动未关联客户档案')
    return
  }
  if (row.entity_type === 'business_journey' && (row.customer_id === null || row.customer_id === '')) {
    toast.info('该旅程未关联客户档案')
    return
  }
  selectedRow.value = row
}

function handleEntityUpdated(): void {
  void fetchDrilldown()
  emit('entity-updated')
}

function handleEscape(event: KeyboardEvent): void {
  if (selectedRow.value !== null) {
    event.preventDefault()
    selectedRow.value = null
  }
}
</script>

<template>
  <DetailSheetSurface
    v-model:open="openModel"
    :title="data?.title || context?.widgetTitle || '下钻明细'"
    @escape-key-down="handleEscape"
  >
    <div class="flex h-full min-h-0 flex-col bg-card" data-testid="dashboard-drilldown-sheet">
      <!-- 移动端统一详情顶栏（< 768px 显示） -->
      <MobileDetailBar
        :title="data?.title || context?.widgetTitle || '下钻明细'"
        @back="openModel = false"
      />

      <!-- 桌面端纸面抬头（右侧 64px 留给 SheetContent 内置关闭 X） -->
      <DetailSheetHead>
        <div class="flex flex-wrap items-center justify-between gap-space-3">
          <div class="flex min-w-0 items-center gap-space-2">
            <span
              class="tone-surface inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg"
              :data-tone="isDwellDrilldown ? 'warning' : 'brand'"
              aria-hidden="true"
            >
              <Clock v-if="isDwellDrilldown" class="h-4 w-4" />
              <Table2 v-else class="h-4 w-4" />
            </span>
            <h2 class="truncate text-title font-semibold text-foreground">
              {{ data?.title || context?.widgetTitle || '下钻明细' }}
            </h2>
            <span
              v-if="data?.header_badge"
              class="inline-flex shrink-0 items-center gap-1.5 rounded-pill px-2.5 py-0.5 text-caption font-medium tabular-nums"
              :class="
                data.header_badge.tone === 'neutral'
                  ? 'bg-muted text-muted-foreground'
                  : 'tone-surface'
              "
              :data-tone="data.header_badge.tone !== 'neutral' ? data.header_badge.tone : undefined"
              role="status"
              data-testid="drilldown-header-badge"
            >
              <span
                v-if="data.header_badge.dot"
                class="h-1.5 w-1.5 rounded-pill bg-[hsl(var(--tone-indicator))]"
                aria-hidden="true"
              />
              {{ data.header_badge.label }}
            </span>
            <span
              v-else-if="data?.badge"
              class="tone-surface inline-flex shrink-0 items-center rounded-pill px-2.5 py-0.5 text-caption font-medium tabular-nums"
              data-tone="danger"
              role="status"
            >
              {{ data.badge }}
            </span>
            <span
              v-else-if="context?.bucketLabel"
              class="tone-surface inline-flex shrink-0 items-center rounded-pill px-2.5 py-0.5 text-caption font-medium"
              data-tone="brand"
              role="status"
            >
              {{ context.bucketLabel }}
              <template v-if="context.seriesLabel"> · {{ context.seriesLabel }}</template>
            </span>
          </div>

          <div class="flex shrink-0 items-center gap-space-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              class="h-control-sm px-space-3 text-caption"
              :disabled="loading || exporting || (data?.total ?? 0) === 0"
              data-testid="drilldown-export-csv-btn"
              @click="handleExportCsv"
            >
              <Download class="size-icon-xs" aria-hidden="true" />
              {{ exporting ? '导出中…' : '导出 CSV' }}
            </Button>
          </div>
        </div>
      </DetailSheetHead>

      <!-- 主体滚动区：无嵌套卡片，无多余空 Footer -->
      <ScrollArea class="min-h-0 flex-1">
        <div class="flex flex-col gap-space-4 px-space-6 py-space-4 max-sm:px-space-4">
          <div
            v-if="data?.scope_clipped"
            class="flex items-center gap-space-2 rounded-lg border border-hairline bg-surface-inset px-space-3 py-space-2 text-caption text-muted-foreground"
          >
            <Info class="h-3.5 w-3.5 shrink-0 text-brand" aria-hidden="true" />
            <span>{{ data.scope_clip_reason || '已按你的个人数据权限范围筛选明细' }}</span>
          </div>

          <DetailSheetSkeleton v-if="loading && data === null" />
          <ErrorState
            v-else-if="errorMessage !== null"
            title="加载明细失败"
            :description="errorMessage"
          >
            <template #action>
              <Button type="button" variant="outline" size="sm" @click="fetchDrilldown">
                重试
              </Button>
            </template>
          </ErrorState>

          <template v-else-if="data !== null">
            <!-- 4格纸面信息条 -->
            <DetailInfoStrip v-if="stripItems.length > 0" :items="stripItems" />

            <!-- 明细表头 + 排序说明 -->
            <div class="flex flex-col gap-space-2">
              <div class="flex items-center justify-between gap-space-3">
                <h3 class="text-body font-semibold text-foreground">
                  {{ data.object_label }}明细
                  <span class="ml-1 font-normal tabular-nums text-muted-foreground">({{ data.total }})</span>
                </h3>
                <span class="text-caption text-muted-foreground">{{ data.sort_label }}</span>
              </div>

              <div class="overflow-x-auto">
                <PaperList
                  :columns="paperColumns"
                  :items="paperItems"
                  interactive
                  :row-aria-label="(item) => `查看 ${item.raw.title} 详情`"
                  empty-text="当前筛选条件下暂无符合记录"
                  @row-click="handleOpenRow"
                >
                  <template #row="{ item }">
                    <!-- 移动端双列紧凑纸面行（避免多列裁切） -->
                    <template v-if="isMobile">
                      <div class="plist__stack min-w-0">
                        <span class="plist__clip font-medium text-foreground">{{ item.raw.title }}</span>
                        <span class="plist__sub plist__clip">
                          {{
                            [
                              item.raw.subtitle && item.raw.subtitle !== '—' ? item.raw.subtitle : null,
                              item.raw.cells['product'] && item.raw.cells['product'] !== '未填写' ? item.raw.cells['product'] : null,
                              item.raw.cells['owner'] && item.raw.cells['owner'] !== '—' ? item.raw.cells['owner'] : null,
                            ]
                              .filter(Boolean)
                              .join(' · ') || '—'
                          }}
                        </span>
                      </div>
                      <div class="flex shrink-0 items-center justify-end gap-space-2">
                        <div class="flex flex-col items-end gap-0.5">
                          <span
                            v-if="
                              mobilePrimaryColKey !== null &&
                              item.raw.cell_tones?.[mobilePrimaryColKey] !== undefined
                            "
                            class="inline-flex items-center gap-1 rounded-pill px-2 py-0.5 text-caption font-semibold tabular-nums"
                            :class="
                              item.raw.cell_tones[mobilePrimaryColKey] === 'neutral'
                                ? 'bg-muted text-foreground'
                                : 'tone-surface'
                            "
                            :data-tone="
                              item.raw.cell_tones[mobilePrimaryColKey] !== 'neutral'
                                ? item.raw.cell_tones[mobilePrimaryColKey]
                                : undefined
                            "
                          >
                            <span
                              v-if="
                                item.raw.cell_tones[mobilePrimaryColKey] === 'danger' ||
                                item.raw.cell_tones[mobilePrimaryColKey] === 'warning'
                              "
                              class="h-1.5 w-1.5 rounded-pill bg-[hsl(var(--tone-indicator))]"
                              aria-hidden="true"
                            />
                            {{ item.raw.cells[mobilePrimaryColKey] ?? '—' }}
                          </span>
                          <span
                            v-else-if="mobilePrimaryColKey !== null && mobilePrimaryColKey !== 'status'"
                            class="text-caption font-semibold tabular-nums text-foreground"
                          >
                            {{ item.raw.cells[mobilePrimaryColKey] ?? '—' }}
                          </span>
                          <StatusBadge
                            v-if="resolveStatusDomain(item.raw.status_domain) !== null && item.raw.status_value"
                            :type="resolveStatusDomain(item.raw.status_domain) ?? 'generic'"
                            :status="item.raw.status_value"
                            :label="item.raw.cells['status'] ?? item.raw.cells['stage']"
                            size="small"
                          />
                        </div>
                        <ChevronRight class="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
                      </div>
                    </template>

                    <!-- 桌面端多列纸面清单 -->
                    <template v-else>
                      <template v-for="col in data.columns" :key="col.key">
                        <!-- 标题主列：名称 + 次行 -->
                        <div v-if="col.key === 'title'" class="plist__stack">
                          <span class="plist__clip font-medium text-foreground">{{ item.raw.title }}</span>
                          <span v-if="item.raw.subtitle" class="plist__sub plist__clip">
                            {{ item.raw.subtitle }}
                          </span>
                        </div>

                        <!-- 状态列：统一 StatusBadge -->
                        <div v-else-if="col.key === 'status'" class="flex items-center">
                          <StatusBadge
                            v-if="resolveStatusDomain(item.raw.status_domain) !== null && item.raw.status_value"
                            :type="resolveStatusDomain(item.raw.status_domain) ?? 'generic'"
                            :status="item.raw.status_value"
                            :label="item.raw.cells[col.key]"
                            size="small"
                          />
                          <span v-else class="plist__clip text-caption text-foreground">
                            {{ item.raw.cells[col.key] ?? '—' }}
                          </span>
                        </div>
                        <!-- 语气胶囊列（如阶段停留天数色阶胶囊，匹配图 4） -->
                        <div
                          v-else-if="item.raw.cell_tones?.[col.key] !== undefined"
                          class="flex items-center"
                        >
                          <span
                            class="inline-flex items-center gap-1.5 rounded-pill px-2.5 py-0.5 text-caption tabular-nums"
                            :class="
                              item.raw.cell_tones[col.key] === 'neutral'
                                ? 'bg-muted font-medium text-foreground'
                                : 'tone-surface font-semibold'
                            "
                            :data-tone="
                              item.raw.cell_tones[col.key] !== 'neutral'
                                ? item.raw.cell_tones[col.key]
                                : undefined
                            "
                            :data-cell-tone="item.raw.cell_tones[col.key]"
                          >
                            <span
                              v-if="
                                item.raw.cell_tones[col.key] === 'danger' ||
                                item.raw.cell_tones[col.key] === 'warning'
                              "
                              class="h-1.5 w-1.5 rounded-pill bg-[hsl(var(--tone-indicator))]"
                              aria-hidden="true"
                            />
                            {{ item.raw.cells[col.key] ?? '—' }}
                          </span>
                        </div>

                        <!-- 金额 / 右对齐数字列 -->
                        <div
                          v-else-if="col.align === 'right'"
                          class="plist__clip text-right font-semibold tabular-nums text-foreground"
                        >
                          {{ item.raw.cells[col.key] ?? '—' }}
                        </div>

                        <!-- 常规文本列 -->
                        <div v-else class="plist__clip text-caption text-muted-foreground">
                          {{ item.raw.cells[col.key] ?? '—' }}
                        </div>
                      </template>

                      <!-- 末端操作提示 -->
                      <div class="flex items-center justify-end text-caption font-medium text-brand">
                        查看 ›
                      </div>
                    </template>
                  </template>
                </PaperList>
              </div>

              <!-- 仅超过一页时显示分页，无空 Footer -->
              <div
                v-if="data.total > PAGE_SIZE"
                class="flex items-center justify-between border-t border-hairline pt-space-3 text-caption text-muted-foreground"
              >
                <span class="tabular-nums">{{ rangeLabel }}</span>
                <div class="flex items-center gap-space-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    class="h-control-sm px-control-sm text-caption max-sm:h-touch-target max-sm:min-h-touch-target max-sm:px-space-3"
                    :disabled="page <= 1 || loading"
                    @click="page = Math.max(1, page - 1)"
                  >
                    <ChevronLeft class="size-icon-xs" aria-hidden="true" />
                    上一页
                  </Button>
                  <span class="px-1.5 tabular-nums text-foreground">{{ page }} / {{ totalPages }}</span>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    class="h-control-sm px-control-sm text-caption max-sm:h-touch-target max-sm:min-h-touch-target max-sm:px-space-3"
                    :disabled="page >= totalPages || loading"
                    @click="page = Math.min(totalPages, page + 1)"
                  >
                    下一页
                    <ChevronRight class="size-icon-xs" aria-hidden="true" />
                  </Button>
                </div>
              </div>
            </div>
          </template>
        </div>
      </ScrollArea>
    </div>
  </DetailSheetSurface>

  <!-- 原地二级详情抽屉（置于同级避免 Reka Portal interact-outside 误关闭下钻抽屉） -->
  <DashboardEntityDetailHost
    :row="selectedRow"
    @close="selectedRow = null"
    @refresh="handleEntityUpdated"
  />
</template>
