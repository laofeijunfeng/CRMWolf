<script setup lang="ts">
/**
 * CustomerBatchTransferDialog - 批量移交客户弹窗（CRM-318，对齐图 4 右上与右下）
 * 统一选择 1 位新负责人、3 档商机与合同处理方式、选填移交备注；
 * 携带 CommandExecution 幂等键执行，完成后在弹窗内直接呈现逐条回执卡。
 */
import { computed, reactive, ref, watch } from 'vue'
import { AlertTriangle, Loader2 } from 'lucide-vue-next'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { SelectField, TextareaField } from '@/components/crmwolf'
import BatchActionResultView from './BatchActionResultView.vue'
import customerApi, { type CustomerResponse, type CustomerTransferScope } from '@/api/customer'
import { teamApi, type TeamMemberResponse } from '@/api/team'
import { useTeamStore } from '@/stores/team'
import { useBatchCommand } from '@/composables/useBatchCommand'
import type { BatchActionSummaryResponse } from '@/schemas/batchAction'

interface Props {
  open: boolean
  customers: readonly CustomerResponse[]
}

const props = defineProps<Props>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  completed: [summary: BatchActionSummaryResponse]
}>()

const teamStore = useTeamStore()
const batchCommand = useBatchCommand()

const members = ref<TeamMemberResponse[]>([])
const loadingMembers = ref(false)
const membersError = ref('')

const form = reactive<{
  owner_id: string
  transfer_scope: CustomerTransferScope
  remark: string
}>({
  owner_id: '',
  transfer_scope: 'customer_and_opportunities',
  remark: '',
})

const scopeOptions: readonly {
  value: CustomerTransferScope
  label: string
  description: string
}[] = [
  {
    value: 'customer_only',
    label: '仅移交客户',
    description: '名下商机与合同负责人保持不变',
  },
  {
    value: 'customer_and_opportunities',
    label: '同步移交跟进中商机与可转合同',
    description: '未锁定合同自动跟随，审批中/已签锁定合同跳过',
  },
  {
    value: 'customer_opportunities_and_contracts',
    label: '同步移交全部商机与可转合同',
    description: '含历史商机及所有允许变更负责人的关联合同',
  },
]

const memberOptions = computed(() =>
  members.value.map((member) => ({
    value: String(member.id),
    label: member.name || member.email || String(member.id),
  })),
)

const selectedOwnerName = computed(() => {
  const found = members.value.find((m) => String(m.id) === form.owner_id)
  const name = found?.name
  if (name !== undefined && name !== '') return name
  const email = found?.email
  return email !== undefined && email !== '' ? email : ''
})

const canSubmit = computed(() =>
  !batchCommand.submitting.value
  && !loadingMembers.value
  && props.customers.length > 0
  && form.owner_id !== '',
)

async function loadTeamMembers(): Promise<void> {
  if (members.value.length > 0) return
  loadingMembers.value = true
  membersError.value = ''
  try {
    if (!teamStore.currentTeam) {
      await teamStore.fetchUserTeams()
    }
    const teamId = teamStore.currentTeam?.id
    if (teamId === undefined || teamId <= 0) {
      membersError.value = '未获取到当前团队信息'
      return
    }
    members.value = await teamApi.getTeamMembers(teamId)
  } catch {
    membersError.value = '加载团队成员失败，请重试'
  } finally {
    loadingMembers.value = false
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      batchCommand.reset()
      form.owner_id = ''
      form.transfer_scope = 'customer_and_opportunities'
      form.remark = ''
      void loadTeamMembers()
    }
  },
)

function handleOpenChange(nextOpen: boolean): void {
  if (!nextOpen && batchCommand.submitting.value) return
  emit('update:open', nextOpen)
}

async function handleSubmit(): Promise<void> {
  if (!canSubmit.value) return
  const summary = await batchCommand.execute((options) =>
    customerApi.batchAssignCustomers(
      {
        items: props.customers.map((customer) => ({
          id: customer.id,
          expected_version: customer.version,
        })),
        owner_id: form.owner_id,
        transfer_scope: form.transfer_scope,
        reason: form.remark.trim() || null,
      },
      options,
    ),
  )
  if (summary) {
    emit('completed', summary)
  }
}
</script>

<template>
  <Dialog :open="open" @update:open="handleOpenChange">
    <DialogContent size="md" data-testid="customer-batch-transfer-dialog">
      <DialogHeader>
        <div class="flex items-center justify-between gap-space-3 pr-space-6">
          <DialogTitle>批量移交 {{ batchCommand.receipt.value?.total_count ?? customers.length }} 家客户</DialogTitle>
          <span class="inline-flex h-control-xs items-center whitespace-nowrap rounded-pill bg-muted px-space-2 text-caption font-medium text-muted-foreground">
            单次上限 50 条
          </span>
        </div>
      </DialogHeader>

      <div v-if="batchCommand.receipt.value" class="flex flex-col gap-space-4 py-space-2">
        <BatchActionResultView
          :summary="batchCommand.receipt.value"
          unit="家"
          :success-summary-text="selectedOwnerName ? `已全部移交至${selectedOwnerName}` : '已全部移交'"
        />
      </div>

      <div v-else class="flex flex-col gap-space-4 py-space-2">
        <div class="flex flex-col gap-space-1">
          <SelectField
            id="batch-transfer-owner"
            v-model="form.owner_id"
            label="新负责人"
            required
            placeholder="请选择新负责人"
            :options="memberOptions"
            :disabled="loadingMembers || batchCommand.submitting.value"
            :error="membersError"
            data-testid="batch-transfer-owner-select"
          />
          <button
            v-if="membersError"
            type="button"
            class="self-start border-0 bg-transparent p-0 text-caption text-brand hover:underline"
            @click="loadTeamMembers"
          >
            重新加载成员
          </button>
        </div>

        <fieldset class="m-0 border-0 p-0" :disabled="batchCommand.submitting.value">
          <legend class="mb-space-2 text-control-sm font-semibold text-foreground">关联商机与合同处理</legend>
          <div class="flex flex-col gap-space-2">
            <label
              v-for="option in scopeOptions"
              :key="option.value"
              class="flex cursor-pointer items-start gap-space-3 rounded-md border p-space-3 transition-colors"
              :class="
                form.transfer_scope === option.value
                  ? 'border-brand bg-brand/5'
                  : 'border-border bg-card hover:border-brand/40'
              "
              :data-testid="`batch-transfer-scope-${option.value}`"
            >
              <input
                v-model="form.transfer_scope"
                type="radio"
                name="batch-transfer-scope"
                :value="option.value"
                class="mt-0.5 shrink-0 accent-brand"
              >
              <span class="flex flex-col gap-0.5">
                <span class="text-body font-semibold text-foreground">{{ option.label }}</span>
                <span class="text-caption text-muted-foreground">{{ option.description }}</span>
              </span>
            </label>
          </div>
        </fieldset>

        <TextareaField
          id="batch-transfer-remark"
          v-model="form.remark"
          label="移交备注（选填）"
          placeholder="例如：离职客户交接"
          :maxlength="500"
          :rows="2"
          :disabled="batchCommand.submitting.value"
          data-testid="batch-transfer-remark-input"
        />

        <div class="flex items-start gap-space-2 rounded-md border border-warning/25 bg-warning/10 p-space-3 text-caption leading-5 text-tone-warning" role="note">
          <AlertTriangle class="mt-0.5 size-icon-sm shrink-0" aria-hidden="true" />
          <span>按条安全执行并防重复提交：无权限或含锁定合同绝不静默跳过，完成后展示明细。</span>
        </div>

        <div
          v-if="batchCommand.submitError.value"
          class="rounded-md border border-danger/25 bg-danger/10 px-space-3 py-space-2 text-control-sm text-tone-danger"
          role="alert"
        >
          {{ batchCommand.submitError.value }}
        </div>
      </div>

      <DialogFooter>
        <template v-if="batchCommand.receipt.value">
          <Button
            type="button"
            data-testid="batch-transfer-done-btn"
            @click="handleOpenChange(false)"
          >
            完成
          </Button>
        </template>
        <template v-else>
          <Button
            type="button"
            variant="outline"
            :disabled="batchCommand.submitting.value"
            @click="handleOpenChange(false)"
          >
            取消
          </Button>
          <Button
            type="button"
            :disabled="!canSubmit"
            data-testid="batch-transfer-confirm-btn"
            @click="handleSubmit"
          >
            <Loader2 v-if="batchCommand.submitting.value" class="size-icon-sm animate-spin" aria-hidden="true" />
            确认移交 {{ customers.length }} 家客户
          </Button>
        </template>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
