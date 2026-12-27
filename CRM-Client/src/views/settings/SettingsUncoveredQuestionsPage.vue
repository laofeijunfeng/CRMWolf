<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { toast } from 'vue-sonner'

import {
  listUncoveredQuestions,
  transitionUncoveredQuestion
} from '@/api/assistantUncoveredQuestions'
import {
  UNCOVERED_NOTE_MAX_LENGTH,
  UNCOVERED_REF_MAX_LENGTH,
  type UncoveredReason,
  type UncoveredResolutionKind,
  type UncoveredStatus,
  type UncoveredView
} from '@/schemas/assistantUncovered'
import { assistantApiErrorDetail, assistantApiErrorStatus } from '@/components/sales-assistant/assistantApiError'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { DataTable, LoadingSkeleton, StatusBadge } from '@/components/crmwolf'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import { defineListFields } from '@/components/crmwolf/listFieldCatalog'
import type { ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import { settingsListColumn } from '@/views/settings/settingsListCatalog'
import { useSettingsPagination } from '@/views/settings/useSettingsPagination'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { usePageTitle } from '@/composables/usePageTitle'
import { getSettingsNavigationItem } from '@/settingsNavigation'
import { useTeamStore } from '@/stores/team'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import SettingsContent from '@/views/settings/SettingsContent.vue'

usePageTitle()

type StatusFilter = 'ALL' | UncoveredStatus
type DialogMode = 'resolve' | 'dismiss'

interface PendingAction {
  mode: DialogMode
  row: UncoveredView
}

const STATUS_FILTERS: readonly { value: StatusFilter; label: string }[] = [
  { value: 'ALL', label: '全部' },
  { value: 'OPEN', label: '待处理' },
  { value: 'IN_PROGRESS', label: '处理中' },
  { value: 'RESOLVED', label: '已解决' },
  { value: 'DISMISSED', label: '已忽略' }
]

const STATUS_LABELS: Readonly<Record<UncoveredStatus, string>> = {
  OPEN: '待处理',
  IN_PROGRESS: '处理中',
  RESOLVED: '已解决',
  DISMISSED: '已忽略'
}

const STATUS_TONES: Readonly<Record<UncoveredStatus, 'pending' | 'info' | 'success' | 'inactive'>> = {
  OPEN: 'pending',
  IN_PROGRESS: 'info',
  RESOLVED: 'success',
  DISMISSED: 'inactive'
}

const REASON_LABELS: Readonly<Record<UncoveredReason, string>> = {
  not_in_crm: '缺少数据或字段',
  unsupported_combination: '暂不支持组合',
  permission_denied: '权限不足',
  not_found: '未查到记录',
  out_of_scope: '超出能力范围'
}

const RESOLUTION_KIND_LABELS: Readonly<Record<UncoveredResolutionKind, string>> = {
  registry: '补充注册 / 口径',
  query: '补充查询能力'
}

const teamStore = useTeamStore()
const { currentTeam } = storeToRefs(teamStore)
const { canAccess, permissionsUnavailable, permissionsPending } = useSettingsAccess()
const settingsItem = getSettingsNavigationItem('uncovered-questions')
const hasAccess = computed(() => settingsItem !== undefined && canAccess(settingsItem))

const items = ref<UncoveredView[]>([])
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)
const statusFilter = ref<StatusFilter>('ALL')
const submittedSearch = ref('')
const busyId = ref<number | null>(null)

const fields: ListFieldDefinition[] = defineListFields([
  settingsListColumn({ key: 'detail', label: '缺口摘要与标签', column: { fixed: 'left' } }),
  settingsListColumn({ key: 'reason', label: '原因', column: { width: '140px' } }),
  settingsListColumn({ key: 'status', label: '状态', column: { width: '110px' } }),
  settingsListColumn({ key: 'resolution', label: '闭环记录', column: { width: '240px' } }),
  settingsListColumn({ key: 'created_time', label: '记录时间', column: { width: '170px' } }),
  settingsListColumn({ key: 'actions', label: '操作', column: { width: '210px' } })
])

const displayed = computed(() => {
  const query = submittedSearch.value.trim().toLowerCase()
  return items.value.filter(item => {
    if (statusFilter.value !== 'ALL' && item.status !== statusFilter.value) return false
    if (query.length === 0) return true
    const haystack = [
      item.detail,
      item.week,
      REASON_LABELS[item.reason],
      ...item.tags.objects,
      ...item.tags.fields,
      ...item.tags.calibers,
      item.resolution_ref ?? '',
      item.resolution_case ?? '',
      item.resolution_note ?? ''
    ]
      .join(' ')
      .toLowerCase()
    return haystack.includes(query)
  })
})

const {
  page,
  pageSize,
  total,
  paginatedItems,
  handlePageChange,
  handlePageSizeChange
} = useSettingsPagination(displayed, { resetOn: [submittedSearch, statusFilter] })

const load = async (): Promise<void> => {
  if (!hasAccess.value || currentTeam.value === null) return
  loading.value = true
  loadError.value = null
  try {
    const response = await listUncoveredQuestions({ limit: 200, offset: 0 })
    items.value = response.items
  } catch (error) {
    loadError.value = toFeedbackError(error, '加载待补问题列表')
  } finally {
    loading.value = false
  }
}

const replaceItem = (updated: UncoveredView): void => {
  items.value = items.value.map(item => (item.id === updated.id ? updated : item))
}

const startProgress = async (row: UncoveredView): Promise<void> => {
  if (row.status !== 'OPEN' || busyId.value !== null) return
  busyId.value = row.id
  try {
    const updated = await transitionUncoveredQuestion(row.id, {
      status: 'IN_PROGRESS',
      note: ''
    })
    replaceItem(updated)
    toast.success('已标记为处理中')
  } catch (error) {
    toast.error('状态流转失败', {
      description: assistantApiErrorDetail(error, toFeedbackError(error, '开始处理待补问题').description)
    })
    if (assistantApiErrorStatus(error) === 409) void load()
  } finally {
    busyId.value = null
  }
}

// ===== 已解决 / 已忽略弹窗 =====
const pendingAction = ref<PendingAction | null>(null)
const resolutionKind = ref<UncoveredResolutionKind>('registry')
const resolutionRef = ref('')
const resolutionCase = ref('')
const note = ref('')
const formError = ref('')
const submitting = ref(false)

const dialogOpen = computed({
  get: (): boolean => pendingAction.value !== null,
  set: (open: boolean): void => {
    if (!open && submitting.value) return
    if (!open) {
      pendingAction.value = null
      formError.value = ''
    }
  }
})

const openActionDialog = async (mode: DialogMode, row: UncoveredView): Promise<void> => {
  resolutionKind.value = 'registry'
  resolutionRef.value = ''
  resolutionCase.value = ''
  note.value = ''
  formError.value = ''
  pendingAction.value = { mode, row }
  await nextTick()
  const focusId = mode === 'resolve' ? 'uncovered-resolution-ref' : 'uncovered-dismiss-note'
  document.getElementById(focusId)?.focus()
}

const confirmAction = async (): Promise<void> => {
  const target = pendingAction.value
  if (target === null || submitting.value) return

  if (target.mode === 'resolve') {
    const refText = resolutionRef.value.trim()
    const caseText = resolutionCase.value.trim()
    if (refText === '') {
      formError.value = '请填写补充的字段、指标或需求引用'
      return
    }
    if (caseText === '') {
      formError.value = '请填写对应的评测回归用例名'
      return
    }
    formError.value = ''
    submitting.value = true
    try {
      const updated = await transitionUncoveredQuestion(target.row.id, {
        status: 'RESOLVED',
        resolution_kind: resolutionKind.value,
        resolution_ref: refText,
        resolution_case: caseText,
        note: note.value.trim()
      })
      replaceItem(updated)
      toast.success('已标记为已解决')
      pendingAction.value = null
    } catch (error) {
      if (assistantApiErrorStatus(error) === 409) {
        pendingAction.value = null
        toast.error(assistantApiErrorDetail(error, '这条待补问题已被处理，列表已更新'))
        void load()
        return
      }
      formError.value = assistantApiErrorDetail(error, toFeedbackError(error, '提交解决记录').description)
    } finally {
      submitting.value = false
    }
    return
  }

  const noteText = note.value.trim()
  if (noteText === '') {
    formError.value = '请填写忽略原因'
    return
  }
  formError.value = ''
  submitting.value = true
  try {
    const updated = await transitionUncoveredQuestion(target.row.id, {
      status: 'DISMISSED',
      note: noteText
    })
    replaceItem(updated)
    toast.success('已标记为已忽略')
    pendingAction.value = null
  } catch (error) {
    if (assistantApiErrorStatus(error) === 409) {
      pendingAction.value = null
      toast.error(assistantApiErrorDetail(error, '这条待补问题已被处理，列表已更新'))
      void load()
      return
    }
    formError.value = assistantApiErrorDetail(error, toFeedbackError(error, '提交忽略说明').description)
  } finally {
    submitting.value = false
  }
}

const formatTagsSummary = (row: UncoveredView): string => {
  const parts: string[] = []
  if (row.tags.objects.length > 0) parts.push(`对象: ${row.tags.objects.join(', ')}`)
  if (row.tags.fields.length > 0) parts.push(`字段: ${row.tags.fields.join(', ')}`)
  if (row.tags.calibers.length > 0) parts.push(`口径: ${row.tags.calibers.join(', ')}`)
  return parts.join(' · ')
}

watch(
  [hasAccess, (): string => String(currentTeam.value?.id ?? '')],
  () => {
    void load()
  },
  { immediate: true }
)
</script>

<template>
  <SettingsContent ariaLabel="待补问题闭环">
    <ErrorState
      v-if="permissionsUnavailable"
      variant="error"
      title="权限信息暂不可用"
      description="暂时无法确认你的团队设置权限，请稍后重试。"
    />
    <LoadingSkeleton v-else-if="permissionsPending" type="table" :rows="6" />
    <ErrorState
      v-else-if="!hasAccess"
      variant="forbidden"
      title="暂无访问权限"
      description="只有团队管理员可以处理待补问题闭环。"
    />
    <DataTable
      v-else
      density="compact"
      :fields="fields"
      :data="paginatedItems"
      :loading="loading"
      :load-error="loadError"
      :page="page"
      :page-size="pageSize"
      :total="total"
      height="calc(100vh - 65px)"
      height-strategy="fill"
      scroll-mode="contained"
      compact-pagination
      empty-title="暂无待补问题"
      :empty-reason="submittedSearch.trim() !== '' || statusFilter !== 'ALL' ? 'filtered' : 'not-created'"
      search-enabled
      :search="submittedSearch"
      search-placeholder="搜索缺口摘要、对象、字段或用例名"
      :search-loading="loading"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      @search-apply="(value: string) => { submittedSearch = value.trim() }"
      @search-clear="() => { submittedSearch = '' }"
      @filter-reset="() => { submittedSearch = ''; statusFilter = 'ALL' }"
      @retry="load"
    >
      <template #toolbarLeft>
        <div class="flex flex-wrap items-center gap-space-1" role="group" aria-label="按状态筛选">
          <Button
            v-for="tab in STATUS_FILTERS"
            :key="tab.value"
            type="button"
            size="sm"
            :variant="statusFilter === tab.value ? 'secondary' : 'ghost'"
            :data-testid="`uncovered-filter-${tab.value}`"
            @click="statusFilter = tab.value"
          >
            {{ tab.label }}
          </Button>
        </div>
      </template>

      <template #cell-detail="{ row }">
        <div class="space-y-1">
          <p class="m-0 text-sm text-foreground [overflow-wrap:anywhere]">
            {{ row.detail || '（未记录缺口摘要）' }}
          </p>
          <p class="m-0 text-caption text-muted-foreground [overflow-wrap:anywhere]">
            <span>{{ row.week }}</span>
            <template v-if="formatTagsSummary(row)">
              <span> · {{ formatTagsSummary(row) }}</span>
            </template>
          </p>
        </div>
      </template>

      <template #cell-reason="{ row }">
        <span>{{ REASON_LABELS[row.reason] }}</span>
      </template>

      <template #cell-status="{ row }">
        <StatusBadge
          type="generic"
          :status="STATUS_TONES[row.status]"
          :label="STATUS_LABELS[row.status]"
          size="small"
        />
      </template>

      <template #cell-resolution="{ row }">
        <div v-if="row.status === 'RESOLVED'" class="space-y-0.5 text-caption">
          <p class="m-0 text-foreground">
            {{ row.resolution_kind ? RESOLUTION_KIND_LABELS[row.resolution_kind] : '已解决' }}
            <span v-if="row.resolution_ref"> · {{ row.resolution_ref }}</span>
          </p>
          <p v-if="row.resolution_case" class="m-0 text-muted-foreground">
            用例：{{ row.resolution_case }}
          </p>
        </div>
        <span v-else-if="row.status === 'DISMISSED'" class="text-caption text-muted-foreground [overflow-wrap:anywhere]">
          {{ row.resolution_note || '已忽略' }}
        </span>
        <span v-else class="text-muted-foreground">—</span>
      </template>

      <template #cell-created_time="{ row }">
        <span>{{ new Date(row.created_time).toLocaleString('zh-CN') }}</span>
      </template>

      <template #cell-actions="{ row }">
        <div class="flex gap-space-1">
          <Button
            v-if="row.status === 'OPEN'"
            type="button"
            size="sm"
            variant="outline"
            data-testid="uncovered-start"
            :loading="busyId === row.id"
            :disabled="busyId !== null"
            @click="startProgress(row)"
          >
            开始处理
          </Button>
          <Button
            v-if="row.status === 'OPEN' || row.status === 'IN_PROGRESS'"
            type="button"
            size="sm"
            variant="outline"
            data-testid="uncovered-resolve"
            :disabled="busyId !== null"
            @click="openActionDialog('resolve', row)"
          >
            已解决
          </Button>
          <Button
            v-if="row.status === 'OPEN' || row.status === 'IN_PROGRESS'"
            type="button"
            size="sm"
            variant="ghost"
            data-testid="uncovered-dismiss"
            :disabled="busyId !== null"
            @click="openActionDialog('dismiss', row)"
          >
            忽略
          </Button>
          <span
            v-if="row.status === 'RESOLVED' || row.status === 'DISMISSED'"
            class="text-caption text-muted-foreground"
          >
            —
          </span>
        </div>
      </template>
    </DataTable>

    <Dialog :open="dialogOpen" @update:open="dialogOpen = $event">
      <DialogContent>
        <DialogHeader>
          <DialogTitle>
            {{ pendingAction?.mode === 'resolve' ? '标记为已解决' : '忽略这条待补问题' }}
          </DialogTitle>
          <DialogDescription>
            {{
              pendingAction?.mode === 'resolve'
                ? '登记补充的能力引用与回归用例名，形成从待补问题到评测集的闭环。'
                : '请填写忽略原因，后续同周统计将归入已忽略。'
            }}
          </DialogDescription>
        </DialogHeader>

        <div v-if="pendingAction" class="space-y-4">
          <p class="m-0 text-caption text-muted-foreground [overflow-wrap:anywhere]">
            {{ pendingAction.row.detail || '（未记录缺口摘要）' }}
          </p>

          <template v-if="pendingAction.mode === 'resolve'">
            <div class="space-y-2">
              <Label>解决类型</Label>
              <div class="flex gap-space-2">
                <Button
                  type="button"
                  size="sm"
                  :variant="resolutionKind === 'registry' ? 'default' : 'outline'"
                  data-testid="uncovered-kind-registry"
                  @click="resolutionKind = 'registry'"
                >
                  补充注册 / 口径
                </Button>
                <Button
                  type="button"
                  size="sm"
                  :variant="resolutionKind === 'query' ? 'default' : 'outline'"
                  data-testid="uncovered-kind-query"
                  @click="resolutionKind = 'query'"
                >
                  补充查询能力
                </Button>
              </div>
            </div>

            <div class="space-y-1.5">
              <Label for="uncovered-resolution-ref">能力引用（必填）</Label>
              <Input
                id="uncovered-resolution-ref"
                v-model="resolutionRef"
                data-testid="uncovered-resolution-ref"
                placeholder="例如：contract.actual_margin 或 PR #412"
                :maxlength="UNCOVERED_REF_MAX_LENGTH"
                @update:model-value="formError = ''"
              />
            </div>

            <div class="space-y-1.5">
              <Label for="uncovered-resolution-case">回归用例名（必填）</Label>
              <Input
                id="uncovered-resolution-case"
                v-model="resolutionCase"
                data-testid="uncovered-resolution-case"
                placeholder="例如：gc_contract_margin_parity"
                :maxlength="UNCOVERED_REF_MAX_LENGTH"
                @update:model-value="formError = ''"
              />
            </div>

            <div class="space-y-1.5">
              <Label for="uncovered-resolve-note">处理说明（选填）</Label>
              <Textarea
                id="uncovered-resolve-note"
                v-model="note"
                data-testid="uncovered-resolve-note"
                placeholder="可补充实现背景或注意事项"
                :rows="3"
                :maxlength="UNCOVERED_NOTE_MAX_LENGTH"
              />
            </div>
          </template>

          <template v-else>
            <div class="space-y-1.5">
              <Label for="uncovered-dismiss-note">忽略原因（必填）</Label>
              <Textarea
                id="uncovered-dismiss-note"
                v-model="note"
                data-testid="uncovered-dismiss-note"
                placeholder="请说明为什么无需补充，例如不属于 CRM 业务范围"
                :rows="4"
                :maxlength="UNCOVERED_NOTE_MAX_LENGTH"
                @update:model-value="formError = ''"
              />
            </div>
          </template>

          <p v-if="formError" class="m-0 text-sm text-tone-danger" role="alert">
            {{ formError }}
          </p>
        </div>

        <DialogFooter>
          <Button type="button" variant="ghost" :disabled="submitting" @click="dialogOpen = false">
            取消
          </Button>
          <Button
            type="button"
            :variant="pendingAction?.mode === 'dismiss' ? 'destructive' : 'default'"
            data-testid="uncovered-action-confirm"
            :disabled="submitting"
            :loading="submitting"
            @click="confirmAction"
          >
            {{ pendingAction?.mode === 'resolve' ? '确认已解决' : '确认忽略' }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </SettingsContent>
</template>
