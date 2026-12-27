<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { ChevronDown, ChevronLeft, RefreshCw } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Skeleton } from '@/components/ui/skeleton'
import DashboardWidgetCard from './DashboardWidgetCard.vue'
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
    <!-- 移动端只读顶栏（对齐图 6 手机预览） -->
    <header class="sticky top-0 z-20 flex h-12 items-center justify-between border-b border-hairline bg-card px-space-2">
      <Button
        type="button"
        variant="ghost"
        size="sm"
        class="h-11 min-w-[44px] rounded-pill px-space-2 text-caption font-medium text-muted-foreground"
        data-testid="mobile-dashboard-back-btn"
        @click="router.push('/more')"
      >
        <ChevronLeft class="mr-0.5 h-4 w-4" aria-hidden="true" />
        更多
      </Button>

      <DropdownMenu>
        <DropdownMenuTrigger as-child>
          <button
            type="button"
            class="inline-flex h-11 max-w-[56vw] items-center gap-1 rounded-pill px-space-2 text-body font-semibold text-foreground"
            data-testid="mobile-board-switcher"
          >
            <span class="truncate">{{ activeDashboard?.name || '数据看板' }}</span>
            <ChevronDown class="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="center" class="w-56">
          <DropdownMenuItem
            v-for="board in orderedDashboards"
            :key="board.public_id"
            :class="board.public_id === activeDashboard?.public_id ? 'font-semibold text-brand' : ''"
            @select="emit('select-board', board.public_id)"
          >
            <span class="truncate">{{ board.name }}</span>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <Button
        type="button"
        variant="ghost"
        size="icon"
        class="h-11 w-11 rounded-pill text-muted-foreground"
        aria-label="刷新看板数据"
        :disabled="refreshing"
        data-testid="mobile-dashboard-refresh-btn"
        @click="emit('refresh')"
      >
        <RefreshCw class="h-4 w-4" :class="refreshing ? 'animate-spin' : ''" aria-hidden="true" />
      </Button>
    </header>

    <!-- 快捷时间与成员筛选条 -->
    <div class="flex items-center justify-between gap-space-2 px-space-3 py-space-2.5">
      <div class="flex items-center gap-1.5 overflow-x-auto" role="group" aria-label="快捷时间范围">
        <button
          v-for="opt in QUICK_DATE_PRESETS"
          :key="opt.value"
          type="button"
          class="h-8 shrink-0 rounded-pill px-space-3 text-caption font-medium transition-colors"
          :class="
            globalFilters.date_preset === opt.value
              ? 'bg-brand text-white shadow-1'
              : 'border border-hairline bg-card text-foreground'
          "
          :aria-pressed="globalFilters.date_preset === opt.value"
          :data-testid="`mobile-time-pill-${opt.value}`"
          @click="toggleDatePreset(opt.value)"
        >
          {{ opt.label }}
        </button>
      </div>

      <DropdownMenu>
        <DropdownMenuTrigger as-child>
          <button
            type="button"
            class="inline-flex h-8 shrink-0 items-center gap-1 rounded-pill border border-hairline bg-card px-space-3 text-caption font-medium text-foreground"
            data-testid="mobile-member-filter"
          >
            <span class="max-w-[72px] truncate">{{ activeMemberLabel }}</span>
            <ChevronDown class="h-3 w-3 text-muted-foreground" aria-hidden="true" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" class="max-h-64 w-44 overflow-y-auto">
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

    <!-- 移动端只读画布 -->
    <main class="flex flex-1 flex-col gap-space-3 px-space-3 pb-24">
      <template v-if="activeLoading && activeDashboard === null">
        <div class="grid grid-cols-2 gap-space-3">
          <Skeleton class="h-28 rounded-xl" />
          <Skeleton class="h-28 rounded-xl" />
        </div>
        <Skeleton class="h-64 rounded-xl" />
      </template>

      <template v-else-if="activeDashboard !== null">
        <!-- KPI 2列网格 -->
        <div v-if="kpiWidgets.length > 0" class="grid grid-cols-2 gap-space-3">
          <DashboardWidgetCard
            v-for="widget in kpiWidgets"
            :key="widget.public_id"
            :widget="widget"
            :loading="stateOf(widget.public_id).loading"
            :error="stateOf(widget.public_id).error"
            :data="stateOf(widget.public_id).data"
            :can-edit="false"
            compact
            :has-global-filters="hasActiveFilters"
            @retry="emit('retry', $event)"
            @drilldown="(w, p) => emit('drilldown', w, p)"
            @clear-filters="emit('clear-filters')"
          />
        </div>

        <!-- 图表卡片单列全宽 -->
        <DashboardWidgetCard
          v-for="widget in chartWidgets"
          :key="widget.public_id"
          :widget="widget"
          :loading="stateOf(widget.public_id).loading"
          :error="stateOf(widget.public_id).error"
          :data="stateOf(widget.public_id).data"
          :can-edit="false"
          compact
          :has-global-filters="hasActiveFilters"
          @retry="emit('retry', $event)"
          @drilldown="(w, p) => emit('drilldown', w, p)"
          @clear-filters="emit('clear-filters')"
        />

        <div
          v-if="orderedWidgets.length === 0"
          class="rounded-xl border border-dashed border-hairline bg-card px-space-4 py-12 text-center text-caption text-muted-foreground"
        >
          该看板暂无图表，请在桌面端添加图表
        </div>
      </template>
    </main>
  </div>
</template>
