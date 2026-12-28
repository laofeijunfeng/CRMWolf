<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { toast } from 'vue-sonner'

import {
  listUncoveredQuestions,
  transitionUncoveredQuestion,
  type ListUncoveredQuestionsParams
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
import {
  CopyableText,
  DataTable,
  InputField,
  LoadingSkeleton,
  SegmentedChoiceControl,
  StatusBadge,
  TextareaField,
  TopBarTabs,
  type ActionConfig,
  type TableRowActionSet
} from '@/components/crmwolf'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import { defineListFields } from '@/components/crmwolf/listFieldCatalog'
import type { ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import { settingsListColumn } from '@/views/settings/settingsListCatalog'
import { useDialogCloseGuard } from '@/composables/useDialogCloseGuard'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { usePageTitle } from '@/composables/usePageTitle'
import { getSettingsNavigationItem } from '@/settingsNavigation'
import type { TabItem } from '@/stores/header'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import { formatDateRelative } from '@/utils/format'
import SettingsContent from '@/views/settings/SettingsContent.vue'

usePageTitle()

type StatusFilter = 'ALL' | UncoveredStatus
type DialogMode = 'resolve' | 'dismiss'

interface PendingAction {
  mode: DialogMode
  row: UncoveredView
}

const DEFAULT_PAGE_SIZE = 20

const STATUS_TABS: TabItem[] = [
  { key: 'ALL', label: '全部' },
  { key: 'OPEN', label: '待处理' },
  { key: 'IN_PROGRESS', label: '处理中' },
  { key: 'RESOLVED', label: '已解决' },
  { key: 'DISMISSED', label: '已忽略' }
]

const STATUS_FILTER_KEYS = new Set<StatusFilter>(['ALL', 'OPEN', 'IN_PROGRESS', 'RESOLVED', 'DISMISSED'])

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

const RESOLUTION_KIND_OPTIONS = [
  { value: 'registry', label: '补充注册 / 口径', tone: 'choice' as const },
  { value: 'query', label: '补充查询能力', tone: 'choice' as const }
]

const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const { currentTeam } = storeToRefs(teamStore)
const { canAccess, permissionsUnavailable, permissionsPending } = useSettingsAccess()
const settingsItem = getSettingsNavigationItem('uncovered-questions')
const hasAccess = computed(() => settingsItem !== undefined && canAccess(settingsItem))
const retryingPermissions = computed(() => permissionStore.loadState === 'loading')

const retryPermissions = async (): Promise<void> => {
  await teamStore.retryPermissionSync()
}

const items = ref<UncoveredView[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(DEFAULT_PAGE_SIZE)
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref(0)
const statusFilter = ref<StatusFilter>('ALL')
const submittedSearch = ref('')
const busyId = ref<number | null>(null)

const fields: ListFieldDefinition[] = defineListFields([
  settingsListColumn({ key: 'detail', label: '缺口摘要与标签', column: { fixed: 'left' } }),
  settingsListColumn({ key: 'reason', label: '原因', column: { width: '140px' } }),
  settingsListColumn({ key: 'status', label: '状态', column: { width: '110px' } }),
  settingsListColumn({ key: 'resolution', label: '闭环记录', column: { width: '240px' } }),
  settingsListColumn({ key: 'created_time', label: '记录时间', column: { width: '170px' } })
])

const load = async (): Promise<void> => {
  if (!hasAccess.value || currentTeam.value === null) return
  const requestId = ++listRequestId.value
  loading.value = true
  loadError.value = null
  try {
    const params: ListUncoveredQuestionsParams = {
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value
    }
    if (statusFilter.value !== 'ALL') {
      params.status = statusFilter.value
    }
    const query = submittedSearch.value.trim()
    if (query.length > 0) {
      params.q = query
    }
    const response = await listUncoveredQuestions(params)
    if (requestId !== listRequestId.value) return
    if (response.total > 0 && page.value > 1 && (page.value - 1) * pageSize.value >= response.total) {
      page.value = Math.max(1, Math.ceil(response.total / pageSize.value))
      void load()
      return
    }
    items.value = response.items
    total.value = response.total
  } catch (error) {
    if (requestId !== listRequestId.value) return
    loadError.value = toFeedbackError(error, '加载待补问题列表')
  } finally {
    if (requestId === listRequestId.value) {
      loading.value = false
    }
  }
}

const handleStatusTabChange = (nextKey: string): void => {
  if (!STATUS_FILTER_KEYS.has(nextKey as StatusFilter)) return
  const nextStatus = nextKey as StatusFilter
  if (statusFilter.value === nextStatus) return
  statusFilter.value = nextStatus
  page.value = 1
  void load()
}

const handleSearchApply = (value: string): void => {
  submittedSearch.value = value.trim()
  page.value = 1
  void load()
}

const handleSearchClear = (): void => {
  submittedSearch.value = ''
  page.value = 1
  void load()
}

const handleFilterReset = (): void => {
  submittedSearch.value = ''
  statusFilter.value = 'ALL'
  page.value = 1
  void load()
}

const handlePageChange = (nextPage: number): void => {
  const normalized = Number.isFinite(nextPage) ? Math.max(1, Math.trunc(nextPage)) : 1
  if (normalized === page.value) return
  page.value = normalized
  void load()
}

const handlePageSizeChange = (nextPageSize: number): void => {
  const normalized = Number.isFinite(nextPageSize) ? Math.max(1, Math.trunc(nextPageSize)) : DEFAULT_PAGE_SIZE
  pageSize.value = normalized
  page.value = 1
  void load()
}

const applyUpdatedRow = (updated: UncoveredView): void => {
  if (statusFilter.value !== 'ALL' && updated.status !== statusFilter.value) {
    void load()
    return
  }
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
    applyUpdatedRow(updated)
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
const refError = ref('')
const caseError = ref('')
const noteError = ref('')
const submitError = ref('')
const submitting = ref(false)

const dialogOpen = computed(() => pendingAction.value !== null)
const isDialogDirty = computed(() =>
  pendingAction.value !== null && (
    resolutionKind.value !== 'registry' ||
    resolutionRef.value.trim().length > 0 ||
    resolutionCase.value.trim().length > 0 ||
    note.value.trim().length > 0
  )
)

const closeActionDialog = (): void => {
  pendingAction.value = null
  resolutionKind.value = 'registry'
  resolutionRef.value = ''
  resolutionCase.value = ''
  note.value = ''
  refError.value = ''
  caseError.value = ''
  noteError.value = ''
  submitError.value = ''
}

const dialogCloseGuard = useDialogCloseGuard({
  isDirty: isDialogDirty,
  submitting,
  emitOpen: (open) => {
    if (!open) closeActionDialog()
  }
})

const handleResolutionKindChange = (value: string): void => {
  if (value === 'registry' || value === 'query') {
    resolutionKind.value = value
    submitError.value = ''
  }
}

const openActionDialog = async (mode: DialogMode, row: UncoveredView): Promise<void> => {
  dialogCloseGuard.reset()
  resolutionKind.value = 'registry'
  resolutionRef.value = ''
  resolutionCase.value = ''
  note.value = ''
  refError.value = ''
  caseError.value = ''
  noteError.value = ''
  submitError.value = ''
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
    refError.value = refText === '' ? '请填写补充的字段、指标或需求引用' : ''
    caseError.value = caseText === '' ? '请填写对应的评测回归用例名' : ''
    if (refError.value !== '' || caseError.value !== '') return

    submitError.value = ''
    submitting.value = true
    try {
      const updated = await transitionUncoveredQuestion(target.row.id, {
        status: 'RESOLVED',
        resolution_kind: resolutionKind.value,
        resolution_ref: refText,
        resolution_case: caseText,
        note: note.value.trim()
      })
      applyUpdatedRow(updated)
      toast.success('已标记为已解决')
      dialogCloseGuard.approveClose()
      closeActionDialog()
    } catch (error) {
      if (assistantApiErrorStatus(error) === 409) {
        dialogCloseGuard.approveClose()
        closeActionDialog()
        toast.error(assistantApiErrorDetail(error, '这条待补问题已被处理，列表已更新'))
        void load()
        return
      }
      submitError.value = assistantApiErrorDetail(error, toFeedbackError(error, '提交解决记录').description)
    } finally {
      submitting.value = false
    }
    return
  }

  const noteText = note.value.trim()
  if (noteText === '') {
    noteError.value = '请填写忽略原因'
    return
  }
  noteError.value = ''
  submitError.value = ''
  submitting.value = true
  try {
    const updated = await transitionUncoveredQuestion(target.row.id, {
      status: 'DISMISSED',
      note: noteText
    })
    applyUpdatedRow(updated)
    toast.success('已标记为已忽略')
    dialogCloseGuard.approveClose()
    closeActionDialog()
  } catch (error) {
    if (assistantApiErrorStatus(error) === 409) {
      dialogCloseGuard.approveClose()
      closeActionDialog()
      toast.error(assistantApiErrorDetail(error, '这条待补问题已被处理，列表已更新'))
      void load()
      return
    }
    submitError.value = assistantApiErrorDetail(error, toFeedbackError(error, '提交忽略说明').description)
  } finally {
    submitting.value = false
  }
}

const getRowActions = (row: UncoveredView): TableRowActionSet => {
  const primaryActions: ActionConfig[] = []
  const secondaryActions: ActionConfig[] = []
  const disabled = busyId.value !== null

  if (row.status === 'OPEN') {
    primaryActions.push({
      id: 'advance-stage',
      label: '开始处理',
      desktopPrimary: true,
      disabled,
      handler: (rawRow) => { void startProgress(rawRow as UncoveredView) }
    })
  }
  if (row.status === 'OPEN' || row.status === 'IN_PROGRESS') {
    primaryActions.push({
      id: 'complete',
      label: '已解决',
      desktopPrimary: true,
      disabled,
      handler: (rawRow) => { void openActionDialog('resolve', rawRow as UncoveredView) }
    })
    secondaryActions.push({
      id: 'mark-invalid',
      label: '忽略',
      destructive: true,
      risk: 'destructive',
      disabled,
      handler: (rawRow) => { void openActionDialog('dismiss', rawRow as UncoveredView) }
    })
  }

  return { primaryActions, secondaryActions }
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
    page.value = 1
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
      description="暂时无法确认你的团队设置权限。请重试权限同步，避免在权限不明确时继续操作。"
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
      title="暂无访问权限"
      description="只有团队管理员可以处理待补问题闭环。"
    />
    <DataTable
      v-else
      density="compact"
      :fields="fields"
      :data="items"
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
      :get-row-actions="getRowActions"
      search-enabled
      :search="submittedSearch"
      search-placeholder="搜索缺口摘要、对象、字段或用例名"
      :search-loading="loading"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-reset="handleFilterReset"
      @retry="load"
    >
      <template #toolbarLeft>
        <TopBarTabs
          :tabs="STATUS_TABS"
          :active-tab="statusFilter"
          :show-custom-menu="false"
          @change="handleStatusTabChange"
        />
      </template>

      <template #cell-detail="{ row }">
        <div class="data-table-stacked-cell gap-space-1">
          <p class="m-0 text-body text-foreground [overflow-wrap:anywhere]">
            {{ row.detail || '（未记录缺口摘要）' }}
          </p>
          <p class="m-0 text-caption text-muted-foreground [overflow-wrap:anywhere]">
            <span class="tabular-nums">{{ row.week }}</span>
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
        <div v-if="row.status === 'RESOLVED'" class="data-table-stacked-cell gap-space-1 text-caption">
          <p class="m-0 text-foreground [overflow-wrap:anywhere]">
            <span>{{ row.resolution_kind ? RESOLUTION_KIND_LABELS[row.resolution_kind] : '已解决' }}</span>
            <template v-if="row.resolution_ref">
              <span> · </span>
              <CopyableText :value="row.resolution_ref" label="能力引用" />
            </template>
          </p>
          <p v-if="row.resolution_case" class="m-0 font-mono text-muted-foreground [overflow-wrap:anywhere]">
            用例：{{ row.resolution_case }}
          </p>
        </div>
        <span v-else-if="row.status === 'DISMISSED'" class="text-caption text-muted-foreground [overflow-wrap:anywhere]">
          {{ row.resolution_note || '已忽略' }}
        </span>
        <span v-else class="text-muted-foreground">—</span>
      </template>

      <template #cell-created_time="{ row }">
        <span class="tabular-nums text-muted-foreground">{{ formatDateRelative(row.created_time) }}</span>
      </template>

      <template #mobile-card="{ row }">
        <div class="flex items-start justify-between gap-space-2">
          <p class="m-0 font-medium text-foreground [overflow-wrap:anywhere]">
            {{ row.detail || '（未记录缺口摘要）' }}
          </p>
          <StatusBadge
            type="generic"
            :status="STATUS_TONES[row.status]"
            :label="STATUS_LABELS[row.status]"
            size="small"
            class="shrink-0"
          />
        </div>
        <div class="mt-space-1 flex flex-wrap gap-x-space-3 gap-y-space-1 text-caption text-muted-foreground">
          <span>{{ REASON_LABELS[row.reason] }}</span>
          <span class="tabular-nums">{{ row.week }}</span>
          <span v-if="formatTagsSummary(row)" class="[overflow-wrap:anywhere]">{{ formatTagsSummary(row) }}</span>
        </div>
        <div v-if="row.status === 'RESOLVED'" class="mt-space-2 grid gap-space-1 text-caption">
          <p class="m-0 text-foreground [overflow-wrap:anywhere]">
            <span>{{ row.resolution_kind ? RESOLUTION_KIND_LABELS[row.resolution_kind] : '已解决' }}</span>
            <template v-if="row.resolution_ref">
              <span> · </span>
              <CopyableText :value="row.resolution_ref" label="能力引用" />
            </template>
          </p>
          <p v-if="row.resolution_case" class="m-0 font-mono text-muted-foreground [overflow-wrap:anywhere]">
            用例：{{ row.resolution_case }}
          </p>
        </div>
        <p
          v-else-if="row.status === 'DISMISSED' && row.resolution_note"
          class="mt-space-2 mb-0 text-caption text-muted-foreground [overflow-wrap:anywhere]"
        >
          {{ row.resolution_note }}
        </p>
        <div class="mt-space-2 text-caption text-muted-foreground tabular-nums">
          记录时间：{{ formatDateRelative(row.created_time) }}
        </div>
      </template>
    </DataTable>

    <Dialog :open="dialogOpen" @update:open="dialogCloseGuard.handleOpenChange">
      <DialogContent :size="pendingAction?.mode === 'dismiss' ? 'sm' : 'md'">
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

        <div v-if="pendingAction" class="grid gap-space-4">
          <p class="m-0 text-caption text-muted-foreground [overflow-wrap:anywhere]">
            {{ pendingAction.row.detail || '（未记录缺口摘要）' }}
          </p>

          <template v-if="pendingAction.mode === 'resolve'">
            <div class="grid gap-space-2">
              <span id="uncovered-resolution-kind-label" class="text-caption font-medium text-foreground">
                解决类型
              </span>
              <SegmentedChoiceControl
                :model-value="resolutionKind"
                :options="RESOLUTION_KIND_OPTIONS"
                labelled-by="uncovered-resolution-kind-label"
                id-prefix="uncovered-kind"
                @update:model-value="handleResolutionKindChange"
              />
            </div>

            <InputField
              id="uncovered-resolution-ref"
              label="能力引用"
              required
              :model-value="resolutionRef"
              data-testid="uncovered-resolution-ref"
              placeholder="例如：contract.actual_margin 或 PR 编号 412"
              :maxlength="UNCOVERED_REF_MAX_LENGTH"
              :error="refError"
              @update:model-value="(val) => { resolutionRef = String(val); refError = ''; submitError = '' }"
            />

            <InputField
              id="uncovered-resolution-case"
              label="回归用例名"
              required
              :model-value="resolutionCase"
              data-testid="uncovered-resolution-case"
              placeholder="例如：gc_contract_margin_parity"
              :maxlength="UNCOVERED_REF_MAX_LENGTH"
              :error="caseError"
              @update:model-value="(val) => { resolutionCase = String(val); caseError = ''; submitError = '' }"
            />

            <TextareaField
              id="uncovered-resolve-note"
              label="处理说明"
              :model-value="note"
              data-testid="uncovered-resolve-note"
              placeholder="可补充实现背景或注意事项（选填）"
              :rows="3"
              :maxlength="UNCOVERED_NOTE_MAX_LENGTH"
              @update:model-value="(val) => { note = val === undefined ? '' : String(val); submitError = '' }"
            />
          </template>

          <template v-else>
            <TextareaField
              id="uncovered-dismiss-note"
              label="忽略原因"
              required
              :model-value="note"
              data-testid="uncovered-dismiss-note"
              placeholder="请说明为什么无需补充，例如不属于 CRM 业务范围"
              :rows="4"
              :maxlength="UNCOVERED_NOTE_MAX_LENGTH"
              :error="noteError"
              @update:model-value="(val) => { note = val === undefined ? '' : String(val); noteError = ''; submitError = '' }"
            />
          </template>

          <p v-if="submitError" class="m-0 text-body text-tone-danger" role="alert">
            {{ submitError }}
          </p>
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" :disabled="submitting" @click="dialogCloseGuard.requestClose">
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
