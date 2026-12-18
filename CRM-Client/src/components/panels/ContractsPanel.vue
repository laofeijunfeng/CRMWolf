<script setup lang="ts">
/**
 * ContractsPanel.vue - 合同面板组件
 *
 * 纸面抽屉骨架：DetailGroup（标题 · 计数 + 新建入口）+ DetailRowList + EntityRow；
 * 移动端（< 768px）沿用分行皮肤与「···」行菜单。
 * 技术栈：shadcn-vue + base.css 设计令牌
 * 无障碍：所有图标按钮均有 aria-label
 *
 * Task 6: 改为 emit 'view' 事件，由父组件决定打开 Sheet 或导航
 */
import { Pencil, Send, RotateCcw, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import AmountText from '@/components/crmwolf/AmountText.vue'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { DetailGroup, DetailRowList, EntityRow } from '@/components/ui/detail-sheet'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import type { ContractListResponse, ContractStatus } from '@/api/contract'

type ContractActionPredicate = (contract: ContractListResponse) => boolean

interface Props {
  customerId: string
  contracts: ContractListResponse[]
  loading?: boolean
  showAdd?: boolean
  canEdit?: ContractActionPredicate | null
  canSubmitApproval?: ContractActionPredicate | null
  canWithdrawApproval?: ContractActionPredicate | null
  canDelete?: ContractActionPredicate | null
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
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

const hasActions = (contract: ContractListResponse): boolean =>
  shouldShowAction(props.canEdit, contract)
  || shouldShowAction(props.canSubmitApproval, contract)
  || shouldShowAction(props.canWithdrawApproval, contract)
  || shouldShowAction(props.canDelete, contract)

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
    mobile-card
    :action-label="showAdd ? '新建合同' : undefined"
    @action="handleAdd"
  >
    <DetailRowList
      :items="contracts"
      empty-text="暂无合同"
      :loading="loading === true"
      row-interactive
      plain-rows
      :row-actions="contractRowActions"
      @row-click="handleView"
    >
      <template #itemMain="{ item }">
        <EntityRow v-if="!isMobile" :name="item.contract_name">
          <!-- 名称 + 编号 · 金额 · 签署日期 -->
          <template #name>
            <div class="flex min-w-0 flex-col">
              <span class="truncate text-body font-medium text-foreground">{{ item.contract_name }}</span>
              <span class="block min-w-0 truncate text-caption text-muted-foreground">
                <span>{{ item.contract_number }}</span>
                <span> · </span>
                <AmountText :value="item.total_amount" size="sm" />
                <span> · 签署日期: {{ formatDate(item.signing_date) }}</span>
              </span>
            </div>
          </template>
          <template #badges>
            <StatusBadge
              :status="mapStatus(item.status)"
              type="contract"
              size="small"
            />
          </template>
          <template v-if="hasActions(item)" #actions>
            <Tooltip v-if="shouldShowAction(canEdit, item)">
              <TooltipTrigger as-child>
                <Button
                  variant="ghost"
                  size="icon"
                  class="h-7 w-7"
                  :aria-label="`编辑合同 ${item.contract_name}`"
                  @click="handleEdit(item)"
                >
                  <Pencil class="w-4 h-4" aria-hidden="true" />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="top" align="center">编辑</TooltipContent>
            </Tooltip>

            <Tooltip v-if="shouldShowAction(canSubmitApproval, item)">
              <TooltipTrigger as-child>
                <Button
                  variant="ghost"
                  size="icon"
                  class="h-7 w-7"
                  :aria-label="`提交合同 ${item.contract_name} 审批`"
                  @click="handleSubmitApproval(item)"
                >
                  <Send class="w-4 h-4" aria-hidden="true" />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="top" align="center">提交审批</TooltipContent>
            </Tooltip>

            <Tooltip v-if="shouldShowAction(canWithdrawApproval, item)">
              <TooltipTrigger as-child>
                <Button
                  variant="ghost"
                  size="icon"
                  class="h-7 w-7"
                  :aria-label="`撤回合同 ${item.contract_name} 审批`"
                  @click="handleWithdrawApproval(item)"
                >
                  <RotateCcw class="w-4 h-4" aria-hidden="true" />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="top" align="center">撤回审批</TooltipContent>
            </Tooltip>

            <Tooltip v-if="shouldShowAction(canDelete, item)">
              <TooltipTrigger as-child>
                <Button
                  variant="ghost"
                  size="icon"
                  class="h-7 w-7"
                  :aria-label="`删除合同 ${item.contract_name}`"
                  @click="handleDelete(item)"
                >
                  <Trash2 class="w-4 h-4" aria-hidden="true" />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="top" align="center">删除</TooltipContent>
            </Tooltip>
          </template>
        </EntityRow>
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
