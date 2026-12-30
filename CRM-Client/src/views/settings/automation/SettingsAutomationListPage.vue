<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import { Plug, Plus, Shield, Sparkles, X } from 'lucide-vue-next'
import automationApi from '@/api/automation'
import type { AutomationListItem } from '@/schemas/automation'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import { Switch } from '@/components/ui/switch'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  DataTable,
  ErrorState,
  LoadingSkeleton,
  StatusBadge,
  TableToolbarButton,
  TopBarTabs,
  defineListFields,
} from '@/components/crmwolf'
import type {
  ActionConfig,
  ListFilterCondition,
  ListSortCondition,
  TableRowActionSet,
} from '@/components/crmwolf'
import type { ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import { usePageTitle } from '@/composables/usePageTitle'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { getSettingsNavigationItem } from '@/settingsNavigation'
import type { HeaderAction, TabItem } from '@/stores/header'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import { confirmDialog } from '@/utils/confirmDialog'
import { handleApiError } from '@/utils/errorHandler'
import SettingsContent from '@/views/settings/SettingsContent.vue'
import { useSettingsPagination } from '@/views/settings/useSettingsPagination'

usePageTitle()

const route = useRoute()
const router = useRouter()
const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const { canAccess, permissionsUnavailable, permissionsPending } = useSettingsAccess()

const settingsItem = getSettingsNavigationItem('automation')
const hasAccess = computed(() => settingsItem !== undefined && canAccess(settingsItem))
const canCreate = computed(() => hasAccess.value && permissionStore.hasPermission('automation:create'))
const canEdit = computed(() => hasAccess.value && permissionStore.hasPermission('automation:edit'))
const canPublish = computed(() => hasAccess.value && permissionStore.hasPermission('automation:publish'))
const canManageRoles = computed(() => permissionStore.hasPermission('role:view'))
const retryingPermissions = computed(() => permissionStore.loadState === 'loading')

const retryPermissions = async (): Promise<void> => {
  await teamStore.retryPermissionSync()
}

const activeTab = ref<'assistant' | 'linkage'>('assistant')
const automationTabs: TabItem[] = [
  { key: 'assistant', label: '助手型流程' },
  { key: 'linkage', label: '联动规则' },
]

const items = ref<AutomationListItem[]>([])
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)
const actionBusyId = ref<string | null>(null)

const submittedSearch = ref('')
const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])
const migrationDismissed = ref(false)

const showMigrationBanner = computed(
  () => route.query['migrated'] === '1' && !migrationDismissed.value,
)

const fields: ListFieldDefinition[] = defineListFields([
  {
    key: 'name',
    label: '名称与一句话规则',
    type: 'text',
    column: { fixed: 'left', multiline: true },
    filter: false,
    filterDisabledReason: '请使用顶部搜索框搜索名称或规则',
    sort: true,
  },
  {
    key: 'status',
    label: '状态',
    type: 'enum',
    options: [
      { value: 'published', label: '已发布' },
      { value: 'draft', label: '草稿' },
      { value: 'paused', label: '已暂停' },
    ],
    column: { width: '110px' },
    filter: true,
    sort: false,
    sortDisabledReason: '状态不支持排序',
  },
  {
    key: 'trigger_kind',
    label: '触发方式',
    type: 'enum',
    options: [
      { value: 'schedule', label: '定时' },
      { value: 'event', label: '事件' },
      { value: 'manual', label: '手动' },
    ],
    column: false,
    filter: true,
    sort: false,
    sortDisabledReason: '触发方式不支持排序',
  },
  {
    key: 'last_run',
    label: '最近一次运行',
    column: { width: '240px', multiline: true },
    filter: false,
    sort: false,
    filterDisabledReason: '运行摘要不支持筛选',
    sortDisabledReason: '运行摘要不支持排序',
  },
  {
    key: 'enabled',
    label: '启用',
    column: { width: '80px', align: 'center' },
    filter: false,
    sort: false,
    filterDisabledReason: '请使用状态筛选',
    sortDisabledReason: '启用状态不支持排序',
  },
  {
    key: 'updated_time',
    label: '更新时间',
    type: 'date',
    column: false,
    filter: false,
    filterDisabledReason: '当前列表按更新时间排序',
    sort: true,
  },
])

const matchesEnumFilter = (actualValue: string, cond: ListFilterCondition): boolean => {
  const raw = cond.value
  const values = Array.isArray(raw) ? raw.map((v) => String(v)) : raw !== undefined && raw !== null && raw !== '' ? [String(raw)] : []
  if (cond.op === 'is_empty') return actualValue === ''
  if (cond.op === 'is_not_empty') return actualValue !== ''
  if (values.length === 0) return true
  if (cond.op === 'neq' || cond.op === 'not_in') {
    return !values.includes(actualValue)
  }
  return values.includes(actualValue)
}

const filteredItems = computed(() => {
  const q = submittedSearch.value.trim().toLowerCase()
  const list = items.value.filter((item) => {
    for (const cond of activeFilters.value) {
      if (cond.field === 'status' && !matchesEnumFilter(item.status, cond)) return false
      if (cond.field === 'trigger_kind' && !matchesEnumFilter(item.trigger_kind, cond)) return false
    }
    if (q.length > 0) {
      const hitName = item.name.toLowerCase().includes(q)
      const hitSentence = item.sentence.toLowerCase().includes(q)
      const hitCode = item.code.toLowerCase().includes(q)
      if (!hitName && !hitSentence && !hitCode) return false
    }
    return true
  })
  return [...list].sort((a, b) => {
    for (const sort of activeSorts.value) {
      const dir = sort.direction === 'asc' ? 1 : -1
      if (sort.field === 'name') {
        const diff = a.name.localeCompare(b.name, 'zh-CN')
        if (diff !== 0) return diff * dir
      } else if (sort.field === 'updated_time') {
        const diff = a.updated_time.localeCompare(b.updated_time)
        if (diff !== 0) return diff * dir
      }
    }
    return b.updated_time.localeCompare(a.updated_time)
  })
})

const {
  page,
  pageSize,
  total,
  paginatedItems,
  handlePageChange,
  handlePageSizeChange,
} = useSettingsPagination(filteredItems, { resetOn: [submittedSearch, activeFilters, activeSorts] })

const hasActiveQuery = computed(
  () => submittedSearch.value.trim() !== '' || activeFilters.value.length > 0,
)

const loadAutomations = async (): Promise<void> => {
  if (!hasAccess.value || teamStore.currentTeam?.id === undefined) return
  loading.value = true
  loadError.value = null
  try {
    items.value = await automationApi.list()
  } catch (err) {
    loadError.value = toFeedbackError(err, '加载自动化列表失败')
  } finally {
    loading.value = false
  }
}

watch(
  [hasAccess, (): number | undefined => teamStore.currentTeam?.id],
  () => {
    void loadAutomations()
  },
  { immediate: true },
)

const handleTabChange = (nextTab: string): void => {
  activeTab.value = nextTab === 'linkage' ? 'linkage' : 'assistant'
}

const handleSearchApply = (value: string): void => {
  submittedSearch.value = value.trim()
}

const handleSearchClear = (): void => {
  submittedSearch.value = ''
}

const handleFilterApply = (next: ListFilterCondition[]): void => {
  activeFilters.value = next
}

const handleClearAll = (): void => {
  activeFilters.value = []
  activeSorts.value = []
  submittedSearch.value = ''
}

const handleSortApply = (next: ListSortCondition[]): void => {
  activeSorts.value = next
}

const handleSortReset = (): void => {
  activeSorts.value = []
}

const formatShortTime = (iso: string | null | undefined): string => {
  if (iso === null || iso === undefined || iso === '') return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  const h = String(date.getHours()).padStart(2, '0')
  const min = String(date.getMinutes()).padStart(2, '0')
  return `${m}-${d} ${h}:${min}`
}

const formatElapsed = (ms: number | null | undefined): string => {
  if (ms === null || ms === undefined || ms <= 0) return ''
  if (ms < 1000) return `耗时 ${ms} 毫秒`
  return `耗时 ${(ms / 1000).toFixed(1)} 秒`
}

const handleToggleEnable = async (item: AutomationListItem, nextEnabled: boolean): Promise<void> => {
  if (!canPublish.value || item.status === 'draft') return
  actionBusyId.value = item.public_id
  try {
    if (nextEnabled) {
      await automationApi.resume(item.public_id)
      toast.success(`已启用「${item.name}」`)
    } else {
      await automationApi.pause(item.public_id)
      toast.success(`已暂停「${item.name}」`)
    }
    await loadAutomations()
  } catch (err) {
    handleApiError(err, nextEnabled ? '启用失败' : '暂停失败')
  } finally {
    actionBusyId.value = null
  }
}

const handlePublish = async (item: AutomationListItem): Promise<void> => {
  if (!canPublish.value) return
  actionBusyId.value = item.public_id
  try {
    await automationApi.publish(item.public_id)
    toast.success(`已发布「${item.name}」`)
    await loadAutomations()
  } catch (err) {
    handleApiError(err, '发布失败')
  } finally {
    actionBusyId.value = null
  }
}

const handleDryRun = async (item: AutomationListItem): Promise<void> => {
  actionBusyId.value = item.public_id
  try {
    const run = await automationApi.dryRun(item.public_id)
    toast.success('试运行已完成')
    void router.push(`/settings/automation/${item.public_id}/runs/${run.public_id}`)
  } catch (err) {
    handleApiError(err, '试运行失败')
  } finally {
    actionBusyId.value = null
  }
}

const handleDelete = async (item: AutomationListItem): Promise<void> => {
  const confirmed = await confirmDialog(
    `删除后「${item.name}」将停止触发并移除其配置记录，确认删除吗？`,
    '删除自动化',
    { confirmText: '确认删除', cancelText: '取消', variant: 'destructive' },
  )
  if (!confirmed) return
  actionBusyId.value = item.public_id
  try {
    await automationApi.remove(item.public_id)
    toast.success(`已删除「${item.name}」`)
    await loadAutomations()
  } catch (err) {
    handleApiError(err, '删除失败')
  } finally {
    actionBusyId.value = null
  }
}

const asAutomationHandler = (handler: (row: AutomationListItem) => void): ActionConfig['handler'] => {
  return (row) => {
    handler(row as AutomationListItem)
  }
}

const getRowActions = (row: AutomationListItem): TableRowActionSet => {
  const busy = actionBusyId.value === row.public_id
  const isPublishedActive = row.status === 'published' && row.enabled
  const canResumeDirectly = row.status === 'paused' && !row.has_unpublished_changes
  return {
    primaryActions: [],
    secondaryActions: [
      {
        id: 'detail',
        label: '查看详情与运行记录',
        visible: true,
        handler: asAutomationHandler((item) => {
          void router.push(`/settings/automation/${item.public_id}`)
        }),
      },
      {
        id: 'edit',
        label: '编辑',
        visible: canEdit.value,
        handler: asAutomationHandler((item) => {
          void router.push(`/settings/automation/${item.public_id}/edit`)
        }),
      },
      {
        label: '暂停',
        visible: canPublish.value && isPublishedActive,
        disabled: busy,
        handler: asAutomationHandler((item) => {
          void handleToggleEnable(item, false)
        }),
      },
      {
        label: canResumeDirectly ? '重新启用' : '发布',
        visible: canPublish.value && !isPublishedActive,
        disabled: busy,
        handler: asAutomationHandler((item) => {
          if (item.status === 'paused' && !item.has_unpublished_changes) {
            void handleToggleEnable(item, true)
          } else {
            void handlePublish(item)
          }
        }),
      },
      {
        label: '立即试运行',
        visible: canEdit.value,
        disabled: busy,
        handler: asAutomationHandler((item) => {
          void handleDryRun(item)
        }),
      },
      {
        id: 'delete',
        label: '删除',
        destructive: true,
        risk: 'destructive',
        visible: canEdit.value,
        disabled: busy,
        handler: asAutomationHandler((item) => {
          void handleDelete(item)
        }),
      },
    ],
  }
}

useTopBarRegistration({
  actionDeps: [canCreate],
  actions: (): HeaderAction[] => [{
    id: 'create-automation',
    label: '新建自动化',
    type: 'primary',
    icon: Plus,
    visible: canCreate.value,
    handler: (): void => {
      void router.push('/settings/automation/new')
    },
  }],
})
</script>

<template>
  <SettingsContent ariaLabel="自动化设置">
    <ErrorState
      v-if="permissionsUnavailable"
      variant="error"
      title="权限信息暂不可用"
      description="暂时无法确认你的自动化访问权限，请重试权限同步。"
    >
      <template #action>
        <Button type="button" variant="outline" size="sm" :loading="retryingPermissions" @click="retryPermissions">
          重试权限同步
        </Button>
      </template>
    </ErrorState>

    <LoadingSkeleton v-else-if="permissionsPending" type="table" :rows="6" />

    <ErrorState
      v-else-if="!hasAccess"
      variant="forbidden"
      title="无权访问自动化"
      description="当前角色未开通「查看自动化」权限，请联系团队管理员在角色管理中授权。"
    />

    <template v-else>
      <Alert v-if="showMigrationBanner" variant="info" class="pr-space-8">
        <Sparkles class="size-4" aria-hidden="true" />
        <AlertDescription class="flex items-start justify-between gap-space-3">
          <span>原「提醒规则」已升级并迁移至「自动化」；已有定时提醒均已保留并继续按原计划运行。</span>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            class="shrink-0"
            aria-label="关闭提示"
            @click="migrationDismissed = true"
          >
            <X class="size-4" aria-hidden="true" />
          </Button>
        </AlertDescription>
      </Alert>

      <DataTable
        density="compact"
        row-key="public_id"
        :fields="fields"
        :data="paginatedItems"
        :loading="loading"
        :load-error="loadError"
        :page="page"
        :page-size="pageSize"
        :total="total"
        :content-hidden="activeTab === 'linkage'"
        height="calc(100vh - 65px)"
        height-strategy="fill"
        scroll-mode="contained"
        compact-pagination
        empty-title="还没有配置自动化流程"
        empty-description="从商机停留、回款催收、合同审批通知或周度客户简报模板开始，几分钟即可上线。"
        filtered-empty-title="没有符合条件的自动化"
        filtered-empty-description="试试放宽筛选条件或清空搜索关键词。"
        :empty-reason="hasActiveQuery ? 'filtered' : 'not-created'"
        :get-row-actions="getRowActions"
        :filters="activeFilters"
        :sorts="activeSorts"
        row-interactive
        search-enabled
        :search="submittedSearch"
        search-placeholder="搜索自动化名称或一句话规则"
        :search-loading="loading"
        @update:page="handlePageChange"
        @update:page-size="handlePageSizeChange"
        @search-apply="handleSearchApply"
        @search-clear="handleSearchClear"
        @filter-apply="handleFilterApply"
        @clear-filters="handleClearAll"
        @filter-reset="handleClearAll"
        @sort-apply="handleSortApply"
        @sort-reset="handleSortReset"
        @retry="loadAutomations"
        @row-click="(row: AutomationListItem) => router.push(`/settings/automation/${row.public_id}`)"
      >
        <template #toolbarLeft>
          <TopBarTabs
            :tabs="automationTabs"
            :active-tab="activeTab"
            :show-custom-menu="false"
            @update:active-tab="handleTabChange"
          />
        </template>

        <template v-if="canManageRoles || canCreate" #tableTools>
          <TableToolbarButton
            v-if="canManageRoles"
            icon-only
            tooltip="管理自动化权限"
            aria-label="管理自动化权限"
            @click="router.push('/settings/roles')"
          >
            <Shield class="size-4" aria-hidden="true" />
          </TableToolbarButton>
          <Button
            v-if="canCreate"
            type="button"
            class="h-control gap-space-1 px-space-4 text-control-sm font-medium shadow-1"
            @click="router.push('/settings/automation/new')"
          >
            <Plus class="size-3.5" aria-hidden="true" />
            新建自动化
          </Button>
        </template>

        <template v-if="activeTab === 'linkage'" #replacement>
          <div class="flex flex-1 items-center justify-center p-space-6">
            <Empty variant="plain">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <Plug aria-hidden="true" />
                </EmptyMedia>
                <EmptyTitle>联动规则将在后续版本提供</EmptyTitle>
                <EmptyDescription>
                  所有「当…就…」的系统自带规则会列在这里：团队习惯类的可关可改，事实类的只能查看。
                </EmptyDescription>
              </EmptyHeader>
            </Empty>
          </div>
        </template>

        <template #cell-name="{ row }">
          <div class="data-table-stacked-cell min-w-0">
            <div class="flex min-w-0 flex-wrap items-center gap-space-2">
              <RouterLink
                :to="`/settings/automation/${row.public_id}`"
                class="min-w-0 max-w-full truncate text-body font-medium text-brand hover:underline"
                @click.stop
              >
                {{ row.name }}
              </RouterLink>
              <Badge
                v-if="row.has_unpublished_changes && row.current_version > 0"
                variant="outline"
                class="font-medium"
              >
                有未发布修改
              </Badge>
            </div>
            <p class="mt-space-1 line-clamp-2 text-caption text-muted-foreground">
              {{ row.sentence }}
            </p>
            <p v-if="row.pause_reason" class="mt-space-1 text-caption text-tone-danger">
              暂停原因：{{ row.pause_reason }}
            </p>
          </div>
        </template>

        <template #cell-status="{ row }">
          <StatusBadge type="automation" :status="row.status" size="small" />
        </template>

        <template #cell-last_run="{ row }">
          <div class="data-table-stacked-cell min-w-0 text-caption">
            <template v-if="row.last_run">
              <div class="tabular-nums text-muted-foreground">
                {{ formatShortTime(row.last_run.created_time) }}
                <span v-if="row.last_run.elapsed_ms"> · {{ formatElapsed(row.last_run.elapsed_ms) }}</span>
              </div>
              <div class="mt-space-1 flex min-w-0 max-w-full flex-col items-start gap-space-1">
                <Tooltip v-if="row.last_run.summary_text">
                  <TooltipTrigger as-child>
                    <div class="min-w-0 max-w-full">
                      <StatusBadge
                        type="automationRun"
                        :status="row.last_run.status"
                        :label="row.last_run.summary_text"
                        size="small"
                        class="!inline-block min-w-0 max-w-full truncate align-middle [&_.status-badge-dot]:inline-block [&_.status-badge-dot]:align-middle"
                      />
                    </div>
                  </TooltipTrigger>
                  <TooltipContent>{{ row.last_run.summary_text }}</TooltipContent>
                </Tooltip>
                <StatusBadge
                  v-else
                  type="automationRun"
                  :status="row.last_run.status"
                  size="small"
                />
                <RouterLink
                  :to="`/settings/automation/${row.public_id}/runs/${row.last_run.public_id}`"
                  class="font-medium text-brand hover:underline"
                  @click.stop
                >
                  查看运行详情
                </RouterLink>
              </div>
            </template>
            <template v-else>
              <div class="font-medium text-foreground">尚未运行</div>
              <div class="mt-space-1 text-muted-foreground">
                {{ row.status === 'draft' ? '发布后才开始接收事件' : '等待下一次触发' }}
              </div>
            </template>
          </div>
        </template>

        <template #cell-enabled="{ row }">
          <div class="inline-flex items-center justify-center" @click.stop>
            <Switch
              size="sm"
              :model-value="row.enabled"
              :disabled="!canPublish || row.status === 'draft' || actionBusyId === row.public_id"
              :aria-label="`切换启用状态：${row.name}`"
              @update:model-value="(val) => handleToggleEnable(row, Boolean(val))"
            />
          </div>
        </template>

        <template #mobile-card="{ row }">
          <div class="flex items-start justify-between gap-space-2">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-space-2">
                <RouterLink
                  :to="`/settings/automation/${row.public_id}`"
                  class="inline-flex items-center truncate text-body font-medium text-brand hover:underline"
                  @click.stop
                >
                  {{ row.name }}
                </RouterLink>
                <StatusBadge type="automation" :status="row.status" size="small" />
              </div>
              <p class="mt-space-1 line-clamp-2 text-caption text-muted-foreground">
                {{ row.sentence }}
              </p>
              <p v-if="row.pause_reason" class="mt-space-1 text-caption text-tone-danger">
                暂停原因：{{ row.pause_reason }}
              </p>
            </div>
            <div
              class="flex min-h-touch-target min-w-touch-target shrink-0 items-center justify-center"
              @click.stop
            >
              <Switch
                :model-value="row.enabled"
                :disabled="!canPublish || row.status === 'draft' || actionBusyId === row.public_id"
                :aria-label="`切换启用状态：${row.name}`"
                @update:model-value="(val) => handleToggleEnable(row, Boolean(val))"
              />
            </div>
          </div>

          <div class="mt-space-2 flex flex-wrap items-center justify-between gap-space-2 text-caption text-muted-foreground">
            <template v-if="row.last_run">
              <span class="tabular-nums">
                最近运行：{{ formatShortTime(row.last_run.created_time) }}
              </span>
              <RouterLink
                :to="`/settings/automation/${row.public_id}/runs/${row.last_run.public_id}`"
                class="font-medium text-brand hover:underline"
                @click.stop
              >
                查看运行详情
              </RouterLink>
            </template>
            <span v-else>
              {{ row.status === 'draft' ? '发布后才开始接收事件' : '等待下一次触发' }}
            </span>
          </div>
        </template>
      </DataTable>
    </template>
  </SettingsContent>
</template>
