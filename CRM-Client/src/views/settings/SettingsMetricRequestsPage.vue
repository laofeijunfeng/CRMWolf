<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { toast } from 'vue-sonner'

import {
  approveMetricRequest,
  listMetricRequests,
  rejectMetricRequest,
  retireMetricRequest
} from '@/api/assistantMetricRequests'
import {
  METRIC_REQUEST_NOTE_MAX_LENGTH,
  type MetricRequestStatus,
  type MetricRequestView
} from '@/schemas/assistantMetricRequest'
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

/** 两种要写理由的处理：不通过（申请还在等）和停用（口径已生效）。 */
type DecisionKind = 'reject' | 'retire'
interface PendingDecision {
  kind: DecisionKind
  row: MetricRequestView
}

const STATUS_LABELS: Readonly<Record<MetricRequestStatus, string>> = {
  PENDING: '待处理',
  APPROVED: '已生效',
  REJECTED: '未通过',
  RETIRED: '已停用'
}
const STATUS_TONES: Readonly<Record<MetricRequestStatus, 'pending' | 'success' | 'danger' | 'inactive'>> = {
  PENDING: 'pending',
  APPROVED: 'success',
  REJECTED: 'danger',
  RETIRED: 'inactive'
}
const DECISION_COPY: Readonly<
  Record<DecisionKind, { title: string; description: string; confirm: string; missing: string; done: string }>
> = {
  reject: {
    title: '不通过这条口径申请',
    description: '请填写不通过理由，提交人将据此修改口径。',
    confirm: '确认不通过',
    missing: '请填写不通过理由',
    done: '已标记为未通过'
  },
  retire: {
    title: '停用这条口径',
    description: '停用后助手遇到同样的门槛会恢复询问，原因记在这条申请上。',
    confirm: '确认停用',
    missing: '请填写停用理由',
    done: '已停用，助手恢复询问门槛'
  }
}

const teamStore = useTeamStore()
const { canAccess, permissionsUnavailable, permissionsPending } = useSettingsAccess()
const settingsItem = getSettingsNavigationItem('metric-requests')
const hasAccess = computed(() => settingsItem !== undefined && canAccess(settingsItem))
const requests = ref<MetricRequestView[]>([])
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)
const submittedSearch = ref('')
const busyPublicId = ref<string | null>(null)

const fields: ListFieldDefinition[] = defineListFields([
  settingsListColumn({ key: 'title', label: '指标', column: { fixed: 'left' } }),
  settingsListColumn({ key: 'definition_text', label: '口径', column: true }),
  settingsListColumn({ key: 'status', label: '状态', column: { width: '120px' } }),
  settingsListColumn({ key: 'created_time', label: '提交时间', column: { width: '180px' } }),
  settingsListColumn({ key: 'admin_note', label: '处理备注', column: { width: '220px' } }),
  settingsListColumn({ key: 'actions', label: '操作', column: { width: '170px' } })
])

const displayed = computed(() => {
  const query = submittedSearch.value.trim().toLowerCase()
  if (query.length === 0) return requests.value
  return requests.value.filter(
    item => item.title.toLowerCase().includes(query) || item.resource.toLowerCase().includes(query)
  )
})

const {
  page,
  pageSize,
  total,
  paginatedItems,
  handlePageChange,
  handlePageSizeChange
} = useSettingsPagination(displayed, { resetOn: [submittedSearch] })

const load = async (): Promise<void> => {
  if (!hasAccess.value || teamStore.currentTeam === null) return
  loading.value = true
  loadError.value = null
  try {
    requests.value = await listMetricRequests()
  } catch (error) {
    loadError.value = toFeedbackError(error, '加载指标登记申请')
  } finally {
    loading.value = false
  }
}

const replaceRequest = (updated: MetricRequestView): void => {
  requests.value = requests.value.map(item => item.public_id === updated.public_id ? updated : item)
}

const approve = async (row: MetricRequestView): Promise<void> => {
  if (row.status !== 'PENDING' || busyPublicId.value !== null) return
  busyPublicId.value = row.public_id
  try {
    replaceRequest(await approveMetricRequest(row.public_id))
    toast.success('已通过，助手下次按这个口径计算')
  } catch (error) {
    // 服务端核对过这份口径能否计算；不能通过时它给的原因就是这里要给管理员看的（申请仍在待处理）。
    toast.error('没能通过这条口径', { description: assistantApiErrorDetail(error, toFeedbackError(error, '通过口径申请').description) })
    // 已被别人处理过：列表按最新状态重读，这一行的按钮随之变化。
    if (assistantApiErrorStatus(error) === 409) void load()
  } finally {
    busyPublicId.value = null
  }
}

// ===== 不通过 / 停用：理由必填的小窗 =====
const pendingDecision = ref<PendingDecision | null>(null)
const reason = ref('')
const reasonError = ref('')
const reasonInput = ref<{ focus?: () => void } | null>(null)
const deciding = ref(false)

const decisionOpen = computed({
  get: (): boolean => pendingDecision.value !== null,
  set: (open: boolean): void => {
    if (!open && deciding.value) return
    if (!open) {
      pendingDecision.value = null
      reason.value = ''
      reasonError.value = ''
    }
  }
})
const decisionCopy = computed(() => DECISION_COPY[pendingDecision.value?.kind ?? 'reject'])

const focusReason = async (): Promise<void> => {
  await nextTick()
  const input = reasonInput.value
  if (input && typeof input.focus === 'function') input.focus()
  else document.getElementById('metric-request-reason')?.focus()
}

const openDecision = (kind: DecisionKind, row: MetricRequestView): void => {
  reason.value = ''
  reasonError.value = ''
  pendingDecision.value = { kind, row }
  void focusReason()
}

const confirmDecision = async (): Promise<void> => {
  const target = pendingDecision.value
  const copy = decisionCopy.value
  if (target === null || deciding.value) return
  const text = reason.value.trim()
  // 同步必填守卫：提交入口先校验，空理由不发出请求。
  if (text === '') {
    reasonError.value = copy.missing
    void focusReason()
    return
  }
  reasonError.value = ''
  deciding.value = true
  try {
    const updated = target.kind === 'reject'
      ? await rejectMetricRequest(target.row.public_id, text)
      : await retireMetricRequest(target.row.public_id, text)
    replaceRequest(updated)
    toast.success(copy.done)
    pendingDecision.value = null
    reason.value = ''
  } catch (error) {
    if (assistantApiErrorStatus(error) === 409) {
      // 已被别人处理过：小窗关掉，列表按最新状态重读。
      pendingDecision.value = null
      reason.value = ''
      toast.error(assistantApiErrorDetail(error, '这条申请已被处理，列表已更新'))
      void load()
      return
    }
    // 口径已不能计算、只有已生效的才能停用：保留已填写的理由，服务端的原话在原位说明。
    reasonError.value = assistantApiErrorDetail(error, toFeedbackError(error, copy.title).description)
    void focusReason()
  } finally {
    deciding.value = false
  }
}

watch([hasAccess, (): string => String(teamStore.currentTeam?.id ?? '')], () => { void load() }, { immediate: true })
</script>

<template>
  <SettingsContent ariaLabel="指标登记申请">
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
      description="只有团队管理员可以处理指标登记申请。"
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
      empty-title="暂无指标登记申请"
      :empty-reason="submittedSearch.trim() !== '' ? 'filtered' : 'not-created'"
      search-enabled
      :search="submittedSearch"
      search-placeholder="搜索指标或对象"
      :search-loading="loading"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      @search-apply="(value: string) => { submittedSearch = value.trim() }"
      @search-clear="() => { submittedSearch = '' }"
      @filter-reset="() => { submittedSearch = '' }"
      @retry="load"
    >
      <template #cell-created_time="{ row }">
        <span>{{ new Date(row.created_time).toLocaleString('zh-CN') }}</span>
      </template>
      <template #cell-status="{ row }">
        <StatusBadge
          type="generic"
          :status="STATUS_TONES[row.status]"
          :label="STATUS_LABELS[row.status]"
          size="small"
        />
      </template>
      <template #cell-admin_note="{ row }">
        <span>{{ row.admin_note ?? '—' }}</span>
      </template>
      <template #cell-actions="{ row }">
        <div class="flex gap-space-1">
          <Button
            v-if="row.status === 'PENDING'"
            type="button"
            size="sm"
            variant="outline"
            data-testid="metric-request-approve"
            :loading="busyPublicId === row.public_id"
            :disabled="busyPublicId !== null"
            @click="approve(row)"
          >通过</Button>
          <Button
            v-if="row.status === 'PENDING'"
            type="button"
            size="sm"
            variant="ghost"
            data-testid="metric-request-reject"
            :disabled="busyPublicId !== null"
            @click="openDecision('reject', row)"
          >不通过</Button>
          <Button
            v-if="row.status === 'APPROVED'"
            type="button"
            size="sm"
            variant="ghost"
            class="text-tone-danger"
            data-testid="metric-request-retire"
            :disabled="busyPublicId !== null"
            @click="openDecision('retire', row)"
          >停用</Button>
        </div>
      </template>
    </DataTable>

    <Dialog :open="decisionOpen" @update:open="decisionOpen = $event">
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{{ decisionCopy.title }}</DialogTitle>
          <DialogDescription>{{ decisionCopy.description }}</DialogDescription>
        </DialogHeader>
        <div class="space-y-4">
          <p v-if="pendingDecision" class="m-0 text-caption text-muted-foreground [overflow-wrap:anywhere]">
            {{ pendingDecision.row.title }}：{{ pendingDecision.row.definition_text }}
          </p>
          <Textarea
            id="metric-request-reason"
            ref="reasonInput"
            v-model="reason"
            data-testid="metric-request-reason"
            :placeholder="decisionCopy.missing"
            :rows="4"
            :maxlength="METRIC_REQUEST_NOTE_MAX_LENGTH"
            :aria-invalid="reasonError.length > 0 ? 'true' : undefined"
            :aria-describedby="reasonError.length > 0 ? 'metric-request-reason-error' : undefined"
            @update:model-value="reasonError = ''"
          />
          <p
            v-if="reasonError"
            id="metric-request-reason-error"
            class="text-sm text-tone-danger"
            role="alert"
          >
            {{ reasonError }}
          </p>
          <p class="text-sm text-muted-foreground text-right">
            {{ reason.length }} / {{ METRIC_REQUEST_NOTE_MAX_LENGTH }}
          </p>
        </div>
        <DialogFooter>
          <Button type="button" variant="ghost" :disabled="deciding" @click="decisionOpen = false">取消</Button>
          <Button
            type="button"
            variant="destructive"
            data-testid="metric-request-decision-confirm"
            :disabled="reason.trim().length === 0 || deciding"
            :loading="deciding"
            @click="confirmDecision"
          >{{ decisionCopy.confirm }}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </SettingsContent>
</template>
