<script setup lang="ts">
/**
 * 桌面端三合一快捷输入框（「客户动态」与「业务旅程动态」双锚点共用）：
 * 顶行左侧原地切换「记跟进 / 内部讨论 / 建待办」，右侧展示对应业务红线提示。
 *
 * - 记跟进：复用 FollowUpFormSchema，走客户活动正式链路（60 分质量门槛、只增不改）。
 * - 内部讨论：复用 DiscussionComposer（三级 @同事 + 一步加协作成员），不计入评分与触达时间。
 * - 建待办：复用 AssigneePicker（无权脱敏提示）+ DatePicker，同步待办中心 + 飞书。
 * - 权限门控：无 customer:follow_up:* 权限时自动隐藏「记跟进」并默认激活「内部讨论」。
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { getActivePinia } from 'pinia'
import { CalendarClock, ChevronDown, Lock } from 'lucide-vue-next'
import { Field, useField, useForm } from 'vee-validate'
import { toTypedSchema } from '@vee-validate/zod'
import { toast } from 'vue-sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { DatePicker } from '@/components/ui/date-picker'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { DateField, FormCollapsibleSection, TextareaField } from '@/components/crmwolf'
import FollowUpPrinciplesHint from '@/components/dialogs/FollowUpPrinciplesHint.vue'
import {
  FOLLOW_UP_FORM_EMPTY_VALUES,
  FOLLOW_UP_METHOD_OPTIONS,
  FollowUpFormSchema,
  toFollowUpActivityPayload,
} from '@/components/dialogs/followUpForm'
import customerActivityApi from '@/api/customerActivity'
import {
  followUpTaskApi,
  type FollowUpTaskLinkedEntityType,
} from '@/api/followUpTask'
import {
  internalDiscussionApi,
  type AttachableTargetItem,
  type DiscussionEntityType,
} from '@/api/internalDiscussion'
import DiscussionComposer from '@/components/discussions/DiscussionComposer.vue'
import type { DiscussionComposerExpose, DiscussionComposerSubmitPayload } from '@/components/discussions/discussionFormat'
import AssigneePicker from '@/components/todo/AssigneePicker.vue'
import {
  combineDueDateAndTime,
  defaultCollaborationDueParts,
  formatShortDueDateLabel,
  TODO_TIME_SLOT_OPTIONS,
} from '@/components/todo/todoUtils'
import type { DealJourney } from '@/schemas/dealJourney'
import { useUserStore } from '@/stores/user'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { confirmDiscardChanges } from '@/utils/confirmDialog'
import { handleApiError } from '@/utils/errorHandler'
import { formatLocalDate } from '@/utils/format'
import { logger } from '@/utils/logger'

export type QuickInputMode = 'activity' | 'discussion' | 'todo'

const props = withDefaults(defineProps<{
  customerId: string
  customerName?: string
  journeys?: Pick<DealJourney, 'public_id' | 'name'>[]
  /** 旅程动态模式下锁定归属至本业务旅程 */
  lockedJourneyId?: string | null
  lockedJourneyName?: string
  /** 是否有权创建客户跟进 (customer:follow_up:*) */
  canCreateActivity?: boolean
}>(), {
  customerName: '',
  journeys: () => [],
  lockedJourneyId: null,
  lockedJourneyName: '',
  canCreateActivity: true,
})

const emit = defineEmits<{
  success: []
  'discussion-created': []
  'todo-created': []
  'collaborators-granted': [userIds: number[]]
  'dirty-change': [dirty: boolean]
}>()

const hasPinia = getActivePinia() !== undefined
const userStore = hasPinia ? useUserStore() : null
const confirmationStore = hasPinia ? useFollowUpConfirmationStore() : null

const isJourneyLocked = computed(
  () => props.lockedJourneyId !== null && props.lockedJourneyId !== undefined && props.lockedJourneyId !== '',
)

const activeMode = ref<QuickInputMode>(props.canCreateActivity ? 'activity' : 'discussion')

watch(
  () => props.canCreateActivity,
  (allowed) => {
    if (!allowed && activeMode.value === 'activity') {
      activeMode.value = 'discussion'
    }
  },
)

const modeOptions = computed<{ value: QuickInputMode; label: string }[]>(() => [
  ...(props.canCreateActivity ? [{ value: 'activity' as const, label: '记跟进' }] : []),
  { value: 'discussion', label: '内部讨论' },
  { value: 'todo', label: '建待办' },
])

// ==================== 1. 记跟进状态 ====================
/** Select sentinel for 「自动关联」; journey public ids are `djy_…`, so it cannot collide. */
const AUTO_JOURNEY = 'auto'
const CONTENT_ID = 'timeline-quick-input-content'
const PRIMARY_METHODS = ['PHONE_FOLLOW_UP', 'WECHAT_FOLLOW_UP', 'ONLINE_MEETING', 'VISIT_FOLLOW_UP']
const primaryMethodOptions = FOLLOW_UP_METHOD_OPTIONS
  .filter((option) => PRIMARY_METHODS.includes(option.value))
  .sort((a, b) => PRIMARY_METHODS.indexOf(a.value) - PRIMARY_METHODS.indexOf(b.value))
const moreMethodOptions = FOLLOW_UP_METHOD_OPTIONS.filter((option) => !PRIMARY_METHODS.includes(option.value))

const { handleSubmit, resetForm, meta, values } = useForm({
  validationSchema: toTypedSchema(FollowUpFormSchema),
  initialValues: { ...FOLLOW_UP_FORM_EMPTY_VALUES },
  keepValuesOnUnmount: true,
})
const { value: methodValue, errorMessage: methodError } = useField<string>('method')

const nextStepOpen = ref(false)
const journeyId = ref(AUTO_JOURNEY)
const submittingActivity = ref(false)

const selectedMoreMethod = computed(() => moreMethodOptions.find((option) => option.value === methodValue.value))
const nextStepFilledCount = computed(() =>
  [values.next_follow_time, values.next_action].filter((value) => (value ?? '').trim() !== '').length,
)

const isActivityDirty = computed(() => meta.value.dirty || (!isJourneyLocked.value && journeyId.value !== AUTO_JOURNEY))

const resetActivityForm = (): void => {
  resetForm({ values: { ...FOLLOW_UP_FORM_EMPTY_VALUES } })
  journeyId.value = AUTO_JOURNEY
  nextStepOpen.value = false
}

const onActivitySubmit = handleSubmit(
  async (formValues) => {
    submittingActivity.value = true
    try {
      const resolvedJourneyId = isJourneyLocked.value
        ? props.lockedJourneyId ?? null
        : journeyId.value === AUTO_JOURNEY
          ? null
          : journeyId.value
      await customerActivityApi.createActivity(props.customerId, {
        ...toFollowUpActivityPayload(formValues),
        deal_journey_public_id: resolvedJourneyId,
      })
      toast.success('客户活动添加成功')
      resetActivityForm()
      emit('success')
    } catch {
      toast.error('添加客户活动失败')
    } finally {
      submittingActivity.value = false
    }
  },
  ({ errors }) => {
    if (errors.next_action !== undefined || errors.next_follow_time !== undefined) nextStepOpen.value = true
  },
)

const submitActivityShortcut = (): void => {
  if (!submittingActivity.value) void onActivitySubmit()
}

// ==================== 2. 内部讨论状态 ====================
const discussionComposerRef = ref<DiscussionComposerExpose | null>(null)
const submittingDiscussion = ref(false)
const discussionDirty = ref(false)

const discussionEntityType = computed<DiscussionEntityType>(() =>
  isJourneyLocked.value ? 'DEAL_JOURNEY' : 'CUSTOMER',
)
const discussionEntityId = computed(() =>
  isJourneyLocked.value ? props.lockedJourneyId ?? '' : props.customerId,
)

const discussionAttachableTargets = computed<AttachableTargetItem[]>(() => {
  if (isJourneyLocked.value || props.journeys.length === 0) return []
  return [
    {
      entity_type: 'CUSTOMER',
      entity_id: props.customerId,
      label: `本客户${props.customerName ? `（${props.customerName}）` : ''}`,
      short_label: '本客户',
    },
    ...props.journeys.map((journey) => ({
      entity_type: 'DEAL_JOURNEY' as const,
      entity_id: journey.public_id,
      label: `${journey.name}（旅程）`,
      short_label: journey.name,
    })),
  ]
})

async function handleDiscussionSubmit(payload: DiscussionComposerSubmitPayload): Promise<void> {
  if (submittingDiscussion.value) return
  submittingDiscussion.value = true
  try {
    const resp = await internalDiscussionApi.create({
      entity_type: payload.entityType,
      entity_id: payload.entityId,
      content: payload.content,
      mentioned_user_ids: payload.mentionedUserIds,
      grant_collaborator_user_ids: payload.grantCollaboratorUserIds,
    })
    discussionComposerRef.value?.reset()
    discussionDirty.value = false
    if (resp.granted_collaborator_user_ids.length > 0) {
      emit('collaborators-granted', resp.granted_collaborator_user_ids)
      toast.success('讨论已发送，并已同步添加为客户协作成员（仅查看）')
    } else {
      toast.success('内部讨论已发送')
    }
    emit('discussion-created')
  } catch (err: unknown) {
    logger.warn('[CustomerTimelineQuickInput]', '发送内部讨论失败', { error: err })
    toast.error('发送失败，请重试')
  } finally {
    submittingDiscussion.value = false
  }
}

// ==================== 3. 建待办状态 ====================
const CUSTOMER_TODO_TARGET = 'customer'
const todoInputRef = ref<HTMLInputElement | null>(null)
const todoTitle = ref('')
const todoTargetValue = ref(CUSTOMER_TODO_TARGET)
const todoAssigneeId = ref(userStore?.userInfo?.id !== undefined ? String(userStore.userInfo.id) : '')
const initialDue = defaultCollaborationDueParts()
const todoDueDate = ref<Date | null>(initialDue.date)
const todoDueTimeSlot = ref(initialDue.timeSlot)
const todoDatePopoverOpen = ref(false)
const submittingTodo = ref(false)

const todoDueSummary = computed(() => formatShortDueDateLabel(todoDueDate.value, todoDueTimeSlot.value))

const todoTarget = computed<{ entityType: FollowUpTaskLinkedEntityType; entityId: string }>(() => {
  if (isJourneyLocked.value && props.lockedJourneyId !== null && props.lockedJourneyId !== '') {
    return { entityType: 'DEAL_JOURNEY', entityId: props.lockedJourneyId }
  }
  if (todoTargetValue.value !== CUSTOMER_TODO_TARGET && todoTargetValue.value !== '') {
    return { entityType: 'DEAL_JOURNEY', entityId: todoTargetValue.value }
  }
  return { entityType: 'CUSTOMER', entityId: props.customerId }
})

const isTodoDirty = computed(() => todoTitle.value.trim().length > 0)

function resetTodoForm(): void {
  todoTitle.value = ''
  todoTargetValue.value = CUSTOMER_TODO_TARGET
  todoAssigneeId.value = userStore?.userInfo?.id !== undefined ? String(userStore.userInfo.id) : ''
  const dueParts = defaultCollaborationDueParts()
  todoDueDate.value = dueParts.date
  todoDueTimeSlot.value = dueParts.timeSlot
  todoDatePopoverOpen.value = false
}

async function handleTodoSubmit(): Promise<void> {
  const cleanTitle = todoTitle.value.trim()
  if (!cleanTitle) {
    toast.warning('请填写待办内容')
    return
  }
  if (!todoDueDate.value) {
    toast.warning('请选择截止时间')
    return
  }
  const assignee = todoAssigneeId.value || (userStore?.userInfo?.id !== undefined ? String(userStore.userInfo.id) : '')
  if (!assignee) {
    toast.warning('请选择执行人')
    return
  }
  submittingTodo.value = true
  try {
    const target = todoTarget.value
    await followUpTaskApi.createCollaborationTodo({
      title: cleanTitle,
      due_at: combineDueDateAndTime(todoDueDate.value, todoDueTimeSlot.value),
      assignee_id: assignee,
      linked_entity_type: target.entityType,
      linked_entity_id: target.entityId,
    })
    const isSelf = userStore?.userInfo?.id !== undefined && String(userStore.userInfo.id) === assignee
    toast.success(isSelf ? '协作待办已创建' : '协作待办已派发，将通过飞书通知同事')
    resetTodoForm()
    if (confirmationStore) void confirmationStore.fetchUrgentSummary().catch(() => undefined)
    emit('todo-created')
  } catch (error: unknown) {
    handleApiError(error, '创建协作待办失败')
  } finally {
    submittingTodo.value = false
  }
}

// ==================== 脏状态与重置 ====================
const isDirty = computed(() => isActivityDirty.value || discussionDirty.value || isTodoDirty.value)

watch(isDirty, (dirty) => emit('dirty-change', dirty), { flush: 'sync' })
onBeforeUnmount(() => {
  if (isDirty.value) emit('dirty-change', false)
})

const resetAll = (): void => {
  resetActivityForm()
  discussionComposerRef.value?.reset()
  discussionDirty.value = false
  resetTodoForm()
  activeMode.value = props.canCreateActivity ? 'activity' : 'discussion'
}

watch(() => [props.customerId, props.lockedJourneyId], resetAll)

const handleCancelActivity = async (): Promise<void> => {
  if (submittingActivity.value) return
  if (isActivityDirty.value && !(await confirmDiscardChanges('close'))) return
  resetActivityForm()
}

const expand = async (methodOrMode?: string): Promise<void> => {
  if (methodOrMode === 'discussion' || methodOrMode === 'todo') {
    activeMode.value = methodOrMode
    await nextTick()
    if (methodOrMode === 'discussion') discussionComposerRef.value?.focus()
    else todoInputRef.value?.focus()
    return
  }
  if (props.canCreateActivity) {
    activeMode.value = 'activity'
    if (methodOrMode !== undefined && methodOrMode !== 'activity') {
      methodValue.value = methodOrMode
    }
    await nextTick()
    document.getElementById(CONTENT_ID)?.focus()
  } else {
    activeMode.value = 'discussion'
    await nextTick()
    discussionComposerRef.value?.focus()
  }
}

defineExpose({ expand })
</script>

<template>
  <div class="timeline-quick-input" data-testid="timeline-quick-input">
    <!-- 顶行：三合一原地切换分段 + 右侧红线提示 -->
    <div class="timeline-quick-input__mode-bar">
      <div
        class="timeline-quick-input__mode-tabs"
        role="tablist"
        aria-label="快捷输入模式"
        data-testid="timeline-quick-mode-tabs"
      >
        <button
          v-for="option in modeOptions"
          :key="option.value"
          type="button"
          role="tab"
          :aria-selected="activeMode === option.value"
          class="timeline-quick-input__mode-tab"
          :class="{ 'is-active': activeMode === option.value }"
          :data-testid="`timeline-quick-mode-${option.value}`"
          @click="activeMode = option.value"
        >
          <span
            v-if="option.value === 'discussion' && activeMode === 'discussion'"
            class="timeline-quick-input__mode-dot"
            aria-hidden="true"
          />
          <span>{{ option.label }}</span>
        </button>
      </div>

      <div class="timeline-quick-input__mode-hint">
        <Badge
          v-if="isJourneyLocked && activeMode === 'activity'"
          variant="status"
          data-tone="brand"
          class="font-medium"
          data-testid="timeline-quick-locked-journey-badge"
        >
          自动关联：本业务旅程
        </Badge>
        <Badge
          v-else-if="activeMode === 'activity'"
          variant="status"
          data-tone="info"
          class="font-medium"
        >
          正式对外 · 60分门槛
        </Badge>
        <Badge
          v-else-if="activeMode === 'discussion'"
          variant="status"
          data-tone="brand"
          class="gap-1 font-medium"
          data-testid="timeline-quick-discussion-hint"
        >
          <Lock class="size-icon-xs" aria-hidden="true" />
          <span>仅内部同事可见 · 不计入跟进评分与触达时间</span>
        </Badge>
        <Badge
          v-else
          variant="status"
          data-tone="success"
          class="font-medium"
          data-testid="timeline-quick-todo-hint"
        >
          同步待办中心 + 飞书
        </Badge>
      </div>
    </div>

    <!-- 模式 1：记跟进 -->
    <form
      v-if="activeMode === 'activity' && canCreateActivity"
      class="timeline-quick-input__panel"
      aria-label="记录客户跟进"
      data-testid="timeline-quick-activity-form"
      @submit="onActivitySubmit"
      @keydown.meta.enter.prevent="submitActivityShortcut"
      @keydown.ctrl.enter.prevent="submitActivityShortcut"
    >
      <div class="timeline-quick-input__header">
        <div
          class="timeline-quick-input__chips"
          role="group"
          aria-label="活动类型"
          :aria-describedby="methodError ? 'timeline-quick-input-method-error' : undefined"
        >
          <Button
            v-for="option in primaryMethodOptions"
            :key="option.value"
            type="button"
            :variant="methodValue === option.value ? 'default' : 'secondary'"
            size="sm"
            class="rounded-pill"
            :aria-pressed="methodValue === option.value"
            :data-testid="`timeline-quick-input-method-${option.value}`"
            @click="methodValue = option.value"
          >
            {{ option.label }}
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger as-child>
              <Button
                type="button"
                :variant="selectedMoreMethod !== undefined ? 'default' : 'secondary'"
                size="sm"
                class="rounded-pill"
                :aria-pressed="selectedMoreMethod !== undefined"
                data-testid="timeline-quick-input-more"
              >
                {{ selectedMoreMethod?.label ?? '更多' }}
                <ChevronDown aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem
                v-for="option in moreMethodOptions"
                :key="option.value"
                :data-testid="`timeline-quick-input-method-${option.value}`"
                @select="methodValue = option.value"
              >
                {{ option.label }}
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
        <FollowUpPrinciplesHint />
      </div>

      <p
        v-if="methodError"
        id="timeline-quick-input-method-error"
        class="timeline-quick-input__error"
        role="alert"
      >{{ methodError }}</p>

      <Field v-slot="{ value, handleChange, errorMessage }" name="content">
        <TextareaField
          :id="CONTENT_ID"
          aria-label="活动内容"
          :error="errorMessage ?? ''"
          :model-value="String(value ?? '')"
          :rows="3"
          placeholder="可直接粘贴沟通事实或完整会议纪要（下一步选填，不填不扣分）…"
          control-class="resize-none"
          @update:model-value="handleChange"
        />
      </Field>

      <FormCollapsibleSection
        :open="nextStepOpen"
        title="下一步（可选 · 不填不扣分）"
        :filled-count="nextStepFilledCount > 0 ? nextStepFilledCount : undefined"
        :unmount-on-hide="false"
        content-class="timeline-quick-input__next"
        @update:open="nextStepOpen = $event"
      >
        <Field v-slot="{ value, handleChange, errorMessage }" name="next_follow_time">
          <DateField
            id="timeline-quick-input-next-time"
            :error="errorMessage ?? ''"
            :model-value="value ? new Date(value as string) : null"
            label="下次跟进时间（可选）"
            placeholder="如有安排再选，可留空"
            @update:model-value="(date: Date | null) => handleChange(date ? formatLocalDate(date) : '')"
          />
        </Field>
        <Field v-slot="{ value, handleChange, errorMessage }" name="next_action">
          <TextareaField
            id="timeline-quick-input-next-action"
            :error="errorMessage ?? ''"
            :model-value="String(value ?? '')"
            label="下一步动作（可选）"
            :rows="2"
            placeholder="可留空；填写后自动生成待办"
            control-class="resize-none"
            @update:model-value="handleChange"
          />
        </Field>
      </FormCollapsibleSection>

      <div class="timeline-quick-input__footer">
        <div class="flex min-w-0 flex-wrap items-center gap-space-2">
          <Select
            v-if="!isJourneyLocked && props.journeys.length > 0"
            :model-value="journeyId"
            @update:model-value="journeyId = typeof $event === 'string' ? $event : AUTO_JOURNEY"
          >
            <SelectTrigger
              class="timeline-quick-input__journey"
              aria-label="关联业务旅程"
              data-testid="timeline-quick-input-journey"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem :value="AUTO_JOURNEY">自动关联业务旅程</SelectItem>
              <SelectItem v-for="journey in props.journeys" :key="journey.public_id" :value="journey.public_id">
                {{ journey.name }}
              </SelectItem>
            </SelectContent>
          </Select>
          <span v-else-if="isJourneyLocked" class="text-caption text-muted-foreground">
            归属：{{ lockedJourneyName || '本业务旅程' }}
          </span>
          <span class="text-caption text-muted-foreground" data-testid="timeline-quick-input-hint">
            提交后后台自动触发更新「客户长期笔记」
          </span>
        </div>

        <div class="timeline-quick-input__actions">
          <Button
            v-if="isActivityDirty"
            type="button"
            variant="outline"
            size="sm"
            :disabled="submittingActivity"
            @click="handleCancelActivity"
          >
            取消
          </Button>
          <Button
            type="submit"
            size="sm"
            class="rounded-pill"
            :loading="submittingActivity"
            aria-keyshortcuts="Meta+Enter Control+Enter"
            data-testid="timeline-quick-input-save"
          >
            {{ isJourneyLocked ? '保存跟进' : '保存' }}
            <kbd class="timeline-quick-input__shortcut" aria-hidden="true">⌘↵</kbd>
          </Button>
        </div>
      </div>
    </form>

    <!-- 模式 2：内部讨论 -->
    <div v-else-if="activeMode === 'discussion'" class="timeline-quick-input__panel" data-testid="timeline-quick-discussion-panel">
      <DiscussionComposer
        ref="discussionComposerRef"
        :entity-type="discussionEntityType"
        :entity-id="discussionEntityId"
        :customer-name="props.customerName"
        :attachable-targets="discussionAttachableTargets"
        :placeholder="isJourneyLocked ? '围绕本旅程发内部讨论，敲 @ 提醒同事...' : '发内部讨论，敲 @ 选同事，支持发完后编辑或删除...'"
        submit-label="发送内部讨论"
        :submitting="submittingDiscussion"
        @submit="handleDiscussionSubmit"
        @dirty-change="discussionDirty = $event"
      />
    </div>

    <!-- 模式 3：建待办 -->
    <div v-else class="timeline-quick-input__panel" data-testid="timeline-quick-todo-panel">
      <input
        ref="todoInputRef"
        v-model="todoTitle"
        type="text"
        placeholder="输入待办事项，如：周五前确认国产化高可用验收指标…"
        class="timeline-quick-input__todo-input"
        :disabled="submittingTodo"
        data-testid="timeline-quick-todo-title"
        @keydown.enter.prevent="handleTodoSubmit"
      />

      <div class="timeline-quick-input__footer">
        <div class="flex flex-wrap items-center gap-2">
          <AssigneePicker
            v-model="todoAssigneeId"
            :entity-type="todoTarget.entityType"
            :entity-id="todoTarget.entityId"
            compact
            prefix-label="执行人："
          />

          <Popover v-model:open="todoDatePopoverOpen">
            <PopoverTrigger as-child>
              <Button
                type="button"
                variant="outline"
                size="sm"
                class="h-control-sm gap-1.5 px-2.5 text-caption font-normal tabular-nums"
                data-testid="timeline-quick-todo-due-trigger"
              >
                <CalendarClock class="size-icon-xs text-muted-foreground" aria-hidden="true" />
                <span>截止：{{ todoDueSummary }}</span>
              </Button>
            </PopoverTrigger>
            <PopoverContent align="start" class="w-popover-sm p-3">
              <div class="flex flex-col gap-2.5">
                <div class="text-caption font-medium text-foreground">截止日期</div>
                <DatePicker v-model="todoDueDate" placeholder="选择日期" />
                <div class="text-caption font-medium text-foreground">截止时刻</div>
                <Select v-model="todoDueTimeSlot">
                  <SelectTrigger class="h-control-sm text-caption">
                    <SelectValue placeholder="选择时刻" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem
                      v-for="slot in TODO_TIME_SLOT_OPTIONS"
                      :key="slot.value"
                      :value="slot.value"
                    >
                      {{ slot.label }}
                    </SelectItem>
                  </SelectContent>
                </Select>
                <Button type="button" size="sm" class="h-control-sm text-caption" @click="todoDatePopoverOpen = false">
                  确定
                </Button>
              </div>
            </PopoverContent>
          </Popover>

          <Select
            v-if="!isJourneyLocked && props.journeys.length > 0"
            :model-value="todoTargetValue"
            @update:model-value="todoTargetValue = typeof $event === 'string' ? $event : CUSTOMER_TODO_TARGET"
          >
            <SelectTrigger
              class="h-control-sm w-auto min-w-36 max-w-52 px-2.5 text-caption"
              aria-label="待办归属"
              data-testid="timeline-quick-todo-target"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem :value="CUSTOMER_TODO_TARGET">归属：本客户</SelectItem>
              <SelectItem v-for="journey in props.journeys" :key="journey.public_id" :value="journey.public_id">
                归属：{{ journey.name }}
              </SelectItem>
            </SelectContent>
          </Select>
          <span v-else-if="isJourneyLocked" class="text-caption text-muted-foreground">
            归属：{{ lockedJourneyName || '本业务旅程' }}
          </span>
        </div>

        <Button
          type="button"
          size="sm"
          class="rounded-pill"
          :disabled="submittingTodo || !todoTitle.trim()"
          data-testid="timeline-quick-todo-submit"
          @click="handleTodoSubmit"
        >
          {{ submittingTodo ? '创建中…' : '创建待办' }}
        </Button>
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;
.timeline-quick-input { display: grid; gap: $space-3; padding: $space-3; border: 1px solid var(--hairline); border-radius: var(--radius-lg); background: hsl(var(--card)); }
.timeline-quick-input__mode-bar, .timeline-quick-input__header, .timeline-quick-input__footer { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: $space-2; }
.timeline-quick-input__mode-tabs { display: inline-flex; align-items: center; gap: 2px; padding: 3px; border-radius: var(--radius-pill); background: var(--surface-segmented); }
.timeline-quick-input__mode-tab {
  display: inline-flex; align-items: center; gap: $space-1; height: 26px; padding: 0 $space-3; border: 1px solid transparent; border-radius: var(--radius-pill);
  background: transparent; color: hsl(var(--muted-foreground)); font-size: var(--font-size-control-sm); font-weight: 500; cursor: pointer;
  transition: color var(--duration-base) var(--ease-standard), background-color var(--duration-base) var(--ease-standard), box-shadow var(--duration-base) var(--ease-standard);
  &:hover { color: hsl(var(--foreground)); }
  &.is-active { border-color: var(--hairline); background: hsl(var(--card)); color: hsl(var(--foreground)); font-weight: 600; box-shadow: var(--shadow-1); }
}
.timeline-quick-input__mode-dot { width: 6px; height: 6px; border-radius: 50%; background: hsl(var(--brand)); }
.timeline-quick-input__mode-hint { display: flex; align-items: center; }
.timeline-quick-input__panel { display: grid; gap: $space-3; }
.timeline-quick-input__chips { display: flex; flex-wrap: wrap; gap: $space-1; }
.timeline-quick-input__journey { width: 220px; max-width: 100%; }
.timeline-quick-input__actions { display: flex; gap: $space-2; margin-left: auto; }
.timeline-quick-input__shortcut { font-family: inherit; font-size: var(--font-size-caption); opacity: 0.7; }
.timeline-quick-input__error { margin: 0; color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground))); font-size: var(--font-size-caption); font-weight: 500; }
.timeline-quick-input__todo-input {
  width: 100%; padding: $space-2 $space-3; border: 1px solid hsl(var(--border)); border-radius: var(--radius-md); background: hsl(var(--card)); color: hsl(var(--foreground));
  font-size: var(--font-size-body); outline: none; transition: border-color var(--duration-base) var(--ease-standard);
  &:focus { border-color: hsl(var(--brand)); }
  &::placeholder { color: hsl(var(--muted-foreground)); }
}
:deep(.timeline-quick-input__next) { display: grid; gap: $space-3; padding-top: $space-2; }
</style>
