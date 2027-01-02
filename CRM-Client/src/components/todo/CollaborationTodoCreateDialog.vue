<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { getActivePinia } from 'pinia'
import { Search, X } from 'lucide-vue-next'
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
import { DateField, InputField, SelectField, TextareaField } from '@/components/crmwolf'
import {
  followUpTaskApi,
  type FollowUpTaskBusinessType,
  type FollowUpTaskItem,
  type FollowUpTaskLinkedEntityType,
  type TodoAssigneeCandidate,
  type TodoAssigneeCandidatesResponse,
} from '@/api/followUpTask'
import { globalSearchApi } from '@/api/globalSearch'
import customerApi from '@/api/customer'
import { useUserStore } from '@/stores/user'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { handleApiError } from '@/utils/errorHandler'
import AssigneePicker from './AssigneePicker.vue'
import {
  combineDueDateAndTime,
  defaultCollaborationDueParts,
  getMemberRoleForBusinessType,
  splitIsoDueDateAndTime,
  TODO_BUSINESS_TYPE_OPTIONS,
  TODO_ENTITY_SHORT_LABELS,
  TODO_TIME_SLOT_OPTIONS,
  type TodoEntityOption,
} from './todoUtils'

interface Props {
  open: boolean
  mode?: 'create' | 'edit'
  task?: FollowUpTaskItem | null
  lockedEntity?: TodoEntityOption | null
  entityOptions?: readonly TodoEntityOption[]
  elevated?: boolean
  sourceQuote?: { kindLabel: string; snippet: string } | null
  sourceActivityId?: number | null
  sourceDiscussionPublicId?: string | null
  defaultBusinessType?: FollowUpTaskBusinessType | null
  defaultTitle?: string | null
}

const props = withDefaults(defineProps<Props>(), {
  mode: 'create',
  task: null,
  lockedEntity: null,
  entityOptions: () => [],
  elevated: false,
  sourceQuote: null,
  sourceActivityId: null,
  sourceDiscussionPublicId: null,
  defaultBusinessType: null,
  defaultTitle: null,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  saved: [task: FollowUpTaskItem]
}>()

const hasPinia = getActivePinia() !== undefined
const userStore = hasPinia ? useUserStore() : null
const confirmationStore = hasPinia ? useFollowUpConfirmationStore() : null

const title = ref('')
const description = ref('')
const businessType = ref<FollowUpTaskBusinessType>('CUSTOMER_FOLLOW_UP')
const dueDate = ref<Date | null>(null)
const dueTimeSlot = ref('18:00')
const assigneeId = ref('')
const submitting = ref(false)
const formError = ref<string | null>(null)

const canManageCustomerMembers = ref(false)
const selectedCandidate = ref<TodoAssigneeCandidate | null>(null)
const grantCollaborator = ref(true)

// Entity selection state when creating from Todo Hub or DealJourney chain
const selectedChainIndex = ref('0')
const entitySearchQuery = ref('')
const entitySearchLoading = ref(false)
const entitySuggestions = ref<TodoEntityOption[]>([])
const pickedEntity = ref<TodoEntityOption | null>(null)

let searchTimer: number | undefined
let searchSeq = 0

const isEditMode = computed(() => props.mode === 'edit' && props.task !== null)

const hasChainSelector = computed(() => !isEditMode.value && !props.lockedEntity && props.entityOptions.length > 0)

const activeEntity = computed<TodoEntityOption | null>(() => {
  if (isEditMode.value && props.task?.linked_entity) {
    const linked = props.task.linked_entity
    const entityType = linked.entity_type as FollowUpTaskLinkedEntityType
    const entityId = linked.entity_id ?? linked.public_id ?? props.task.customer?.public_id ?? ''
    if (entityId) {
      return {
        entityType,
        entityId,
        label: linked.display_label,
        typeLabel: linked.entity_type_label,
      }
    }
  }
  const editCustomer = props.task?.customer
  if (isEditMode.value && editCustomer !== undefined && editCustomer !== null && editCustomer.public_id !== '') {
    return {
      entityType: 'CUSTOMER',
      entityId: editCustomer.public_id,
      label: editCustomer.account_name || editCustomer.name,
      typeLabel: '客户',
    }
  }
  if (props.lockedEntity) return props.lockedEntity
  if (hasChainSelector.value) {
    const idx = Number.parseInt(selectedChainIndex.value, 10) || 0
    return props.entityOptions[idx] ?? props.entityOptions[0] ?? null
  }
  return pickedEntity.value
})

const memberRoleInfo = computed(() => getMemberRoleForBusinessType(businessType.value))

const isCustomerLinkedEntity = computed<boolean>(() => {
  const entity = activeEntity.value
  if (!entity) return false
  return entity.entityType !== 'LEAD'
})

const shouldShowGrantCheckbox = computed<boolean>(() => {
  if (!isCustomerLinkedEntity.value) return false
  if (!canManageCustomerMembers.value) return false
  if (selectedCandidate.value === null) return false
  return !selectedCandidate.value.can_view_entity && selectedCandidate.value.can_grant_collaborator === true
})

watch(shouldShowGrantCheckbox, (visible) => {
  if (visible) {
    grantCollaborator.value = true
  }
})

const chainSelectOptions = computed(() =>
  props.entityOptions.map((item, idx) => ({
    value: String(idx),
    label: `${item.typeLabel} · ${item.label}`,
  })),
)

const timeSlotOptions = computed(() => {
  const exists = TODO_TIME_SLOT_OPTIONS.some((opt) => opt.value === dueTimeSlot.value)
  if (exists || !dueTimeSlot.value) return [...TODO_TIME_SLOT_OPTIONS]
  return [{ value: dueTimeSlot.value, label: dueTimeSlot.value }, ...TODO_TIME_SLOT_OPTIONS]
})

function resolveBusinessTypeValue(raw: string | null | undefined): FollowUpTaskBusinessType {
  const found = TODO_BUSINESS_TYPE_OPTIONS.find((item) => item.value === raw)
  return found ? found.value : 'CUSTOMER_FOLLOW_UP'
}

function mapSearchTypeToEntityType(type: string): FollowUpTaskLinkedEntityType | null {
  switch (type) {
    case 'lead':
      return 'LEAD'
    case 'customer':
      return 'CUSTOMER'
    case 'opportunity':
      return 'OPPORTUNITY'
    case 'contract':
      return 'CONTRACT'
    case 'invoice':
      return 'INVOICE'
    case 'deal_journey':
      return 'DEAL_JOURNEY'
    default:
      return null
  }
}

async function loadInitialEntitySuggestions(): Promise<void> {
  entitySearchLoading.value = true
  try {
    const recent = await globalSearchApi.listRecentViews(10)
    const mapped: TodoEntityOption[] = []
    for (const item of recent.items) {
      const et = mapSearchTypeToEntityType(item.open_target_type)
      if (!et) continue
      mapped.push({
        entityType: et,
        entityId: item.open_target_id,
        label: item.title,
        typeLabel: TODO_ENTITY_SHORT_LABELS[et],
        sublabel: item.subtitle ?? undefined,
      })
    }
    if (mapped.length > 0) {
      entitySuggestions.value = mapped
      return
    }
    const customersResp = await customerApi.getCustomers({ limit: 10 })
    const customerList = Array.isArray(customersResp) ? customersResp : customersResp.items
    entitySuggestions.value = customerList.map((c) => ({
      entityType: 'CUSTOMER',
      entityId: c.public_id,
      label: c.account_name,
      typeLabel: '客户',
      ...(c.city !== null && c.city !== undefined && c.city !== '' ? { sublabel: c.city } : {}),
    }))
  } catch {
    entitySuggestions.value = []
  } finally {
    entitySearchLoading.value = false
  }
}

async function runEntitySearch(q: string): Promise<void> {
  const trimmed = q.trim()
  if (!trimmed) {
    await loadInitialEntitySuggestions()
    return
  }
  const currentSeq = ++searchSeq
  entitySearchLoading.value = true
  try {
    const res = await globalSearchApi.quickSearch({ q: trimmed, type: 'all', limit: 10 })
    if (currentSeq !== searchSeq) return
    const items: TodoEntityOption[] = []
    for (const group of res.groups) {
      for (const item of group.items) {
        const et = mapSearchTypeToEntityType(item.open_target_type)
        if (!et) continue
        const subtitleText = item.subtitle_parts.map((s) => s.text).join(' · ').trim()
        items.push({
          entityType: et,
          entityId: item.open_target_id,
          label: item.title,
          typeLabel: TODO_ENTITY_SHORT_LABELS[et],
          ...(subtitleText !== '' ? { sublabel: subtitleText } : {}),
        })
      }
    }
    entitySuggestions.value = items
  } catch {
    if (currentSeq === searchSeq) entitySuggestions.value = []
  } finally {
    if (currentSeq === searchSeq) entitySearchLoading.value = false
  }
}

watch(entitySearchQuery, (val) => {
  if (!props.open || isEditMode.value || props.lockedEntity || hasChainSelector.value) return
  if (searchTimer !== undefined) window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => {
    void runEntitySearch(val)
  }, 220)
})

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) return
    formError.value = null
    canManageCustomerMembers.value = false
    selectedCandidate.value = null
    grantCollaborator.value = true
    if (isEditMode.value && props.task) {
      title.value = props.task.title
      description.value = props.task.description ?? ''
      businessType.value = resolveBusinessTypeValue(props.task.business_type)
      const dueParts = splitIsoDueDateAndTime(props.task.due_at)
      dueDate.value = dueParts.date
      dueTimeSlot.value = dueParts.timeSlot
      assigneeId.value = props.task.owner_id
      pickedEntity.value = null
    } else {
      title.value = props.defaultTitle?.trim() ?? ''
      description.value = ''
      businessType.value = resolveBusinessTypeValue(props.defaultBusinessType)
      const dueParts = defaultCollaborationDueParts()
      dueDate.value = dueParts.date
      dueTimeSlot.value = dueParts.timeSlot
      assigneeId.value = userStore?.userInfo?.id !== undefined ? String(userStore.userInfo.id) : ''
      selectedChainIndex.value = '0'
      pickedEntity.value = null
      entitySearchQuery.value = ''
      if (!props.lockedEntity && !hasChainSelector.value) {
        void loadInitialEntitySuggestions()
      }
    }
  },
  { immediate: true },
)

function handleCandidatesLoaded(response: TodoAssigneeCandidatesResponse): void {
  canManageCustomerMembers.value = response.can_manage_customer_members === true
}

function handleCandidateSelected(candidate: TodoAssigneeCandidate | null): void {
  selectedCandidate.value = candidate
}

const canSubmit = computed(() => {
  if (submitting.value) return false
  if (!title.value.trim()) return false
  if (!dueDate.value) return false
  if (!isEditMode.value) {
    if (!activeEntity.value) return false
    if (!assigneeId.value) return false
  }
  return true
})

async function handleSubmit(): Promise<void> {
  formError.value = null
  const cleanTitle = title.value.trim()
  if (!cleanTitle) {
    formError.value = '请填写待办内容'
    return
  }
  if (!dueDate.value) {
    formError.value = '请选择截止时间'
    return
  }
  const dueAtIso = combineDueDateAndTime(dueDate.value, dueTimeSlot.value)
  const shouldGrant = shouldShowGrantCheckbox.value && grantCollaborator.value

  submitting.value = true
  try {
    let saved: FollowUpTaskItem
    if (isEditMode.value && props.task) {
      saved = await followUpTaskApi.updateCollaborationTodo(props.task.public_id, {
        title: cleanTitle,
        description: description.value.trim() || null,
        due_at: dueAtIso,
        business_type: businessType.value,
        ...(assigneeId.value ? { assignee_id: assigneeId.value } : {}),
        ...(shouldGrant
          ? {
              grant_collaborator: true,
              member_role: memberRoleInfo.value.role,
            }
          : {}),
      })
      toast.success('待办已更新')
    } else {
      const entity = activeEntity.value
      if (!entity) {
        formError.value = '请选择关联单据'
        return
      }
      if (!assigneeId.value) {
        formError.value = '请选择执行人'
        return
      }
      saved = await followUpTaskApi.createCollaborationTodo({
        title: cleanTitle,
        description: description.value.trim() || null,
        due_at: dueAtIso,
        assignee_id: assigneeId.value,
        linked_entity_type: entity.entityType,
        linked_entity_id: entity.entityId,
        business_type: businessType.value,
        ...(props.sourceActivityId !== null ? { source_activity_id: props.sourceActivityId } : {}),
        ...(props.sourceDiscussionPublicId !== null && props.sourceDiscussionPublicId !== ''
          ? { source_discussion_public_id: props.sourceDiscussionPublicId }
          : {}),
        ...(shouldGrant
          ? {
              grant_collaborator: true,
              member_role: memberRoleInfo.value.role,
            }
          : {}),
      })
      const isSelf = userStore?.userInfo?.id !== undefined && String(userStore.userInfo.id) === assigneeId.value
      toast.success(isSelf ? '待办已创建' : '待办已创建，将通过飞书通知同事')
    }

    if (confirmationStore) void confirmationStore.fetchUrgentSummary().catch(() => undefined)
    emit('saved', saved)
    emit('update:open', false)
  } catch (error: unknown) {
    handleApiError(error, isEditMode.value ? '更新待办失败' : '创建待办失败')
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
      data-testid="collaboration-todo-dialog"
    >
      <DialogHeader>
        <DialogTitle>{{ isEditMode ? '编辑待办' : '新建待办' }}</DialogTitle>
        <DialogDescription>
          {{
            isEditMode
              ? '支持编辑内容、业务类型、改期或改派同事；改派后将通知新执行人。'
              : '选择业务类型后智能置顶匹配岗位同事。'
          }}
        </DialogDescription>
      </DialogHeader>

      <div class="flex min-w-0 flex-col gap-space-4 py-1">
        <!-- 源自跟进 / 讨论 / 评论引用条 -->
        <div
          v-if="!isEditMode && sourceQuote"
          class="rounded-lg bg-[var(--surface-inset)] px-3 py-2 text-caption text-muted-foreground"
          data-testid="todo-source-quote"
        >
          <span class="font-medium text-foreground">源于{{ sourceQuote.kindLabel }}：</span>
          <span>{{ sourceQuote.snippet }}</span>
        </div>

        <!-- 7 种中性黑白业务类型胶囊（严禁彩虹色） -->
        <div class="flex flex-col gap-2">
          <div class="flex flex-wrap items-baseline justify-between gap-1 text-caption">
            <span class="font-medium text-foreground">业务类型</span>
            <span class="text-muted-foreground">默认客户跟进，用于角色推荐与筛选</span>
          </div>
          <div
            class="flex flex-wrap items-center gap-1.5"
            role="radiogroup"
            aria-label="待办业务类型"
            data-testid="todo-business-type-pills"
          >
            <button
              v-for="opt in TODO_BUSINESS_TYPE_OPTIONS"
              :key="opt.value"
              type="button"
              role="radio"
              :aria-checked="businessType === opt.value"
              class="inline-flex min-h-[30px] items-center rounded-pill border px-3 text-caption font-medium transition-colors max-md:min-h-[38px]"
              :class="
                businessType === opt.value
                  ? 'border-foreground bg-foreground text-background'
                  : 'border-transparent bg-muted text-foreground hover:bg-muted/80'
              "
              :data-testid="`todo-business-type-${opt.value}`"
              @click="businessType = opt.value"
            >
              {{ opt.label }}
            </button>
          </div>
        </div>

        <!-- 关联单据区 -->
        <div v-if="isEditMode && activeEntity" class="flex items-center gap-2 rounded-lg bg-muted/60 px-3 py-2 text-xs text-muted-foreground">
          <span class="rounded bg-card px-1.5 py-0.5 font-medium text-foreground">
            {{ activeEntity.typeLabel }}
          </span>
          <span class="min-w-0 truncate text-foreground">
            {{ activeEntity.label }}
          </span>
        </div>

        <div v-else-if="lockedEntity" class="flex items-center gap-2 rounded-lg bg-muted/60 px-3 py-2 text-xs text-muted-foreground">
          <span class="shrink-0">关联对象</span>
          <span class="rounded bg-card px-1.5 py-0.5 font-medium text-foreground">
            {{ lockedEntity.typeLabel }}
          </span>
          <span class="min-w-0 truncate font-medium text-foreground">
            {{ lockedEntity.label }}
          </span>
        </div>

        <SelectField
          v-else-if="hasChainSelector"
          v-model="selectedChainIndex"
          label="关联对象"
          :options="chainSelectOptions"
          required
        />

        <!-- 待办中心自由选择单据 -->
        <div v-else class="flex min-w-0 flex-col gap-space-2">
          <div class="text-sm font-medium text-foreground">
            关联对象 <span class="text-tone-danger">*</span>
          </div>

          <div
            v-if="pickedEntity"
            class="flex items-center justify-between gap-2 rounded-lg border border-border bg-muted/40 px-3 py-2"
          >
            <div class="flex min-w-0 items-center gap-2 text-sm">
              <span class="shrink-0 rounded bg-card px-1.5 py-0.5 text-xs font-medium text-foreground">
                {{ pickedEntity.typeLabel }}
              </span>
              <span class="truncate font-medium text-foreground">{{ pickedEntity.label }}</span>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              class="h-control-sm px-2 text-caption text-muted-foreground"
              @click="pickedEntity = null"
            >
              <X class="size-3.5" aria-hidden="true" />
              重选
            </Button>
          </div>

          <div v-else class="flex min-w-0 flex-col gap-space-2">
            <InputField
              v-model="entitySearchQuery"
              placeholder="搜索客户、商机、合同或发票单号…"
              class="mb-0"
              control-class="max-md:text-body-strong"
            >
              <template #prefix>
                <Search class="size-4 text-muted-foreground" aria-hidden="true" />
              </template>
            </InputField>

            <div class="max-h-40 w-full min-w-0 overflow-x-hidden overflow-y-auto rounded-lg border border-border bg-card p-1">
              <div v-if="entitySearchLoading" class="px-3 py-4 text-center text-xs text-muted-foreground">
                正在搜索单据…
              </div>
              <div v-else-if="entitySuggestions.length === 0" class="px-3 py-4 text-center text-xs text-muted-foreground">
                请输入关键词搜索你有权查看的客户、商机、合同或发票
              </div>
              <button
                v-for="item in entitySuggestions"
                :key="`${item.entityType}:${item.entityId}`"
                type="button"
                class="flex w-full min-w-0 items-center justify-between gap-2 overflow-hidden rounded-md px-2.5 py-2 text-left text-sm transition-colors hover:bg-accent max-md:min-h-touch-target"
                @click="pickedEntity = item"
              >
                <span class="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">
                  <span class="shrink-0 rounded bg-muted px-1.5 py-0.5 text-caption font-medium text-muted-foreground">
                    {{ item.typeLabel }}
                  </span>
                  <span class="min-w-0 flex-1 truncate text-foreground">{{ item.label }}</span>
                </span>
                <span v-if="item.sublabel" class="max-w-28 shrink-0 truncate text-xs text-muted-foreground">
                  {{ item.sublabel }}
                </span>
              </button>
            </div>
          </div>
        </div>

        <!-- 任务内容 -->
        <InputField
          v-model="title"
          label="任务内容"
          placeholder="例如：联系成交客户 IT 负责人确认私有化部署排期"
          required
          control-class="max-md:text-body-strong"
          data-testid="todo-title-input"
        />

        <!-- 补充说明 -->
        <TextareaField
          v-model="description"
          label="补充说明（可选）"
          placeholder="填写背景要求、交付标准或沟通要点"
          :rows="2"
          control-class="max-md:text-body-strong"
        />

        <!-- 执行人选人（按业务类型智能推荐 + 全团队可达） -->
        <div class="flex flex-col gap-space-2">
          <div class="text-sm font-medium text-foreground">
            指派执行人 <span class="text-tone-danger">*</span>
          </div>
          <AssigneePicker
            v-if="activeEntity"
            v-model="assigneeId"
            :entity-type="activeEntity.entityType"
            :entity-id="activeEntity.entityId"
            :business-type="businessType"
            placeholder="选择执行同事"
            @loaded="handleCandidatesLoaded"
            @select-candidate="handleCandidateSelected"
          />
          <div v-else class="rounded-md border border-dashed border-border px-3 py-2 text-xs text-muted-foreground">
            请先选择关联对象，系统将按业务类型智能置顶匹配岗位同事
          </div>

          <!-- 条件显示：一键顺手加为客户协作成员 -->
          <div
            v-if="shouldShowGrantCheckbox && selectedCandidate"
            class="flex items-start gap-2.5 rounded-xl border border-brand/25 bg-brand/5 px-3.5 py-2.5"
            data-testid="todo-grant-collaborator-box"
          >
            <Checkbox
              id="todo-grant-collaborator"
              :checked="grantCollaborator"
              class="mt-0.5"
              @update:checked="grantCollaborator = $event"
            />
            <label for="todo-grant-collaborator" class="flex cursor-pointer flex-col gap-0.5 text-caption">
              <span class="font-medium text-foreground">
                同时加 {{ selectedCandidate.name }}（{{ memberRoleInfo.label }}）为客户协作成员
              </span>
              <span class="text-muted-foreground">
                自动预选角色「{{ memberRoleInfo.label }}」・「可跟进」权限；不勾选则走脱敏摘要（不露金额）
              </span>
            </label>
          </div>
        </div>

        <!-- 截止时间（Q3=A 必填，默认今天/明天 18:00） -->
        <div class="grid grid-cols-1 gap-space-3 sm:grid-cols-2">
          <DateField
            v-model="dueDate"
            label="截止日期"
            placeholder="选择日期"
            required
          />
          <SelectField
            v-model="dueTimeSlot"
            label="截止时刻"
            :options="timeSlotOptions"
            required
          />
        </div>

        <p v-if="formError" class="text-xs text-tone-danger" role="alert">
          {{ formError }}
        </p>
      </div>

      <DialogFooter class="flex min-w-0 flex-col-reverse gap-2 sm:flex-row sm:items-center sm:justify-between">
        <span class="min-w-0 text-caption text-muted-foreground">
          {{ isEditMode ? '指派后' : '创建后' }}自动发飞书卡片提醒接单与逾期 · 合同金额红线不变
        </span>
        <div class="flex shrink-0 items-center justify-end gap-2">
          <Button type="button" variant="outline" :disabled="submitting" @click="emit('update:open', false)">
            取消
          </Button>
          <Button
            type="button"
            :disabled="!canSubmit"
            class="max-md:min-h-touch-target"
            data-testid="todo-submit-btn"
            @click="handleSubmit"
          >
            {{ submitting ? '提交中…' : isEditMode ? '保存修改' : '创建待办' }}
          </Button>
        </div>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
