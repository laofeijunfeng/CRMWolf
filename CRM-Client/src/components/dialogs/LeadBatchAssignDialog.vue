<script setup lang="ts">
/**
 * LeadBatchAssignDialog - 线索批量分配弹窗（CRM-318）
 * 统一选择 1 位新负责人，携带 CommandExecution 防重提交并展示逐条回执。
 */
import { computed, ref, watch } from 'vue'
import { AlertTriangle, Loader2 } from 'lucide-vue-next'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { SelectField } from '@/components/crmwolf'
import BatchActionResultView from './BatchActionResultView.vue'
import { leadApi, type Lead } from '@/api/lead'
import { teamApi, type TeamMemberResponse } from '@/api/team'
import { useTeamStore } from '@/stores/team'
import { useBatchCommand } from '@/composables/useBatchCommand'
import type { BatchActionSummaryResponse } from '@/schemas/batchAction'

interface Props {
  open: boolean
  leads: readonly Lead[]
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
const selectedOwnerId = ref('')

const memberOptions = computed(() =>
  members.value.map((member) => ({
    value: String(member.id),
    label: member.name || member.email || String(member.id),
  })),
)

const selectedOwnerName = computed(() => {
  const found = members.value.find((m) => String(m.id) === selectedOwnerId.value)
  const name = found?.name
  if (name !== undefined && name !== '') return name
  const email = found?.email
  return email !== undefined && email !== '' ? email : ''
})

const canSubmit = computed(() =>
  !batchCommand.submitting.value
  && !loadingMembers.value
  && props.leads.length > 0
  && selectedOwnerId.value !== '',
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
      selectedOwnerId.value = ''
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
    leadApi.batchAssignLeads(
      {
        items: props.leads.map((lead) => ({
          id: lead.id,
          expected_version: lead.version,
        })),
        owner_id: selectedOwnerId.value,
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
    <DialogContent size="sm" data-testid="lead-batch-assign-dialog">
      <DialogHeader>
        <div class="flex items-center justify-between gap-space-3 pr-space-6">
          <DialogTitle>批量分配 {{ batchCommand.receipt.value?.total_count ?? leads.length }} 条线索</DialogTitle>
          <span class="inline-flex h-control-xs items-center whitespace-nowrap rounded-pill bg-muted px-space-2 text-caption font-medium text-muted-foreground">
            单次上限 50 条
          </span>
        </div>
      </DialogHeader>

      <div v-if="batchCommand.receipt.value" class="flex flex-col gap-space-4 py-space-2">
        <BatchActionResultView
          :summary="batchCommand.receipt.value"
          unit="条"
          :success-summary-text="selectedOwnerName ? `已分配给${selectedOwnerName}` : '已完成分配'"
        />
      </div>

      <div v-else class="flex flex-col gap-space-4 py-space-2">
        <div class="flex flex-col gap-space-1">
          <SelectField
            id="lead-batch-assign-owner"
            v-model="selectedOwnerId"
            label="新负责人"
            required
            placeholder="请选择新负责人"
            :options="memberOptions"
            :disabled="loadingMembers || batchCommand.submitting.value"
            :error="membersError"
            data-testid="lead-batch-assign-owner-select"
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

        <div class="flex items-start gap-space-2 rounded-md border border-warning/25 bg-warning/10 p-space-3 text-caption leading-5 text-tone-warning" role="note">
          <AlertTriangle class="mt-0.5 size-icon-sm shrink-0" aria-hidden="true" />
          <span>按条安全执行并防重复提交：已转化/无效线索或版本冲突记录将逐条说明，绝不静默跳过。</span>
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
            data-testid="lead-batch-assign-done-btn"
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
            data-testid="lead-batch-assign-confirm-btn"
            @click="handleSubmit"
          >
            <Loader2 v-if="batchCommand.submitting.value" class="size-icon-sm animate-spin" aria-hidden="true" />
            确认分配 {{ leads.length }} 条线索
          </Button>
        </template>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
