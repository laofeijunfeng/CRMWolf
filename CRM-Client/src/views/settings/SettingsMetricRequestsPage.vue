<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import { Check, X } from 'lucide-vue-next'

import { approveMetricRequest, listMetricRequests, rejectMetricRequest } from '@/api/assistantMetricRequests'
import type { MetricRequestView } from '@/schemas/assistantMetricRequest'
import { Button } from '@/components/ui/button'
import { DataTable, LoadingSkeleton } from '@/components/crmwolf'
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

const teamStore = useTeamStore()
const { canAccess, permissionsUnavailable, permissionsPending } = useSettingsAccess()
const settingsItem = getSettingsNavigationItem('metric-requests')
const hasAccess = computed(() => settingsItem !== undefined && canAccess(settingsItem))
const requests = ref<MetricRequestView[]>([])
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)
const submittedSearch = ref('')

const fields: ListFieldDefinition[] = defineListFields([
  settingsListColumn({ key: 'title', label: '指标', column: { fixed: 'left' } }),
  settingsListColumn({ key: 'status', label: '状态', column: { width: '120px' } }),
  settingsListColumn({ key: 'threshold_value', label: '门槛', column: { width: '120px' } }),
  settingsListColumn({ key: 'created_time', label: '提交时间', column: { width: '180px' } }),
  settingsListColumn({ key: 'admin_note', label: '处理备注', column: { width: '220px' } }),
  settingsListColumn({ key: 'actions', label: '操作', column: { width: '150px' } }),
])

const statusLabel = (status: MetricRequestView['status']): string => ({
  PENDING: '待处理',
  APPROVED: '已登记',
  REJECTED: '未通过'
})[status]

const displayed = computed(() => {
  const query = submittedSearch.value.trim().toLowerCase()
  if (query.length === 0) return requests.value
  return requests.value.filter(item => item.title.toLowerCase().includes(query) || item.resource.toLowerCase().includes(query))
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

const decide = async (row: MetricRequestView, approved: boolean): Promise<void> => {
  if (row.status !== 'PENDING') return
  loading.value = true
  try {
    const updated = approved ? await approveMetricRequest(row.public_id) : await rejectMetricRequest(row.public_id)
    requests.value = requests.value.map(item => item.public_id === updated.public_id ? updated : item)
    toast.success(approved ? '已登记为团队口径' : '已标记为未通过')
  } catch (error) {
    loadError.value = toFeedbackError(error, '处理指标登记申请')
  } finally {
    loading.value = false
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
        <span class="inline-flex items-center gap-space-1">
          <Check v-if="row.status === 'APPROVED'" class="size-icon-sm text-tone-success" aria-hidden="true" />
          <X v-else-if="row.status === 'REJECTED'" class="size-icon-sm text-tone-danger" aria-hidden="true" />
          <span>{{ statusLabel(row.status) }}</span>
        </span>
      </template>
      <template #cell-actions="{ row }">
        <div class="flex gap-space-1">
          <Button v-if="row.status === 'PENDING'" type="button" size="sm" variant="outline" @click="decide(row, true)">通过</Button>
          <Button v-if="row.status === 'PENDING'" type="button" size="sm" variant="ghost" @click="decide(row, false)">不通过</Button>
        </div>
      </template>
    </DataTable>
  </SettingsContent>
</template>
