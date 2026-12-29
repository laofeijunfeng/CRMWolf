<script setup lang="ts">
/**
 * Desktop inline composer for 客户动态: a one-line prompt that expands in place into the
 * follow-up form (same validation and payload as `FollowUpFormDialog`) plus an optional
 * business-journey link. 「自动关联」 sends no journey so the server infers the customer's
 * only in-progress journey.
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ChevronDown, Plus } from 'lucide-vue-next'
import { Field, useField, useForm } from 'vee-validate'
import { toTypedSchema } from '@vee-validate/zod'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { DateField, FormCollapsibleSection, TextareaField } from '@/components/crmwolf'
import FollowUpPrinciplesHint from '@/components/dialogs/FollowUpPrinciplesHint.vue'
import {
  FOLLOW_UP_FORM_EMPTY_VALUES,
  FOLLOW_UP_METHOD_OPTIONS,
  FollowUpFormSchema,
  toFollowUpActivityPayload
} from '@/components/dialogs/followUpForm'
import customerActivityApi from '@/api/customerActivity'
import type { DealJourney } from '@/schemas/dealJourney'
import { confirmDiscardChanges } from '@/utils/confirmDialog'
import { formatLocalDate } from '@/utils/format'

const props = defineProps<{
  customerId: string
  journeys: Pick<DealJourney, 'public_id' | 'name'>[]
}>()

const emit = defineEmits<{
  success: []
  'dirty-change': [dirty: boolean]
}>()

/** Select sentinel for 「自动关联」; journey public ids are `djy_…`, so it cannot collide. */
const AUTO_JOURNEY = 'auto'
const CONTENT_ID = 'timeline-quick-input-content'
const PRIMARY_METHODS = ['PHONE_FOLLOW_UP', 'WECHAT_FOLLOW_UP', 'ONLINE_MEETING', 'VISIT_FOLLOW_UP']
const primaryMethodOptions = FOLLOW_UP_METHOD_OPTIONS
  .filter((option) => PRIMARY_METHODS.includes(option.value))
  .sort((a, b) => PRIMARY_METHODS.indexOf(a.value) - PRIMARY_METHODS.indexOf(b.value))
const moreMethodOptions = FOLLOW_UP_METHOD_OPTIONS.filter((option) => !PRIMARY_METHODS.includes(option.value))

// Fields unmount when the composer collapses; keep the form as the single owner of the draft so a
// collapse-after-reset does not leave unset paths that read as dirty.
const { handleSubmit, resetForm, meta, values } = useForm({
  validationSchema: toTypedSchema(FollowUpFormSchema),
  initialValues: { ...FOLLOW_UP_FORM_EMPTY_VALUES },
  keepValuesOnUnmount: true
})
const { value: methodValue, errorMessage: methodError } = useField<string>('method')

const expanded = ref(false)
const nextStepOpen = ref(false)
const journeyId = ref(AUTO_JOURNEY)
const submitting = ref(false)

const selectedMoreMethod = computed(() => moreMethodOptions.find((option) => option.value === methodValue.value))
const nextStepFilledCount = computed(() =>
  [values.next_follow_time, values.next_action].filter((value) => (value ?? '').trim() !== '').length
)
const isDirty = computed(() => meta.value.dirty || journeyId.value !== AUTO_JOURNEY)

// The host mirrors this flag and may unmount the composer in the same flush as a reset (the sheet
// swaps an empty timeline for a skeleton while it reloads after a save). A deferred emit would be
// dropped with the instance and leave the host asking to discard a draft that no longer exists.
watch(isDirty, (dirty) => emit('dirty-change', dirty), { flush: 'sync' })
// Still needed for a draft that is open when the composer goes away (leaving after 放弃更改, close).
onBeforeUnmount(() => {
  if (isDirty.value) emit('dirty-change', false)
})

const resetComposer = (): void => {
  resetForm({ values: { ...FOLLOW_UP_FORM_EMPTY_VALUES } })
  journeyId.value = AUTO_JOURNEY
  nextStepOpen.value = false
  expanded.value = false
}

// A draft belongs to one customer; never carry it over to the next one.
watch(() => props.customerId, resetComposer)

const expand = async (method?: string): Promise<void> => {
  if (method !== undefined) methodValue.value = method
  expanded.value = true
  await nextTick()
  document.getElementById(CONTENT_ID)?.focus()
}

const handleCancel = async (): Promise<void> => {
  if (submitting.value) return
  if (isDirty.value && !(await confirmDiscardChanges('close'))) return
  resetComposer()
}

const onSubmit = handleSubmit(
  async (formValues) => {
    submitting.value = true
    try {
      await customerActivityApi.createActivity(props.customerId, {
        ...toFollowUpActivityPayload(formValues),
        deal_journey_public_id: journeyId.value === AUTO_JOURNEY ? null : journeyId.value
      })
      toast.success('客户活动添加成功')
      resetComposer()
      emit('success')
    } catch {
      toast.error('添加客户活动失败')
    } finally {
      submitting.value = false
    }
  },
  ({ errors }) => {
    // The next-step fields live in a collapsible section; reveal it so its error is visible.
    if (errors.next_action !== undefined || errors.next_follow_time !== undefined) nextStepOpen.value = true
  }
)

const submitShortcut = (): void => {
  if (!submitting.value) void onSubmit()
}

defineExpose({ expand })
</script>

<template>
  <div
    v-if="!expanded"
    class="timeline-quick-input timeline-quick-input--collapsed"
    data-testid="timeline-quick-input"
  >
    <button
      type="button"
      class="timeline-quick-input__prompt"
      data-testid="timeline-quick-input-open"
      @click="expand()"
    >
      <span class="timeline-quick-input__plus" aria-hidden="true"><Plus /></span>
      <span class="timeline-quick-input__placeholder">记录一条客户跟进…</span>
    </button>
    <div class="timeline-quick-input__chips" role="group" aria-label="按类型记录跟进">
      <Button
        v-for="option in primaryMethodOptions"
        :key="option.value"
        type="button"
        variant="outline"
        class="rounded-pill"
        :data-testid="`timeline-quick-input-start-${option.value}`"
        @click="expand(option.value)"
      >
        {{ option.label }}
      </Button>
    </div>
  </div>

  <form
    v-else
    class="timeline-quick-input timeline-quick-input--expanded"
    data-testid="timeline-quick-input"
    aria-label="记录客户跟进"
    @submit="onSubmit"
    @keydown.meta.enter.prevent="submitShortcut"
    @keydown.ctrl.enter.prevent="submitShortcut"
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
        :rows="4"
        placeholder="可直接粘贴跟进内容或完整会议纪要"
        control-class="resize-none"
        @update:model-value="handleChange"
      />
    </Field>

    <FormCollapsibleSection
      :open="nextStepOpen"
      title="下一步（可选）"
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
          label="下次跟进时间"
          placeholder="如有下一步安排，请选择时间"
          @update:model-value="(date: Date | null) => handleChange(date ? formatLocalDate(date) : '')"
        />
      </Field>
      <Field v-slot="{ value, handleChange, errorMessage }" name="next_action">
        <TextareaField
          id="timeline-quick-input-next-action"
          :error="errorMessage ?? ''"
          :model-value="String(value ?? '')"
          label="下一步动作"
          :rows="2"
          placeholder="请输入下一步动作"
          control-class="resize-none"
          @update:model-value="handleChange"
        />
      </Field>
    </FormCollapsibleSection>

    <div class="timeline-quick-input__footer">
      <Select
        v-if="journeys.length > 0"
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
          <SelectItem v-for="journey in journeys" :key="journey.public_id" :value="journey.public_id">
            {{ journey.name }}
          </SelectItem>
        </SelectContent>
      </Select>
      <div class="timeline-quick-input__actions">
        <Button type="button" variant="outline" size="sm" :disabled="submitting" @click="handleCancel">
          取消
        </Button>
        <Button
          type="submit"
          size="sm"
          :loading="submitting"
          aria-keyshortcuts="Meta+Enter Control+Enter"
          data-testid="timeline-quick-input-save"
        >
          保存
          <kbd class="timeline-quick-input__shortcut" aria-hidden="true">⌘↵</kbd>
        </Button>
      </div>
    </div>
  </form>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.timeline-quick-input {
  border: 1px solid var(--hairline);
  border-radius: var(--radius-lg);
  background: hsl(var(--card));
}

// 手机：折叠态透明
.timeline-quick-input--collapsed {
  display: flex;
  align-items: center;
  gap: $space-2;
  padding: $space-2;
  border: 0;
  background: transparent;
}

// 桌面（图 68）：浅底一条 44px 的输入条，类型按钮是 --muted 底的描边小按钮（32px / 10px 圆角）
@media (min-width: $bp-sm) {
  .timeline-quick-input--collapsed {
    gap: $space-3;
    height: 44px;
    padding: 0 $space-2 0 $space-3;
    border-radius: var(--radius-lg);
    background: var(--surface-inset);
  }

  .timeline-quick-input--collapsed :deep(.timeline-quick-input__chips > button) {
    height: var(--control-h-md);
    padding: 0 $space-3;
    border: 0;
    border-radius: var(--radius-md);
    background: hsl(var(--muted));
    color: hsl(var(--foreground));
    font-size: var(--font-size-body);
    line-height: var(--line-height-body);
  }
}

.timeline-quick-input--expanded {
  display: grid;
  gap: $space-3;
  padding: $space-3;
  border-color: hsl(var(--ring) / 0.45);
  box-shadow: var(--shadow-1);
}

.timeline-quick-input__prompt {
  display: flex;
  flex: 1;
  align-items: center;
  gap: $space-2;
  min-width: 0;
  border: 0;
  border-radius: var(--radius-md);
  background: none;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-body);
  text-align: left;
  cursor: text;
}

.timeline-quick-input__plus {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: hsl(var(--primary));
  color: hsl(var(--primary-foreground));

  svg {
    width: 14px;
    height: 14px;
  }
}

.timeline-quick-input__placeholder {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

// 桌面（图 68）：类型按钮靠右，和左侧的「记录一条客户跟进…」同一行
@media (min-width: $bp-sm) {
  .timeline-quick-input--collapsed .timeline-quick-input__chips {
    margin-left: auto;
  }
}

.timeline-quick-input__chips {
  display: flex;
  flex-wrap: wrap;
  gap: $space-1;
}

.timeline-quick-input__header,
.timeline-quick-input__footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
}

.timeline-quick-input__error {
  margin: 0;
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  font-size: var(--font-size-caption);
  font-weight: 500;
}

.timeline-quick-input__journey {
  width: 220px;
  max-width: 100%;
}

.timeline-quick-input__actions {
  display: flex;
  gap: $space-2;
  margin-left: auto;
}

.timeline-quick-input__shortcut {
  font-family: inherit;
  font-size: var(--font-size-caption);
  opacity: 0.7;
}

:deep(.timeline-quick-input__next) {
  display: grid;
  gap: $space-3;
  padding-top: $space-2;
}
</style>
