<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import {
  AlertTriangle,
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  History,
  Pause,
  Pencil,
  Play,
  RotateCcw,
  Send,
  UserRoundCog,
  Zap,
} from 'lucide-vue-next'
import automationApi from '@/api/automation'
import type {
  AutomationDetail,
  AutomationRecipients,
  AutomationRunListItem,
} from '@/schemas/automation'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import {
  DetailSheet,
  DetailSheetContent,
  DetailSheetDescription,
  DetailSheetHeader,
  DetailSheetTitle,
} from '@/components/ui/detail-sheet'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  AmountText,
  CheckboxField,
  CopyableText,
  DataViewStatePanel,
  ErrorState,
  LoadingSkeleton,
  PersonAvatar,
  SelectField,
  StatusBadge,
  TableToolbarButton,
} from '@/components/crmwolf'
import { usePageTitle } from '@/composables/usePageTitle'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import { getSettingsNavigationItem } from '@/settingsNavigation'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { confirmDialog } from '@/utils/confirmDialog'
import { handleApiError } from '@/utils/errorHandler'
import SettingsContent from '@/views/settings/SettingsContent.vue'
import { useSettingsPagination } from '@/views/settings/useSettingsPagination'

usePageTitle()

const route = useRoute()
const router = useRouter()
const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const { canAccess, permissionsPending, permissionsUnavailable } = useSettingsAccess()

const settingsItem = getSettingsNavigationItem('automation')
const hasAccess = computed(() => settingsItem !== undefined && canAccess(settingsItem))
const canEdit = computed(() => hasAccess.value && permissionStore.hasPermission('automation:edit'))
const canPublish = computed(() => hasAccess.value && permissionStore.hasPermission('automation:publish'))
const retryingPermissions = computed(() => permissionStore.loadState === 'loading')

const retryPermissions = async (): Promise<void> => {
  await teamStore.retryPermissionSync()
}

const automationId = computed(() => String(route.params['id'] ?? ''))
const detail = ref<AutomationDetail | null>(null)
const runs = ref<AutomationRunListItem[]>([])
const totalFormalRuns = ref(0)
const recipientsData = ref<AutomationRecipients | null>(null)

const loading = ref(false)
const runsLoading = ref(false)
const runsError = ref<FeedbackError | null>(null)
const activeAction = ref<'publish' | 'toggle' | 'dry-run' | 'manual-run' | 'restore' | 'transfer' | null>(null)
const actionBusy = computed(() => activeAction.value !== null)
const loadError = ref<FeedbackError | null>(null)

const runStatusFilter = ref('all')
const runDaysFilter = ref('30')
const includeDryRun = ref(true)

const {
  page: runsPage,
  pageSize: runsPageSize,
  total: runsTotal,
  paginatedItems: paginatedRuns,
  handlePageChange: handleRunsPageChange,
  handlePageSizeChange: handleRunsPageSizeChange,
} = useSettingsPagination(runs, {
  defaultPageSize: 10,
  resetOn: [runStatusFilter, runDaysFilter, includeDryRun],
})

const runsTotalPages = computed(() => Math.max(1, Math.ceil(runsTotal.value / runsPageSize.value)))
const runsPageSizeOptions = [
  { value: '10', label: '每页 10 条' },
  { value: '20', label: '每页 20 条' },
  { value: '50', label: '每页 50 条' },
]

const versionsOpen = ref(false)
const transferOpen = ref(false)
const selectedOwnerId = ref('')

const activeConfig = computed(() => detail.value?.published_config ?? detail.value?.draft_config ?? null)
const ownerOptions = computed(() =>
  (recipientsData.value?.users ?? []).map((u) => ({ value: u.id, label: u.name })),
)

const loadDetail = async (): Promise<void> => {
  if (!hasAccess.value || !automationId.value) return
  loading.value = true
  loadError.value = null
  try {
    const [d, recips] = await Promise.all([
      automationApi.get(automationId.value),
      automationApi.recipients(),
    ])
    detail.value = d
    recipientsData.value = recips
    selectedOwnerId.value = d.owner.id
  } catch (err) {
    loadError.value = toFeedbackError(err, '加载自动化详情失败')
  } finally {
    loading.value = false
  }
}

const loadRuns = async (): Promise<void> => {
  if (!hasAccess.value || !automationId.value) return
  runsLoading.value = true
  runsError.value = null
  try {
    const resp = await automationApi.listRuns(automationId.value, {
      include_dry_run: includeDryRun.value,
      days: Number(runDaysFilter.value) || 30,
      ...(runStatusFilter.value === 'all' ? {} : { status: runStatusFilter.value }),
    })
    runs.value = resp.items
    totalFormalRuns.value = resp.total_formal_runs
  } catch (err) {
    runsError.value = toFeedbackError(err, '加载运行记录失败')
  } finally {
    runsLoading.value = false
  }
}

watch([hasAccess, automationId], () => {
  void loadDetail()
  void loadRuns()
}, { immediate: true })

watch([runStatusFilter, runDaysFilter, includeDryRun], () => {
  void loadRuns()
})

const formatTime = (iso: string | null | undefined): string => {
  if (iso === null || iso === undefined || iso === '') return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  const h = String(date.getHours()).padStart(2, '0')
  const min = String(date.getMinutes()).padStart(2, '0')
  return `${date.getFullYear()}-${m}-${d} ${h}:${min}`
}

const formatElapsed = (ms: number | null | undefined): string => {
  if (ms === null || ms === undefined || ms <= 0) return '—'
  if (ms < 1000) return `${ms} 毫秒`
  return `${(ms / 1000).toFixed(1)} 秒`
}

const triggerSourceLabel = (source: string): string => {
  if (source === 'schedule') return '定时触发'
  if (source === 'event') return '事件触发'
  if (source === 'manual') return '手动运行'
  if (source === 'dry_run') return '试运行'
  return source
}

const handlePublish = async (): Promise<void> => {
  if (!detail.value) return
  activeAction.value = 'publish'
  try {
    detail.value = await automationApi.publish(detail.value.public_id)
    toast.success(`已发布至版本 v${detail.value.current_version}`)
  } catch (err) {
    handleApiError(err, '发布失败')
  } finally {
    activeAction.value = null
  }
}

const handleTogglePause = async (): Promise<void> => {
  if (!detail.value) return
  activeAction.value = 'toggle'
  try {
    if (detail.value.enabled) {
      detail.value = await automationApi.pause(detail.value.public_id)
      toast.success('已暂停该自动化')
    } else {
      detail.value = await automationApi.resume(detail.value.public_id)
      toast.success('已重新启用该自动化')
    }
  } catch (err) {
    handleApiError(err, '切换状态失败')
  } finally {
    activeAction.value = null
  }
}

const handleDryRun = async (): Promise<void> => {
  if (!detail.value) return
  activeAction.value = 'dry-run'
  try {
    const run = await automationApi.dryRun(detail.value.public_id)
    toast.success('试运行已完成（未发通知、未写入 CRM）')
    void router.push(`/settings/automation/${detail.value.public_id}/runs/${run.public_id}`)
  } catch (err) {
    handleApiError(err, '试运行失败')
  } finally {
    activeAction.value = null
  }
}

const handleManualRun = async (): Promise<void> => {
  if (!detail.value) return
  const confirmed = await confirmDialog(
    '立即运行将按当前已发布版本执行，可能会发送飞书通知并生成待确认写入卡，确认继续吗？',
    '立即运行自动化',
    { confirmText: '立即运行', cancelText: '取消' },
  )
  if (!confirmed) return
  activeAction.value = 'manual-run'
  try {
    const run = await automationApi.manualRun(detail.value.public_id)
    toast.success('已触发立即运行')
    void router.push(`/settings/automation/${detail.value.public_id}/runs/${run.public_id}`)
  } catch (err) {
    handleApiError(err, '立即运行失败')
  } finally {
    activeAction.value = null
  }
}

const handleRestoreVersion = async (versionNum: number): Promise<void> => {
  if (!detail.value) return
  const confirmed = await confirmDialog(
    `将把版本 v${versionNum} 的配置恢复到当前草稿（不会影响线上运行版本，需重新发布生效），确认继续吗？`,
    '恢复历史版本到草稿',
    { confirmText: '恢复为草稿', cancelText: '取消' },
  )
  if (!confirmed) return
  activeAction.value = 'restore'
  try {
    detail.value = await automationApi.restoreVersion(detail.value.public_id, versionNum)
    versionsOpen.value = false
    toast.success(`已将版本 v${versionNum} 恢复至草稿`)
  } catch (err) {
    handleApiError(err, '恢复版本失败')
  } finally {
    activeAction.value = null
  }
}

const handleTransferOwner = async (): Promise<void> => {
  if (!detail.value || !selectedOwnerId.value) return
  activeAction.value = 'transfer'
  try {
    detail.value = await automationApi.transferOwner(detail.value.public_id, Number(selectedOwnerId.value))
    transferOpen.value = false
    toast.success(`负责人已转交为 ${detail.value.owner.name}`)
  } catch (err) {
    handleApiError(err, '转交负责人失败')
  } finally {
    activeAction.value = null
  }
}
</script>

<template>
  <SettingsContent ariaLabel="自动化详情">
    <ErrorState
      v-if="permissionsUnavailable"
      variant="error"
      title="权限信息暂不可用"
      description="暂时无法确认你的自动化权限，请重试权限同步。"
    >
      <template #action>
        <Button type="button" variant="outline" size="sm" :loading="retryingPermissions" @click="retryPermissions">
          重试权限同步
        </Button>
      </template>
    </ErrorState>

    <LoadingSkeleton v-else-if="permissionsPending" :rows="6" />

    <ErrorState
      v-else-if="!hasAccess"
      variant="forbidden"
      title="无权访问自动化"
      description="当前角色未开通「查看自动化」权限。"
    />

    <ErrorState
      v-else-if="loadError"
      :title="loadError.title"
      :description="loadError.description"
    >
      <template #action>
        <Button type="button" variant="outline" size="sm" @click="loadDetail">
          重新加载
        </Button>
      </template>
    </ErrorState>

    <LoadingSkeleton v-else-if="loading || !detail" :rows="6" />

    <template v-else>
      <div class="flex flex-col gap-space-3 md:flex-row md:items-center md:justify-between">
        <div class="flex min-w-0 items-start gap-space-3">
          <TableToolbarButton
            icon-only
            tooltip="返回自动化列表"
            aria-label="返回自动化列表"
            @click="router.push('/settings/automation')"
          >
            <ArrowLeft class="size-4" aria-hidden="true" />
          </TableToolbarButton>
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-space-2">
              <span class="truncate text-body-strong text-foreground">{{ detail.name }}</span>
              <CopyableText :value="detail.code" label="规则编号" class="text-caption" />
              <StatusBadge type="automation" :status="detail.status" size="small" />
              <Badge v-if="detail.current_version > 0" variant="outline" class="font-medium tabular-nums">
                v{{ detail.current_version }}
              </Badge>
              <Badge v-if="detail.has_unpublished_changes && detail.current_version > 0" variant="outline" class="font-medium">
                有未发布草稿
              </Badge>
            </div>
            <p class="mt-space-1 text-caption text-muted-foreground">{{ detail.sentence }}</p>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-space-2 md:shrink-0">
          <Button
            v-if="canEdit"
            type="button"
            variant="outline"
            size="sm"
            :loading="activeAction === 'dry-run'"
            :disabled="actionBusy"
            @click="handleDryRun"
          >
            <Play class="size-3.5" aria-hidden="true" />
            立即试运行
          </Button>
          <Button
            v-if="canPublish && detail.current_version > 0"
            type="button"
            variant="outline"
            size="sm"
            :loading="activeAction === 'manual-run'"
            :disabled="actionBusy"
            @click="handleManualRun"
          >
            <Zap class="size-3.5" aria-hidden="true" />
            立即运行
          </Button>
          <Button
            v-if="canEdit"
            type="button"
            variant="outline"
            size="sm"
            @click="router.push(`/settings/automation/${detail.public_id}/edit`)"
          >
            <Pencil class="size-3.5" aria-hidden="true" />
            编辑
          </Button>
          <span
            v-if="canPublish"
            class="mx-space-1 hidden h-4 w-px shrink-0 bg-border md:inline-block"
            aria-hidden="true"
          />
          <Button
            v-if="canPublish && detail.status === 'published' && detail.enabled"
            type="button"
            variant="outline"
            size="sm"
            :loading="activeAction === 'toggle'"
            :disabled="actionBusy"
            @click="handleTogglePause"
          >
            <Pause class="size-3.5" aria-hidden="true" />
            暂停
          </Button>
          <Button
            v-else-if="canPublish"
            type="button"
            size="sm"
            class="h-8 gap-space-1 px-space-4 text-caption font-medium shadow-1"
            :loading="activeAction === 'publish' || activeAction === 'toggle'"
            :disabled="actionBusy"
            @click="detail.status === 'paused' && !detail.has_unpublished_changes ? handleTogglePause() : handlePublish()"
          >
            <Send class="size-3.5" aria-hidden="true" />
            {{ detail.status === 'paused' && !detail.has_unpublished_changes ? '重新启用' : '发布' }}
          </Button>
        </div>
      </div>

      <Alert v-if="detail.pause_reason" variant="destructive">
        <AlertTriangle class="size-4" aria-hidden="true" />
        <AlertDescription>
          自动化已暂停：{{ detail.pause_reason }}。请转交负责人为有效团队成员后重新启用。
        </AlertDescription>
      </Alert>

      <Card class="flex flex-col gap-space-4 p-space-4">
        <div class="flex flex-wrap items-center justify-between gap-space-2">
          <h2 class="text-body-strong text-foreground">规则概览</h2>
          <div class="flex flex-wrap items-center gap-space-2">
            <Button
              v-if="canPublish"
              type="button"
              variant="outline"
              size="sm"
              @click="transferOpen = true"
            >
              <UserRoundCog class="size-3.5" aria-hidden="true" />
              转交负责人
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              @click="versionsOpen = true"
            >
              <History class="size-3.5" aria-hidden="true" />
              版本历史（{{ detail.versions.length }}）
            </Button>
          </div>
        </div>

        <dl class="settings-dl">
          <dt>负责人</dt>
          <dd class="flex flex-wrap items-center gap-space-2">
            <PersonAvatar size="xs" :name="detail.owner.name" :seed="detail.owner.id" />
            <span class="text-caption text-muted-foreground">（执行只读查数按负责人数据范围）</span>
          </dd>
          <dt>创建人</dt>
          <dd>
            <PersonAvatar size="xs" :name="detail.created_by.name" :seed="detail.created_by.id" />
          </dd>
          <dt>更新时间</dt>
          <dd class="tabular-nums">{{ formatTime(detail.updated_time) }}</dd>
          <dt>已发布版本</dt>
          <dd class="tabular-nums">{{ detail.current_version > 0 ? `v${detail.current_version}` : '尚未发布' }}</dd>
        </dl>

        <div v-if="activeConfig && activeConfig.steps.length > 0" class="flex flex-col gap-space-2 border-t border-hairline pt-space-3">
          <div class="text-caption font-medium text-muted-foreground">执行步骤</div>
          <ol class="grid grid-cols-1 gap-space-2 md:grid-cols-2">
            <li
              v-for="(step, idx) in activeConfig.steps"
              :key="step.key || idx"
              class="rounded-lg bg-muted/30 px-space-3 py-space-2 text-caption"
            >
              <div class="font-medium text-foreground">{{ idx + 1 }}. {{ step.title }}</div>
              <p v-if="step.goal" class="mt-space-1 text-muted-foreground">{{ step.goal }}</p>
              <p v-else-if="step.message_template" class="mt-space-1 text-muted-foreground">{{ step.message_template }}</p>
            </li>
          </ol>
        </div>
      </Card>

      <Card class="flex flex-col gap-space-3 p-space-4">
        <div class="flex flex-wrap items-center justify-between gap-space-3">
          <div class="flex items-center gap-space-2">
            <h2 class="text-body-strong text-foreground">运行记录</h2>
            <Badge variant="secondary" class="font-medium tabular-nums">
              正式运行 {{ totalFormalRuns }} 次（不含试运行）
            </Badge>
          </div>

          <div class="flex flex-wrap items-center gap-space-3">
            <SelectField
              :model-value="runStatusFilter"
              aria-label="按状态筛选运行记录"
              class="w-32"
              :options="[
                { value: 'all', label: '全部状态' },
                { value: 'COMPLETED', label: '成功' },
                { value: 'WAITING_CONFIRMATION', label: '等待确认' },
                { value: 'FAILED', label: '失败' },
                { value: 'SKIPPED', label: '已跳过' },
              ]"
              @update:model-value="(v) => { runStatusFilter = String(v) }"
            />
            <SelectField
              :model-value="runDaysFilter"
              aria-label="时间范围"
              class="w-28"
              :options="[
                { value: '7', label: '近 7 天' },
                { value: '30', label: '近 30 天' },
                { value: '90', label: '近 90 天' },
              ]"
              @update:model-value="(v) => { runDaysFilter = String(v) }"
            />
            <CheckboxField
              v-model="includeDryRun"
              label="显示试运行"
            />
          </div>
        </div>

        <LoadingSkeleton v-if="runsLoading" :rows="4" />

        <ErrorState
          v-else-if="runsError"
          :title="runsError.title"
          :description="runsError.description"
        >
          <template #action>
            <Button type="button" variant="outline" size="sm" @click="loadRuns">
              重新加载
            </Button>
          </template>
        </ErrorState>

        <DataViewStatePanel
          v-else-if="runs.length === 0"
          state="empty"
          empty-title="暂无运行记录"
          empty-description="点击右上角「立即试运行」可以先看实际分析结果，不会发送通知或写入 CRM。"
        />

        <template v-else>
          <div class="flex flex-col gap-space-2">
            <article
              v-for="run in paginatedRuns"
              :key="run.public_id"
              :class="[
                'grid grid-cols-1 items-center gap-space-3 rounded-lg border bg-background px-space-4 py-space-3 text-caption md:grid-cols-[10rem_6.5rem_minmax(0,1fr)_minmax(0,15rem)_5rem]',
                run.dry_run ? 'border-dashed border-hairline bg-muted/20' : 'border-hairline',
              ]"
            >
              <div class="tabular-nums text-muted-foreground">{{ formatTime(run.created_time) }}</div>
              <div class="flex items-center gap-space-1">
                <Badge :variant="run.dry_run ? 'outline' : 'secondary'" class="font-medium">
                  {{ triggerSourceLabel(run.trigger_source) }}
                </Badge>
              </div>
              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-space-2">
                  <span class="truncate font-medium text-foreground">{{ run.object_name || detail.name }}</span>
                  <CopyableText :value="run.public_id" label="运行编号" class="text-caption" />
                </div>
                <div class="mt-space-1 flex flex-wrap items-center gap-space-1 tabular-nums text-muted-foreground">
                  <span>{{ run.version_number > 0 ? `v${run.version_number}` : '草稿试运行' }}</span>
                  <span>· {{ formatElapsed(run.elapsed_ms) }}</span>
                  <span>· 估算</span>
                  <AmountText :value="run.estimated_cost" size="sm" tone="muted" />
                </div>
              </div>
              <div class="min-w-0">
                <StatusBadge
                  type="automationRun"
                  :status="run.status"
                  size="small"
                />
                <Tooltip v-if="run.summary_text">
                  <TooltipTrigger as-child>
                    <div class="mt-space-1 truncate text-muted-foreground">
                      {{ run.summary_text }}
                    </div>
                  </TooltipTrigger>
                  <TooltipContent>{{ run.summary_text }}</TooltipContent>
                </Tooltip>
              </div>
              <div class="flex md:justify-end">
                <RouterLink
                  :to="`/settings/automation/${detail.public_id}/runs/${run.public_id}`"
                  class="font-medium text-brand hover:underline"
                >
                  查看详情
                </RouterLink>
              </div>
            </article>
          </div>

          <div
            v-if="runsTotal > runsPageSize"
            class="flex flex-wrap items-center justify-between gap-space-3 border-t border-hairline pt-space-3 text-caption text-muted-foreground"
          >
            <div class="flex items-center gap-space-3">
              <span class="tabular-nums">共 {{ runsTotal }} 条记录</span>
              <SelectField
                :model-value="String(runsPageSize)"
                :options="runsPageSizeOptions"
                aria-label="运行记录每页条数"
                class="w-32"
                @update:model-value="(val) => handleRunsPageSizeChange(Number(val))"
              />
            </div>
            <div class="flex items-center gap-space-1">
              <Button
                type="button"
                variant="outline"
                size="icon-sm"
                :disabled="runsPage <= 1"
                aria-label="上一页"
                @click="handleRunsPageChange(runsPage - 1)"
              >
                <ChevronLeft class="size-4" aria-hidden="true" />
              </Button>
              <span class="px-space-2 text-caption font-medium tabular-nums text-foreground">
                {{ runsPage }} / {{ runsTotalPages }}
              </span>
              <Button
                type="button"
                variant="outline"
                size="icon-sm"
                :disabled="runsPage >= runsTotalPages"
                aria-label="下一页"
                @click="handleRunsPageChange(runsPage + 1)"
              >
                <ChevronRight class="size-4" aria-hidden="true" />
              </Button>
            </div>
          </div>
        </template>
      </Card>

      <DetailSheet v-model:open="versionsOpen">
        <DetailSheetContent>
          <DetailSheetHeader>
            <DetailSheetTitle>发布版本历史</DetailSheetTitle>
            <DetailSheetDescription>
              每次发布都会保存不可变快照；可将历史版本恢复为草稿，重新发布后生效。
            </DetailSheetDescription>
          </DetailSheetHeader>

          <div class="mt-space-4 flex flex-col gap-space-3">
            <div
              v-if="detail.versions.length === 0"
              class="rounded-lg border border-dashed border-hairline p-space-4 text-caption text-muted-foreground"
            >
              尚未发布过正式版本。
            </div>
            <Card
              v-for="ver in detail.versions"
              :key="ver.id"
              class="flex flex-col gap-space-2 p-space-3 text-caption"
            >
              <div class="flex items-center justify-between gap-space-2">
                <div class="flex items-center gap-space-2">
                  <Badge variant="secondary" class="font-medium tabular-nums">v{{ ver.version }}</Badge>
                  <span class="font-medium text-foreground">{{ ver.name }}</span>
                </div>
                <span class="tabular-nums text-muted-foreground">{{ formatTime(ver.published_at) }}</span>
              </div>
              <p class="text-muted-foreground">{{ ver.sentence }}</p>
              <div class="flex items-center justify-between pt-space-1">
                <span class="inline-flex items-center gap-space-1 text-muted-foreground">
                  <span>发布人：</span>
                  <PersonAvatar size="xs" :name="ver.published_by.name" :seed="ver.published_by.id" />
                </span>
                <Button
                  v-if="canEdit"
                  type="button"
                  variant="outline"
                  size="sm"
                  :disabled="actionBusy"
                  @click="handleRestoreVersion(ver.version)"
                >
                  <RotateCcw class="size-3.5" aria-hidden="true" />
                  恢复为草稿
                </Button>
              </div>
            </Card>
          </div>
        </DetailSheetContent>
      </DetailSheet>

      <Dialog v-model:open="transferOpen">
        <DialogContent size="sm">
          <DialogHeader>
            <DialogTitle>转交自动化负责人</DialogTitle>
            <DialogDescription>
              后台运行只读查数时会使用负责人的数据权限；当原负责人离职或权限变动时，可转交给其他在职团队成员。
            </DialogDescription>
          </DialogHeader>
          <div class="py-space-2">
            <SelectField
              v-model="selectedOwnerId"
              :options="ownerOptions"
              label="新负责人"
              placeholder="选择在职团队成员"
            />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" @click="transferOpen = false">取消</Button>
            <Button
              type="button"
              :loading="actionBusy"
              :disabled="actionBusy || !selectedOwnerId"
              @click="handleTransferOwner"
            >
              确认转交
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </template>
  </SettingsContent>
</template>
