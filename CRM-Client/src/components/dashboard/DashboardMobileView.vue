<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Check, ChevronDown, ChevronLeft, Inbox, RefreshCw } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import { Skeleton } from '@/components/ui/skeleton'
import DashboardMobileCard from './DashboardMobileCard.vue'
import type {
  ChartDrilldownPayload,
  DashboardDetailResponse,
  DashboardGlobalFilters,
  DashboardMemberOption,
  DashboardSummaryResponse,
  DashboardWidgetResponse,
} from '@/schemas/dashboard'
import type { WidgetQueryState } from '@/stores/dashboard'

interface Props {
  allDashboards: DashboardSummaryResponse[]
  activeDashboard: DashboardDetailResponse | null
  activeLoading: boolean
  widgetStates: Record<string, WidgetQueryState>
  globalFilters: DashboardGlobalFilters
  members: DashboardMemberOption[]
  refreshing: boolean
  hasActiveFilters: boolean
}

const props = defineProps<Props>()

const emit = defineEmits<{
  'select-board': [publicId: string]
  'update:globalFilters': [filters: DashboardGlobalFilters]
  refresh: []
  retry: [widget: DashboardWidgetResponse]
  drilldown: [widget: DashboardWidgetResponse, payload: ChartDrilldownPayload]
  'clear-filters': []
}>()

const router = useRouter()

const QUICK_DATE_PRESETS: { value: string; label: string }[] = [
  { value: 'this_month', label: '本月' },
  { value: 'this_quarter', label: '本季度' },
  { value: 'this_year', label: '今年' },
]

// 280ms delayed skeleton to avoid fast-fetch flash
const SKELETON_DELAY_MS = 280
const showInitialSkeleton = ref(false)
let skeletonTimer: ReturnType<typeof setTimeout> | null = null

const isInitialLoading = computed<boolean>(
  () => props.activeLoading && props.activeDashboard === null,
)

watch(
  isInitialLoading,
  (loading) => {
    if (skeletonTimer !== null) {
      clearTimeout(skeletonTimer)
      skeletonTimer = null
    }
    if (!loading) {
      showInitialSkeleton.value = false
      return
    }
    skeletonTimer = setTimeout(() => {
      skeletonTimer = null
      if (isInitialLoading.value) {
        showInitialSkeleton.value = true
      }
    }, SKELETON_DELAY_MS)
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  if (skeletonTimer !== null) {
    clearTimeout(skeletonTimer)
    skeletonTimer = null
  }
})

const orderedDashboards = computed<DashboardSummaryResponse[]>(() => {
  const pinned = props.allDashboards.filter((b) => b.is_pinned)
  const unpinned = props.allDashboards.filter((b) => !b.is_pinned)
  return [...pinned, ...unpinned]
})

const orderedWidgets = computed<DashboardWidgetResponse[]>(() => {
  const list = props.activeDashboard?.widgets ?? []
  return [...list].sort((a, b) =>
    a.row_index !== b.row_index ? a.row_index - b.row_index : a.col_order - b.col_order,
  )
})

const kpiWidgets = computed<DashboardWidgetResponse[]>(() =>
  orderedWidgets.value.filter((w) => w.widget_kind === 'kpi' || w.chart_type === 'kpi'),
)

const chartWidgets = computed<DashboardWidgetResponse[]>(() =>
  orderedWidgets.value.filter((w) => w.widget_kind !== 'kpi' && w.chart_type !== 'kpi'),
)

const activeMemberLabel = computed<string>(() => {
  const ids = props.globalFilters.owner_ids
  if (ids.length === 0) return '全部'
  if (ids.length === 1) {
    const found = props.members.find((m) => m.id === ids[0])
    return found?.name ?? '1 人'
  }
  return `${ids.length} 人`
})

function stateOf(widgetId: string): WidgetQueryState {
  return props.widgetStates[widgetId] ?? { loading: false, error: null, data: null }
}

function toggleDatePreset(preset: string): void {
  const nextPreset = props.globalFilters.date_preset === preset ? null : preset
  emit('update:globalFilters', {
    ...props.globalFilters,
    date_preset: nextPreset,
    start_date: null,
    end_date: null,
  })
}

function selectMember(userId: string | null): void {
  emit('update:globalFilters', {
    ...props.globalFilters,
    owner_ids: userId === null ? [] : [userId],
  })
}
</script>

<template>
  <div class="flex min-h-full flex-col bg-background" data-testid="dashboard-mobile-view">
    <!-- 移动端专属只读顶栏（56px + safe-top，触控热区 44px） -->
    <header class="dashboard-mobile-header sticky top-0 z-20 flex items-center justify-between bg-background/95 px-space-2 backdrop-blur-sm">
      <Button
        type="button"
        variant="ghost"
        size="sm"
        class="h-touch-target min-w-touch-target px-space-2 text-body font-normal text-muted-foreground"
        data-testid="mobile-dashboard-back-btn"
        @click="router.push('/more')"
      >
        <ChevronLeft class="size-icon-sm" aria-hidden="true" />
        更多
      </Button>

      <DropdownMenu>
        <DropdownMenuTrigger as-child>
          <button
            type="button"
            class="dashboard-mobile-switcher inline-flex h-touch-target items-center gap-space-1 rounded-md px-space-2 text-body-strong font-semibold text-foreground"
            data-testid="mobile-board-switcher"
          >
            <span class="truncate">{{ activeDashboard?.name || '数据看板' }}</span>
            <ChevronDown class="size-icon-xs shrink-0 text-muted-foreground" aria-hidden="true" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="center" class="min-w-menu">
          <DropdownMenuItem
            v-for="board in orderedDashboards"
            :key="board.public_id"
            class="flex items-center justify-between gap-space-2"
            :class="board.public_id === activeDashboard?.public_id ? 'font-semibold text-brand' : ''"
            @select="emit('select-board', board.public_id)"
          >
            <span class="truncate">{{ board.name }}</span>
            <Check
              v-if="board.public_id === activeDashboard?.public_id"
              class="size-icon-sm shrink-0 text-brand"
              aria-hidden="true"
            />
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <Button
        type="button"
        variant="ghost"
        size="icon"
        class="h-touch-target min-w-touch-target text-muted-foreground"
        aria-label="刷新看板数据"
        :disabled="refreshing"
        data-testid="mobile-dashboard-refresh-btn"
        @click="emit('refresh')"
      >
        <RefreshCw
          class="size-icon-sm"
          :class="refreshing ? 'animate-spin motion-reduce:animate-none' : ''"
          aria-hidden="true"
        />
      </Button>
    </header>

    <!-- 轻量单行筛选胶囊条（44px 触控热区包裹 28px 视觉胶囊） -->
    <div class="flex items-center justify-between gap-space-2 px-space-4 pb-space-2">
      <div class="flex items-center gap-space-2 overflow-x-auto" role="group" aria-label="快捷时间范围">
        <button
          v-for="opt in QUICK_DATE_PRESETS"
          :key="opt.value"
          type="button"
          class="inline-flex h-touch-target shrink-0 items-center justify-center bg-transparent p-0"
          :aria-pressed="globalFilters.date_preset === opt.value"
          :data-testid="`mobile-time-pill-${opt.value}`"
          @click="toggleDatePreset(opt.value)"
        >
          <span
            class="inline-flex h-control-sm items-center whitespace-nowrap rounded-pill px-space-3 text-caption transition-colors"
            :class="
              globalFilters.date_preset === opt.value
                ? 'bg-primary font-semibold text-primary-foreground shadow-1'
                : 'border border-hairline bg-card font-medium text-muted-foreground'
            "
          >
            {{ opt.label }}
          </span>
        </button>
      </div>

      <DropdownMenu>
        <DropdownMenuTrigger as-child>
          <button
            type="button"
            class="inline-flex h-touch-target shrink-0 items-center justify-center bg-transparent p-0"
            data-testid="mobile-member-filter"
          >
            <span
              class="inline-flex h-control-sm items-center gap-space-1 whitespace-nowrap rounded-pill border px-space-3 text-caption font-medium transition-colors"
              :class="
                globalFilters.owner_ids.length > 0
                  ? 'tone-surface border-brand/30 text-tone-brand'
                  : 'border-hairline bg-card text-foreground'
              "
              :data-tone="globalFilters.owner_ids.length > 0 ? 'brand' : undefined"
            >
              <span class="max-w-16 truncate">{{ activeMemberLabel }}</span>
              <ChevronDown class="size-icon-xs text-muted-foreground" aria-hidden="true" />
            </span>
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" class="max-h-64 min-w-menu overflow-y-auto">
          <DropdownMenuItem
            :class="globalFilters.owner_ids.length === 0 ? 'font-semibold text-brand' : ''"
            @select="selectMember(null)"
          >
            全部成员
          </DropdownMenuItem>
          <DropdownMenuItem
            v-for="member in members"
            :key="member.id"
            :class="globalFilters.owner_ids.includes(member.id) ? 'font-semibold text-brand' : ''"
            @select="selectMember(member.id)"
          >
            {{ member.name }}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>

    <!-- 移动端专属画布（避让 5 槽位底栏，不嵌套 main） -->
    <section class="dashboard-mobile-body flex flex-1 flex-col gap-space-3 px-space-4" aria-label="数据看板内容">
      <template v-if="showInitialSkeleton">
        <div class="grid grid-cols-2 gap-space-3">
          <Skeleton class="dashboard-mobile-surface h-24" />
          <Skeleton class="dashboard-mobile-surface h-24" />
        </div>
        <Skeleton class="dashboard-mobile-surface h-56" />
        <Skeleton class="dashboard-mobile-surface h-44" />
      </template>

      <template v-else-if="activeDashboard !== null">
        <!-- 2列原生手机极简指标卡 -->
        <div v-if="kpiWidgets.length > 0" class="grid grid-cols-2 gap-space-3">
          <DashboardMobileCard
            v-for="widget in kpiWidgets"
            :key="widget.public_id"
            :widget="widget"
            :loading="stateOf(widget.public_id).loading"
            :error="stateOf(widget.public_id).error"
            :data="stateOf(widget.public_id).data"
            :has-global-filters="hasActiveFilters"
            @retry="emit('retry', $event)"
            @drilldown="(w, p) => emit('drilldown', w, p)"
            @clear-filters="emit('clear-filters')"
          />
        </div>

        <!-- 专属手机柱图 / 折线图 / 排行列表卡 -->
        <DashboardMobileCard
          v-for="widget in chartWidgets"
          :key="widget.public_id"
          :widget="widget"
          :loading="stateOf(widget.public_id).loading"
          :error="stateOf(widget.public_id).error"
          :data="stateOf(widget.public_id).data"
          :has-global-filters="hasActiveFilters"
          @retry="emit('retry', $event)"
          @drilldown="(w, p) => emit('drilldown', w, p)"
          @clear-filters="emit('clear-filters')"
        />

        <Empty
          v-if="orderedWidgets.length === 0"
          variant="dashed"
          class="dashboard-mobile-surface border-hairline bg-card"
        >
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <Inbox aria-hidden="true" />
            </EmptyMedia>
            <EmptyTitle>该看板暂无图表</EmptyTitle>
            <EmptyDescription>请在桌面端添加图表后在手机端随时查看。</EmptyDescription>
          </EmptyHeader>
        </Empty>
      </template>
    </section>
  </div>
</template>

<style scoped>
.dashboard-mobile-header {
  padding-top: var(--safe-top);
  min-height: calc(56px + var(--safe-top));
}

.dashboard-mobile-switcher {
  max-width: 56vw;
}

.dashboard-mobile-body {
  padding-bottom: var(--mobile-dock-clearance);
}

.dashboard-mobile-surface {
  border-radius: var(--mobile-card-radius);
  box-shadow: var(--mobile-card-shadow);
}
</style>
