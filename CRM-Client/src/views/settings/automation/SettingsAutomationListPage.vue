<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import {
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  Filter,
  MoreHorizontal,
  Pencil,
  Plug,
  Plus,
  Shield,
  Sparkles,
  X,
} from 'lucide-vue-next'
import automationApi from '@/api/automation'
import type { AutomationListItem } from '@/schemas/automation'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Switch } from '@/components/ui/switch'
import {
  DataViewStatePanel,
  ErrorState,
  InputField,
  LoadingSkeleton,
  SelectField,
  StatusBadge,
} from '@/components/crmwolf'
import { usePageTitle } from '@/composables/usePageTitle'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { getSettingsNavigationItem } from '@/settingsNavigation'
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

const items = ref<AutomationListItem[]>([])
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)
const actionBusyId = ref<string | null>(null)

const searchQuery = ref('')
const statusFilter = ref<'all' | 'published' | 'draft' | 'paused'>('all')
const triggerFilter = ref<'all' | 'schedule' | 'event' | 'manual'>('all')
const sortBy = ref<'updated' | 'name'>('updated')
const migrationDismissed = ref(false)

const showMigrationBanner = computed(
  () => route.query['migrated'] === '1' && !migrationDismissed.value,
)

const STATUS_LABELS: Record<string, string> = {
  published: '已发布',
  draft: '草稿',
  paused: '已暂停',
}

const TRIGGER_LABELS: Record<string, string> = {
  schedule: '定时',
  event: '事件',
  manual: '手动',
}

const activeFilterChips = computed(() => {
  const chips: { key: 'status' | 'trigger'; label: string }[] = []
  if (statusFilter.value !== 'all') {
    chips.push({ key: 'status', label: `状态 ${STATUS_LABELS[statusFilter.value] ?? statusFilter.value}` })
  }
  if (triggerFilter.value !== 'all') {
    chips.push({ key: 'trigger', label: `触发方式 ${TRIGGER_LABELS[triggerFilter.value] ?? triggerFilter.value}` })
  }
  return chips
})

const filteredItems = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  const list = items.value.filter((item) => {
    if (statusFilter.value !== 'all' && item.status !== statusFilter.value) return false
    if (triggerFilter.value !== 'all' && item.trigger_kind !== triggerFilter.value) return false
    if (q.length > 0) {
      const hitName = item.name.toLowerCase().includes(q)
      const hitSentence = item.sentence.toLowerCase().includes(q)
      const hitCode = item.code.toLowerCase().includes(q)
      if (!hitName && !hitSentence && !hitCode) return false
    }
    return true
  })
  return [...list].sort((a, b) => {
    if (sortBy.value === 'name') return a.name.localeCompare(b.name, 'zh-CN')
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
} = useSettingsPagination(filteredItems, { resetOn: [searchQuery, statusFilter, triggerFilter, sortBy] })

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))

const pageSizeOptions = [
  { value: '10', label: '每页 10 条' },
  { value: '20', label: '每页 20 条' },
  { value: '50', label: '每页 50 条' },
]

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

const clearFilter = (key: 'status' | 'trigger'): void => {
  if (key === 'status') statusFilter.value = 'all'
  if (key === 'trigger') triggerFilter.value = 'all'
}

const clearAllFilters = (): void => {
  statusFilter.value = 'all'
  triggerFilter.value = 'all'
  searchQuery.value = ''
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
</script>

<template>

  <SettingsContent ariaLabel="自动化设置">
    <div v-if="permissionsPending" class="py-4">
      <LoadingSkeleton :rows="4" />
    </div>

    <ErrorState
      v-else-if="permissionsUnavailable"
      title="权限状态暂不可用"
      description="暂时无法校验自动化访问权限，请稍后重试。"
      @retry="teamStore.retryPermissionSync()"
    />

    <ErrorState
      v-else-if="!hasAccess"
      variant="forbidden"
      title="无权访问自动化"
      description="当前角色未开通「查看自动化」权限，请联系团队管理员在角色管理中授权。"
    />

    <template v-else>
      <header class="flex flex-wrap items-start justify-between gap-4">
        <div class="min-w-0">
          <h1 class="text-xl font-semibold tracking-tight text-foreground">自动化</h1>
          <p class="mt-1 text-sm text-muted-foreground">
            所有「当...就...」的规则都在这里：助手型流程事后判断、写入前由人确认；联动规则条件满足当场生效。
          </p>
        </div>
        <Button
          v-if="canCreate"
          class="shrink-0 rounded-full"
          @click="router.push('/settings/automation/new')"
        >
          <Plus class="mr-1.5 size-4" aria-hidden="true" />
          新建自动化
        </Button>
      </header>

      <div
        v-if="showMigrationBanner"
        class="flex items-start justify-between gap-3 rounded-xl border border-border bg-card px-4 py-3 text-sm text-foreground shadow-xs"
      >
        <div class="flex items-center gap-2">
          <Sparkles class="size-4 shrink-0 text-primary" aria-hidden="true" />
          <span>原「提醒规则」已升级并迁移至「自动化」；已有定时提醒均已保留并继续按原计划运行。</span>
        </div>
        <Button type="button" variant="ghost" size="icon" aria-label="关闭迁移提示" @click="migrationDismissed = true">
          <X class="size-4" aria-hidden="true" />
        </Button>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex flex-wrap items-center gap-2">
          <InputField
            :model-value="searchQuery"
            type="search"
            placeholder="搜索自动化名称或一句话规则"
            aria-label="搜索自动化名称或一句话规则"
            class="w-full sm:w-72"
            @update:model-value="(v) => { searchQuery = String(v) }"
          />
          <Popover>
            <PopoverTrigger as-child>
              <Button type="button" variant="outline" size="sm">
                <Filter class="mr-1.5 size-3.5" aria-hidden="true" />
                筛选
              </Button>
            </PopoverTrigger>
            <PopoverContent align="start" class="w-64">
              <div class="flex flex-col gap-3">
                <SelectField
                  :model-value="statusFilter"
                  label="状态"
                  :options="[
                    { value: 'all', label: '全部状态' },
                    { value: 'published', label: '已发布' },
                    { value: 'draft', label: '草稿' },
                    { value: 'paused', label: '已暂停' },
                  ]"
                  @update:model-value="(v) => { statusFilter = v as typeof statusFilter }"
                />
                <SelectField
                  :model-value="triggerFilter"
                  label="触发方式"
                  :options="[
                    { value: 'all', label: '全部触发方式' },
                    { value: 'schedule', label: '定时' },
                    { value: 'event', label: '事件' },
                    { value: 'manual', label: '手动' },
                  ]"
                  @update:model-value="(v) => { triggerFilter = v as typeof triggerFilter }"
                />
              </div>
            </PopoverContent>
          </Popover>

          <Button
            type="button"
            variant="outline"
            size="sm"
            @click="sortBy = sortBy === 'updated' ? 'name' : 'updated'"
          >
            <ArrowUpDown class="mr-1.5 size-3.5" aria-hidden="true" />
            {{ sortBy === 'updated' ? '最近更新' : '按名称排序' }}
          </Button>
        </div>

        <Button
          v-if="canManageRoles"
          type="button"
          variant="outline"
          size="sm"
          @click="router.push('/settings/roles')"
        >
          <Shield class="mr-1.5 size-3.5" aria-hidden="true" />
          管理权限
        </Button>
      </div>

      <div
        v-if="activeFilterChips.length > 0"
        class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-card px-4 py-2.5 text-xs"
      >
        <div class="flex flex-wrap items-center gap-2">
          <span class="text-muted-foreground">已选筛选</span>
          <Badge
            v-for="chip in activeFilterChips"
            :key="chip.key"
            variant="secondary"
            class="gap-1"
          >
            {{ chip.label }}
            <button
              type="button"
              class="ml-0.5 rounded-full hover:text-foreground"
              :aria-label="`清除${chip.label}`"
              @click="clearFilter(chip.key)"
            >
              <X class="size-3" aria-hidden="true" />
            </button>
          </Badge>
        </div>
        <Button type="button" variant="ghost" size="sm" @click="clearAllFilters">
          清除全部
        </Button>
      </div>

      <ErrorState
        v-if="loadError"
        :title="loadError.title"
        :description="loadError.description"
        @retry="loadAutomations"
      />

      <LoadingSkeleton v-else-if="loading" :rows="5" />

      <template v-else>
        <section class="flex flex-col gap-3" aria-label="助手型流程">
          <div class="hidden grid-cols-[minmax(0,2.4fr)_110px_minmax(0,1.6fr)_80px_190px] items-center gap-4 px-4 text-xs font-medium text-muted-foreground lg:grid">
            <span>名称与一句话规则</span>
            <span>状态</span>
            <span>最近一次运行</span>
            <span>启用</span>
            <span class="text-right">操作</span>
          </div>

          <div class="flex flex-wrap items-center gap-2.5 px-1">
            <h2 class="text-sm font-semibold text-foreground">助手型流程</h2>
            <Badge variant="secondary">{{ filteredItems.length }}</Badge>
            <span class="text-xs text-muted-foreground">事后判断 · 写入前确认</span>
          </div>

          <DataViewStatePanel
            v-if="filteredItems.length === 0"
            state="empty"
            :empty-title="items.length === 0 ? '还没有配置自动化流程' : '没有符合条件的自动化'"
            :empty-description="items.length === 0 ? '从商机停留、回款催收、合同审批通知或周度客户简报模板开始，几分钟即可上线。' : '试试放宽筛选条件或清空搜索关键词。'"
          >
            <template #empty-action>
              <Button v-if="items.length === 0 && canCreate" size="sm" @click="router.push('/settings/automation/new')">
                <Plus class="mr-1.5 size-4" aria-hidden="true" />
                从模板新建自动化
              </Button>
              <Button v-else-if="items.length > 0" variant="outline" size="sm" @click="clearAllFilters">
                清除筛选条件
              </Button>
            </template>
          </DataViewStatePanel>
          <div v-else class="flex flex-col gap-2.5">
            <article
              v-for="item in paginatedItems"
              :key="item.public_id"
              class="grid grid-cols-1 items-center gap-3 rounded-xl border border-border bg-card px-4 py-3.5 shadow-xs transition-colors hover:border-primary/30 lg:grid-cols-[minmax(0,2.4fr)_110px_minmax(0,1.6fr)_80px_190px] lg:gap-4"
            >
              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <RouterLink
                    :to="`/settings/automation/${item.public_id}`"
                    class="truncate text-sm font-semibold text-foreground hover:text-primary hover:underline"
                  >
                    {{ item.name }}
                  </RouterLink>
                  <Badge v-if="item.has_unpublished_changes && item.current_version > 0" variant="outline">
                    有未发布修改
                  </Badge>
                </div>
                <p class="mt-1 line-clamp-2 text-xs text-muted-foreground">
                  {{ item.sentence }}
                </p>
                <p v-if="item.pause_reason" class="mt-1 text-xs text-destructive">
                  暂停原因：{{ item.pause_reason }}
                </p>
              </div>

              <div>
                <StatusBadge type="automation" :status="item.status" size="small" />
              </div>

              <div class="min-w-0 text-xs">
                <template v-if="item.last_run">
                  <div class="text-muted-foreground">
                    {{ formatShortTime(item.last_run.created_time) }}
                    <span v-if="item.last_run.elapsed_ms"> · {{ formatElapsed(item.last_run.elapsed_ms) }}</span>
                  </div>
                  <div class="mt-1 flex flex-col items-start gap-1">
                    <div class="max-w-full overflow-hidden" :title="item.last_run.summary_text || undefined">
                      <StatusBadge
                        type="automationRun"
                        :status="item.last_run.status"
                        :label="item.last_run.summary_text || undefined"
                        size="small"
                        class="max-w-full truncate"
                      />
                    </div>
                    <RouterLink
                      :to="`/settings/automation/${item.public_id}/runs/${item.last_run.public_id}`"
                      class="text-primary hover:underline"
                    >
                      查看运行详情
                    </RouterLink>
                  </div>
                </template>
                <template v-else>
                  <div class="font-medium text-foreground">尚未运行</div>
                  <div class="mt-0.5 text-muted-foreground">
                    {{ item.status === 'draft' ? '发布后才开始接收事件' : '等待下一次触发' }}
                  </div>
                </template>
              </div>

              <div class="flex items-center">
                <Switch
                  :model-value="item.enabled"
                  :disabled="!canPublish || item.status === 'draft' || actionBusyId === item.public_id"
                  :aria-label="`切换启用状态：${item.name}`"
                  class="!min-h-0 !min-w-0"
                  @update:model-value="(val) => handleToggleEnable(item, Boolean(val))"
                />
              </div>

              <div class="flex items-center justify-start gap-1.5 lg:justify-end">
                <Button
                  v-if="canEdit"
                  type="button"
                  variant="outline"
                  size="sm"
                  @click="router.push(`/settings/automation/${item.public_id}/edit`)"
                >
                  <Pencil class="mr-1 size-3.5" aria-hidden="true" />
                  编辑
                </Button>

                <Button
                  v-if="canPublish && item.status === 'published' && item.enabled"
                  type="button"
                  variant="outline"
                  size="sm"
                  :disabled="actionBusyId === item.public_id"
                  @click="handleToggleEnable(item, false)"
                >
                  暂停
                </Button>
                <Button
                  v-else-if="canPublish"
                  type="button"
                  size="sm"
                  class="rounded-full"
                  :disabled="actionBusyId === item.public_id"
                  @click="item.status === 'paused' && !item.has_unpublished_changes ? handleToggleEnable(item, true) : handlePublish(item)"
                >
                  发布
                </Button>

                <DropdownMenu>
                  <DropdownMenuTrigger as-child>
                    <Button type="button" variant="ghost" size="icon" :aria-label="`更多操作：${item.name}`">
                      <MoreHorizontal class="size-4" aria-hidden="true" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    <DropdownMenuItem @click="router.push(`/settings/automation/${item.public_id}`)">
                      查看详情与运行记录
                    </DropdownMenuItem>
                    <DropdownMenuItem v-if="canEdit" @click="handleDryRun(item)">
                      立即试运行
                    </DropdownMenuItem>
                    <DropdownMenuSeparator v-if="canEdit" />
                    <DropdownMenuItem v-if="canEdit" class="text-destructive" @click="handleDelete(item)">
                      删除
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
            </article>
          </div>
        </section>

        <section class="mt-2 flex flex-col gap-3" aria-label="联动规则">
          <div class="flex flex-wrap items-center gap-2.5 px-1">
            <h2 class="text-sm font-semibold text-foreground">联动规则</h2>
            <span class="text-xs text-muted-foreground">条件满足 · 当场生效</span>
            <Badge variant="secondary">后续版本提供</Badge>
          </div>

          <div class="flex items-center gap-4 rounded-xl border border-border bg-muted/35 p-4">
            <div class="flex size-10 shrink-0 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground">
              <Plug class="size-5" aria-hidden="true" />
            </div>
            <div class="min-w-0">
              <div class="text-sm font-medium text-foreground">联动规则将在后续版本提供</div>
              <p class="mt-0.5 text-xs text-muted-foreground">
                系统自带的规则会列在这里：团队习惯类的可关可改，事实类的只能查看。
              </p>
            </div>
          </div>
        </section>

        <footer
          v-if="total > 0"
          class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card px-4 py-2.5 text-xs text-muted-foreground"
        >
          <div class="flex items-center gap-3">
            <span>共 {{ total }} 条自动化</span>
            <SelectField
              :model-value="String(pageSize)"
              :options="pageSizeOptions"
              aria-label="每页显示条数"
              class="w-32"
              @update:model-value="(val) => handlePageSizeChange(Number(val))"
            />
          </div>
          <div class="flex items-center gap-1.5">
            <Button
              type="button"
              variant="outline"
              size="icon"
              :disabled="page <= 1"
              aria-label="上一页"
              @click="handlePageChange(page - 1)"
            >
              <ChevronLeft class="size-4" aria-hidden="true" />
            </Button>
            <span class="inline-flex size-8 items-center justify-center rounded-md bg-primary text-xs font-medium text-primary-foreground">
              {{ page }}
            </span>
            <Button
              type="button"
              variant="outline"
              size="icon"
              :disabled="page >= totalPages"
              aria-label="下一页"
              @click="handlePageChange(page + 1)"
            >
              <ChevronRight class="size-4" aria-hidden="true" />
            </Button>
          </div>
        </footer>
      </template>
    </template>
  </SettingsContent>
</template>
