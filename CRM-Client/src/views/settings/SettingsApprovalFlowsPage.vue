<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import { toast } from 'vue-sonner'
import { Plus, Sparkles } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'

import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog'
import { Badge } from '@/components/ui/badge'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import { handleApiError } from '@/utils/errorHandler'

import { confirmDialog } from '@/utils/confirmDialog'
import approvalFlowApi, {
  type ApprovalFlowDetail,
  type ApprovalFlowListItem,
  type ApprovalNode
} from '@/api/approvalFlow'
import ApprovalFlowFormDialog from '@/components/dialogs/ApprovalFlowFormDialog.vue'
import ApprovalFlowAIDialog from '@/components/ApprovalFlowAIDialog.vue'
import ApprovalNodeApproverPicker from '@/components/ApprovalNodeApproverPicker.vue'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { getSettingsNavigationItem } from '@/settingsNavigation'

import { usePageTitle } from '@/composables/usePageTitle'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { AmountText, DataTable, DataViewStatePanel, LoadingSkeleton, StatusBadge, TableToolbarButton } from '@/components/crmwolf'
import type { ActionConfig, TableRowActionSet } from '@/components/crmwolf'
import { defineListFields } from '@/components/crmwolf/listFieldCatalog'
import type { ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import { settingsListColumn } from '@/views/settings/settingsListCatalog'
import { useSettingsPagination } from '@/views/settings/useSettingsPagination'
import { toFeedbackError } from '@/types/feedback'
import type { FeedbackError } from '@/types/feedback'
import SettingsContent from '@/views/settings/SettingsContent.vue'

usePageTitle()

const route = useRoute()
const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const { canAccess, permissionsUnavailable, permissionsPending } = useSettingsAccess()
const approvalFlowsSettings = getSettingsNavigationItem('approval-flows')
const hasAccess = computed(() => approvalFlowsSettings !== undefined && canAccess(approvalFlowsSettings))
const retryingPermissions = computed(() => permissionStore.loadState === 'loading')
const teamId = computed(() => teamStore.currentTeam?.id)


const retryPermissions = async (): Promise<void> => {
  await teamStore.retryPermissionSync()
}


const submittedSearch = ref('')
const approvalFlows = ref<ApprovalFlowListItem[]>([])
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref(0)

const detailDialogOpen = ref(false)
const currentFlow = ref<ApprovalFlowDetail | null>(null)

const formDialogOpen = ref(false)
const formDialogMode = ref<'create' | 'edit'>('create')
const editingFlowId = ref<number | null>(null)
const aiDialogOpen = ref(false)

const canCreate = computed(() => permissionStore.hasPermission('approval:flow:create'))
const canEdit = computed(() => permissionStore.hasPermission('approval:flow:edit'))

const displayedFlows = computed(() => {
  const query = submittedSearch.value.trim().toLowerCase()
  const flows = approvalFlows.value.filter((flow): flow is ApprovalFlowListItem => typeof flow.id === 'number')
  if (query.length === 0) return flows
  return flows.filter((flow) => {
    const name = flow.flow_name.toLowerCase()
    const code = flow.flow_code.toLowerCase()
    return name.includes(query) || code.includes(query)
  })
})

const {
  page,
  pageSize,
  total,
  paginatedItems: paginatedFlows,
  handlePageChange,
  handlePageSizeChange,
} = useSettingsPagination(displayedFlows, { resetOn: submittedSearch })

const fields: ListFieldDefinition[] = defineListFields([
  settingsListColumn({ key: 'flow_name', label: '流程', column: { fixed: 'left' } }),
  settingsListColumn({ key: 'business_type', label: '单据', column: true }),
  settingsListColumn({ key: 'amount_range', label: '金额范围', column: true }),
  settingsListColumn({ key: 'node_count', label: '节点', column: true }),
  settingsListColumn({ key: 'is_active', label: '状态', column: true }),
])

const businessTypeLabels: Record<string, string> = {
  CONTRACT: '合同',
  PAYMENT: '回款登记',
  INVOICE: '发票申请',
  INVOICE_REISSUE: '发票重开申请',
  LICENSE: 'License申请',
  OPPORTUNITY: '商机'
}

const licenseTypeLabels: Record<string, string> = {
  SUBSCRIPTION: '订阅',
  PERPETUAL: '买断'
}

const queryParam = (value: unknown): string => {
  if (typeof value === 'string') return value
  if (Array.isArray(value) && typeof value[0] === 'string') return value[0]
  return ''
}

const loadApprovalFlows = async (): Promise<void> => {
  if (!hasAccess.value) return

  const requestId = ++listRequestId.value
  loading.value = true
  loadError.value = null
  try {
    const data = await approvalFlowApi.getApprovalFlows()
    if (requestId !== listRequestId.value) return
    approvalFlows.value = Array.isArray(data) ? data : []
  } catch (error) {
    if (requestId !== listRequestId.value) return
    loadError.value = toFeedbackError(error, '审批流程')
  } finally {
    if (requestId === listRequestId.value) {
      loading.value = false
    }
  }
}

const handleView = async (record: ApprovalFlowListItem): Promise<void> => {
  if (typeof record.id !== 'number') return
  try {
    const data = await approvalFlowApi.getApprovalFlowDetail(record.id)
    currentFlow.value = data
    detailDialogOpen.value = true
  } catch (error) {
    handleApiError(error, '获取流程详情')
  }
}

const handleEdit = (record: ApprovalFlowListItem): void => {
  if (typeof record.id !== 'number') return
  formDialogMode.value = 'edit'
  editingFlowId.value = record.id
  formDialogOpen.value = true
}

const handleToggleStatus = async (record: ApprovalFlowListItem): Promise<void> => {
  if (typeof record.id !== 'number') return
  const isActive = record.is_active === 1
  const action = isActive ? '停用' : '启用'
  const confirmed = await confirmDialog(
    `确定要${action}流程"${record.flow_name}"吗？`,
    `确认${action}`
  )

  if (!confirmed) return

  try {
    await approvalFlowApi.updateApprovalFlow(record.id, {
      is_active: isActive ? 0 : 1
    })
    toast.success(`流程已${action}`)
    void loadApprovalFlows()
  } catch (error) {
    handleApiError(error, `${action}流程`)
  }
}

const handleManualCreate = (): void => {
  formDialogMode.value = 'create'
  editingFlowId.value = null
  formDialogOpen.value = true
}

const handleAICreate = (): void => {
  aiDialogOpen.value = true
}

const handleFormSuccess = (): void => {
  void loadApprovalFlows()
}

const handleAICreated = (): void => {
  void loadApprovalFlows()
}

const isApprovalFlowListItem = (row: unknown): row is ApprovalFlowListItem => {
  if (typeof row !== 'object' || row === null) return false
  const record = row as Record<string, unknown>
  return typeof record['id'] === 'number' &&
    typeof record['flow_name'] === 'string' &&
    typeof record['flow_code'] === 'string' &&
    typeof record['business_type'] === 'string' &&
    typeof record['is_active'] === 'number'
}

const asFlowHandler = (handler: (row: ApprovalFlowListItem) => void): ActionConfig['handler'] => {
  return (row) => {
    if (!isApprovalFlowListItem(row)) return
    handler(row)
  }
}

const getRowActions = (row: ApprovalFlowListItem): TableRowActionSet => {
  const isActive = row.is_active === 1
  return {
    primaryActions: [{
      id: 'edit',
      label: '编辑',
      desktopPrimary: true,
      visible: canEdit.value,
      handler: asFlowHandler(handleEdit),
    }],
    secondaryActions: [
      { label: isActive ? '停用' : '启用', visible: canEdit.value, handler: asFlowHandler((flow) => { void handleToggleStatus(flow) }) },
    ],
  }
}

useTopBarRegistration({
  actionDeps: [canCreate],
  actions: () => [
    { id: 'create-flow', label: '手动创建', type: 'primary', icon: Plus, visible: canCreate.value, handler: handleManualCreate },
    { id: 'ai-create-flow', label: 'AI 创建', type: 'default', visible: canCreate.value, handler: handleAICreate },
  ],
})

const handleSearchApply = (value: string): void => {
  submittedSearch.value = value.trim()
}

const handleSearchClear = (): void => {
  submittedSearch.value = ''
}

function getSortedNodes(nodes: ApprovalNode[] | undefined): ApprovalNode[] {
  if (!nodes) return []
  return [...nodes].sort((a, b) => a.node_order - b.node_order)
}

function hasAmountRange(minAmount: number | null | undefined, maxAmount: number | null | undefined): boolean {
  return (minAmount !== null && minAmount !== undefined) || (maxAmount !== null && maxAmount !== undefined)
}

watch(() => [route.query['action'], canCreate.value] as const, ([action]) => {
  if (queryParam(action) === 'create' && canCreate.value) {
    handleManualCreate()
  }
}, { immediate: true })

watch(() => [route.query['action'], route.query['id'], approvalFlows.value.length, canEdit.value] as const, ([action, id]) => {
  const actionValue = queryParam(action)
  const idValue = queryParam(id)
  if (actionValue === 'edit' && idValue !== '' && canEdit.value) {
    const flow = approvalFlows.value.find(item => String(item.id) === idValue)
    if (flow !== undefined) handleEdit(flow)
  }
}, { immediate: true })

watch([hasAccess, teamId], (): void => {
  if (!hasAccess.value) return
  void loadApprovalFlows()
}, { immediate: true })



</script>

<template>
  <SettingsContent ariaLabel="审批流程管理">
    <ErrorState
      v-if="permissionsUnavailable"
      variant="error"
      title="权限信息暂不可用"
      description="暂时无法确认你的团队设置权限。请重试权限同步，避免在权限不明确时继续操作。"
    >
      <template #action>
        <Button :loading="retryingPermissions" @click="retryPermissions">
          重试权限同步
        </Button>
      </template>
    </ErrorState>
    <LoadingSkeleton v-else-if="permissionsPending" type="table" :rows="6" />
    <ErrorState
      v-else-if="!hasAccess"
      variant="forbidden"
      title="暂无访问权限"
      description="你没有访问审批流程的权限，请联系团队所有者或管理员。"
    />
    <DataTable
      v-else
      density="compact"
      :fields="fields"
      :data="paginatedFlows"
      :loading="loading"
      :load-error="loadError"
      :page="page"
      :page-size="pageSize"
      :total="total"
      height="calc(100vh - 65px)"
      height-strategy="fill"
      scroll-mode="contained"
      compact-pagination
      row-interactive
      empty-title="暂无审批流程"
      :empty-reason="submittedSearch.trim() !== '' ? 'filtered' : 'not-created'"
      :get-row-actions="getRowActions"
      search-enabled
      :search="submittedSearch"
      search-placeholder="搜索流程名称、编码"
      :search-loading="loading"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-reset="handleSearchClear"
      @retry="loadApprovalFlows"
      @row-click="(row: ApprovalFlowListItem) => { void handleView(row) }"
    >
      <template v-if="canCreate" #tableTools>
        <TableToolbarButton
          icon-only
          tooltip="AI 创建"
          aria-label="AI 创建"
          @click="handleAICreate"
        >
          <Sparkles class="size-4" aria-hidden="true" />
        </TableToolbarButton>
        <Button
          type="button"
          class="h-control gap-space-1 px-space-4 text-control-sm font-medium shadow-1"
          @click="handleManualCreate"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          手动创建
        </Button>
      </template>
      <template #cell-flow_name="{ row }">
        <div class="min-w-0 max-w-full truncate font-medium text-foreground">{{ row.flow_name }}</div>
        <div class="mt-1 min-w-0 max-w-full truncate text-xs text-muted-foreground">
          {{ row.flow_code }}
        </div>
        <div v-if="row.description" class="mt-1 min-w-0 max-w-full truncate text-sm text-muted-foreground">
          {{ row.description }}
        </div>
      </template>
      <template #cell-business_type="{ row }">
        <div class="inline-flex max-w-full items-center gap-1">
          <Badge variant="secondary">
            {{ businessTypeLabels[row.business_type] || row.business_type }}
          </Badge>
          <Badge v-if="row.license_type" variant="outline">
            {{ licenseTypeLabels[row.license_type] || row.license_type }}
          </Badge>
        </div>
      </template>
      <template #cell-amount_range="{ row }">
        <span v-if="hasAmountRange(row.min_amount, row.max_amount)" class="block min-w-0 max-w-full truncate">
          <AmountText :value="row.min_amount ?? 0" size="sm" tone="warning" />
          <span> - </span>
          <AmountText :value="row.max_amount ?? 0" size="sm" tone="warning" />
        </span>
        <span v-else class="block min-w-0 max-w-full truncate">不限金额</span>
      </template>
      <template #cell-node_count="{ row }">
        <span class="tabular-nums">{{ row.nodes?.length || 0 }}</span>
      </template>
      <template #cell-is_active="{ row }">
        <StatusBadge
          type="generic"
          :status="row.is_active ? 'active' : 'inactive'"
          :label="row.is_active ? '启用' : '禁用'"
        />
      </template>
    </DataTable>
  </SettingsContent>

  <!-- 流程详情 Dialog (z-[1000]) -->
  <Dialog v-model:open="detailDialogOpen">
    <DialogContent size="lg" class="max-h-[90vh] overflow-y-auto z-[1000]">
      <DialogHeader>
        <DialogTitle>流程详情 - {{ currentFlow?.flow_name }}</DialogTitle>
        <DialogDescription class="sm:sr-only">
          查看审批流程详细信息
        </DialogDescription>
      </DialogHeader>

      <div v-if="currentFlow" class="space-y-6">
        <!-- 基本信息 -->
        <div class="grid grid-cols-2 gap-4">
          <div class="space-y-1">
            <div class="text-sm text-muted-foreground">流程名称</div>
            <div class="font-medium">{{ currentFlow.flow_name }}</div>
          </div>
          <div class="space-y-1">
            <div class="text-sm text-muted-foreground">流程编码</div>
            <div class="font-medium">{{ currentFlow.flow_code }}</div>
          </div>
          <div class="space-y-1">
            <div class="text-sm text-muted-foreground">金额范围</div>
            <div class="font-medium">
              <span v-if="hasAmountRange(currentFlow.min_amount, currentFlow.max_amount)">
                <AmountText :value="currentFlow.min_amount ?? 0" tone="warning" />
                <span> - </span>
                <AmountText :value="currentFlow.max_amount ?? 0" tone="warning" />
              </span>
              <span v-else class="text-muted-foreground">不限</span>
            </div>
          </div>
          <div class="space-y-1">
            <div class="text-sm text-muted-foreground">授权类型</div>
            <div class="font-medium">
              <Badge v-if="currentFlow.license_type" variant="outline">
                {{ licenseTypeLabels[currentFlow.license_type] || currentFlow.license_type }}
              </Badge>
              <span v-else class="text-muted-foreground">不限</span>
            </div>
          </div>
          <div class="space-y-1">
            <div class="text-sm text-muted-foreground">单据类型</div>
            <div class="font-medium">
              <Badge variant="secondary">
                {{ businessTypeLabels[currentFlow.business_type] || currentFlow.business_type }}
              </Badge>
            </div>
          </div>
          <div class="space-y-1">
            <div class="text-sm text-muted-foreground">状态</div>
            <div class="font-medium">
              <StatusBadge
                type="generic"
                :status="currentFlow.is_active ? 'active' : 'inactive'"
                :label="currentFlow.is_active ? '启用' : '禁用'"
              />
            </div>
          </div>
        </div>

        <!-- 描述 -->
        <div v-if="currentFlow.description" class="space-y-1">
          <div class="text-sm text-muted-foreground">描述</div>
          <div class="text-sm">{{ currentFlow.description }}</div>
        </div>

        <!-- 审批节点 -->
        <div class="space-y-3">
          <div class="text-sm font-semibold">审批节点</div>
          <DataViewStatePanel
            :state="currentFlow.nodes && currentFlow.nodes.length > 0 ? 'ready' : 'empty'"
            empty-title="暂无审批节点"
          >
            <div class="space-y-3">
              <div
                v-for="node in getSortedNodes(currentFlow.nodes)"
                :key="node.id"
                class="p-4 rounded-lg border bg-card"
              >
                <div class="flex items-center justify-between mb-2">
                  <div class="flex items-center gap-2">
                    <Badge variant="outline">{{ node.node_order }}</Badge>
                    <span class="font-medium">{{ node.node_name }}</span>
                    <Badge :variant="node.node_type === 'CC' ? 'secondary' : 'default'" class="text-xs">{{ node.node_type === 'CC' ? '抄送' : '审批' }}</Badge>
                  </div>
                </div>
                <div class="text-sm text-muted-foreground space-y-1">
                  <div>编码：{{ node.node_code }}</div>
                  <div class="flex items-center gap-2">
                    <span class="shrink-0">审批人：</span>
                    <ApprovalNodeApproverPicker
                      :model-value="{ roles: node.approver_roles, users: node.approver_users }"
                      placeholder="无"
                      disabled
                    />
                  </div>
                  <div v-if="node.description">描述：{{ node.description }}</div>
                </div>
              </div>
            </div>
          </DataViewStatePanel>
        </div>
      </div>
    </DialogContent>
  </Dialog>

  <ApprovalFlowFormDialog
    v-model:open="formDialogOpen"
    :mode="formDialogMode"
    :flow-id="editingFlowId"
    @success="handleFormSuccess"
  />

  <ApprovalFlowAIDialog
    v-model="aiDialogOpen"
    @created="handleAICreated"
  />
</template>
