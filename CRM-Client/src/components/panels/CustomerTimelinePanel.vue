<script setup lang="ts">
/**
 * Customer-detail 「客户动态」: one newest-first timeline of customer activities and
 * deal-journey milestones, grouped by month. Data and paging live in
 * `useCustomerTimeline`; the host refetches page 1 on `filter-change`.
 */
import { computed, ref, watch, type Component } from 'vue'
import { watchDebounced } from '@vueuse/core'
import { CircleDot, Loader2, Plus, Search, X } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from '@/components/ui/input-group'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { DataViewStatePanel } from '@/components/crmwolf'
import type { CustomerTimelineActivity, CustomerTimelineActivityItem, CustomerTimelineItem } from '@/api/customerTimeline'
import type { CustomerTimelineState } from '@/composables/useCustomerTimeline'
import { CustomerTimelineTypeSchema, type CustomerTimelineType } from '@/schemas/customerTimeline'
import {
  getActivityMethodIcon,
  getActivityPrimaryContent,
  getText,
  isActivityFailed,
  isActivityProcessing
} from '@/utils/activityPrimaryContent'
import {
  JOURNEY_EVENT_ICONS,
  JOURNEY_EVENT_TONES,
  groupTimelineByMonth,
  type TimelineTone
} from '@/utils/customerTimeline'
import { confirmDialog } from '@/utils/confirmDialog'
import CustomerTimelineActivityCard from './CustomerTimelineActivityCard.vue'
import CustomerTimelineJourneyNode from './CustomerTimelineJourneyNode.vue'
import CustomerTimelineQuickInput from './CustomerTimelineQuickInput.vue'
import CustomerTimelineReadingDialog from './CustomerTimelineReadingDialog.vue'
import type { DealJourney } from '@/schemas/dealJourney'

const props = withDefaults(defineProps<{
  timeline: CustomerTimelineState
  customerId: string
  currentUserId: string
  canCreate: boolean
  retryingIds?: number[]
  elevated?: boolean
  /** Desktop inline composer; mobile keeps the 记跟进 dialog via `add`. */
  showQuickInput?: boolean
  journeys?: Pick<DealJourney, 'public_id' | 'name'>[]
  /** 阅读器：手机端用居中弹窗；桌面端（v2）由宿主在右栏渲染，本面板只发 open-reading */
  reader?: 'dialog' | 'external'
  /** 右栏正在阅读的那一条；时间线里高亮 */
  highlightedReadingId?: string | null
}>(), {
  retryingIds: () => [],
  elevated: false,
  showQuickInput: false,
  journeys: () => [],
  reader: 'dialog',
  highlightedReadingId: null
})

const emit = defineEmits<{
  add: []
  created: []
  'quick-input-dirty-change': [dirty: boolean]
  process: [activity: CustomerTimelineActivity]
  delete: [activity: CustomerTimelineActivity]
  'view-journey': [journeyPublicId: string]
  'filter-change': []
  'open-reading': [itemId: string, trigger?: HTMLElement]
}>()

const quickInput = ref<{ expand: (method?: string) => Promise<void> } | null>(null)

const handleEmptyAdd = (): void => {
  if (quickInput.value !== null) void quickInput.value.expand()
  else emit('add')
}

/** Select sentinel for 「全部业务旅程」; journey public ids are `djy_…`, so it cannot collide. */
const ALL_JOURNEYS = 'all'

const items = computed(() => props.timeline.items.value)
const filter = computed(() => props.timeline.filter.value)
const counts = computed(() => props.timeline.counts.value)
const monthGroups = computed(() => groupTimelineByMonth(items.value))
const isFiltered = computed(() =>
  filter.value.type !== 'all' || filter.value.journeyId !== null || filter.value.keyword !== ''
)
const showFilters = computed(() => props.timeline.unfilteredTotal.value > 0 || isFiltered.value)
const typeOptions = computed<{ value: CustomerTimelineType; label: string }[]>(() => [
  { value: 'all', label: `全部 ${counts.value.all}` },
  { value: 'activity', label: `客户跟进 ${counts.value.activity}` },
  { value: 'journey', label: `业务旅程 ${counts.value.journey}` }
])

const statusBand = computed(() => props.timeline.statusBand.value)
const nextStepText = computed(() => {
  const band = statusBand.value
  if (band === null) return ''
  return [band.next_follow_time?.slice(5, 10), band.next_action]
    .filter((part): part is string => part !== undefined && part !== null)
    .join(' · ')
})

const changeFilter = (next: { type?: CustomerTimelineType; journeyId?: string | null; keyword?: string }): void => {
  const current = filter.value
  const type = next.type ?? current.type
  const journeyId = next.journeyId !== undefined ? next.journeyId : current.journeyId
  const keyword = next.keyword ?? current.keyword
  if (type === current.type && journeyId === current.journeyId && keyword === current.keyword) return
  props.timeline.setFilter({ type, journeyId, keyword })
  emit('filter-change')
}

const changeType = (value: unknown): void => {
  const parsed = CustomerTimelineTypeSchema.safeParse(value)
  if (parsed.success) changeFilter({ type: parsed.data })
}

// Typed search text; applied to the filter after a pause so each keystroke does not refetch.
const searchText = ref(filter.value.keyword)
watchDebounced(searchText, (value) => changeFilter({ keyword: value.trim() }), { debounce: 300 })
// External resets (filter reset, customer switch) clear the box too.
watch(() => filter.value.keyword, (keyword) => {
  if (keyword !== searchText.value.trim()) searchText.value = keyword
})

const resetFilter = (): void => {
  props.timeline.setFilter({ type: 'all', journeyId: null, keyword: '' })
  emit('filter-change')
}

// Expansion is keyed by item id so it survives polling refreshes; several cards may be open.
const expandedIds = ref(new Set<string>())
const toggleExpanded = (id: string): void => {
  if (!expandedIds.value.delete(id)) expandedIds.value.add(id)
}

const canDelete = (activity: CustomerTimelineActivity): boolean =>
  props.currentUserId !== '' && String(activity.creator_id) === props.currentUserId
const canProcess = (activity: CustomerTimelineActivity): boolean =>
  getText(activity.customer_id) !== '' && isActivityFailed(activity)

interface TimelineNodeVisual {
  icon: Component
  tone: TimelineTone | undefined
  spinning: boolean
}

const getNodeVisual = (item: CustomerTimelineItem): TimelineNodeVisual => {
  if (item.kind === 'journey_event') {
    return {
      icon: JOURNEY_EVENT_ICONS[item.event_type] ?? CircleDot,
      // v2 颜色克制：节点平时中性，只有好 / 需关注 / 坏着色（info 类事件也中性）
      tone: JOURNEY_EVENT_TONES[item.event_type] === 'info' ? undefined : JOURNEY_EVENT_TONES[item.event_type] ?? 'neutral',
      spinning: false
    }
  }
  if (isActivityProcessing(item.activity)) return { icon: Loader2, tone: undefined, spinning: true }
  return {
    icon: getActivityMethodIcon(item.activity),
    tone: isActivityFailed(item.activity) ? 'danger' : undefined,
    spinning: false
  }
}

const handleDelete = async (activity: CustomerTimelineActivity): Promise<void> => {
  const method = getText(activity.method) || '该条活动'
  const content = getActivityPrimaryContent(activity, { markdown: true }).trim()
  const summary = content !== '' ? `“${content.slice(0, 40)}${content.length > 40 ? '…' : ''}”` : method
  const confirmed = await confirmDialog(
    `确定删除客户活动吗？${method}，${summary}。删除后无法恢复。`,
    '删除客户活动',
    { variant: 'destructive', confirmText: '删除' }
  )
  if (confirmed) emit('delete', activity)
}

const handleProcess = (activity: CustomerTimelineActivity): void => {
  if (props.retryingIds.includes(activity.id)) return
  emit('process', activity)
}

// Reading dialog pages over loaded activity items; at the end it pulls further pages.
const readingId = ref<string | null>(null)
const activityItems = computed(() =>
  items.value.filter((item): item is CustomerTimelineActivityItem => item.kind === 'activity')
)
const readingIndex = computed(() => activityItems.value.findIndex((item) => item.id === readingId.value))
const readingItem = computed(() => activityItems.value[readingIndex.value] ?? null)
const readingHasNext = computed(() =>
  readingIndex.value >= 0 && (readingIndex.value < activityItems.value.length - 1 || props.timeline.hasMore.value)
)

const showNextReading = async (): Promise<void> => {
  const currentId = readingId.value
  // Later pages may hold only journey events; keep paging until an activity or the end.
  while (readingIndex.value === activityItems.value.length - 1 && props.timeline.hasMore.value) {
    const loaded = items.value.length
    await props.timeline.loadMore(props.customerId)
    if (readingId.value !== currentId || items.value.length === loaded) return
  }
  const next = activityItems.value[readingIndex.value + 1]
  if (next !== undefined) readingId.value = next.id
}

const showPrevReading = (): void => {
  const prev = activityItems.value[readingIndex.value - 1]
  if (prev !== undefined) readingId.value = prev.id
}

const openReading = (itemId: string, trigger?: HTMLElement): void => {
  readingId.value = itemId
  if (props.reader === 'external') emit('open-reading', itemId, trigger)
}

const closeReading = (): void => {
  readingId.value = null
}

const readingTotal = computed(() => activityItems.value.length)
const readingCanDelete = computed(() => readingItem.value !== null && canDelete(readingItem.value.activity))
const readingCanProcess = computed(() => readingItem.value !== null && canProcess(readingItem.value.activity))

defineExpose({
  readingItem,
  readingIndex,
  readingTotal,
  readingCanDelete,
  readingCanProcess,
  readingHasNext,
  showPrevReading,
  showNextReading,
  openReading,
  closeReading,
  processReading: (): void => {
    if (readingItem.value !== null) handleProcess(readingItem.value.activity)
  },
  deleteReading: (): void => {
    if (readingItem.value !== null) void handleDelete(readingItem.value.activity)
  },
})
</script>

<template>
  <section class="customer-timeline" data-testid="customer-timeline-panel">
    <CustomerTimelineQuickInput
      v-if="canCreate && showQuickInput"
      ref="quickInput"
      :customer-id="customerId"
      :journeys="props.journeys"
      @success="emit('created')"
      @dirty-change="emit('quick-input-dirty-change', $event)"
    />
    <div v-if="statusBand !== null" class="customer-timeline__band" data-testid="timeline-status-band">
      <p
        v-if="nextStepText !== ''"
        class="customer-timeline__band-row tone-surface"
        data-tone="info"
        data-testid="timeline-status-next"
      >
        <strong class="customer-timeline__band-label">下一步</strong>
        <span class="customer-timeline__band-text">{{ nextStepText }}</span>
        <span
          v-if="statusBand.is_overdue"
          class="customer-timeline__band-flag tone-surface"
          data-tone="danger"
          data-testid="timeline-status-overdue"
        >已逾期</span>
      </p>
      <p
        v-if="statusBand.risks.length > 0"
        class="customer-timeline__band-row tone-surface"
        data-tone="warning"
        data-testid="timeline-status-risks"
      >
        <strong class="customer-timeline__band-label">风险</strong>
        <span class="customer-timeline__band-text">{{ statusBand.risks.join('、') }}</span>
      </p>
    </div>

    <div v-if="showFilters" class="customer-timeline__filters">
      <Tabs :model-value="filter.type" class="customer-timeline__type-tabs w-auto" @update:model-value="changeType">
        <TabsList
          aria-label="动态类型"
          class="customer-timeline__type-list gap-0.5 rounded-pill bg-[var(--surface-segmented)]"
        >
          <TabsTrigger
            v-for="option in typeOptions"
            :key="option.value"
            :value="option.value"
            :data-testid="`timeline-filter-${option.value}`"
            class="customer-timeline__type-trigger rounded-pill border border-transparent bg-transparent text-muted-foreground transition-colors hover:text-foreground data-[state=active]:border-hairline data-[state=active]:bg-card data-[state=active]:text-foreground data-[state=active]:shadow-1"
          >
            {{ option.label }}
          </TabsTrigger>
        </TabsList>
      </Tabs>
      <Select
        v-if="timeline.journeyOptions.value.length > 1 || filter.journeyId !== null"
        :model-value="filter.journeyId ?? ALL_JOURNEYS"
        @update:model-value="changeFilter({ journeyId: $event === ALL_JOURNEYS || typeof $event !== 'string' ? null : $event })"
      >
        <SelectTrigger class="customer-timeline__journey-select" aria-label="业务旅程筛选" data-testid="timeline-journey-filter">
          <SelectValue placeholder="全部业务旅程" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem :value="ALL_JOURNEYS">全部业务旅程</SelectItem>
          <SelectItem v-for="option in timeline.journeyOptions.value" :key="option.public_id" :value="option.public_id">
            {{ option.name }} · {{ option.count }}
          </SelectItem>
        </SelectContent>
      </Select>
      <InputGroup class="customer-timeline__search h-control rounded-pill border-hairline" role="search">
        <InputGroupAddon align="inline-start">
          <Search class="customer-timeline__button-icon text-muted-foreground" aria-hidden="true" />
        </InputGroupAddon>
        <InputGroupInput
          v-model="searchText"
          class="text-body"
          placeholder="搜索动态…"
          aria-label="搜索动态"
          autocomplete="off"
          data-testid="timeline-search"
        />
        <InputGroupAddon v-if="searchText !== ''" align="inline-end">
          <InputGroupButton
            type="button"
            variant="ghost"
            size="icon-xs"
            aria-label="清空搜索"
            data-testid="timeline-search-clear"
            @click="searchText = ''"
          >
            <X class="customer-timeline__button-icon" aria-hidden="true" />
          </InputGroupButton>
        </InputGroupAddon>
      </InputGroup>
    </div>

    <DataViewStatePanel
      v-if="items.length === 0 && isFiltered"
      state="empty"
      :empty-title="filter.keyword !== '' ? `没有找到与“${filter.keyword}”相关的动态` : '没有符合筛选的动态'"
      density="compact"
      data-testid="timeline-filtered-empty"
    >
      <template #empty-action>
        <Button variant="outline" size="sm" @click="resetFilter">重置筛选</Button>
      </template>
    </DataViewStatePanel>
    <DataViewStatePanel
      v-else-if="items.length === 0"
      state="empty"
      empty-title="还没有客户动态"
      density="compact"
      data-testid="timeline-empty"
    >
      <template v-if="canCreate" #empty-action>
        <Button variant="outline" size="sm" @click="handleEmptyAdd">
          <Plus class="customer-timeline__button-icon" />
          添加活动
        </Button>
      </template>
    </DataViewStatePanel>

    <template v-else>
      <section
        v-for="group in monthGroups"
        :key="group.key"
        class="customer-timeline__month"
        data-testid="timeline-month"
      >
        <h4 class="customer-timeline__month-label">{{ group.label }}</h4>
        <ol class="customer-timeline__list">
          <li v-for="item in group.items" :key="item.id" class="customer-timeline__entry">
            <span class="customer-timeline__node" aria-hidden="true">
              <span
                class="customer-timeline__node-surface"
                :class="{ 'tone-surface': getNodeVisual(item).tone !== undefined }"
                :data-tone="getNodeVisual(item).tone"
              >
                <component
                  :is="getNodeVisual(item).icon"
                  class="customer-timeline__node-icon"
                  :class="{ 'is-spinning': getNodeVisual(item).spinning }"
                />
              </span>
            </span>
            <CustomerTimelineActivityCard
              v-if="item.kind === 'activity'"
              :item="item"
              :expanded="expandedIds.has(item.id)"
              :highlighted="highlightedReadingId === item.id"
              :can-delete="canDelete(item.activity)"
              :can-process="canProcess(item.activity)"
              :retrying="props.retryingIds.includes(item.activity.id)"
              @toggle="toggleExpanded(item.id)"
              @open-reading="openReading(item.id, $event)"
              @process="handleProcess(item.activity)"
              @delete="handleDelete(item.activity)"
              @view-journey="emit('view-journey', $event)"
            />
            <CustomerTimelineJourneyNode
              v-else
              :item="item"
              @view-journey="emit('view-journey', $event)"
            />
          </li>
        </ol>
      </section>

      <div v-if="timeline.hasMore.value || timeline.loadMoreError.value" class="customer-timeline__more">
        <span v-if="timeline.loadMoreError.value" class="customer-timeline__more-error" data-tone="danger">
          加载失败
        </span>
        <Button
          variant="outline"
          size="sm"
          :disabled="timeline.loadingMore.value"
          data-testid="timeline-load-more"
          @click="timeline.loadMore(customerId)"
        >
          <Loader2 v-if="timeline.loadingMore.value" class="customer-timeline__button-icon is-spinning" />
          {{ timeline.loadMoreError.value ? '重试' : '加载更多' }}
        </Button>
      </div>
    </template>

    <CustomerTimelineReadingDialog
      v-if="reader === 'dialog'"
      :open="readingItem !== null"
      :item="readingItem"
      :has-prev="readingIndex > 0"
      :has-next="readingHasNext"
      :loading-next="timeline.loadingMore.value"
      :can-delete="readingItem !== null && canDelete(readingItem.activity)"
      :can-process="readingItem !== null && canProcess(readingItem.activity)"
      :retrying="readingItem !== null && props.retryingIds.includes(readingItem.activity.id)"
      :elevated="props.elevated"
      @update:open="!$event && (readingId = null)"
      @prev="showPrevReading"
      @next="showNextReading"
      @process="readingItem !== null && handleProcess(readingItem.activity)"
      @delete="readingItem !== null && handleDelete(readingItem.activity)"
      @view-journey="readingId = null; emit('view-journey', $event)"
    />
  </section>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.customer-timeline {
  display: grid;
  gap: $space-4;
  padding: $space-4;
}

// 桌面（v2）：抽屉主体已有 24px 内边距，时间线贴着纸面，和别的页签同一列起点
@media (min-width: $bp-sm) {
  .customer-timeline {
    padding: 0;
  }
}

.customer-timeline__filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: $space-2;
}

.customer-timeline__search {
  width: 200px;
  margin-left: auto;
}

.customer-timeline__band {
  display: grid;
  gap: $space-2;
}

.customer-timeline__band-row {
  display: flex;
  align-items: baseline;
  gap: $space-2;
  margin: 0;
  padding: $space-2 $space-3;
  border-radius: var(--radius-md);
  font-size: var(--font-size-control-sm);
}

// 桌面（v2 图 67）：一条 12/16 的浅底提示条；需关注时换成需关注色底与文字；「已逾期」是右侧 20px 小胶囊
@media (min-width: $bp-sm) {
  .customer-timeline__band {
    grid-auto-flow: column;
    justify-content: start;
    gap: $space-2;
  }

  .customer-timeline__band-row {
    align-items: center;
    gap: $space-2;
    padding: $space-2 $space-3;
    font-size: var(--font-size-caption);
    line-height: var(--line-height-caption);
    background: var(--surface-inset);
    color: hsl(var(--foreground));
  }

  .customer-timeline__band-row[data-tone='warning'] {
    background: color-mix(in srgb, hsl(var(--status-warning)) 10%, transparent);
    color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  .customer-timeline__band-text {
    color: inherit;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .customer-timeline__band-flag {
    margin-left: auto;
    height: 20px;
    padding: 0 $space-2;
    font-weight: 600;
    line-height: 20px;
    background: color-mix(in srgb, hsl(var(--status-warning)) 14%, transparent);
    color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-fg-mix), hsl(var(--foreground)));
  }
}

.customer-timeline__band-label {
  flex: none;
  font-weight: 600;
}

.customer-timeline__band-text {
  min-width: 0;
  flex: 1;
  color: hsl(var(--foreground));
  overflow-wrap: anywhere;
}

.customer-timeline__band-flag {
  flex: none;
  padding: 0 $space-2;
  border-radius: var(--radius-pill);
  font-size: var(--font-size-caption);
}

.customer-timeline__type-list {
  height: 32px;
  padding: 3px;
}

.customer-timeline__type-trigger {
  height: 26px;
  padding: 0 $space-3;
  font-size: var(--font-size-control-sm);
  font-variant-numeric: tabular-nums;
}

.customer-timeline__journey-select {
  width: auto;
  min-width: 140px;
  max-width: 220px;
}

.customer-timeline__month {
  display: grid;
  gap: $space-3;
}

.customer-timeline__month-label {
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-control-sm);
  font-weight: 500;
}

// 桌面（v2 图 67）：月份标题 14px 加粗；筛选分段与旅程下拉回到控件档（24px / 32px）
@media (min-width: $bp-sm) {
  .customer-timeline__month-label {
    font-size: var(--font-size-body);
    font-weight: 600;
    color: hsl(var(--foreground));
  }

  .customer-timeline__type-trigger {
    height: 24px;
    font-size: var(--font-size-body);
  }

  .customer-timeline__search {
    min-height: var(--control-h-md);
  }
}

.customer-timeline__list {
  position: relative;
  display: grid;
  gap: $space-3;
  margin: 0;
  padding: 0;
  list-style: none;

  // Hairline rail through the node centers.
  &::before {
    content: '';
    position: absolute;
    top: $space-2;
    bottom: $space-2;
    left: 13px;
    width: 1px;
    background: hsl(var(--border));
  }
}

.customer-timeline__entry {
  position: relative;
  display: grid;
  grid-template-columns: 28px minmax(0, 1fr);
  align-items: start;
  gap: $space-3;
}

.customer-timeline__node {
  position: relative;
  display: grid;
  width: 28px;
  height: 28px;
  margin-top: 10px;
  border-radius: 50%;
  // Opaque base so the rail does not show through translucent tone surfaces.
  background: hsl(var(--card));
}

.customer-timeline__node-surface {
  display: grid;
  place-items: center;
  border-radius: 50%;

  // Unlayered scoped CSS beats the layered tone rules, so only paint the fallback when untoned.
  &:not([data-tone]) {
    background: hsl(var(--muted));
    color: hsl(var(--muted-foreground));
  }
}

.customer-timeline__node-icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
}

.customer-timeline__more {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: $space-2;
}

.customer-timeline__more-error {
  font-size: var(--font-size-caption);
}

.customer-timeline__button-icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
  margin-right: $space-1;
}

.is-spinning {
  animation: customer-timeline-spin 1s linear infinite;
}

@keyframes customer-timeline-spin {
  to { transform: rotate(360deg); }
}

@media (max-width: 767px) {
  .customer-timeline {
    padding: var(--mobile-body-top) var(--mobile-page-x) var(--mobile-body-bottom);
  }

  .customer-timeline__type-tabs,
  .customer-timeline__type-list {
    width: 100%;
  }

  .customer-timeline__type-trigger {
    flex: 1;
    padding: 0 $space-2;
  }

  .customer-timeline__journey-select,
  .customer-timeline__search {
    max-width: 100%;
  }

  .customer-timeline__search {
    width: 100%;
    margin-left: 0;
  }
}

// 桌面：客户动态和线索跟进记录同一种纸面行——20px 类型图标片 + 内容，行间只有发丝线；
// 没有竖向时间轴、没有圆节点；悬停 / 正在阅读的带子是直边的整行
@media (min-width: $bp-sm) {
  .customer-timeline__list {
    gap: 0;

    &::before {
      display: none;
    }
  }

  .customer-timeline__entry {
    grid-template-columns: var(--entry-record-icon) minmax(0, 1fr);
    column-gap: 8px;
    margin: 0 -8px;
    padding: 8px;
    transition: background-color var(--duration-base) var(--ease-standard);

    & + & {
      border-top: 1px solid var(--hairline);
    }

    &:hover {
      background: var(--wash-hover);
    }

    &:has(.is-highlighted) {
      background: var(--wash-selected);
    }
  }

  .customer-timeline__node {
    width: var(--entry-record-icon);
    height: var(--entry-record-icon);
    margin-top: 2px;
    border-radius: var(--radius-sm);
    background: transparent;
  }

  .customer-timeline__node-surface {
    width: 100%;
    height: 100%;
    border-radius: var(--radius-sm);
  }

  .customer-timeline__node-icon {
    width: 12px;
    height: 12px;
  }

  .customer-timeline__month-label {
    margin: $space-4 0 $space-1;
  }
}
</style>
