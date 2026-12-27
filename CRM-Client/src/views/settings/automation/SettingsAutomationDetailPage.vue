<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import {
  ArrowLeft,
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
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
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
import {
  CheckboxField,
  DataViewStatePanel,
  ErrorState,
  LoadingSkeleton,
  SelectField,
  StatusBadge,
} from '@/components/crmwolf'
import { usePageTitle } from '@/composables/usePageTitle'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import { getSettingsNavigationItem } from '@/settingsNavigation'
import { usePermissionStore } from '@/stores/permissions'
import { confirmDialog } from '@/utils/confirmDialog'
import { handleApiError } from '@/utils/errorHandler'
import SettingsContent from '@/views/settings/SettingsContent.vue'

usePageTitle()

const route = useRoute()
const router = useRouter()
const permissionStore = usePermissionStore()
const { canAccess } = useSettingsAccess()

const settingsItem = getSettingsNavigationItem('automation')
const hasAccess = computed(() => settingsItem !== undefined && canAccess(settingsItem))
const canEdit = computed(() => hasAccess.value && permissionStore.hasPermission('automation:edit'))
const canPublish = computed(() => hasAccess.value && permissionStore.hasPermission('automation:publish'))

const automationId = computed(() => String(route.params['id'] ?? ''))

const detail = ref<AutomationDetail | null>(null)
const runs = ref<AutomationRunListItem[]>([])
const totalFormalRuns = ref(0)
const recipientsData = ref<AutomationRecipients | null>(null)

const loading = ref(false)
const runsLoading = ref(false)
const actionBusy = ref(false)
const loadError = ref<FeedbackError | null>(null)

const runStatusFilter = ref('all')
const runDaysFilter = ref('30')
const includeDryRun = ref(true)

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
  try {
    const resp = await automationApi.listRuns(automationId.value, {
      include_dry_run: includeDryRun.value,
      days: Number(runDaysFilter.value) || 30,
      ...(runStatusFilter.value === 'all' ? {} : { status: runStatusFilter.value }),
    })
    runs.value = resp.items
    totalFormalRuns.value = resp.total_formal_runs
  } catch (err) {
    handleApiError(err, '加载运行记录失败')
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
  actionBusy.value = true
  try {
    detail.value = await automationApi.publish(detail.value.public_id)
    toast.success(`已发布至版本 v${detail.value.current_version}`)
  } catch (err) {
    handleApiError(err, '发布失败')
  } finally {
    actionBusy.value = false
  }
}

const handleTogglePause = async (): Promise<void> => {
  if (!detail.value) return
  actionBusy.value = true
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
    actionBusy.value = false
  }
}

const handleDryRun = async (): Promise<void> => {
  if (!detail.value) return
  actionBusy.value = true
  try {
    const run = await automationApi.dryRun(detail.value.public_id)
    toast.success('试运行已完成（未发通知、未写入 CRM）')
    void router.push(`/settings/automation/${detail.value.public_id}/runs/${run.public_id}`)
  } catch (err) {
    handleApiError(err, '试运行失败')
  } finally {
    actionBusy.value = false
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
  actionBusy.value = true
  try {
    const run = await automationApi.manualRun(detail.value.public_id)
    toast.success('已触发立即运行')
    void router.push(`/settings/automation/${detail.value.public_id}/runs/${run.public_id}`)
  } catch (err) {
    handleApiError(err, '立即运行失败')
  } finally {
    actionBusy.value = false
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
  actionBusy.value = true
  try {
    detail.value = await automationApi.restoreVersion(detail.value.public_id, versionNum)
    versionsOpen.value = false
    toast.success(`已将版本 v${versionNum} 恢复至草稿`)
  } catch (err) {
    handleApiError(err, '恢复版本失败')
  } finally {
    actionBusy.value = false
  }
}

const handleTransferOwner = async (): Promise<void> => {
  if (!detail.value || !selectedOwnerId.value) return
  actionBusy.value = true
  try {
    detail.value = await automationApi.transferOwner(detail.value.public_id, Number(selectedOwnerId.value))
    transferOpen.value = false
    toast.success(`负责人已转交为 ${detail.value.owner.name}`)
  } catch (err) {
    handleApiError(err, '转交负责人失败')
  } finally {
    actionBusy.value = false
  }
}
</script>

<template>
  <SettingsContent ariaLabel="自动化详情">
    <ErrorState
      v-if="!hasAccess"
      variant="forbidden"
      title="无权访问自动化"
      description="当前角色未开通「查看自动化」权限。"
    />

    <ErrorState
      v-else-if="loadError"
      :title="loadError.title"
      :description="loadError.description"
      @retry="loadDetail"
    />

    <LoadingSkeleton v-else-if="loading || !detail" :rows="6" />

    <template v-else>
      <header class="flex flex-wrap items-start justify-between gap-4">
        <div class="min-w-0">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            class="-ml-2 mb-1"
            @click="router.push('/settings/automation')"
          >
            <ArrowLeft class="mr-1 size-4" aria-hidden="true" />
            返回自动化列表
          </Button>
          <div class="flex flex-wrap items-center gap-2">
            <h1 class="text-xl font-semibold tracking-tight text-foreground">{{ detail.name }}</h1>
            <Badge variant="secondary">{{ detail.code }}</Badge>
            <StatusBadge type="automation" :status="detail.status" />
            <Badge v-if="detail.current_version > 0" variant="outline">v{{ detail.current_version }}</Badge>
            <Badge v-if="detail.has_unpublished_changes && detail.current_version > 0" variant="outline">
              有未发布草稿
            </Badge>
          </div>
          <p class="mt-1.5 text-sm text-muted-foreground">{{ detail.sentence }}</p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <Button
            v-if="canEdit"
            type="button"
            variant="outline"
            size="sm"
            :disabled="actionBusy"
            @click="handleDryRun"
          >
            <Play class="mr-1.5 size-3.5" aria-hidden="true" />
            立即试运行
          </Button>
          <Button
            v-if="canPublish && detail.current_version > 0"
            type="button"
            variant="outline"
            size="sm"
            :disabled="actionBusy"
            @click="handleManualRun"
          >
            <Zap class="mr-1.5 size-3.5" aria-hidden="true" />
            立即运行
          </Button>
          <Button
            v-if="canEdit"
            type="button"
            variant="outline"
            size="sm"
            @click="router.push(`/settings/automation/${detail.public_id}/edit`)"
          >
            <Pencil class="mr-1.5 size-3.5" aria-hidden="true" />
            编辑
          </Button>
          <Button
            v-if="canPublish && detail.status === 'published' && detail.enabled"
            type="button"
            variant="outline"
            size="sm"
            :disabled="actionBusy"
            @click="handleTogglePause"
          >
            <Pause class="mr-1.5 size-3.5" aria-hidden="true" />
            暂停
          </Button>
          <Button
            v-else-if="canPublish"
            type="button"
            size="sm"
            :disabled="actionBusy"
            @click="detail.status === 'paused' && !detail.has_unpublished_changes ? handleTogglePause() : handlePublish()"
          >
            <Send class="mr-1.5 size-3.5" aria-hidden="true" />
            {{ detail.status === 'paused' && !detail.has_unpublished_changes ? '重新启用' : '发布' }}
          </Button>
        </div>
      </header>

      <div
        v-if="detail.pause_reason"
        class="rounded-xl border border-destructive/40 bg-destructive/5 px-4 py-3 text-xs text-destructive"
      >
        自动化已暂停：{{ detail.pause_reason }}。请转交负责人为有效团队成员后重新启用。
      </div>

      <section class="flex flex-col gap-4 rounded-xl border border-border bg-card p-5 shadow-xs">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h2 class="text-sm font-semibold text-foreground">规则概览</h2>
          <div class="flex flex-wrap items-center gap-2">
            <Button
              v-if="canPublish"
              type="button"
              variant="outline"
              size="sm"
              @click="transferOpen = true"
            >
              <UserRoundCog class="mr-1.5 size-3.5" aria-hidden="true" />
              转交负责人
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              @click="versionsOpen = true"
            >
              <History class="mr-1.5 size-3.5" aria-hidden="true" />
              版本历史（{{ detail.versions.length }}）
            </Button>
          </div>
        </div>

        <dl class="settings-dl">
          <dt>负责人</dt>
          <dd>{{ detail.owner.name }}（执行只读查数按负责人数据范围）</dd>
          <dt>创建人</dt>
          <dd>{{ detail.created_by.name }}</dd>
          <dt>更新时间</dt>
          <dd>{{ formatTime(detail.updated_time) }}</dd>
          <dt>已发布版本</dt>
          <dd>{{ detail.current_version > 0 ? `v${detail.current_version}` : '尚未发布' }}</dd>
        </dl>

        <div v-if="activeConfig && activeConfig.steps.length > 0" class="flex flex-col gap-2 border-t border-border pt-3">
          <div class="text-xs font-medium text-muted-foreground">执行步骤</div>
          <ol class="grid grid-cols-1 gap-2 md:grid-cols-2">
            <li
              v-for="(step, idx) in activeConfig.steps"
              :key="step.key || idx"
              class="rounded-lg bg-muted/30 px-3.5 py-2.5 text-xs"
            >
              <div class="font-medium text-foreground">{{ idx + 1 }}. {{ step.title }}</div>
              <p v-if="step.goal" class="mt-1 text-muted-foreground">{{ step.goal }}</p>
              <p v-else-if="step.message_template" class="mt-1 text-muted-foreground">{{ step.message_template }}</p>
            </li>
          </ol>
        </div>
      </section>

      <section class="flex flex-col gap-3 rounded-xl border border-border bg-card p-5 shadow-xs">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex items-center gap-2">
            <h2 class="text-sm font-semibold text-foreground">运行记录</h2>
            <Badge variant="secondary">正式运行 {{ totalFormalRuns }} 次（不含试运行）</Badge>
          </div>

          <div class="flex flex-wrap items-center gap-2.5">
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

        <DataViewStatePanel
          v-else-if="runs.length === 0"
          state="empty"
          empty-title="暂无运行记录"
          empty-description="点击右上角「立即试运行」可以先看实际分析结果，不会发送通知或写入 CRM。"
        />

        <div v-else class="flex flex-col gap-2">
          <article
            v-for="run in runs"
            :key="run.public_id"
            :class="[
              'grid grid-cols-1 items-center gap-3 rounded-lg border bg-background px-4 py-3 text-xs md:grid-cols-[136px_92px_minmax(0,1fr)_minmax(0,220px)_72px]',
              run.dry_run ? 'border-dashed border-border bg-muted/20' : 'border-border',
            ]"
          >
            <div class="text-muted-foreground">{{ formatTime(run.created_time) }}</div>
            <div class="flex items-center gap-1.5">
              <Badge :variant="run.dry_run ? 'outline' : 'secondary'">
                {{ triggerSourceLabel(run.trigger_source) }}
              </Badge>
            </div>
            <div class="min-w-0">
              <div class="truncate font-medium text-foreground">
                {{ run.object_name || detail.name }}
              </div>
              <div class="mt-0.5 text-muted-foreground">
                {{ run.version_number > 0 ? `v${run.version_number}` : '草稿试运行' }}
                · {{ formatElapsed(run.elapsed_ms) }}
                · 估算 ¥{{ run.estimated_cost }}
              </div>
            </div>
            <div class="min-w-0" :title="run.summary_text || undefined">
              <StatusBadge
                type="automationRun"
                :status="run.status"
                size="small"
              />
              <div v-if="run.summary_text" class="mt-1 truncate text-muted-foreground">
                {{ run.summary_text }}
              </div>
            </div>
            <div class="flex md:justify-end">
              <RouterLink
                :to="`/settings/automation/${detail.public_id}/runs/${run.public_id}`"
                class="font-medium text-primary hover:underline"
              >
                查看详情
              </RouterLink>
            </div>
          </article>
        </div>
      </section>

      <DetailSheet v-model:open="versionsOpen">
        <DetailSheetContent>
          <DetailSheetHeader>
            <DetailSheetTitle>发布版本历史</DetailSheetTitle>
            <DetailSheetDescription>
              每次发布都会保存不可变快照；可将历史版本恢复为草稿，重新发布后生效。
            </DetailSheetDescription>
          </DetailSheetHeader>

          <div class="mt-4 flex flex-col gap-3">
            <div
              v-if="detail.versions.length === 0"
              class="rounded-lg border border-dashed border-border p-4 text-xs text-muted-foreground"
            >
              尚未发布过正式版本。
            </div>
            <article
              v-for="ver in detail.versions"
              :key="ver.id"
              class="flex flex-col gap-2 rounded-lg border border-border bg-card p-3.5 text-xs"
            >
              <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <Badge variant="secondary">v{{ ver.version }}</Badge>
                  <span class="font-medium text-foreground">{{ ver.name }}</span>
                </div>
                <span class="text-muted-foreground">{{ formatTime(ver.published_at) }}</span>
              </div>
              <p class="text-muted-foreground">{{ ver.sentence }}</p>
              <div class="flex items-center justify-between pt-1">
                <span class="text-muted-foreground">发布人：{{ ver.published_by.name }}</span>
                <Button
                  v-if="canEdit"
                  type="button"
                  variant="outline"
                  size="sm"
                  :disabled="actionBusy"
                  @click="handleRestoreVersion(ver.version)"
                >
                  <RotateCcw class="mr-1 size-3.5" aria-hidden="true" />
                  恢复为草稿
                </Button>
              </div>
            </article>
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
          <div class="py-2">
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
