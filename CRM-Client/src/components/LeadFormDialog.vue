<script setup lang="ts">
import { ref, computed, watch, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { Field, Form, type GenericObject } from 'vee-validate'
import { toast } from 'vue-sonner'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import {
  DataViewStatePanel,
  InputField,
  ProductIntentPicker,
  SelectField,
} from '@/components/crmwolf'
import { leadApi, type LeadCreate, type LeadDetail, type LeadUpdate } from '@/api/lead'
import { leadSchema, type LeadForm } from '@/schemas/lead-form'
import { useAcquisitionSourceOptions } from '@/composables/useAcquisitionSourceOptions'
import { productPublicIdFromIntent } from '@/utils/productIntent'
import { useDialogCloseGuard } from '@/composables/useDialogCloseGuard'
import {
  createCommandRequestOptions,
  isNetworkOrTimeoutError,
  operationIdFromError,
  pollCommandStatus,
  reusedOperationIdFromError,
  type CommandExecutionResponse,
  type CommandRequestOptions,
} from '@/api/command'
import { handleOutcomeUnknown, isOutcomeUnknown, reportReusedOperation, type ReusedOperationRecord } from '@/utils/errorHandler'

interface Props {
  open: boolean
  mode: 'create' | 'edit'
  leadId?: string | undefined
  /** Optional prefetched detail keeps edit opening synchronous and avoids a loading-layout jump. */
  lead?: LeadDetail | null
}

interface Emits {
  (e: 'update:open', value: boolean): void
  (e: 'success'): void
}

const props = defineProps<Props>()
const emit = defineEmits<Emits>()

// 状态
const submitting = ref(false)
const loading = ref(props.open && props.mode === 'edit' && props.lead?.id !== props.leadId)
const initialValues = ref<Partial<LeadForm>>({})
/** Exposed slice of the vee-validate `<Form>` instance this dialog reads. */
interface LeadFormInstance {
  meta: { dirty: boolean }
}
const formRef = ref<LeadFormInstance | null>(null)
let loadRequestId = 0
/** 新建线索的命令标识：结果未知时留着它查结果，同一个键重试不会建第二条。 */
const createCommandOptions = ref<CommandRequestOptions | null>(null)
const router = useRouter()

/** 那一次提交建成的线索：提示里叫它的名字，「查看」打开线索列表（线索没有独立的详情地址）。 */
function leadCreatedRecord(data: unknown): ReusedOperationRecord {
  const name = typeof data === 'object' && data !== null && 'lead_name' in data ? data.lead_name : undefined
  return {
    name: typeof name === 'string' && name.trim() !== '' ? name : '一条线索',
    href: router.resolve({ name: 'Leads' }).href,
  }
}

// 计算属性
const isDirty = computed(() => formRef.value?.meta.dirty === true)
const closeGuard = useDialogCloseGuard({
  isDirty,
  submitting,
  emitOpen: (open) => emit('update:open', open),
})

interface CreateRecovery {
  succeeded: boolean
  keepCommand: boolean
}

function commandErrorMessage(error: Record<string, unknown> | null | undefined): string {
  const message = error?.['message']
  return typeof message === 'string' && message.length > 0 ? message : '请稍后重试'
}

/** 断网、超时或服务端说结果待确认时，只按操作号查结果，不重新提交。 */
async function recoverLeadCreate(options: CommandRequestOptions): Promise<CreateRecovery> {
  try {
    const result: CommandExecutionResponse = await pollCommandStatus(options.operationId ?? '', {
      attempts: 8,
      intervalMs: 500,
    })
    if (result.status === 'SUCCEEDED') return { succeeded: true, keepCommand: false }
    if (result.status === 'PENDING' || result.status === 'UNKNOWN') {
      handleOutcomeUnknown('新建线索')
      return { succeeded: false, keepCommand: true }
    }
    toast.error('线索创建失败', { description: commandErrorMessage(result.error) })
    return { succeeded: false, keepCommand: false }
  } catch {
    handleOutcomeUnknown('新建线索')
    return { succeeded: false, keepCommand: true }
  }
}

const {
  formSelectOptions: sourceOptions,
  loadFormOptions,
  ensureOption,
} = useAcquisitionSourceOptions()

const companyScaleOptions: { value: NonNullable<LeadForm['company_scale']>; label: string }[] = [
  { value: '1-50人', label: '1-50人' },
  { value: '51-200人', label: '51-200人' },
  { value: '201-500人', label: '201-500人' },
  { value: '501-1000人', label: '501-1000人' },
  { value: '1000人以上', label: '1000人以上' }
]

function applyLeadDetail(lead: LeadDetail): void {
  ensureOption(lead.source_info)
  initialValues.value = {
    lead_name: lead.lead_name,
    source_public_id: lead.source_info?.public_id ?? '',
    product_public_id: productPublicIdFromIntent(lead),
    city: lead.city,
    company_scale: lead.company_scale as LeadForm['company_scale'] | undefined,
    contact_name: lead.contact_name,
    contact_phone: lead.contact_phone
  }
}

// 编辑模式：优先消费父层预加载的详情，避免弹窗打开后再经历空表单/加载态切换。
watch([
  (): boolean => props.open,
  (): string | undefined => props.leadId,
  (): 'create' | 'edit' => props.mode,
  (): LeadDetail | null | undefined => props.lead,
], async ([open, leadId, mode, prefetchedLead], previous): Promise<void> => {
  const requestId = ++loadRequestId
  const wasOpen = previous?.[0] === true

  if (!open) {
    loading.value = false
    if (wasOpen) closeGuard.handleParentClose()
    return
  }

  if (!wasOpen) closeGuard.reset()

  if (mode === 'create') {
    loading.value = false
    createCommandOptions.value = null
    void loadFormOptions()
    return
  }

  if (leadId === undefined || leadId === null) {
    loading.value = false
    return
  }

  if (prefetchedLead !== null && prefetchedLead !== undefined && prefetchedLead.id === leadId) {
    applyLeadDetail(prefetchedLead)
    loading.value = false
    // The selected source is already ensured above; options can load without blocking first paint.
    void loadFormOptions()
    return
  }

  // Set this before the first await so the dialog can never paint an empty edit form.
  loading.value = true
  try {
    const [lead] = await Promise.all([
      leadApi.getLeadDetail(leadId),
      loadFormOptions(),
    ])
    if (requestId !== loadRequestId) return
    applyLeadDetail(lead)
  } catch {
    if (requestId !== loadRequestId) return
    toast.error('加载线索详情失败')
    closeGuard.approveClose()
    emit('update:open', false)
  } finally {
    if (requestId === loadRequestId) loading.value = false
  }
}, { immediate: true })

// 表单提交处理
const handleSubmit = async (values: GenericObject): Promise<void> => {
  submitting.value = true
  try {
    const formData = values as LeadForm
    const payload: LeadCreate = {
      lead_name: formData.lead_name,
      source_public_id: formData.source_public_id,
      product_public_id: formData.product_public_id,
      city: formData.city,
      contact_name: formData.contact_name,
      contact_phone: formData.contact_phone,
      ...(formData.company_scale !== undefined ? { company_scale: formData.company_scale } : {})
    }

    let succeeded = false
    if (props.mode === 'create') {
      const options = createCommandOptions.value ?? createCommandRequestOptions()
      createCommandOptions.value = options
      let keepCommand = true
      try {
        const result = await leadApi.createLead(payload, options)
        succeeded = result.status === 'SUCCEEDED'
        if (result.status === 'PENDING' || result.status === 'UNKNOWN') {
          const recovery = await recoverLeadCreate(options)
          succeeded = recovery.succeeded
          keepCommand = recovery.keepCommand
        } else if (!succeeded) {
          // 确定失败：服务端给的原因原样给销售，改完可以重新提交。
          toast.error('线索创建失败', { description: commandErrorMessage(result.error) })
          keepCommand = false
        }
      } catch (error: unknown) {
        const reusedOperationId = reusedOperationIdFromError(error)
        if (reusedOperationId !== null) {
          if (await reportReusedOperation(reusedOperationId, leadCreatedRecord)) {
            // 那一条已经创建，这次改过的内容留在表单里；下一次按新的操作提交。
            createCommandOptions.value = null
          } else {
            // 那一条暂时读不到：结果仍未知，操作号留着，下一次同号提交会被再次指回那一条。
            handleOutcomeUnknown('新建线索')
          }
          return
        }
        const operationId = operationIdFromError(error)
        if (isNetworkOrTimeoutError(error) || operationId !== null || isOutcomeUnknown(error)) {
          const recovery = await recoverLeadCreate(operationId === null ? options : { ...options, operationId })
          succeeded = recovery.succeeded
          keepCommand = recovery.keepCommand
        } else {
          // 服务端明确拒绝：操作号留着。上一次若已落地，改完再提会被指回那一次的结果；没有记录就是新的一次提交。
          throw error
        }
      }
      if (!succeeded) {
        // 结果未知时弹窗留着、内容都在，下次重试用同一个键；只有服务端记下确定失败才换新的一次提交。
        if (!keepCommand) createCommandOptions.value = null
        return
      }
      toast.success('线索创建成功')
    } else if (props.leadId !== undefined) {
      await leadApi.updateLead(props.leadId, payload satisfies LeadUpdate)
      toast.success('线索更新成功')
    }


    closeGuard.approveClose()
    emit('update:open', false)
    emit('success')
  } catch {
    toast.error(props.mode === 'create' ? '创建线索失败' : '更新线索失败')

    // UX 优化：Focus Management - 提交失败后自动聚焦第一个错误字段
    nextTick(() => {
      const errorElement = document.querySelector('[aria-invalid="true"]') as HTMLInputElement
      if (errorElement !== null && errorElement !== undefined) {
        errorElement.focus()
      }
    })
  } finally {
    submitting.value = false
  }
}

// 取消操作（UX 优化：Escape Route）
const handleCancel = (): void => {
  closeGuard.requestClose()
}
</script>

<template>
  <Dialog :open="props.open" @update:open="closeGuard.handleOpenChange">
    <DialogContent size="lg" class="lead-form-dialog">
      <DialogHeader>
        <DialogTitle>{{ mode === 'create' ? '新建线索' : '编辑线索' }}</DialogTitle>
      </DialogHeader>

      <div class="lead-form-dialog__body">
        <DataViewStatePanel v-if="loading" state="loading" loading-type="list" />

        <Form
          v-else
          id="lead-form"
          ref="formRef"
          :schema="leadSchema"
          :initial-values="initialValues"
          @submit="handleSubmit"
        >
          <!-- 基本信息 Section -->
          <div class="space-y-4">
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <!-- 线索名称 -->
            <Field v-slot="{ value, handleChange, errorMessage }" name="lead_name">
              <InputField
                id="lead-name"
                :error="errorMessage ?? ''"
                :model-value="String(value ?? '')"
                label="线索名称"
                required
                autocomplete="organization"
                placeholder="请输入线索名称"
                @update:model-value="handleChange"
              />
            </Field>

            <!-- 线索来源 -->
            <Field v-slot="{ value, handleChange, errorMessage }" name="source_public_id">
              <SelectField
                id="lead-source"
                :error="errorMessage ?? ''"
                :model-value="String(value ?? '')"
                label="线索来源"
                required
                :options="sourceOptions"
                placeholder="请选择来源"
                @update:model-value="handleChange"
              />
            </Field>

            <!-- 意向产品：分段选择需要整行宽度，避免挤在半列里溢出 -->
            <Field v-slot="{ value, handleChange, errorMessage }" name="product_public_id">
              <div class="grid gap-1 sm:col-span-2">
                <ProductIntentPicker
                  :model-value="String(value ?? '')"
                  id-prefix="lead-product"
                  :invalid="Boolean(errorMessage)"
                  @update:model-value="handleChange"
                />
                <p v-if="errorMessage" id="lead-product-error" class="m-0 text-caption font-medium text-danger" role="alert">{{ errorMessage }}</p>
              </div>
            </Field>

            <!-- 所在城市 -->
            <Field v-slot="{ value, handleChange, errorMessage }" name="city">
              <InputField
                id="lead-city"
                :error="errorMessage ?? ''"
                :model-value="String(value ?? '')"
                label="所在城市"
                required
                autocomplete="address-level2"
                placeholder="请输入城市"
                @update:model-value="handleChange"
              />
            </Field>

            <!-- 公司规模 -->
            <Field v-slot="{ value, handleChange, errorMessage }" name="company_scale">
              <SelectField
                id="lead-company-scale"
                :error="errorMessage ?? ''"
                :model-value="String(value ?? '')"
                label="公司规模"
                :options="companyScaleOptions"
                placeholder="请选择规模"
                @update:model-value="handleChange"
              />
            </Field>

            <!-- 联系人姓名 -->
            <Field v-slot="{ value, handleChange, errorMessage }" name="contact_name">
              <InputField
                id="lead-contact-name"
                :error="errorMessage ?? ''"
                :model-value="String(value ?? '')"
                label="联系人姓名"
                required
                autocomplete="name"
                placeholder="请输入联系人姓名"
                @update:model-value="handleChange"
              />
            </Field>

            <!-- 联系电话（UX 优化：Input Types） -->
            <Field v-slot="{ value, handleChange, errorMessage }" name="contact_phone">
              <InputField
                id="lead-contact-phone"
                :error="errorMessage ?? ''"
                :model-value="String(value ?? '')"
                label="联系电话"
                required
                type="tel"
                autocomplete="tel"
                placeholder="请输入联系电话"
                @update:model-value="handleChange"
              />
            </Field>
          </div>
        </div>
        </Form>
      </div>

      <DialogFooter class="lead-form-dialog__footer">
        <Button variant="outline" type="button" @click="handleCancel">
          取消
        </Button>
        <Button type="submit" form="lead-form" :loading="submitting" :disabled="loading">
          {{ mode === 'create' ? '创建' : '保存' }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

<style lang="scss">
@use '@/styles/tokens.scss' as *;

/* 非 scoped：DialogContent 经 Portal 渲染，scoped data 属性不随 class 传递 */
.lead-form-dialog {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  max-height: min(90vh, 90dvh);
  overflow: hidden;
}

.lead-form-dialog__body {
  display: flex;
  min-height: 0;
  flex-direction: column;
  gap: $space-4;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding-inline: calc(2px + 2px);
  scroll-padding-bottom: calc($space-6 + var(--safe-bottom));
}

.lead-form-dialog__footer {
  gap: $space-2;
  padding-top: $space-4;
  border-top: 1px solid hsl(var(--border));
}
</style>
