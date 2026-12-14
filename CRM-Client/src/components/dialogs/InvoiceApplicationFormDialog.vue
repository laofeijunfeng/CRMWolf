<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import contractApi, { type ContractListResponse } from '@/api/contract'
import customerApi, { type CustomerResponse } from '@/api/customer'
import invoiceApi, {
  type InvoiceApplicationCreate,
  type InvoiceApplicationResponse,
  type InvoiceApplicationUpdate,
  type InvoiceTitleResponse,
  type InvoiceType,
} from '@/api/invoice'
import paymentApi, { type PaymentPlanResponse } from '@/api/payment'
import approvalGenericApi from '@/api/approvalGeneric'
import { handleApiError } from '@/utils/errorHandler'
import { useDialogCloseGuard } from '@/composables/useDialogCloseGuard'
import { formatCurrency } from '@/utils/format'
import { normalizePaginatedResponse } from '@/types/pagination'
import InvoiceTypeSegmentedControl from '@/components/invoice/InvoiceTypeSegmentedControl.vue'
import InvoiceTitleFormDialog from '@/components/dialogs/InvoiceTitleFormDialog.vue'
import {
  CopyableText,
  InputField,
  SearchableSelectField,
  SelectField,
  SelectionSummary,
  TextareaField,
} from '@/components/crmwolf'

interface FixedCustomer {
  id: string
  account_name: string
}

interface Props {
  elevated?: boolean
  open: boolean
  mode: 'create' | 'edit'
  application?: InvoiceApplicationResponse | null
  fixedCustomer?: FixedCustomer | null
  fixedInvoiceTitle?: InvoiceTitleResponse | null
  fixedContractId?: number | null
  canCreateInvoiceTitle?: boolean
}

interface Emits {
  (event: 'update:open', value: boolean): void
  (event: 'success'): void
}

interface InvoiceApplicationForm {
  customerId: string
  contractId: string
  paymentPlanId: string
  invoiceTitleId: string
  invoiceType: InvoiceType
  invoiceAmount: string
  remark: string
}

interface InvoiceApplicationFormErrors {
  customerId: string
  contractId: string
  paymentPlanId: string
  invoiceTitleId: string
  invoiceAmount: string
}

const props = withDefaults(defineProps<Props>(), {
  application: null,
  fixedCustomer: null,
  fixedInvoiceTitle: null,
  fixedContractId: null,
  canCreateInvoiceTitle: false,
})
const emit = defineEmits<Emits>()

const customers = ref<CustomerResponse[]>([])
const contracts = ref<ContractListResponse[]>([])
const paymentPlans = ref<PaymentPlanResponse[]>([])
const invoiceTitles = ref<InvoiceTitleResponse[]>([])
const loadingCustomers = ref(false)
const loadingContracts = ref(false)
const loadingPaymentPlans = ref(false)
const loadingInvoiceTitles = ref(false)
const submitting = ref(false)
const customerSearchKeyword = ref('')
const invoiceTitleDialogOpen = ref(false)

const form = reactive<InvoiceApplicationForm>({
  customerId: '',
  contractId: '',
  paymentPlanId: '',
  invoiceTitleId: '',
  invoiceType: 'VAT_SPECIAL',
  invoiceAmount: '',
  remark: '',
})

const initialForm = ref<InvoiceApplicationForm>({ ...form })

const errors = reactive<InvoiceApplicationFormErrors>({
  customerId: '',
  contractId: '',
  paymentPlanId: '',
  invoiceTitleId: '',
  invoiceAmount: '',
})

const visible = computed({
  get: (): boolean => props.open,
  set: (value: boolean): void => emit('update:open', value),
})

const isCreateMode = computed<boolean>(() => props.mode === 'create')
const isRejectedEditMode = computed<boolean>(() => !isCreateMode.value && props.application?.status === 'REJECTED')
const hasFixedCustomer = computed<boolean>(() => props.fixedCustomer !== null)
const hasFixedInvoiceTitle = computed<boolean>(() => props.fixedInvoiceTitle !== null)
const hasFixedContract = computed<boolean>(() => props.fixedContractId !== null)
const hasFormChanges = computed<boolean>(() => {
  return Object.keys(form).some((key) => {
    const field = key as keyof InvoiceApplicationForm
    return form[field] !== initialForm.value[field]
  })
})
const closeGuard = useDialogCloseGuard({
  isDirty: hasFormChanges,
  submitting,
  emitOpen: (open) => emit('update:open', open),
})
const title = computed<string>(() => {
  if (isCreateMode.value) return '申请开票' // 设计稿 3/4 的弹窗标题
  return isRejectedEditMode.value ? '修改并重新提交发票申请' : '编辑发票申请'
})
const description = computed<string>(() => {
  if (isCreateMode.value && hasFixedInvoiceTitle.value) {
    return '使用当前发票抬头创建申请，并提交到审批流程。'
  }

  if (isCreateMode.value) {
    return '选择客户、合同、回款计划和发票抬头后提交审批。'
  }

  return isRejectedEditMode.value
    ? '调整发票抬头、发票类型、开票金额或备注后重新提交审批。'
    : '调整发票抬头、发票类型、开票金额或备注。'
})
const submitButtonText = computed<string>(() => {
  if (submitting.value) return '提交中...'
  if (isCreateMode.value) return '提交申请'
  return isRejectedEditMode.value ? '修改并重新提交' : '保存'
})
const selectedInvoiceTitle = computed<InvoiceTitleResponse | null>(() => {
  if (props.fixedInvoiceTitle !== null) return props.fixedInvoiceTitle
  return invoiceTitles.value.find(titleItem => String(titleItem.id) === form.invoiceTitleId) ?? null
})
const selectedCustomerName = computed<string>(() => {
  if (props.fixedCustomer !== null) return props.fixedCustomer.account_name
  return customers.value.find(customer => String(customer.id) === form.customerId)?.account_name
    ?? props.application?.customer_name
    ?? ''
})
const selectedContract = computed<ContractListResponse | null>(() => {
  return contracts.value.find(contract => String(contract.id) === form.contractId) ?? null
})
const selectedPaymentPlan = computed<PaymentPlanResponse | null>(() => {
  return paymentPlans.value.find(plan => String(plan.id) === form.paymentPlanId) ?? null
})
/** 抬头只能从交易主体名下的抬头里选；合同没指定主体时就是客户自己。 */
const titleSourceCustomerId = computed<string | null>(() => {
  // 已经选了合同就以合同为准；合同还没加载出来时先不拉抬头，避免先拉一遍客户自己的。
  if (form.contractId.trim() !== '') {
    const contract = selectedContract.value
    if (contract === null) return null
    if (contract.trade_party_hidden === true) return null
    return contract.trade_party_customer_id ?? contract.customer_id
  }
  const customerId = form.customerId.trim()
  return customerId === '' ? null : customerId
})
const titleSourceHidden = computed<boolean>(() => selectedContract.value?.trade_party_hidden === true)
const titleSourceName = computed<string>(() => {
  const contract = selectedContract.value
  if (contract === null) return selectedCustomerName.value
  if (titleSourceHidden.value) return '无权查看'
  return contract.trade_party_name ?? selectedCustomerName.value
})
const NO_TRADE_PARTY_TITLE_ERROR = '该交易主体还没有开票抬头，请先添加。'
const HIDDEN_TRADE_PARTY_TITLE_ERROR = '无权查看交易主体的开票抬头'
/** 选了合同之后交易主体没有抬头：字段内给新增入口、字段下显示错误、提交被拦。 */
const tradePartyTitleError = computed<string>(() => {
  if (titleSourceHidden.value) return HIDDEN_TRADE_PARTY_TITLE_ERROR
  if (selectedContract.value === null || loadingInvoiceTitles.value || form.invoiceTitleId.trim() !== '') return ''
  return invoiceTitles.value.length === 0 ? NO_TRADE_PARTY_TITLE_ERROR : ''
})
const selectedInvoiceTitleSummaryItems = computed(() => {
  if (selectedInvoiceTitle.value === null) return []
  const title = selectedInvoiceTitle.value
  return [
    { key: 'title', label: '开票抬头', value: title.title },
    { key: 'taxpayer_id', label: '纳税人识别号', value: nullText(title.taxpayer_id) },
    { key: 'bank_name', label: '开户行', value: nullText(title.bank_name) },
    { key: 'bank_account', label: '开户账号', value: nullText(title.bank_account) },
    { key: 'address', label: '开票地址', value: nullText(title.address) },
    { key: 'phone', label: '电话', value: nullText(title.phone) },
  ]
})

const customerOptions = computed(() =>
  customers.value.map(customer => ({
    value: customer.id,
    label: customerOptionLabel(customer),
  }))
)

const contractOptions = computed(() =>
  contracts.value.map(contract => ({
    value: contract.id,
    label: contractOptionLabel(contract),
  }))
)

const paymentPlanOptions = computed(() =>
  paymentPlans.value.map(plan => ({
    value: plan.id,
    label: paymentPlanOptionLabel(plan),
  }))
)

const invoiceTitleOptions = computed(() =>
  invoiceTitles.value.map(invoiceTitle => ({
    value: invoiceTitle.id,
    label: `${invoiceTitle.title} · ${invoiceTitleTypeLabel(invoiceTitle.title_type)}`,
  }))
)
const isEditContextLoading = computed<boolean>(() => {
  return !isCreateMode.value && (loadingContracts.value || loadingPaymentPlans.value || loadingInvoiceTitles.value)
})

function clearErrors(): void {
  errors.customerId = ''
  errors.contractId = ''
  errors.paymentPlanId = ''
  errors.invoiceTitleId = ''
  errors.invoiceAmount = ''
}

function resetForm(keepCurrentCreatePaymentPlan = false): void {
  const application = props.application
  const fixedCustomerId = props.fixedCustomer?.id ?? props.fixedInvoiceTitle?.customer_id
  const previousCustomerId = form.customerId
  const previousContractId = form.contractId
  const previousPaymentPlanId = form.paymentPlanId
  const previousInvoiceAmount = form.invoiceAmount

  const nextCustomerId = fixedCustomerId !== undefined
    ? String(fixedCustomerId)
    : application?.customer_id !== undefined ? String(application.customer_id) : ''
  const nextContractId = application?.contract_id !== null && application?.contract_id !== undefined
    ? String(application.contract_id)
    : props.fixedContractId !== null ? String(props.fixedContractId) : ''
  const shouldKeepCreatePaymentPlan = isCreateMode.value
    && keepCurrentCreatePaymentPlan
    && application === null
    && previousPaymentPlanId !== ''
    && previousCustomerId === nextCustomerId
    && previousContractId === nextContractId

  form.customerId = nextCustomerId
  form.contractId = nextContractId
  form.paymentPlanId = application?.payment_plan_id !== null && application?.payment_plan_id !== undefined
    ? String(application.payment_plan_id)
    : shouldKeepCreatePaymentPlan ? previousPaymentPlanId : ''
  form.invoiceTitleId = props.fixedInvoiceTitle !== null
    ? String(props.fixedInvoiceTitle.id)
    : application?.invoice_title_id !== undefined ? String(application.invoice_title_id) : ''
  form.invoiceType = application?.invoice_type ?? 'VAT_SPECIAL'
  form.invoiceAmount = application?.invoice_amount !== undefined
    ? String(application.invoice_amount)
    : shouldKeepCreatePaymentPlan ? previousInvoiceAmount : ''
  form.remark = application?.remark ?? ''
  clearErrors()
  initialForm.value = { ...form }
}

function validateForm(): boolean {
  clearErrors()

  if (form.customerId.trim() === '') {
    errors.customerId = '请选择客户'
  }

  if (isCreateMode.value && form.contractId.trim() === '') {
    errors.contractId = '请选择合同'
  }

  if (isCreateMode.value && form.paymentPlanId.trim() === '') {
    errors.paymentPlanId = '请选择回款计划'
  }

  if (form.invoiceTitleId.trim() === '') {
    errors.invoiceTitleId = tradePartyTitleError.value !== '' ? tradePartyTitleError.value : '请选择发票抬头'
  }

  const amount = Number(form.invoiceAmount)
  if (form.invoiceAmount.trim() === '' || !Number.isFinite(amount) || amount <= 0) {
    errors.invoiceAmount = '请输入大于 0 的开票金额'
  }

  return errors.customerId === ''
    && errors.contractId === ''
    && errors.paymentPlanId === ''
    && errors.invoiceTitleId === ''
    && errors.invoiceAmount === ''
}

function buildCreatePayload(): InvoiceApplicationCreate {
  return {
    payment_plan_id: Number(form.paymentPlanId),
    invoice_title_id: Number(form.invoiceTitleId),
    invoice_amount: Number(form.invoiceAmount),
    invoice_type: form.invoiceType,
    remark: form.remark.trim() === '' ? null : form.remark.trim(),
  }
}

function buildUpdatePayload(): InvoiceApplicationUpdate {
  return {
    invoice_title_id: Number(form.invoiceTitleId),
    invoice_amount: Number(form.invoiceAmount),
    invoice_type: form.invoiceType,
    remark: form.remark.trim() === '' ? null : form.remark.trim(),
  }
}

async function fetchCustomers(keyword?: string): Promise<void> {
  if (hasFixedCustomer.value) return

  loadingCustomers.value = true
  try {
    const params: { skip: number; limit: number; keyword?: string } = { skip: 0, limit: 50 }
    const normalizedKeyword = keyword?.trim()
    if (normalizedKeyword !== undefined && normalizedKeyword !== '') {
      params.keyword = normalizedKeyword
    }

    const response = await customerApi.getCustomers(params)
    customers.value = normalizePaginatedResponse(response).items
  } catch (error: unknown) {
    handleApiError(error, '获取客户列表')
  } finally {
    loadingCustomers.value = false
  }
}

async function handleCustomerSearch(keyword: string | number): Promise<void> {
  const normalizedKeyword = String(keyword).trim()
  customerSearchKeyword.value = normalizedKeyword
  await fetchCustomers(normalizedKeyword || undefined)
}

async function fetchCustomerRelatedData(customerId: string): Promise<void> {
  loadingContracts.value = true
  try {
    contracts.value = await contractApi.getCustomerContracts(customerId, { skip: 0, limit: 100 })
  } catch (error: unknown) {
    handleApiError(error, '获取客户合同')
  } finally {
    loadingContracts.value = false
  }
}

let titleRequestGeneration = 0

/** 抬头按交易主体拉取；主体对当前用户不可见时不拉，提交会被拦。 */
async function fetchInvoiceTitles(sourceCustomerId: string | null): Promise<void> {
  const generation = ++titleRequestGeneration
  loadingInvoiceTitles.value = true
  try {
    if (sourceCustomerId === null) {
      invoiceTitles.value = []
      return
    }
    const titleResponse = await invoiceApi.getInvoiceTitles(sourceCustomerId)
    if (generation !== titleRequestGeneration) return
    invoiceTitles.value = titleResponse.invoice_titles
  } catch (error: unknown) {
    if (generation === titleRequestGeneration) handleApiError(error, '获取开票抬头')
  } finally {
    if (generation === titleRequestGeneration) loadingInvoiceTitles.value = false
  }
}

watch(titleSourceCustomerId, (sourceId, previousSourceId) => {
  if (
    isCreateMode.value
    && props.fixedInvoiceTitle === null
    && previousSourceId !== undefined
    && sourceId !== previousSourceId
  ) {
    form.invoiceTitleId = '' // 抬头换了归属，之前选的不再有效；父组件固定的抬头不动
  }
  void fetchInvoiceTitles(sourceId)
}, { immediate: true })

async function fetchPaymentPlans(contractId: number): Promise<void> {
  loadingPaymentPlans.value = true
  try {
    paymentPlans.value = await paymentApi.getPaymentPlans(contractId)
  } catch (error: unknown) {
    handleApiError(error, '获取回款计划')
  } finally {
    loadingPaymentPlans.value = false
  }
}

function normalizeSelectValue(value: unknown): string | null {
  if (typeof value === 'string') return value
  if (typeof value === 'number') return String(value)
  return null
}

function handleCustomerChange(value: unknown): void {
  const nextCustomerId = normalizeSelectValue(value)
  if (nextCustomerId === null || nextCustomerId === '') return
  if (nextCustomerId === form.customerId) return

  form.customerId = nextCustomerId
  form.contractId = ''
  form.paymentPlanId = ''
  form.invoiceTitleId = ''
  form.invoiceAmount = ''
  contracts.value = []
  paymentPlans.value = []
  invoiceTitles.value = []

  const customerId = form.customerId.trim()
  if (customerId !== '') {
    void fetchCustomerRelatedData(customerId)
  }
}

function handleContractChange(value: unknown): void {
  if (hasFixedContract.value) return

  const nextContractId = normalizeSelectValue(value)
  if (nextContractId === null || nextContractId === '') return
  if (nextContractId === form.contractId) return

  form.contractId = nextContractId
  form.paymentPlanId = ''
  form.invoiceAmount = ''
  paymentPlans.value = []

  const contractId = Number(form.contractId)
  if (Number.isFinite(contractId) && contractId > 0) {
    void fetchPaymentPlans(contractId)
  }
}

function handlePaymentPlanChange(value: unknown): void {
  const nextPaymentPlanId = normalizeSelectValue(value)
  if (nextPaymentPlanId === null || nextPaymentPlanId === '') return
  if (nextPaymentPlanId === form.paymentPlanId) return

  form.paymentPlanId = nextPaymentPlanId
  const plan = selectedPaymentPlan.value
  if (plan === null || !isCreateMode.value) return

  form.invoiceAmount = String(getPaymentPlanInvoiceAmount(plan))
}

function handleAddInvoiceTitle(): void {
  if (!props.canCreateInvoiceTitle || submitting.value || titleSourceCustomerId.value === null || titleSourceHidden.value) return
  invoiceTitleDialogOpen.value = true
}

function handleInvoiceTitleSuccess(invoiceTitle: InvoiceTitleResponse): void {
  invoiceTitles.value = [
    ...invoiceTitles.value.filter((item) => item.id !== invoiceTitle.id),
    invoiceTitle,
  ]
  form.invoiceTitleId = String(invoiceTitle.id)
  errors.invoiceTitleId = ''
  invoiceTitleDialogOpen.value = false
}

function handleInvoiceTitleChange(value: unknown): void {
  const nextInvoiceTitleId = normalizeSelectValue(value)
  if (nextInvoiceTitleId === null || nextInvoiceTitleId === '') return
  if (nextInvoiceTitleId === form.invoiceTitleId) return

  form.invoiceTitleId = nextInvoiceTitleId
}

async function handleSubmit(): Promise<void> {
  if (submitting.value || !validateForm()) return

  submitting.value = true
  try {
    if (isCreateMode.value) {
      const invoice = await invoiceApi.createInvoiceApplication(buildCreatePayload())
      try {
        const result = await approvalGenericApi.submitApproval('INVOICE', invoice.id)
        if (result.approval_id === 0 && result.status === 'APPROVED') {
          toast.success('发票申请已创建并自动批准')
        } else {
          toast.success('发票申请已创建并提交审批')
        }
      } catch (error: unknown) {
        handleApiError(error, '提交审批')
        toast.warning('发票申请已创建，但审批提交失败，请在发票管理页面手动提交')
      }
    } else if (props.application !== null) {
      const updatedInvoice = await invoiceApi.updateInvoiceApplication(props.application.id, buildUpdatePayload())
      if (isRejectedEditMode.value) {
        try {
          const result = await approvalGenericApi.submitApproval('INVOICE', updatedInvoice.id)
          if (result.approval_id === 0 && result.status === 'APPROVED') {
            toast.success('发票申请已更新并自动批准')
          } else {
            toast.success('发票申请已更新并重新提交审批')
          }
        } catch (error: unknown) {
          handleApiError(error, '重新提交审批')
          toast.warning('发票申请已更新，但审批提交失败，请在发票管理页面手动提交')
        }
      } else {
        toast.success('发票申请已更新')
      }
    }

    closeGuard.approveClose()
    visible.value = false
    emit('success')
  } catch (error: unknown) {
    handleApiError(error, isCreateMode.value ? '创建发票申请' : '更新发票申请')
  } finally {
    submitting.value = false
  }
}

function handleOpenChange(open: boolean): void {
  closeGuard.handleOpenChange(open)
}

function handleCancel(): void {
  closeGuard.requestClose()
}

function customerOptionLabel(customer: CustomerResponse): string {
  return customer.account_name
}

function contractOptionLabel(contract: ContractListResponse): string {
  return `${contract.contract_name} · ${formatCurrency(Number(contract.total_amount))}`
}

function paymentPlanOptionLabel(plan: PaymentPlanResponse): string {
  return `${plan.stage_name} · 计划 ${formatCurrency(getPaymentPlanInvoiceAmount(plan))}`
}

function getPaymentPlanInvoiceAmount(plan: PaymentPlanResponse): number {
  const plannedAmount = Number(plan.planned_amount)
  return Number.isFinite(plannedAmount) ? plannedAmount : 0
}

function invoiceTitleTypeLabel(titleType: InvoiceTitleResponse['title_type']): string {
  return titleType === 'COMPANY' ? '企业' : '个人'
}

function nullText(value: string | null | undefined): string {
  return value === null || value === undefined || value.trim() === '' ? '-' : value
}

watch(
  () => [props.open, props.mode, props.application?.id, props.fixedCustomer?.id, props.fixedInvoiceTitle?.id, props.fixedContractId] as const,
  ([open], previousValues) => {
    if (!open) {
      if (closeGuard.handleParentClose()) return
      invoiceTitleDialogOpen.value = false
      clearErrors()
      customerSearchKeyword.value = ''
      return
    }

    closeGuard.reset()
    customerSearchKeyword.value = ''
    resetForm(previousValues?.[0] === true)
    void fetchCustomers(customerSearchKeyword.value)

    const customerId = form.customerId.trim()
    if (customerId !== '') {
      void fetchCustomerRelatedData(customerId).then(() => {
        const contractId = Number(form.contractId)
        if (Number.isFinite(contractId) && contractId > 0) {
          void fetchPaymentPlans(contractId)
        }
      })
    }
  },
  { immediate: true }
)
</script>

<template>
  <Dialog :open="props.open" @update:open="handleOpenChange">
    <DialogContent size="lg" v-bind="elevated ? { elevated: true } : {}" class="invoice-application-form-dialog invoice-application-dialog">
      <DialogHeader>
        <DialogTitle>{{ title }}</DialogTitle>
        <DialogDescription>{{ description }}</DialogDescription>
      </DialogHeader>

      <div class="invoice-application-form-dialog__body">

      <form id="invoice-application-form" class="invoice-application-dialog__form" novalidate @submit.prevent="handleSubmit">
        <InputField
          v-if="(hasFixedCustomer && fixedCustomer !== null) || !isCreateMode"
          id="invoice-application-fixed-customer"
          class="invoice-application-dialog__field"
          :model-value="selectedCustomerName"
          label="客户"
          disabled
        />

        <SearchableSelectField
          v-else
          id="invoice-application-customer"
          :model-value="form.customerId"
          class="invoice-application-dialog__field"
          label="客户"
          required
          :options="customerOptions"
          :search-value="customerSearchKeyword"
          placeholder="请选择客户"
          search-placeholder="搜索客户名称"
          :loading="loadingCustomers"
          loading-text="加载客户中..."
          empty-text="暂无客户"
          :disabled="submitting || !isCreateMode"
          :error="errors.customerId"
          @update:model-value="handleCustomerChange"
          @update:open="(open: boolean) => { if (open) fetchCustomers(customerSearchKeyword) }"
          @update:search-value="handleCustomerSearch"
        />

        <div v-if="isCreateMode" class="invoice-application-dialog__grid">
          <SelectField
            id="invoice-application-contract"
            :model-value="form.contractId"
            class="invoice-application-dialog__field"
            label="合同"
            required
            :options="contractOptions"
            :placeholder="loadingContracts ? '加载合同中...' : '请选择合同'"
            :disabled="loadingContracts || submitting || form.customerId === '' || hasFixedContract"
            :error="errors.contractId"
            @update:model-value="handleContractChange"
          />

          <SelectField
            id="invoice-application-plan"
            :model-value="form.paymentPlanId"
            class="invoice-application-dialog__field"
            label="回款计划"
            required
            :options="paymentPlanOptions"
            :placeholder="loadingPaymentPlans ? '加载计划中...' : '请选择回款计划'"
            :disabled="loadingPaymentPlans || submitting || form.contractId === ''"
            :error="errors.paymentPlanId"
            @update:model-value="handlePaymentPlanChange"
          />
        </div>

        <div v-else class="invoice-application-dialog__readonly-grid">
          <div class="invoice-application-dialog__readonly-item">
            <span>合同</span>
            <strong>{{ selectedContract?.contract_name ?? application?.contract_name ?? '-' }}</strong>
          </div>
          <div class="invoice-application-dialog__readonly-item">
            <span>回款计划</span>
            <strong>{{ selectedPaymentPlan?.stage_name ?? application?.payment_plan_stage_name ?? '-' }}</strong>
          </div>
        </div>

        <div class="invoice-application-dialog__grid">
          <InputField
            v-if="hasFixedInvoiceTitle && fixedInvoiceTitle !== null"
            id="invoice-application-fixed-title"
            class="invoice-application-dialog__field"
            :model-value="fixedInvoiceTitle?.title ?? ''"
            label="发票抬头"
            disabled
          />

          <SelectField
            v-else
            id="invoice-application-title"
            :model-value="form.invoiceTitleId"
            class="invoice-application-dialog__field"
            label="发票抬头"
            required
            :options="invoiceTitleOptions"
            :placeholder="titleSourceHidden ? '无权查看交易主体的开票抬头' : (loadingInvoiceTitles ? '加载抬头中...' : '请选择发票抬头')"
            :disabled="loadingInvoiceTitles || submitting || titleSourceCustomerId === null"
            :add-action-label="canCreateInvoiceTitle && titleSourceCustomerId !== null && !titleSourceHidden ? '新增发票抬头' : ''"
            :add-action-disabled="submitting"
            :error="errors.invoiceTitleId !== '' ? errors.invoiceTitleId : tradePartyTitleError"
            @add="handleAddInvoiceTitle"
            @update:model-value="handleInvoiceTitleChange"
          />

          <div class="invoice-application-dialog__field">
            <label class="invoice-application-dialog__label" id="invoice-application-type-label">
              发票类型
              <span class="invoice-application-dialog__required" aria-hidden="true">*</span>
            </label>
            <InvoiceTypeSegmentedControl
              v-model="form.invoiceType"
              class="invoice-application-dialog__control h-11 min-h-11"
              :disabled="submitting"
              labelled-by="invoice-application-type-label"
            />
          </div>
        </div>

        <InputField
          id="invoice-application-amount"
          v-model="form.invoiceAmount"
          class="invoice-application-dialog__field"
          label="开票金额"
          required
          type="number"
          inputmode="decimal"
          min="0"
          step="0.01"
          placeholder="请输入开票金额"
          :disabled="submitting"
          :error="errors.invoiceAmount"
        />

        <TextareaField
          id="invoice-application-remark"
          v-model="form.remark"
          class="invoice-application-dialog__field"
          label="备注（选填）"
          placeholder="请把发票备注栏写上合同号，并分开邮寄。"
          helper-text="不填也可以提交。填写后会出现在审批通知和发票申请单里。"
          :maxlength="500"
          :disabled="submitting"
        />

        <div v-if="selectedInvoiceTitle !== null" data-testid="invoice-title-summary">
          <div class="mb-space-2 flex items-center justify-between gap-space-3">
            <span class="text-caption font-medium text-foreground">抬头信息</span>
            <span class="text-caption text-muted-foreground truncate">{{ titleSourceName }}</span>
          </div>
          <SelectionSummary :items="selectedInvoiceTitleSummaryItems">
            <template #value-title="{ item }">
              <CopyableText v-if="item.value !== '-'" :value="String(item.value)" :label="item.label" :mono="false" />
              <template v-else>{{ item.value }}</template>
            </template>
            <template #value-taxpayer_id="{ item }">
              <CopyableText v-if="item.value !== '-'" :value="String(item.value)" :label="item.label" />
              <template v-else>{{ item.value }}</template>
            </template>
            <template #value-bank_name="{ item }">
              <CopyableText v-if="item.value !== '-'" :value="String(item.value)" :label="item.label" :mono="false" />
              <template v-else>{{ item.value }}</template>
            </template>
            <template #value-bank_account="{ item }">
              <CopyableText v-if="item.value !== '-'" :value="String(item.value)" :label="item.label" />
              <template v-else>{{ item.value }}</template>
            </template>
            <template #value-address="{ item }">
              <CopyableText v-if="item.value !== '-'" :value="String(item.value)" :label="item.label" :mono="false" />
              <template v-else>{{ item.value }}</template>
            </template>
            <template #value-phone="{ item }">
              <CopyableText v-if="item.value !== '-'" :value="String(item.value)" :label="item.label" :mono="false" />
              <template v-else>{{ item.value }}</template>
            </template>
          </SelectionSummary>
        </div>

        <div v-if="isEditContextLoading" class="space-y-2 py-1" role="status" aria-busy="true" aria-label="正在加载原申请上下文">
          <Skeleton class="h-4 w-40" />
          <Skeleton class="h-8 w-full" />
        </div>

        </form>
      </div>


        <DialogFooter class="invoice-application-form-dialog__footer">
          <Button type="button" variant="outline" :disabled="submitting" @click="handleCancel">
            取消
          </Button>
          <Button type="submit" form="invoice-application-form" :disabled="submitting">
            {{ submitButtonText }}
          </Button>
        </DialogFooter>
    </DialogContent>
  </Dialog>

  <InvoiceTitleFormDialog
    v-if="titleSourceCustomerId !== null"
    :customer-id="titleSourceCustomerId"
    :open="invoiceTitleDialogOpen"
    @update:open="invoiceTitleDialogOpen = $event"
    @success="handleInvoiceTitleSuccess"
  />
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.invoice-application-dialog__form {
  display: flex;
  flex-direction: column;
  gap: $space-4;
}

.invoice-application-dialog__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: $space-3;
}

.invoice-application-dialog__field {
  display: flex;
  flex-direction: column;
  gap: $space-1;
  min-width: 0;
}

.invoice-application-dialog__label {
  display: flex;
  align-items: center;
  gap: $space-1;
  min-height: 20px;
  color: hsl(var(--foreground));
  font-size: var(--font-size-caption);
  font-weight: 500;
  line-height: 20px;
}

.invoice-application-dialog__required,
.invoice-application-dialog__error {
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
}

.invoice-application-dialog__error {
  font-weight: 500;
}

.invoice-application-dialog__control {
  width: 100%;
}

.invoice-application-dialog__error,
.invoice-application-dialog__hint {
  margin: 0;
  font-size: var(--font-size-caption);
  line-height: 20px;
}

.invoice-application-dialog__hint {
  color: hsl(var(--muted-foreground));
}

.invoice-application-dialog__readonly-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: $space-2 $space-3;
  padding: $space-3;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-md);
  background: hsl(var(--muted));
}

.invoice-application-dialog__readonly-item {
  display: flex;
  flex-direction: column;
  gap: $space-1;
  min-width: 0;

  span {
    color: hsl(var(--muted-foreground));
    font-size: var(--font-size-caption);
  }

  strong {
    color: hsl(var(--foreground));
    font-size: var(--font-size-body);
    font-weight: 500;
    overflow-wrap: anywhere;
  }
}

.invoice-application-dialog__footer {
  padding-top: $space-2;
}

@media (max-width: $bp-sm - 1) {
  .invoice-application-dialog__grid,
  .invoice-application-dialog__readonly-grid {
    grid-template-columns: 1fr;
  }
}
</style>

<style lang="scss">
@use '@/styles/tokens.scss' as *;

/* 非 scoped：DialogContent 经 Portal 渲染，scoped data 属性不随 class 传递 */
.invoice-application-form-dialog {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  max-height: min(90vh, 90dvh);
  overflow: hidden;
}

.invoice-application-form-dialog__body {
  display: flex;
  min-height: 0;
  flex-direction: column;
  gap: $space-4;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding-inline: calc(2px + 2px);
  scroll-padding-bottom: calc($space-6 + var(--safe-bottom));
}
</style>
