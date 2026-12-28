<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  Copy,
  LayoutGrid,
  Maximize2,
  Plus,
  RefreshCw,
  Share2,
} from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { TableToolbarButton, TopBarTabs } from '@/components/crmwolf'
import type { TabItem } from '@/stores/header'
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

const props = defineProps<Props>()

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

const filterBarRef = ref<{ openPopover: () => void } | null>(null)

const boardTabs = computed<TabItem[]>(() => {
  const items: TabItem[] = props.pinnedDashboards.map((board) => ({
    key: board.public_id,
    label: board.name,
    viewKind: board.is_system_preset ? 'built-in' : 'custom',
  }))
  const active = props.activeDashboard
  if (active !== null && !props.pinnedDashboards.some((b) => b.public_id === active.public_id)) {
    items.push({
      key: active.public_id,
      label: active.name,
      viewKind: active.is_system_preset ? 'built-in' : 'custom',
    })
  }
  return items
})

const showPrimaryCta = computed<boolean>(
  () => props.canEdit || (props.activeDashboard !== null && props.activeDashboard.is_system_preset),
)

defineExpose({
  openFilterPopover: (): void => {
    filterBarRef.value?.openPopover()
  },
})
</script>

<template>
  <header
    class="flex min-h-control flex-wrap items-center justify-between gap-space-4"
    aria-label="数据看板工具栏"
  >
    <!-- Left: TopBarTabs + 32x32 LayoutGrid directory button immediately adjacent to ListPlus -->
    <div class="flex min-w-0 flex-1 items-center">
      <TopBarTabs
        :tabs="boardTabs"
        :active-tab="activeDashboard?.public_id ?? ''"
        :show-tab-popover="false"
        :can-add-view="true"
        add-view-label="新建看板"
        blank-view-title="空白看板"
        blank-view-description="从空白画布开始创建"
        class="min-w-0"
        @change="emit('select-board', $event)"
        @add-view="emit('quick-create')"
      >
        <template #trailing>
          <TableToolbarButton
            icon-only
            tooltip="全部看板"
            aria-label="全部看板"
            data-testid="dashboard-directory-btn"
            @click="emit('open-directory')"
          >
            <LayoutGrid class="size-icon-sm" aria-hidden="true" />
          </TableToolbarButton>
        </template>
      </TopBarTabs>
    </div>

    <!-- Right: 32x32 icon-only tool buttons + 1x18px divider + 28px black CTA -->
    <div class="flex shrink-0 items-center gap-control">
      <DashboardGlobalFilterBar
        ref="filterBarRef"
        :model-value="globalFilters"
        :date-presets="datePresets"
        :members="members"
        :products="products"
        @update:model-value="emit('update:globalFilters', $event)"
        @save-as-new="emit('save-as-new')"
      />

      <TableToolbarButton
        v-if="activeDashboard !== null"
        icon-only
        tooltip="共享设置"
        aria-label="共享设置"
        data-testid="dashboard-share-btn"
        @click="emit('open-share')"
      >
        <Share2 class="size-icon-sm" aria-hidden="true" />
      </TableToolbarButton>

      <TableToolbarButton
        icon-only
        :disabled="activeDashboard === null || activeDashboard.widgets.length === 0"
        :tooltip="activeDashboard === null || activeDashboard.widgets.length === 0 ? '暂无可演示图表' : '全屏演示'"
        aria-label="全屏演示"
        data-testid="dashboard-fullscreen-btn"
        @click="emit('enter-fullscreen')"
      >
        <Maximize2 class="size-icon-sm" aria-hidden="true" />
      </TableToolbarButton>

      <TableToolbarButton
        icon-only
        :active="hasStaleUpdates"
        :tooltip="hasStaleUpdates ? '有最新业务数据，点击刷新' : '刷新数据'"
        aria-label="刷新数据"
        data-testid="dashboard-refresh-btn"
        @click="emit('refresh')"
      >
        <RefreshCw
          class="size-icon-sm"
          :class="refreshing ? 'animate-spin motion-reduce:animate-none' : ''"
          aria-hidden="true"
        />
      </TableToolbarButton>

      <span v-if="showPrimaryCta" class="dashboard-toolbar-divider" aria-hidden="true" />

      <Button
        v-if="canEdit"
        type="button"
        size="sm"
        class="h-8 gap-space-1 px-space-4 text-caption font-medium shadow-1"
        data-testid="dashboard-add-chart-btn"
        @click="emit('add-chart')"
      >
        <Plus class="size-icon-sm" aria-hidden="true" />
        添加图表
      </Button>

      <Button
        v-else-if="activeDashboard !== null && activeDashboard.is_system_preset"
        type="button"
        size="sm"
        class="h-8 gap-space-1 px-space-4 text-caption font-medium shadow-1"
        data-testid="dashboard-copy-preset-btn"
        @click="emit('copy-preset')"
      >
        <Copy class="size-icon-sm" aria-hidden="true" />
        复制改造
      </Button>
    </div>
  </header>
</template>

<style scoped>
.dashboard-toolbar-divider {
  width: 1px;
  height: 18px;
  margin: 0 4px;
  background: hsl(var(--border));
  flex-shrink: 0;
}
</style>
