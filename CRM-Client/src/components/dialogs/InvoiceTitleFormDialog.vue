<script setup lang="ts">
/**
 * InvoiceTitleFormDialog.vue - 发票抬头表单对话框
 *
 * 用于创建/编辑客户发票抬头
 * 使用 VeeValidate + Zod 进行表单验证
 *
 * 技术栈：shadcn-vue + base.css 设计令牌
 */
import { ref, computed, watch } from 'vue'
import { Field, useForm, useField } from 'vee-validate'
import { toTypedSchema } from '@vee-validate/zod'
import { z } from 'zod'
import { toast } from 'vue-sonner'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Button } from '@/components/ui/button'
import {
  InputField,
  SegmentedChoiceControl,
} from '@/components/crmwolf'
import FeedbackAlert from '@/components/crmwolf/FeedbackAlert.vue'
import { handleApiError, parseDuplicateRecordError, type DuplicateRecordError } from '@/utils/errorHandler'
import { confirmDiscardChanges } from '@/utils/confirmDialog'
import { useDialogCloseGuard } from '@/composables/useDialogCloseGuard'
import type { FeedbackError } from '@/types/feedback'
import invoiceApi, {
  type InvoiceTitleResponse,
  type InvoiceTitleCreate,
  type InvoiceTitleUpdate,
  type TitleType
} from '@/api/invoice'

// ==================== Zod Schema ====================
const schema = toTypedSchema(
  z.object({
    title_type: z.enum(['COMPANY', 'PERSONAL']).default('COMPANY'),
    title: z.string().min(1, '请输入发票抬头名称').max(100, '名称不能超过100字'),
    taxpayer_id: z.string().min(1, '请输入税号').max(30, '税号不能超过30字'),
    bank_name: z.string().max(50, '银行名称不能超过50字').optional().or(z.literal('')),
    bank_account: z.string().max(30, '账号不能超过30字').optional().or(z.literal('')),
    address: z.string().max(200, '地址不能超过200字').optional().or(z.literal('')),
    phone: z.string().max(20, '电话不能超过20字').optional().or(z.literal(''))
  })
)

// ==================== Props & Emits ====================
interface Props {
  elevated?: boolean
  customerId: string
  open: boolean
  invoiceTitle?: InvoiceTitleResponse | null
  /** 重复时是否提供「打开已有抬头」；父组件须处理 open-existing。 */
  allowOpenExisting?: boolean
}

interface Emits {
  (e: 'update:open', value: boolean): void
  (e: 'success', invoiceTitle: InvoiceTitleResponse): void
  (e: 'open-existing', invoiceTitleId: number): void
}

const props = defineProps<Props>()
const emit = defineEmits<Emits>()

// ==================== VeeValidate Setup ====================
const { handleSubmit, resetForm, meta } = useForm({
  validationSchema: schema,
  initialValues: {
    title_type: 'COMPANY' as TitleType,
    title: '',
    taxpayer_id: '',
    bank_name: '',
    bank_account: '',
    address: '',
    phone: ''
  }
})

// Use useField for RadioGroup to handle type compatibility
const { value: titleTypeValue } = useField<TitleType>('title_type')

// ==================== State ====================
const submitting = ref(false)
const duplicate = ref<DuplicateRecordError | null>(null)
const duplicateFeedback = computed<FeedbackError | null>(() =>
  duplicate.value === null
    ? null
    : { title: '开票抬头重复', description: duplicate.value.detail, kind: 'conflict' }
)

// ==================== Computed ====================
const isEdit = computed(() => !!props.invoiceTitle)

const visible = computed({
  get: () => props.open,
  set: (val) => emit('update:open', val)
})
const isDirty = computed(() => meta.value.dirty)

const closeGuard = useDialogCloseGuard({
  isDirty,
  submitting,
  emitOpen: (open) => emit('update:open', open),
})

const titleTypeOptions = [
  { value: 'COMPANY', label: '企业', tone: 'primary' as const },
  { value: 'PERSONAL', label: '个人', tone: 'success' as const },
]

watch(() => props.open, (newOpen) => {
  if (!newOpen) {
    if (closeGuard.handleParentClose()) return
    return
  }

  if (newOpen) {
    closeGuard.reset()
    duplicate.value = null
    if (props.invoiceTitle) {
      // Edit mode: populate form
      resetForm({
        values: {
          title_type: props.invoiceTitle.title_type,
          title: props.invoiceTitle.title,
          taxpayer_id: props.invoiceTitle.taxpayer_id,
          bank_name: props.invoiceTitle.bank_name ?? '',
          bank_account: props.invoiceTitle.bank_account ?? '',
          address: props.invoiceTitle.address ?? '',
          phone: props.invoiceTitle.phone ?? ''
        }
      })
    } else {
      // Create mode: reset form
      resetForm({
        values: {
          title_type: 'COMPANY',
          title: '',
          taxpayer_id: '',
          bank_name: '',
          bank_account: '',
          address: '',
          phone: ''
        }
      })
    }
  }
})

// ==================== Methods ====================
const onSubmit = handleSubmit(async (formValues) => {
  submitting.value = true
  duplicate.value = null
  try {
    const data: InvoiceTitleCreate | InvoiceTitleUpdate = {
      title_type: formValues.title_type,
      title: formValues.title,
      taxpayer_id: formValues.taxpayer_id,
      bank_name: formValues.bank_name ?? null,
      bank_account: formValues.bank_account ?? null,
      address: formValues.address ?? null,
      phone: formValues.phone ?? null
    }

    const savedInvoiceTitle = isEdit.value && props.invoiceTitle
      ? await invoiceApi.updateInvoiceTitle(props.invoiceTitle.id, data as InvoiceTitleUpdate)
      : await invoiceApi.createInvoiceTitle(props.customerId, data as InvoiceTitleCreate)

    toast.success(isEdit.value ? '发票抬头更新成功' : '发票抬头创建成功')
    closeGuard.approveClose()
    visible.value = false
    emit('success', savedInvoiceTitle)
  } catch (error) {
    duplicate.value = parseDuplicateRecordError(error)
    if (duplicate.value === null) {
      handleApiError(error, isEdit.value ? '更新发票抬头' : '创建发票抬头')
    }
  } finally {
    submitting.value = false
  }
})

async function openExisting(invoiceTitleId: number): Promise<void> {
  if (isDirty.value && !(await confirmDiscardChanges('close'))) return
  closeGuard.approveClose()
  visible.value = false
  emit('open-existing', invoiceTitleId)
}

function handleCancel(): void {
  closeGuard.requestClose()
}

function handleOpenChange(open: boolean): void {
  closeGuard.handleOpenChange(open)
}
</script>

<template>
  <Dialog :open="props.open" @update:open="handleOpenChange">
    <DialogContent v-bind="elevated ? { elevated: true } : {}" class="invoice-title-form-dialog">
      <DialogHeader>
        <DialogTitle>{{ isEdit ? '编辑发票抬头' : '新建发票抬头' }}</DialogTitle>
      </DialogHeader>

      <div class="invoice-title-form-dialog__body">

      <FeedbackAlert :error="duplicateFeedback" density="compact">
        <template v-if="duplicate !== null && allowOpenExisting" #actions>
          <Button type="button" variant="outline" size="sm" @click="openExisting(duplicate.existingId)">
            打开已有抬头
          </Button>
        </template>
      </FeedbackAlert>

      <form id="invoice-title-form" class="space-y-4" @submit="onSubmit">
        <!-- Title Type -->
        <div class="grid gap-1">
          <Label id="invoice-title-type-label" class="flex h-5 items-center text-caption font-medium text-foreground">
            类型 <span class="text-danger" aria-hidden="true">*</span>
          </Label>
          <SegmentedChoiceControl
            v-model="titleTypeValue"
            :options="titleTypeOptions"
            labelled-by="invoice-title-type-label"
            id-prefix="invoice-title-type"
          />
        </div>

        <!-- Title Name (required) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="title">
          <InputField
            id="invoice-title-name"
            :error="errorMessage ?? ''"
            :model-value="String(value ?? '')"
            label="发票抬头"
            required
            placeholder="请输入发票抬头名称"
            @update:model-value="handleChange"
          />
        </Field>

        <!-- Taxpayer ID (required) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="taxpayer_id">
          <InputField
            id="invoice-title-taxpayer-id"
            :error="errorMessage ?? ''"
            :model-value="String(value ?? '')"
            label="税号"
            required
            placeholder="请输入纳税人识别号"
            @update:model-value="handleChange"
          />
        </Field>

        <!-- Bank Name -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="bank_name">
          <InputField
            id="invoice-title-bank-name"
            :error="errorMessage ?? ''"
            :model-value="String(value ?? '')"
            label="开户银行"
            placeholder="请输入开户银行名称"
            @update:model-value="handleChange"
          />
        </Field>

        <!-- Bank Account -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="bank_account">
          <InputField
            id="invoice-title-bank-account"
            :error="errorMessage ?? ''"
            :model-value="String(value ?? '')"
            label="银行账号"
            placeholder="请输入银行账号"
            @update:model-value="handleChange"
          />
        </Field>

        <!-- Address -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="address">
          <InputField
            id="invoice-title-address"
            :error="errorMessage ?? ''"
            :model-value="String(value ?? '')"
            label="地址"
            placeholder="请输入注册地址"
            @update:model-value="handleChange"
          />
        </Field>

        <!-- Phone -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="phone">
          <InputField
            id="invoice-title-phone"
            :error="errorMessage ?? ''"
            :model-value="String(value ?? '')"
            label="电话"
            placeholder="请输入电话号码"
            @update:model-value="handleChange"
          />
        </Field>

        <!-- DialogFooter -->
        </form>
      </div>

        <DialogFooter class="invoice-title-form-dialog__footer">
          <Button variant="outline" type="button" :disabled="submitting" @click="handleCancel">
            取消
          </Button>
          <Button type="submit" form="invoice-title-form" :loading="submitting">
            确定
          </Button>
        </DialogFooter>
    </DialogContent>
  </Dialog>

</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;
</style>

<style lang="scss">
@use '@/styles/tokens.scss' as *;

/* 非 scoped：DialogContent 经 Portal 渲染，scoped data 属性不随 class 传递 */
.invoice-title-form-dialog {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  max-height: min(90vh, 90dvh);
  overflow: hidden;
}

.invoice-title-form-dialog__body {
  display: flex;
  min-height: 0;
  flex-direction: column;
  gap: $space-4;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding-inline: calc(2px + 2px);
  scroll-padding-bottom: calc($space-6 + var(--safe-bottom));
}

.invoice-title-form-dialog__footer {
  gap: $space-2;
  padding-top: $space-4;
  border-top: 1px solid hsl(var(--border));
}
</style>
