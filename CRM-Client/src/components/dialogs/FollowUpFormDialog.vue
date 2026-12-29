<script setup lang="ts">
import { ref, computed, nextTick, watch } from 'vue'
import { Field, useForm, useField } from 'vee-validate'
import { toTypedSchema } from '@vee-validate/zod'
import { toast } from 'vue-sonner'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import {
  DateField,
  SegmentedChoiceControl,
  TextareaField,
} from '@/components/crmwolf'
import FormErrorSummary from '@/components/crmwolf/FormErrorSummary.vue'
import customerActivityApi from '@/api/customerActivity'
import { formatLocalDate } from '@/utils/format'
import { useDialogCloseGuard } from '@/composables/useDialogCloseGuard'
import {
  FOLLOW_UP_FORM_EMPTY_VALUES,
  FOLLOW_UP_METHOD_OPTIONS,
  FollowUpFormSchema,
  toFollowUpActivityPayload,
  type FollowUpFormValues,
} from './followUpForm'

const schema = toTypedSchema(FollowUpFormSchema)

interface Props {
  elevated?: boolean
  customerId: string
  open: boolean
  sourceTaskPublicId?: string | null
  dealJourneyPublicId?: string | null
  dealJourneyBindingMode?: 'auto' | 'explicit' | 'customer_only' | null
}

interface Emits {
  (e: 'update:open', value: boolean): void
  (e: 'success', completedTaskPublicId: string | null): void
}

type SubmitMode = 'activity' | 'activity_and_complete_tracking'

const props = withDefaults(defineProps<Props>(), {
  elevated: false,
  sourceTaskPublicId: null,
  dealJourneyPublicId: null,
  dealJourneyBindingMode: null,
})
const emit = defineEmits<Emits>()

// VeeValidate form setup
const { handleSubmit, resetForm, meta, errors } = useForm({
  validationSchema: schema,
  initialValues: { ...FOLLOW_UP_FORM_EMPTY_VALUES }
})

// Use useField for RadioGroup to handle type compatibility
const { value: methodValue, errorMessage: methodError } = useField<string>('method')

// State
const submittingMode = ref<SubmitMode | null>(null)

// Computed property for dialog visibility
const visible = computed({
  get: () => props.open,
  set: (val) => emit('update:open', val)
})
const submitting = computed(() => submittingMode.value !== null)
const isDirty = computed(() => meta.value.dirty)
const closeGuard = useDialogCloseGuard({
  isDirty,
  submitting,
  emitOpen: (open) => emit('update:open', open),
})
const canSubmitAndCompleteTracking = computed(() => {
  const taskPublicId = props.sourceTaskPublicId
  return taskPublicId !== null && taskPublicId !== undefined && taskPublicId.trim().length > 0
})

const validationErrorItems = computed(() => [
  { field: 'method', label: '活动类型', message: errors.value.method ?? '', targetId: 'follow-up-method-PHONE_FOLLOW_UP' },
  { field: 'content', label: '活动内容', message: errors.value.content ?? '', targetId: 'follow-up-content' },
  { field: 'next_follow_time', label: '下次跟进时间', message: errors.value.next_follow_time ?? '', targetId: 'follow-up-next-time' },
  { field: 'next_action', label: '下一步动作', message: errors.value.next_action ?? '', targetId: 'follow-up-next-action' },
].filter((item): item is { field: string; label: string; message: string; targetId: string } => item.message.length > 0))

async function focusFirstError(): Promise<void> {
  await nextTick()
  const firstError = validationErrorItems.value[0]
  if (firstError === undefined || typeof document === 'undefined') return

  const target = document.getElementById(firstError.targetId)
  if (!(target instanceof HTMLElement)) return
  target.scrollIntoView?.({ behavior: 'smooth', block: 'center' })
  target.focus({ preventScroll: true })
}

// Reset form when dialog opens
watch(() => props.open, (newOpen) => {
  if (!newOpen) {
    if (closeGuard.handleParentClose()) return
    return
  }

  if (newOpen) {
    resetForm({ values: { ...FOLLOW_UP_FORM_EMPTY_VALUES } })
    closeGuard.reset()
  }
})

function handleNextFollowTimeChange(
  handleChange: (value: string) => void,
  date: Date | null
): void {
  handleChange(date ? formatLocalDate(date) : '')
}

async function submitActivity(
  formValues: FollowUpFormValues,
  mode: SubmitMode,
): Promise<void> {
  const activity = {
    ...toFollowUpActivityPayload(formValues),
    ...(props.dealJourneyPublicId !== undefined && props.dealJourneyPublicId !== null && props.dealJourneyPublicId !== ''
      ? { deal_journey_public_id: props.dealJourneyPublicId }
      : {}),
    ...(props.dealJourneyBindingMode !== undefined && props.dealJourneyBindingMode !== null
      ? { deal_journey_binding_mode: props.dealJourneyBindingMode }
      : {}),
  }
  submittingMode.value = mode
  try {
    if (mode === 'activity_and_complete_tracking') {
      const taskPublicId = props.sourceTaskPublicId
      if (taskPublicId === null || taskPublicId === undefined || taskPublicId.trim().length === 0) {
        throw new Error('缺少要完成的追踪任务')
      }
      await customerActivityApi.createActivityAndCompleteTracking(props.customerId, taskPublicId, activity)
      toast.success('客户活动已添加，追踪已完成')
      emit('success', taskPublicId)
    } else {
      await customerActivityApi.createActivity(props.customerId, activity)
      toast.success('客户活动添加成功')
      emit('success', null)
    }
    closeGuard.approveClose()
    visible.value = false
  } catch {
    toast.error(mode === 'activity_and_complete_tracking' ? '提交并完成追踪失败' : '添加客户活动失败')
  } finally {
    submittingMode.value = null
  }
}

const onInvalidSubmit = (): void => {
  void focusFirstError()
}

const onSubmit = handleSubmit(
  async (formValues) => submitActivity(formValues, 'activity'),
  onInvalidSubmit
)
const submitAndCompleteTracking = handleSubmit(
  async (formValues) => submitActivity(formValues, 'activity_and_complete_tracking'),
  onInvalidSubmit
)

// Cancel operation
function handleCancel(): void {
  closeGuard.requestClose()
}

function handleOpenChange(open: boolean): void {
  closeGuard.handleOpenChange(open)
}
</script>

<template>
  <Dialog :open="props.open" @update:open="handleOpenChange">
    <DialogContent v-bind="elevated ? { elevated: true } : {}" class="follow-up-form-dialog flex flex-col">
      <DialogHeader class="shrink-0">
        <DialogTitle>添加客户跟进</DialogTitle>
        <DialogDescription class="sr-only">记录本次客户活动的详细信息</DialogDescription>
      </DialogHeader>

      <div class="follow-up-form-dialog__body flex-1">

      <form id="follow-up-form" class="space-y-4" @submit="onSubmit">
        <FormErrorSummary :items="validationErrorItems" />

        <!-- Follow-up Method (RadioGroup) -->
        <div class="grid gap-1">
          <p id="follow-up-method-label" class="flex h-5 items-center text-caption font-medium text-foreground">
            活动类型 <span class="text-danger" aria-hidden="true">*</span>
          </p>
          <SegmentedChoiceControl
            v-model="methodValue"
            :options="FOLLOW_UP_METHOD_OPTIONS"
            labelled-by="follow-up-method-label"
            id-prefix="follow-up-method"
            :invalid="Boolean(methodError)"
            described-by="follow-up-method-error"
            style="--segmented-choice-columns: 4;"
          />
          <p v-if="methodError" id="follow-up-method-error" class="m-0 text-caption font-medium text-danger" role="alert">{{ methodError }}</p>
        </div>

        <!-- Follow-up Content (Textarea, required) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="content">
          <TextareaField
            id="follow-up-content"
            :error="errorMessage ?? ''"
            :model-value="String(value ?? '')"
            label="活动内容"
            required
            :rows="6"
            placeholder="可直接粘贴跟进内容或完整会议纪要"
            control-class="resize-none"
            @update:model-value="handleChange"
          />
        </Field>

        <!-- Next Follow-up Time -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="next_follow_time">
          <DateField
            id="follow-up-next-time"
            :error="errorMessage ?? ''"
            :model-value="value ? new Date(value as string) : null"
            label="下次跟进时间（可选）"
            placeholder="如有安排再选，可留空"
            @update:model-value="(date: Date | null) => handleNextFollowTimeChange(handleChange, date)"
          />
        </Field>

        <!-- Next Action (Textarea) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="next_action">
          <TextareaField
            id="follow-up-next-action"
            :error="errorMessage ?? ''"
            :model-value="String(value ?? '')"
            label="下一步动作（可选）"
            :rows="2"
            placeholder="可留空；填写后自动生成待办"
            control-class="resize-none"
            @update:model-value="handleChange"
          />
        </Field>

        <!-- DialogFooter -->
        </form>
      </div>

        <DialogFooter class="follow-up-form-dialog__footer shrink-0 items-stretch sm:items-center sm:justify-between">
          <p class="m-0 min-w-0 flex-1 text-center text-caption text-muted-foreground sm:text-left" data-testid="follow-up-footer-hint">
            提交后后台自动触发更新「客户长期笔记」
          </p>
          <div class="flex shrink-0 items-center justify-end gap-space-2">
            <Button variant="outline" type="button" :disabled="submittingMode !== null" @click="handleCancel">
              取消
            </Button>
            <Button
              :variant="canSubmitAndCompleteTracking ? 'outline' : 'default'"
              type="submit"
              form="follow-up-form"
              :loading="submittingMode === 'activity'"
              :disabled="submittingMode !== null"
            >
              提交
            </Button>
            <Button
              v-if="canSubmitAndCompleteTracking"
              type="button"
              :loading="submittingMode === 'activity_and_complete_tracking'"
              :disabled="submittingMode !== null"
              @click="submitAndCompleteTracking"
            >
              提交并完成追踪
            </Button>
          </div>
        </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

<style lang="scss">
@use '@/styles/tokens.scss' as *;

/* 非 scoped：DialogContent 经 Portal 渲染，scoped data 属性不随 class 传递 */
.follow-up-form-dialog {
  display: flex;
  flex-direction: column;
  max-height: min(90vh, 90dvh);
  overflow: hidden;
}

.follow-up-form-dialog__body {
  display: flex;
  min-height: 0;
  flex-direction: column;
  gap: $space-4;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding-inline: calc(2px + 2px);
  scroll-padding-bottom: calc($space-6 + var(--safe-bottom));
}

.follow-up-form-dialog__footer {
  gap: $space-2;
  padding-top: $space-4;
  border-top: 1px solid hsl(var(--border));
}
</style>
