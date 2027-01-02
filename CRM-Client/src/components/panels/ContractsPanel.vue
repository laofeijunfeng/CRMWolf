<script setup lang="ts">
/**
 * ContractsPanel.vue - 业务旅程里的「合同」卡片
 *
 * 桌面：一行一份合同——名称 + 状态，第二行合同编号，行尾金额；草稿行尾直接编辑 / 删除，点行在右栏打开合同详情
 * （提交、撤回审批在合同详情里）。移动端（< 768px）沿用分行皮肤与「···」行菜单。
 */
import { computed } from 'vue'
import { FileText, Pencil, Plus, Send, RotateCcw, Trash2 } from 'lucide-vue-next'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { formatCurrency } from '@/utils/format'
import { DetailGroup, DetailIconButton, DetailRecordRow, DetailRowList, type DetailGroupState, type DetailTone } from '@/components/ui/detail-sheet'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import type { ContractListResponse, ContractStatus } from '@/api/contract'
import { getStatusPresentation } from '@/utils/statusPresentation'

type ContractActionPredicate = (contract: ContractListResponse) => boolean

interface Props {
  customerId: string
  contracts: ContractListResponse[]
  loading?: boolean
  /** 右栏正打开的那份合同（桌面行高亮） */
  activeContractId?: number | null
  showAdd?: boolean
  canEdit?: ContractActionPredicate | null
  canSubmitApproval?: ContractActionPredicate | null
  canWithdrawApproval?: ContractActionPredicate | null
  canDelete?: ContractActionPredicate | null
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  activeContractId: null,
  showAdd: true,
  canEdit: null,
  canSubmitApproval: null,
  canWithdrawApproval: null,
  canDelete: null
})

const emit = defineEmits<{
  'add': []
  'view': [contractId: number]
  'edit': [contract: ContractListResponse]
  'submit-approval': [contract: ContractListResponse]
  'withdraw-approval': [contract: ContractListResponse]
  'delete': [contract: ContractListResponse]
}>()

const isMobile = useMobileViewport()

/** 首次加载压成卡头一行；已有数据时的刷新由列表自己的细条表示 */
const state = computed<DetailGroupState>(() => (props.loading && props.contracts.length === 0 ? 'loading' : 'ready'))

const handleAdd = (): void => {
  emit('add')
}

const handleView = (contract: ContractListResponse): void => {
  emit('view', contract.id)
}

const shouldShowAction = (
  predicate: ContractActionPredicate | null | undefined,
  contract: ContractListResponse
): boolean => predicate?.(contract) === true

const handleEdit = (contract: ContractListResponse): void => {
  emit('edit', contract)
}

const handleSubmitApproval = (contract: ContractListResponse): void => {
  emit('submit-approval', contract)
}

const handleWithdrawApproval = (contract: ContractListResponse): void => {
  emit('withdraw-approval', contract)
}

const handleDelete = (contract: ContractListResponse): void => {
  emit('delete', contract)
}

const contractRowActions = (contract: ContractListResponse): ActionConfig[] => [
  { id: 'edit', label: '编辑', icon: Pencil, visible: shouldShowAction(props.canEdit, contract), handler: () => handleEdit(contract) },
  {
    id: 'submit-approval',
    label: '提交审批',
    icon: Send,
    visible: shouldShowAction(props.canSubmitApproval, contract),
    handler: () => handleSubmitApproval(contract)
  },
  {
    id: 'withdraw',
    label: '撤回审批',
    icon: RotateCcw,
    visible: shouldShowAction(props.canWithdrawApproval, contract),
    handler: () => handleWithdrawApproval(contract)
  },
  {
    id: 'delete',
    label: '删除',
    icon: Trash2,
    destructive: true,
    separator: true,
    visible: shouldShowAction(props.canDelete, contract),
    handler: () => handleDelete(contract)
  }
]

const mapStatus = (status: ContractStatus): string => {
  const statusMap: Record<ContractStatus, string> = {
    'DRAFT': 'draft',
    'PENDING_REVIEW': 'pending_review',
    'SIGNED': 'signed',
    'EFFECTIVE': 'signed',
    'EXPIRED': 'expired',
    'TERMINATED': 'terminated',
    'REVOKED': 'revoked'
  }
  return Object.prototype.hasOwnProperty.call(statusMap, status) ? statusMap[status] : status
}

/** 已签署的合同用合同自己的颜色（和卡头图标一致），其余跟状态走 */
const contractTone = (contract: ContractListResponse): DetailTone => {
  const { tone } = getStatusPresentation('contract', mapStatus(contract.status))
  return tone === 'success' ? 'brand' : tone
}

const formatDate = (dateStr: string | null): string => {
  if (dateStr === null || dateStr === '') {
    return '-'
  }
  const date = new Date(dateStr)
  return date.toLocaleDateString('zh-CN')
}
</script>

<template>
  <DetailGroup
    title="合同"
    :count="contracts.length"
    :icon="FileText"
    tone="brand"
    :state="state"
    mobile-card
    empty-text="还没有合同"
    :action-label="showAdd ? '添加合同' : undefined"
    :action-icon="Plus"
    @action="handleAdd"
  >
    <DetailRowList
      :items="contracts"
      empty-text="还没有合同"
      unit="份合同"
      :loading="loading"
      row-interactive
      :highlighted-item-id="activeContractId"
      :row-actions="contractRowActions"
      @row-click="handleView"
    >
      <template #itemMain="{ item }">
        <DetailRecordRow
          v-if="!isMobile"
          :name="item.contract_name"
          :sub="item.contract_number"
          sub-mono
          :icon="FileText"
          :tone="contractTone(item)"
          :amount="formatCurrency(item.total_amount)"
          chevron
        >
          <template #badges>
            <StatusBadge :status="mapStatus(item.status)" type="contract" size="small" />
          </template>
          <template v-if="shouldShowAction(canEdit, item) || shouldShowAction(canDelete, item)" #actions>
            <DetailIconButton
              v-if="shouldShowAction(canEdit, item)"
              :icon="Pencil"
              :label="`编辑合同 ${item.contract_name}`"
              tip="编辑"
              @click="handleEdit(item)"
            />
            <DetailIconButton
              v-if="shouldShowAction(canDelete, item)"
              :icon="Trash2"
              :label="`删除合同 ${item.contract_name}`"
              tip="删除"
              @click="handleDelete(item)"
            />
          </template>
        </DetailRecordRow>
        <span v-else class="font-medium text-foreground truncate">
          {{ item.contract_name }}
        </span>
      </template>

      <!-- 移动端沿用分行皮肤 -->
      <template v-if="isMobile" #itemMeta="{ item }">
        <span>{{ item.contract_number }}</span>
        <span> · </span>
        <AmountText :value="item.total_amount" size="sm" />
        <span> · 签署日期: {{ formatDate(item.signing_date) }}</span>
      </template>

      <template v-if="isMobile" #itemBadges="{ item }">
        <StatusBadge
          :status="mapStatus(item.status)"
          type="contract"
          size="small"
        />
      </template>
    </DetailRowList>
  </DetailGroup>
</template>
