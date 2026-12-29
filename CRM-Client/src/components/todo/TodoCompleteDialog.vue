<script setup lang="ts">
import type { TodoCompleteTaskInput } from './todoUtils'
import { computed, ref, watch } from 'vue'
import { getActivePinia } from 'pinia'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { DateField, InputField, SelectField, TextareaField } from '@/components/crmwolf'
import {
  followUpTaskApi,
  type FollowUpTaskBusinessType,
  type TodoAssigneeCandidate,
  type TodoAssigneeCandidatesResponse,
  type TodoCompletePayload,
  type TodoCompleteResponse,
} from '@/api/followUpTask'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { useUserStore } from '@/stores/user'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { handleApiError } from '@/utils/errorHandler'
import AssigneePicker from './AssigneePicker.vue'
import {
  combineDueDateAndTime,
  defaultCollaborationDueParts,
  formatRelativeTodoDue,
  getMemberRoleForBusinessType,
  getTodoBusinessTypeLabel,
  shouldDefaultToActivityCompletion,
  TODO_BUSINESS_TYPE_OPTIONS,
  TODO_TIME_SLOT_OPTIONS,
} from './todoUtils'

interface Props {
  open: boolean
  task: TodoCompleteTaskInput | null
  customerPublicId?: string | null
  customerName?: string | null
  defaultDealJourneyPublicId?: string | null
  initialMode?: 'activity' | 'internal_note' | null
  elevated?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  customerPublicId: null,
  customerName: null,
  defaultDealJourneyPublicId: null,
  initialMode: null,
  elevated: false,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  completed: [response: TodoCompleteResponse]
}>()

const ACTIVITY_KIND_OPTIONS = [
  { value: 'PHONE_FOLLOW_UP', label: '电话跟进', mobileLabel: '电话' },
  { value: 'WECHAT_FOLLOW_UP', label: '微信', mobileLabel: '微信' },
  { value: 'ONLINE_MEETING', label: '线上会议', mobileLabel: '会议' },
  { value: 'OFFLINE_MEETING', label: '线下拜访', mobileLabel: '拜访' },
] as const

const BUSINESS_TYPE_SELECT_OPTIONS = TODO_BUSINESS_TYPE_OPTIONS.map((item) => ({
  value: item.value,
  label: item.label,
}))

const hasPinia = getActivePinia() !== undefined
const userStore = hasPinia ? useUserStore() : null
const confirmationStore = hasPinia ? useFollowUpConfirmationStore() : null
const isMobile = useMobileViewport()

const mode = ref<'activity' | 'internal_note'>('internal_note')
const activityKind = ref<string>('PHONE_FOLLOW_UP')
const sourceContent = ref('')
const completionNote = ref('')
const attachNextTodo = ref(false)
const nextTodoBusinessType = ref<FollowUpTaskBusinessType>('CUSTOMER_FOLLOW_UP')
const nextTodoTitle = ref('')
const nextTodoAssigneeId = ref('')
const nextTodoDueDate = ref<Date | null>(null)
const nextTodoDueTimeSlot = ref('18:00')
const nextCanManageMembers = ref(false)
const nextSelectedCandidate = ref<TodoAssigneeCandidate | null>(null)
const nextGrantCollaborator = ref(true)
const submitting = ref(false)
const formError = ref<string | null>(null)

const resolvedCustomerId = computed<string>(() => {
  const fromProp = props.customerPublicId?.trim() ?? ''
  if (fromProp !== '') return fromProp
  const fromTaskCustomer = props.task?.customer?.public_id?.trim() ?? ''
  if (fromTaskCustomer !== '') return fromTaskCustomer
  const fromLinked = props.task?.linked_entity?.customer_public_id?.trim() ?? ''
  if (fromLinked !== '') return fromLinked
  if (props.task?.linked_entity?.entity_type === 'CUSTOMER') {
    const linkedId = (props.task.linked_entity.public_id ?? props.task.linked_entity.entity_id ?? '').trim()
    if (linkedId !== '') return linkedId
  }
  return ''
})

const resolvedCustomerName = computed<string>(() => {
  const fromProp = props.customerName?.trim() ?? ''
  if (fromProp !== '') return fromProp
  const fromTask = (props.task?.customer?.account_name ?? props.task?.customer?.name ?? '').trim()
  if (fromTask !== '') return fromTask
  const fromLinked = props.task?.linked_entity?.customer_name?.trim() ?? ''
  if (fromLinked !== '') return fromLinked
  return props.task?.linked_entity?.display_label?.trim() ?? ''
})

const businessTypeLabel = computed<string>(() => {
  const explicit = props.task?.business_type_label?.trim() ?? ''
  if (explicit !== '') return explicit
  return getTodoBusinessTypeLabel(props.task?.business_type)
})

const subtitleText = computed<string>(() => {
  const parts: string[] = []
  if (resolvedCustomerName.value !== '') parts.push(resolvedCustomerName.value)
  parts.push(businessTypeLabel.value)
  const creatorName = props.task?.creator_info?.name?.trim() ?? ''
  if (creatorName !== '') parts.push(`${creatorName}派发`)
  return parts.join(' · ')
})

const overduePillLabel = computed<string | null>(() => {
  if (props.task?.due_at === undefined || props.task.due_at === null || props.task.due_at === '') return null
  const info = formatRelativeTodoDue(props.task.due_at, props.task.status ?? 'OPEN')
  return info.tone === 'overdue' ? info.label : null
})

const canRecordActivity = computed<boolean>(() => {
  if (resolvedCustomerId.value === '') return false
  return props.task?.can_create_activity_on_customer === true
})

const timeSlotOptions = computed(() => {
  const exists = TODO_TIME_SLOT_OPTIONS.some((opt) => opt.value === nextTodoDueTimeSlot.value)
  if (exists || !nextTodoDueTimeSlot.value) return [...TODO_TIME_SLOT_OPTIONS]
  return [{ value: nextTodoDueTimeSlot.value, label: nextTodoDueTimeSlot.value }, ...TODO_TIME_SLOT_OPTIONS]
})

const nextMemberRoleInfo = computed(() => getMemberRoleForBusinessType(nextTodoBusinessType.value))

const shouldShowNextGrantCheckbox = computed<boolean>(() => {
  if (!attachNextTodo.value) return false
  if (resolvedCustomerId.value === '') return false
  if (!nextCanManageMembers.value) return false
  if (nextSelectedCandidate.value === null) return false
  return !nextSelectedCandidate.value.can_view_entity && nextSelectedCandidate.value.can_grant_collaborator === true
})

function resolveInitialBusinessType(raw: string | null | undefined): FollowUpTaskBusinessType {
  const found = TODO_BUSINESS_TYPE_OPTIONS.find((item) => item.value === raw)
  return found ? found.value : 'CUSTOMER_FOLLOW_UP'
}

watch(
  () => [props.open, props.task?.public_id, props.initialMode] as const,
  ([isOpen]) => {
    if (!isOpen) return
    formError.value = null
    activityKind.value = 'PHONE_FOLLOW_UP'
    sourceContent.value = ''
    completionNote.value = ''
    attachNextTodo.value = false
    nextTodoBusinessType.value = resolveInitialBusinessType(props.task?.business_type)
    nextTodoTitle.value = ''
    nextTodoAssigneeId.value = userStore?.userInfo?.id !== undefined ? String(userStore.userInfo.id) : ''
    const dueParts = defaultCollaborationDueParts()
    nextTodoDueDate.value = dueParts.date
    nextTodoDueTimeSlot.value = dueParts.timeSlot
    nextCanManageMembers.value = false
    nextSelectedCandidate.value = null
    nextGrantCollaborator.value = true
    if (!canRecordActivity.value) {
      mode.value = 'internal_note'
    } else if (props.initialMode === 'activity' || props.initialMode === 'internal_note') {
      mode.value = props.initialMode
    } else if (
      props.task
      && shouldDefaultToActivityCompletion({
        ...(props.task.business_type !== null && props.task.business_type !== undefined
          ? { business_type: props.task.business_type }
          : {}),
        ...(props.task.is_external_business_type !== undefined
          ? { is_external_business_type: props.task.is_external_business_type }
          : {}),
        ...(props.task.can_create_activity_on_customer !== undefined
          ? { can_create_activity_on_customer: props.task.can_create_activity_on_customer }
          : {}),
      })
    ) {
      mode.value = 'activity'
    } else {
      mode.value = 'internal_note'
    }
  },
  { immediate: true },
)

watch(shouldShowNextGrantCheckbox, (visible) => {
  if (visible) {
    nextGrantCollaborator.value = true
  }
})

function handleModeChange(nextMode: 'activity' | 'internal_note'): void {
  if (nextMode === 'activity' && !canRecordActivity.value) return
  mode.value = nextMode
  formError.value = null
}

function handleNextCandidatesLoaded(response: TodoAssigneeCandidatesResponse): void {
  nextCanManageMembers.value = response.can_manage_customer_members === true
}

function handleNextCandidateSelected(candidate: TodoAssigneeCandidate | null): void {
  nextSelectedCandidate.value = candidate
}

const canSubmit = computed<boolean>(() => {
  if (submitting.value || props.task === null) return false
  if (mode.value === 'activity') {
    if (!canRecordActivity.value) return false
    if (sourceContent.value.trim().length === 0) return false
    if (attachNextTodo.value) {
      if (nextTodoTitle.value.trim().length === 0) return false
      if (nextTodoDueDate.value === null) return false
    }
  }
  return true
})

async function handleSubmit(): Promise<void> {
  if (!props.task || submitting.value) return
  formError.value = null

  if (mode.value === 'activity') {
    if (!canRecordActivity.value) {
      formError.value = '无该客户跟进写权限，仅可标记完成'
      return
    }
    const cleanContent = sourceContent.value.trim()
    if (cleanContent.length === 0) {
      formError.value = '请简要填写沟通事实后再提交'
      return
    }
    if (attachNextTodo.value) {
      if (nextTodoTitle.value.trim().length === 0) {
        formError.value = '请填写下一棒待办内容，或取消勾选下一棒待办'
        return
      }
      if (nextTodoDueDate.value === null) {
        formError.value = '请选择下一棒待办的截止日期'
        return
      }
    }
  }

  submitting.value = true
  try {
    let payload: TodoCompletePayload
    if (mode.value === 'activity') {
      const grantNext = shouldShowNextGrantCheckbox.value && nextGrantCollaborator.value
      const hasJourney = props.defaultDealJourneyPublicId !== null && props.defaultDealJourneyPublicId.trim() !== ''
      payload = {
        mode: 'activity',
        activity_kind: activityKind.value,
        source_content: sourceContent.value.trim(),
        deal_journey_binding_mode: hasJourney ? 'explicit' : 'auto',
        ...(hasJourney ? { deal_journey_public_id: props.defaultDealJourneyPublicId } : {}),
        ...(attachNextTodo.value && nextTodoDueDate.value !== null
          ? {
              next_todo: {
                title: nextTodoTitle.value.trim(),
                business_type: nextTodoBusinessType.value,
                assignee_id: nextTodoAssigneeId.value !== '' ? nextTodoAssigneeId.value : null,
                due_at: combineDueDateAndTime(nextTodoDueDate.value, nextTodoDueTimeSlot.value),
                grant_collaborator: grantNext,
                member_role: grantNext ? nextMemberRoleInfo.value.role : null,
              },
            }
          : {}),
      }
    } else {
      const cleanNote = completionNote.value.trim()
      payload = {
        mode: 'internal_note',
        completion_note: cleanNote.length > 0 ? cleanNote : null,
      }
    }

    const response = await followUpTaskApi.completeDualPath(props.task.public_id, payload)
    if (confirmationStore) {
      void confirmationStore.fetchUrgentSummary().catch(() => undefined)
    }
    toast.success(mode.value === 'activity' ? '已完成并沉淀跟进' : '待办已完成')
    emit('completed', response)
    emit('update:open', false)
  } catch (error: unknown) {
    handleApiError(error, mode.value === 'activity' ? '完成并记跟进失败' : '标记完成失败')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <Dialog :open="open" @update:open="emit('update:open', $event)">
    <DialogContent
      size="md"
      v-bind="elevated === true ? { elevated: true } : {}"
      class="max-h-[90vh] overflow-y-auto"
      data-testid="todo-complete-dialog"
    >
      <DialogHeader class="min-w-0 pr-8">
        <div class="flex flex-wrap items-start justify-between gap-2">
          <DialogTitle class="min-w-0 flex-1 text-left leading-snug">
            {{ isMobile ? '完成待办' : `完成待办：${task?.title ?? ''}` }}
          </DialogTitle>
          <span
            v-if="overduePillLabel && !isMobile"
            class="shrink-0 rounded-pill bg-danger/10 px-2.5 py-0.5 text-caption font-medium text-tone-danger tabular-nums"
          >
            {{ overduePillLabel }}
          </span>
          <span
            v-else-if="isMobile"
            class="shrink-0 rounded-pill bg-muted px-2.5 py-0.5 text-caption font-medium text-foreground"
          >
            {{ businessTypeLabel }}
          </span>
        </div>
        <DialogDescription class="text-left">
          {{ isMobile ? (task?.title ?? '') : subtitleText }}
        </DialogDescription>
      </DialogHeader>

      <div class="flex min-w-0 flex-col gap-space-4 py-1">
        <!-- 双路径分段切换 -->
        <div class="flex flex-col gap-1.5">
          <div
            class="grid grid-cols-2 gap-1 rounded-xl bg-[var(--surface-segmented)] p-1"
            role="tablist"
            aria-label="待办完成方式"
            data-testid="todo-complete-mode-toggle"
          >
            <Tooltip v-if="!canRecordActivity">
              <TooltipTrigger as-child>
                <span class="block">
                  <button
                    type="button"
                    role="tab"
                    disabled
                    :aria-selected="mode === 'activity'"
                    class="flex min-h-[38px] w-full cursor-not-allowed items-center justify-center rounded-lg px-2.5 text-center text-caption font-medium text-muted-foreground/60 max-md:min-h-[44px]"
                    data-testid="todo-complete-mode-activity"
                  >
                    {{ isMobile ? '完成并记跟进' : '完成并记跟进（刷新触达）' }}
                  </button>
                </span>
              </TooltipTrigger>
              <TooltipContent side="top">
                无该客户跟进写权限，仅可标记完成
              </TooltipContent>
            </Tooltip>
            <button
              v-else
              type="button"
              role="tab"
              :aria-selected="mode === 'activity'"
              class="flex min-h-[38px] w-full items-center justify-center rounded-lg px-2.5 text-center text-caption font-medium transition-colors max-md:min-h-[44px]"
              :class="
                mode === 'activity'
                  ? 'bg-card text-foreground shadow-1'
                  : 'text-muted-foreground hover:text-foreground'
              "
              data-testid="todo-complete-mode-activity"
              @click="handleModeChange('activity')"
            >
              {{ isMobile ? '完成并记跟进' : '完成并记跟进（刷新触达）' }}
            </button>

            <button
              type="button"
              role="tab"
              :aria-selected="mode === 'internal_note'"
              class="flex min-h-[38px] w-full items-center justify-center rounded-lg px-2.5 text-center text-caption font-medium transition-colors max-md:min-h-[44px]"
              :class="
                mode === 'internal_note'
                  ? 'bg-card text-foreground shadow-1'
                  : 'text-muted-foreground hover:text-foreground'
              "
              data-testid="todo-complete-mode-internal"
              @click="handleModeChange('internal_note')"
            >
              {{ isMobile ? '仅标记完成' : '仅标记完成（内部轨迹 · 不刷触达）' }}
            </button>
          </div>
          <p
            v-if="!canRecordActivity"
            class="m-0 text-caption text-muted-foreground"
            data-testid="todo-complete-no-activity-hint"
          >
            无该客户跟进写权限，仅可标记完成
          </p>
        </div>

        <!-- 路径 A：完成并记跟进 -->
        <template v-if="mode === 'activity'">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex flex-wrap items-center gap-1.5" role="radiogroup" aria-label="跟进方式">
              <button
                v-for="opt in ACTIVITY_KIND_OPTIONS"
                :key="opt.value"
                type="button"
                role="radio"
                :aria-checked="activityKind === opt.value"
                class="inline-flex min-h-[32px] items-center rounded-pill px-3 text-caption font-medium transition-colors max-md:min-h-[40px] max-md:px-3.5"
                :class="
                  activityKind === opt.value
                    ? 'bg-foreground text-background'
                    : 'bg-muted text-foreground hover:bg-muted/80'
                "
                @click="activityKind = opt.value"
              >
                {{ isMobile ? opt.mobileLabel : opt.label }}
              </button>
            </div>
            <span v-if="!isMobile" class="text-caption text-muted-foreground">
              无 60 分门槛
            </span>
          </div>

          <TextareaField
            v-model="sourceContent"
            placeholder="直接说清沟通事实即可保存，无 60 分门槛"
            :rows="isMobile ? 4 : 3"
            control-class="min-h-24 max-md:min-h-28 max-md:text-body-strong"
            data-testid="todo-complete-activity-content"
          />

          <!-- 可选：顺手定下一棒待办 -->
          <div class="flex flex-col gap-3 rounded-xl border border-border bg-muted/40 p-3">
            <div class="flex items-center justify-between gap-2">
              <label
                for="todo-complete-attach-next"
                class="flex min-h-control-xs cursor-pointer items-center gap-2 text-caption font-medium text-foreground max-md:min-h-touch-target"
              >
                <Checkbox
                  id="todo-complete-attach-next"
                  :checked="attachNextTodo"
                  @update:checked="attachNextTodo = $event"
                />
                <span>
                  {{ isMobile ? '顺手定下一棒待办（可选改派同事）' : '顺手定下一棒待办（选填 · 支持改派给销售/交付同事）' }}
                </span>
              </label>
              <span v-if="!isMobile" class="shrink-0 text-caption text-muted-foreground">
                不填不扣分
              </span>
            </div>

            <div v-if="attachNextTodo" class="flex flex-col gap-3">
              <div class="grid grid-cols-1 gap-2 sm:grid-cols-12">
                <div class="sm:col-span-4">
                  <SelectField
                    :model-value="nextTodoBusinessType"
                    :options="BUSINESS_TYPE_SELECT_OPTIONS"
                    aria-label="下一棒业务类型"
                    @update:model-value="nextTodoBusinessType = $event as FollowUpTaskBusinessType"
                  />
                </div>
                <div class="sm:col-span-8">
                  <InputField
                    v-model="nextTodoTitle"
                    placeholder="例如：下周二进场部署并高可用验收"
                    control-class="max-md:text-body-strong"
                    data-testid="todo-complete-next-title"
                  />
                </div>
              </div>

              <div class="grid grid-cols-1 gap-2 sm:grid-cols-12">
                <div class="sm:col-span-5">
                  <AssigneePicker
                    v-model="nextTodoAssigneeId"
                    entity-type="CUSTOMER"
                    :entity-id="resolvedCustomerId || null"
                    :business-type="nextTodoBusinessType"
                    placeholder="指派同事"
                    prefix-label="执行人："
                    @loaded="handleNextCandidatesLoaded"
                    @select-candidate="handleNextCandidateSelected"
                  />
                </div>
                <div class="sm:col-span-4">
                  <DateField
                    v-model="nextTodoDueDate"
                    placeholder="截止日期"
                  />
                </div>
                <div class="sm:col-span-3">
                  <SelectField
                    v-model="nextTodoDueTimeSlot"
                    :options="timeSlotOptions"
                    aria-label="截止时刻"
                  />
                </div>
              </div>

              <div
                v-if="shouldShowNextGrantCheckbox && nextSelectedCandidate"
                class="flex items-start gap-2.5 rounded-lg border border-brand/25 bg-brand/5 px-3 py-2"
                data-testid="todo-complete-next-grant-box"
              >
                <Checkbox
                  id="todo-complete-next-grant"
                  :checked="nextGrantCollaborator"
                  class="mt-0.5"
                  @update:checked="nextGrantCollaborator = $event"
                />
                <label for="todo-complete-next-grant" class="flex cursor-pointer flex-col gap-0.5 text-caption">
                  <span class="font-medium text-foreground">
                    同时加 {{ nextSelectedCandidate.name }}（{{ nextMemberRoleInfo.label }}）为客户协作成员
                  </span>
                  <span class="text-muted-foreground">
                    自动预选角色「{{ nextMemberRoleInfo.label }}」・「可跟进」权限；不勾选则走脱敏摘要（不露金额）
                  </span>
                </label>
              </div>
            </div>
          </div>
        </template>

        <!-- 路径 B：仅标记完成 -->
        <template v-else>
          <TextareaField
            v-model="completionNote"
            label="完成备注（可选）"
            placeholder="选填一句完成备注，将作为内部轨迹沉淀到客户动态（不刷新最近触达时间）"
            :rows="3"
            control-class="min-h-24 max-md:text-body-strong"
            data-testid="todo-complete-note-input"
          />
        </template>

        <p v-if="formError" class="m-0 text-xs text-tone-danger" role="alert">
          {{ formError }}
        </p>
      </div>

      <DialogFooter class="flex min-w-0 flex-col-reverse gap-2 sm:flex-row sm:items-center sm:justify-between">
        <span
          v-if="!isMobile && mode === 'activity'"
          class="min-w-0 text-caption text-muted-foreground"
        >
          切到「仅标记完成」→ 1 秒跳过或选填一句结果备注，仅留轻量单行轨迹
        </span>
        <span v-else-if="!isMobile" class="min-w-0 text-caption text-muted-foreground">
          仅写入轻量内部完成轨迹，不刷新客户最近触达时间
        </span>

        <div class="flex w-full shrink-0 items-center justify-end gap-2 sm:w-auto">
          <Button
            v-if="!isMobile"
            type="button"
            variant="outline"
            :disabled="submitting"
            @click="emit('update:open', false)"
          >
            取消
          </Button>
          <Button
            type="button"
            :disabled="!canSubmit"
            class="max-md:min-h-[48px] max-md:w-full max-md:rounded-xl max-md:text-sm"
            data-testid="todo-complete-submit-btn"
            @click="handleSubmit"
          >
            {{
              submitting
                ? '提交中…'
                : mode === 'activity'
                  ? (isMobile ? '完成并沉淀正式跟进' : '完成并沉淀跟进')
                  : '确认完成'
            }}
          </Button>
        </div>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
