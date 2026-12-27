<script setup lang="ts">
import {
  CopyPlus,
  LayoutGrid,
  Maximize2,
  Plus,
  RefreshCw,
  Share2,
} from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import DashboardGlobalFilterBar from './DashboardGlobalFilterBar.vue'
import type {
  DashboardDetailResponse,
  DashboardGlobalFilters,
  DashboardMemberOption,
  DashboardOptionItem,
  DashboardSummaryResponse,
} from '@/schemas/dashboard'

interface Props {
  pinnedDashboards: DashboardSummaryResponse[]
  activeDashboard: DashboardDetailResponse | null
  globalFilters: DashboardGlobalFilters
  datePresets: DashboardOptionItem[]
  members: DashboardMemberOption[]
  products: DashboardOptionItem[]
  canEdit: boolean
  refreshing: boolean
  hasStaleUpdates: boolean
}

defineProps<Props>()

const emit = defineEmits<{
  'select-board': [publicId: string]
  'quick-create': []
  'open-directory': []
  'update:globalFilters': [filters: DashboardGlobalFilters]
  'save-as-new': []
  'open-share': []
  'enter-fullscreen': []
  refresh: []
  'add-chart': []
  'copy-preset': []
}>()
</script>

<template>
  <header class="flex flex-wrap items-center justify-between gap-space-3" aria-label="数据看板工具栏">
    <!-- Left: Pinned boards pill rail + '+' + 全部看板 -->
    <div class="flex min-w-0 flex-wrap items-center gap-space-2">
      <nav
        class="inline-flex max-w-full items-center gap-1 overflow-x-auto rounded-pill bg-[var(--surface-segmented)] p-1"
        aria-label="置顶数据看板"
      >
        <button
          v-for="board in pinnedDashboards"
          :key="board.public_id"
          type="button"
          class="h-control-sm shrink-0 rounded-pill px-control-lg text-control-sm font-medium transition-all"
          :class="
            activeDashboard?.public_id === board.public_id
              ? 'bg-card text-foreground shadow-1'
              : 'text-muted-foreground hover:text-foreground'
          "
          :aria-current="activeDashboard?.public_id === board.public_id ? 'page' : undefined"
          @click="emit('select-board', board.public_id)"
        >
          {{ board.name }}
        </button>

        <!-- Show active unpinned board inline as current pill so user always knows where they are -->
        <span
          v-if="
            activeDashboard !== null &&
            !pinnedDashboards.some((b) => b.public_id === activeDashboard?.public_id)
          "
          class="inline-flex h-control-sm shrink-0 items-center rounded-pill bg-card px-control-lg text-control-sm font-medium text-foreground shadow-1"
        >
          {{ activeDashboard.name }}
        </span>

        <Tooltip>
          <TooltipTrigger as-child>
            <button
              type="button"
              class="inline-flex h-control-sm w-7 shrink-0 items-center justify-center rounded-pill text-muted-foreground transition-colors hover:bg-card hover:text-foreground"
              aria-label="快速新建看板"
              data-testid="dashboard-quick-create-btn"
              @click="emit('quick-create')"
            >
              <Plus class="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </TooltipTrigger>
          <TooltipContent>快速新建看板</TooltipContent>
        </Tooltip>
      </nav>

      <Button
        type="button"
        variant="outline"
        size="sm"
        class="h-control-lg rounded-pill border-hairline bg-card px-control-lg text-control-sm font-medium shadow-none hover:bg-wash-hover"
        data-testid="dashboard-directory-btn"
        @click="emit('open-directory')"
      >
        <LayoutGrid class="mr-1.5 h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
        全部看板
      </Button>
    </div>

    <!-- Right: Global filter pill, Share, Fullscreen, Refresh, + 添加图表 / 复制改造 -->
    <div class="flex flex-wrap items-center gap-space-2">
      <DashboardGlobalFilterBar
        :model-value="globalFilters"
        :date-presets="datePresets"
        :members="members"
        :products="products"
        @update:model-value="emit('update:globalFilters', $event)"
        @save-as-new="emit('save-as-new')"
      />

      <Button
        v-if="activeDashboard !== null"
        type="button"
        variant="outline"
        size="sm"
        class="h-control-lg rounded-pill border-hairline bg-card px-control-lg text-control-sm font-medium shadow-none hover:bg-wash-hover"
        data-testid="dashboard-share-btn"
        @click="emit('open-share')"
      >
        <Share2 class="mr-1.5 h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
        共享
      </Button>

      <Tooltip>
        <TooltipTrigger as-child>
          <Button
            type="button"
            variant="outline"
            size="icon"
            class="h-control-lg w-9 rounded-pill border-hairline bg-card text-muted-foreground shadow-none hover:bg-wash-hover hover:text-foreground"
            aria-label="全屏演示"
            data-testid="dashboard-fullscreen-btn"
            @click="emit('enter-fullscreen')"
          >
            <Maximize2 class="h-4 w-4" aria-hidden="true" />
          </Button>
        </TooltipTrigger>
        <TooltipContent>全屏演示</TooltipContent>
      </Tooltip>

      <Tooltip>
        <TooltipTrigger as-child>
          <Button
            type="button"
            variant="outline"
            size="icon"
            class="relative h-control-lg w-9 rounded-pill border-hairline bg-card text-muted-foreground shadow-none hover:bg-wash-hover hover:text-foreground"
            aria-label="刷新数据"
            data-testid="dashboard-refresh-btn"
            @click="emit('refresh')"
          >
            <RefreshCw class="h-4 w-4" :class="refreshing ? 'animate-spin' : ''" aria-hidden="true" />
            <span
              v-if="hasStaleUpdates"
              class="absolute right-1.5 top-1.5 h-2 w-2 rounded-pill bg-brand-indicator"
              aria-hidden="true"
            />
          </Button>
        </TooltipTrigger>
        <TooltipContent>{{ hasStaleUpdates ? '有最新业务数据，点击刷新' : '刷新数据' }}</TooltipContent>
      </Tooltip>

      <Button
        v-if="canEdit"
        type="button"
        size="sm"
        class="h-control-lg rounded-pill px-control-lg text-control-sm font-medium"
        data-testid="dashboard-add-chart-btn"
        @click="emit('add-chart')"
      >
        <Plus class="mr-1.5 h-4 w-4" aria-hidden="true" />
        添加图表
      </Button>

      <Button
        v-else-if="activeDashboard !== null && activeDashboard.is_system_preset"
        type="button"
        size="sm"
        class="h-control-lg rounded-pill px-control-lg text-control-sm font-medium"
        data-testid="dashboard-copy-preset-btn"
        @click="emit('copy-preset')"
      >
        <CopyPlus class="mr-1.5 h-4 w-4" aria-hidden="true" />
        复制改造
      </Button>
    </div>
  </header>
</template>
