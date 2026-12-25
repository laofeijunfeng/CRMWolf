<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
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
import {
  DateField,
  InputField,
  SearchableSelectField,
  SelectField,
  TextareaField,
} from '@/components/crmwolf'
import contractApi, { type ContractListResponse } from '@/api/contract'
import customerApi, { type CustomerResponse } from '@/api/customer'
import { opportunityApi } from '@/api/opportunity'
import paymentApi, {
  type PaymentPlanCreate,
  type PaymentPlanResponse,
  type PaymentPlanUpdate,
} from '@/api/payment'
import {
  createCommandRequestOptions,
  isNetworkOrTimeoutError,
  operationIdFromError,
  pollCommandStatus,
  reusedOperationIdFromError,
  type CommandExecutionResponse,
  type CommandRequestOptions,
} from '@/api/command'
import { handleApiError, handleOutcomeUnknown, isOutcomeUnknown, reportReusedOperation, type ReusedOperationRecord } from '@/utils/errorHandler'
import { formatCurrency } from '@/utils/format'
import { useDialogCloseGuard } from '@/composables/useDialogCloseGuard'
import { normalizePaginatedResponse } from '@/types/pagination'
import type { FormSuccessPayload } from '@/types/actionOutcome'

interface Props {
  elevated?: boolean
  open: boolean
  mode: 'create' | 'edit'
  plan?: PaymentPlanResponse | null
  fixedContract?: PaymentPlanContractOption | null
}

interface Emits {
  (event: 'update:open', value: boolean): void
  (event: 'success', payload?: FormSuccessPayload): void
}

interface PaymentPlanForm {
  customerId: string
  contractId: string
  stageName: string
  plannedAmount: string
  dueDate: string
  notes: string
}

interface PaymentPlanFormErrors {
  customerId: string
  contractId: string
  stageName: string
  plannedAmount: string
  dueDate: string
}

interface PaymentPlanContractOption {
  id: number
  contract_name: string
  total_amount: string | number
  customer_name?: string
  opportunity_id?: string | null
  expected_closing_date?: string | null
}

const props = withDefaults(defineProps<Props>(), {
  plan: null,
  fixedContract: null,
})
const emit = defineEmits<Emits>()

const customers = ref<CustomerResponse[]>([])
const contracts = ref<ContractListResponse[]>([])
const customersLoading = ref(false)
const contractsLoading = ref(false)
const existingPlans = ref<PaymentPlanResponse[]>([])
const existingPlansLoading = ref(false)
const existingPlansFailed = ref(false)
const contractTotalOverride = ref<string | null>(null)
const contractTotalLoading = ref(false)
const contractTotalFailed = ref(false)
const submitting = ref(false)
/** 新建回款计划的命令标识：结果未知时留着它查结果，同一个键重试不会建第二条。 */
const createCommandOptions = ref<CommandRequestOptions | null>(null)
const customerSearchKeyword = ref('')
let allocationLoadGeneration = 0

const initialForm = ref<PaymentPlanForm>({
  customerId: '',
  contractId: '',
  stageName: '',
  plannedAmount: '',
  dueDate: '',
  notes: '',
})

const form = reactive<PaymentPlanForm>({
  customerId: '',
  contractId: '',
  stageName: '',
  plannedAmount: '',
  dueDate: '',
  notes: '',
})

const errors = reactive<PaymentPlanFormErrors>({
  customerId: '',
  contractId: '',
  stageName: '',
  plannedAmount: '',
  dueDate: '',
})

const visible = computed({
  get: (): boolean => props.open,
  set: (value: boolean): void => emit('update:open', value),
})

const isCreateMode = computed<boolean>(() => props.mode === 'create')
const hasFixedContract = computed<boolean>(() => props.fixedContract !== null)
const hasFormChanges = computed<boolean>(() => {
  return Object.keys(form).some((key) => {
    const field = key as keyof PaymentPlanForm
    return form[field] !== initialForm.value[field]
  })
})
const closeGuard = useDialogCloseGuard({
  isDirty: hasFormChanges,
  submitting,
  emitOpen: (open) => emit('update:open', open),
})
const title = computed<string>(() => isCreateMode.value ? '新建回款计划' : '编辑回款计划')
const description = computed<string>(() => {
  if (isCreateMode.value && hasFixedContract.value) {
    return '为当前合同填写计划金额、日期等信息。'
  }

  return isCreateMode.value
    ? '选择客户和合同，并填写计划金额、日期等信息。'
    : '调整当前回款计划的阶段、金额、日期或备注。'
})
const fixedContractLabel = computed<string>(() => {
  return props.fixedContract === null ? '' : contractOptionLabel(props.fixedContract)
})
const customerOptions = computed(() =>
  customers.value.map((customer) => ({
    value: customer.id,
    label: customerOptionLabel(customer),
  }))
)
const contractOptions = computed(() =>
  contracts.value.map((contract) => ({
    value: String(contract.id),
    label: contractOptionLabel(contract),
  }))
)

function clearErrors(): void {
  errors.customerId = ''
  errors.contractId = ''
  errors.stageName = ''
  errors.plannedAmount = ''
  errors.dueDate = ''
}

function resetForm(): void {
  const plan = props.plan
  form.customerId = props.fixedContract !== null
    ? ''
    : plan?.customer_id !== null && plan?.customer_id !== undefined ? String(plan.customer_id) : ''
  form.contractId = props.fixedContract !== null
    ? String(props.fixedContract.id)
    : plan?.contract_id !== undefined ? String(plan.contract_id) : ''
  form.stageName = plan?.stage_name ?? ''
  form.plannedAmount = plan?.planned_amount !== undefined ? String(plan.planned_amount) : ''
  form.dueDate = plan?.due_date ?? ''
  form.notes = plan?.notes ?? ''
  clearErrors()
  initialForm.value = { ...form }
}

function isValidLocalDate(value: string): boolean {
  return /^\d{4}-\d{2}-\d{2}$/.test(value)
}

function formatLocalDate(date: Date): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function parseLocalDate(value: string): Date | null {
  if (!isValidLocalDate(value)) return null

  const [year, month, day] = value.split('-').map(Number)
  if (year === undefined || month === undefined || day === undefined) return null
  return new Date(year, month - 1, day)
}

function handleDueDateChange(date: Date | null): void {
  form.dueDate = date !== null ? formatLocalDate(date) : ''
}

function validateForm(): boolean {
  clearErrors()

  if (isCreateMode.value && !hasFixedContract.value && form.customerId.trim() === '') {
    errors.customerId = '请选择客户'
  }

  if (isCreateMode.value && form.contractId.trim() === '') {
    errors.contractId = '请选择合同'
  }

  if (form.stageName.trim() === '') {
    errors.stageName = '请输入阶段名称'
  }

  validatePlannedAmount('submit')

  if (form.dueDate.trim() === '' || !isValidLocalDate(form.dueDate.trim())) {
    errors.dueDate = '请选择计划日期'
  }

  return errors.customerId === ''
    && errors.contractId === ''
    && errors.stageName === ''
    && errors.plannedAmount === ''
    && errors.dueDate === ''
}

function buildCreatePayload(): PaymentPlanCreate {
  const payload: PaymentPlanCreate = {
    stage_name: form.stageName.trim(),
    planned_amount: Number(form.plannedAmount),
    due_date: form.dueDate.trim(),
  }

  const notes = form.notes.trim()
  if (notes !== '') {
    payload.notes = notes
  }

  return payload
}

function buildUpdatePayload(): PaymentPlanUpdate {
  const payload: PaymentPlanUpdate = {
    stage_name: form.stageName.trim(),
    planned_amount: Number(form.plannedAmount),
    due_date: form.dueDate.trim(),
  }

  const notes = form.notes.trim()
  if (notes !== '') {
    payload.notes = notes
  }

  return payload
}

async function fetchCustomers(keyword?: string): Promise<void> {
  if (!isCreateMode.value || hasFixedContract.value) return

  customersLoading.value = true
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
    customersLoading.value = false
  }
}

async function handleCustomerSearch(keyword: string | number): Promise<void> {
  const normalizedKeyword = String(keyword).trim()
  customerSearchKeyword.value = normalizedKeyword
  await fetchCustomers(normalizedKeyword || undefined)
}

async function fetchContracts(customerId?: string): Promise<void> {
  if (!isCreateMode.value || hasFixedContract.value) return

  if (customerId === undefined || customerId.trim() === '') {
    contracts.value = []
    return
  }

  contractsLoading.value = true
  try {
    contracts.value = await contractApi.getCustomerContracts(customerId, { skip: 0, limit: 100 })
  } catch (error: unknown) {
    handleApiError(error, '获取合同列表')
  } finally {
    contractsLoading.value = false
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
  form.plannedAmount = ''
  contracts.value = []

  const customerId = form.customerId.trim()
  if (customerId !== '') {
    void fetchContracts(customerId)
  }
}

function handleContractChange(value: unknown): void {
  const nextContractId = normalizeSelectValue(value)
  if (nextContractId === null || nextContractId === '') return

  form.contractId = nextContractId
}

interface CreateRecovery {
  planId: number | null
  keepCommand: boolean
}

/** 命令结果里存的是这次新建的那批计划；弹窗只需要第一条的 id。读不出 id 就按没有建成处理。 */
function createdPlanId(data: unknown): number | null {
  if (!Array.isArray(data)) return null
  const first: unknown = data[0]
  if (typeof first !== 'object' || first === null || !('id' in first)) return null
  const id: unknown = first.id
  return typeof id === 'number' ? id : null
}

const router = useRouter()

/** 那一次提交建成的那批计划：提示里说有几条，「查看」打开第一条的详情。 */
function planCreatedRecord(data: unknown): ReusedOperationRecord {
  const planId = createdPlanId(data)
  return {
    name: Array.isArray(data) ? `${data.length} 条回款计划` : '一批回款计划',
    href: planId === null
      ? router.resolve({ name: 'PaymentPlans' }).href
      : router.resolve({ name: 'PaymentPlanDetail', params: { id: String(planId) } }).href,
  }
}

function commandErrorMessage(error: Record<string, unknown> | null | undefined): string {
  const message = error?.['message']
  return typeof message === 'string' && message.length > 0 ? message : '请稍后重试'
}

/** 断网、超时或服务端说结果待确认时，只按操作号查结果，不重新提交。 */
async function recoverPlanCreate(options: CommandRequestOptions): Promise<CreateRecovery> {
  try {
    const result: CommandExecutionResponse = await pollCommandStatus(options.operationId ?? '', {
      attempts: 8,
      intervalMs: 500,
    })
    if (result.status === 'SUCCEEDED') {
      const planId = createdPlanId(result.data)
      if (planId === null) throw new Error('回款计划创建结果读不出来')
      return { planId, keepCommand: false }
    }
    if (result.status === 'PENDING' || result.status === 'UNKNOWN') {
      handleOutcomeUnknown('新建回款计划')
      return { planId: null, keepCommand: true }
    }
    toast.error('回款计划创建失败', { description: commandErrorMessage(result.error) })
    return { planId: null, keepCommand: false }
  } catch {
    handleOutcomeUnknown('新建回款计划')
    return { planId: null, keepCommand: true }
  }
}

async function handleSubmit(): Promise<void> {
  if (submitting.value || !validateForm()) return

  submitting.value = true
  try {
    let entityId: number
    let operation: FormSuccessPayload['operation']
    if (isCreateMode.value) {
      const options = createCommandOptions.value ?? createCommandRequestOptions()
      createCommandOptions.value = options
      let planId: number | null = null
      let keepCommand = true
      try {
        const result = await paymentApi.createPaymentPlans(
          Number(form.contractId),
          { plans: [buildCreatePayload()] },
          options
        )
        if (result.status === 'SUCCEEDED') {
          planId = createdPlanId(result.data)
          if (planId === null) throw new Error('回款计划创建结果读不出来')
        } else if (result.status === 'PENDING' || result.status === 'UNKNOWN') {
          const recovery = await recoverPlanCreate(options)
          planId = recovery.planId
          keepCommand = recovery.keepCommand
        } else {
          // 确定失败：服务端给的原因原样给销售，改完可以重新提交。
          toast.error('回款计划创建失败', { description: commandErrorMessage(result.error) })
          keepCommand = false
        }
      } catch (error: unknown) {
        const reusedOperationId = reusedOperationIdFromError(error)
        if (reusedOperationId !== null) {
          if (await reportReusedOperation(reusedOperationId, planCreatedRecord)) {
            // 那一批已经创建，这次改过的内容留在表单里；下一次按新的操作提交。
            createCommandOptions.value = null
          } else {
            // 那一批暂时读不到：结果仍未知，操作号留着，下一次同号提交会被再次指回那一批。
            handleOutcomeUnknown('新建回款计划')
          }
          return
        }
        const operationId = operationIdFromError(error)
        if (isNetworkOrTimeoutError(error) || operationId !== null || isOutcomeUnknown(error)) {
          const recovery = await recoverPlanCreate(operationId === null ? options : { ...options, operationId })
          planId = recovery.planId
          keepCommand = recovery.keepCommand
        } else {
          // 服务端明确拒绝：操作号留着。上一次若已落地，改完再提会被指回那一次的结果；没有记录就是新的一次提交。
          throw error
        }
      }
      if (planId === null) {
        // 结果未知时弹窗留着、内容都在，下次重试用同一个键；只有服务端记下确定失败才换新的一次提交。
        if (!keepCommand) createCommandOptions.value = null
        return
      }
      entityId = planId
      operation = 'create'
      toast.success('回款计划创建成功')
    } else if (props.plan !== null) {
      const updatedPlan = await paymentApi.updatePaymentPlan(props.plan.id, buildUpdatePayload())
      entityId = updatedPlan.id
      operation = 'update'
      toast.success('回款计划更新成功')
    } else {
      throw new Error('缺少待更新的回款计划')
    }

    closeGuard.approveClose()
    visible.value = false
    emit('success', {
      entityType: 'payment-plan',
      entityId,
      operation,
      outcome: 'success',
      stateSyncRequested: true,
    })
  } catch (error: unknown) {
    handleApiError(error, isCreateMode.value ? '创建回款计划' : '更新回款计划')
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

function contractOptionLabel(contract: PaymentPlanContractOption): string {
  return contract.contract_name
}

function customerOptionLabel(customer: CustomerResponse): string {
  return customer.account_name
}

function toCents(value: string | number): number | null {
  const amount = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(amount)) return null
  return Math.round(amount * 100)
}

function centsToAmountString(cents: number): string {
  return (cents / 100).toString()
}

const resolvedContractId = computed<number | null>(() => {
  const raw = form.contractId.trim()
  if (raw === '') return null
  const id = Number(raw)
  return Number.isInteger(id) && id > 0 ? id : null
})

const contractTotalCents = computed<number | null>(() => {
  if (props.fixedContract !== null) {
    return toCents(props.fixedContract.total_amount)
  }
  if (!isCreateMode.value) {
    if (contractTotalFailed.value) return null
    if (contractTotalOverride.value !== null) {
      return toCents(contractTotalOverride.value)
    }
  }
  const selected = contracts.value.find((contract) => String(contract.id) === form.contractId)
  return selected === undefined ? null : toCents(selected.total_amount)
})

const allocatedCents = computed<number>(() => {
  const currentId = props.plan?.id
  return existingPlans.value.reduce((total, plan) => {
    if (currentId !== undefined && plan.id === currentId) return total
    const cents = toCents(plan.planned_amount)
    return cents === null ? total : total + cents
  }, 0)
})

const remainingCents = computed<number | null>(() => {
  if (existingPlansFailed.value || contractTotalCents.value === null) return null
  if (existingPlansLoading.value || contractTotalLoading.value) return null
  return Math.max(0, contractTotalCents.value - allocatedCents.value)
})

const amountHelperText = computed<string>(() => {
  if (errors.plannedAmount !== '') return ''
  if (remainingCents.value === null) return ''
  return `还可分配 ${formatCurrency(remainingCents.value / 100)}`
})

function plannedAmountOverCapMessage(amountCents: number): string {
  if (remainingCents.value === null || contractTotalCents.value === null) return ''
  if (isCreateMode.value) {
    if (amountCents > remainingCents.value) {
      return `回款计划合计不能超过合同金额 ${formatCurrency(contractTotalCents.value / 100)}，当前还可分配 ${formatCurrency(remainingCents.value / 100)}`
    }
    return ''
  }
  const originalCents = toCents(props.plan?.planned_amount ?? 0) ?? 0
  const oldTotal = allocatedCents.value + originalCents
  const newTotal = allocatedCents.value + amountCents
  if (newTotal > oldTotal && newTotal > contractTotalCents.value) {
    return `回款计划合计不能超过合同金额 ${formatCurrency(contractTotalCents.value / 100)}，当前还可分配 ${formatCurrency(remainingCents.value / 100)}`
  }
  return ''
}

function validatePlannedAmount(trigger: 'input' | 'submit'): void {
  const raw = form.plannedAmount.trim()
  if (raw === '') {
    errors.plannedAmount = trigger === 'submit' ? '请输入大于 0 的计划金额' : ''
    return
  }
  const amount = Number(raw)
  if (!Number.isFinite(amount) || amount <= 0) {
    errors.plannedAmount = '请输入大于 0 的计划金额'
    return
  }
  const amountCents = toCents(raw)
  if (amountCents === null) {
    errors.plannedAmount = '请输入大于 0 的计划金额'
    return
  }
  errors.plannedAmount = plannedAmountOverCapMessage(amountCents)
}

function resetAllocationState(): void {
  allocationLoadGeneration += 1
  existingPlans.value = []
  existingPlansLoading.value = false
  existingPlansFailed.value = false
  contractTotalOverride.value = null
  contractTotalLoading.value = false
  contractTotalFailed.value = false
}

async function loadExistingPlans(contractId: number, generation: number): Promise<void> {
  existingPlansLoading.value = true
  existingPlansFailed.value = false
  try {
    const plans = await paymentApi.getPaymentPlans(contractId)
    if (generation !== allocationLoadGeneration) return
    existingPlans.value = plans
  } catch (error: unknown) {
    if (generation !== allocationLoadGeneration) return
    existingPlans.value = []
    existingPlansFailed.value = true
    handleApiError(error, '获取回款计划')
  } finally {
    if (generation === allocationLoadGeneration) {
      existingPlansLoading.value = false
    }
  }
}

async function loadContractTotalForEdit(contractId: number, generation: number): Promise<void> {
  if (props.fixedContract !== null || isCreateMode.value) return
  contractTotalLoading.value = true
  contractTotalFailed.value = false
  try {
    const contract = await contractApi.getContract(contractId)
    if (generation !== allocationLoadGeneration) return
    contractTotalOverride.value = String(contract.total_amount)
  } catch (error: unknown) {
    if (generation !== allocationLoadGeneration) return
    contractTotalOverride.value = null
    contractTotalFailed.value = true
    handleApiError(error, '获取合同金额')
  } finally {
    if (generation === allocationLoadGeneration) {
      contractTotalLoading.value = false
    }
  }
}

async function refreshAllocation(contractId: number): Promise<void> {
  const generation = allocationLoadGeneration + 1
  allocationLoadGeneration = generation
  await Promise.all([
    loadExistingPlans(contractId, generation),
    loadContractTotalForEdit(contractId, generation),
    prefillCreateDueDate(contractId, generation),
  ])
  if (generation !== allocationLoadGeneration) return
  applyCreatePrefill()
  validatePlannedAmount('input')
}


async function prefillCreateDueDate(contractId: number, generation: number): Promise<void> {
  if (!isCreateMode.value) return
  const knownDate = props.fixedContract?.id === contractId
    ? opportunityCloseDate(props.fixedContract.expected_closing_date)
    : ''
  if (knownDate !== '') {
    if (generation !== allocationLoadGeneration) return
    applyCreateDueDatePrefill(knownDate)
    return
  }

  let opportunityId = props.fixedContract?.id === contractId
    ? props.fixedContract.opportunity_id ?? ''
    : contracts.value.find((contract) => contract.id === contractId)?.opportunity_id ?? ''
  if (opportunityId.trim() === '') {
    try {
      const contract = await contractApi.getContract(contractId)
      if (generation !== allocationLoadGeneration) return
      opportunityId = contract.opportunity_id ?? ''
    } catch {
      return
    }
  }
  if (opportunityId.trim() === '') return

  try {
    const opportunity = await opportunityApi.getOpportunity(opportunityId)
    if (generation !== allocationLoadGeneration) return
    applyCreateDueDatePrefill(opportunity.expected_closing_date)
  } catch {
    // 预计成交日期拿不到时，计划日期保持空白，仍由用户手选。
  }
}

function opportunityCloseDate(value: string | null | undefined): string {
  const date = value?.trim() ?? ''
  return isValidLocalDate(date) ? date : ''
}

function applyCreateDueDatePrefill(date: string): void {
  if (!isCreateMode.value || form.dueDate.trim() !== '') return
  const closeDate = opportunityCloseDate(date)
  if (closeDate === '') return
  form.dueDate = closeDate
  initialForm.value = { ...form }
}

function applyCreatePrefill(): void {
  if (!isCreateMode.value) return
  if (remainingCents.value === null) {
    form.plannedAmount = ''
    return
  }
  form.plannedAmount = remainingCents.value > 0 ? centsToAmountString(remainingCents.value) : ''
  initialForm.value = { ...form }
}

watch(
  () => [props.open, props.mode, props.plan?.id, props.fixedContract?.id] as const,
  ([open]) => {
    if (open) {
      closeGuard.reset()
      createCommandOptions.value = null
      customerSearchKeyword.value = ''
      resetForm()
      resetAllocationState()
      void fetchCustomers(customerSearchKeyword.value)
      const customerId = form.customerId.trim()
      if (customerId !== '') {
        void fetchContracts(customerId)
      }
      const contractId = resolvedContractId.value
      if (contractId !== null) {
        void refreshAllocation(contractId)
      }
    } else {
      resetAllocationState()
      if (closeGuard.handleParentClose()) return
      clearErrors()
      customerSearchKeyword.value = ''
    }
  },
  { immediate: true }
)

watch(
  () => form.plannedAmount,
  () => {
    if (!visible.value) return
    validatePlannedAmount('input')
  },
)

watch(
  () => resolvedContractId.value,
  (contractId) => {
    if (!visible.value) return
    if (contractId === null) {
      resetAllocationState()
      return
    }
    void refreshAllocation(contractId)
  },
)
</script>

<template>
  <Dialog :open="props.open" @update:open="handleOpenChange">
    <DialogContent size="lg" v-bind="elevated ? { elevated: true } : {}" class="payment-plan-form-dialog payment-plan-form-dialog">
      <DialogHeader>
        <DialogTitle>{{ title }}</DialogTitle>
        <DialogDescription>{{ description }}</DialogDescription>
      </DialogHeader>

      <div class="payment-plan-form-dialog__body">

      <form id="payment-plan-form" class="payment-plan-form-dialog__form" novalidate @submit.prevent="handleSubmit">
        <InputField
          v-if="isCreateMode && hasFixedContract && fixedContract !== null"
          id="payment-plan-fixed-contract"
          class="payment-plan-form-dialog__field"
          label="所属合同"
          :model-value="fixedContractLabel"
          disabled
        />

        <template v-else-if="isCreateMode">
          <SearchableSelectField
            id="payment-plan-customer"
            :model-value="form.customerId"
            class="payment-plan-form-dialog__field"
            label="所属客户"
            required
            :options="customerOptions"
            :search-value="customerSearchKeyword"
            placeholder="请选择客户"
            search-placeholder="搜索客户名称"
            :loading="customersLoading"
            loading-text="加载客户中..."
            empty-text="暂无客户"
            :disabled="submitting"
            :error="errors.customerId"
            @update:model-value="handleCustomerChange"
            @update:open="(open: boolean) => { if (open) fetchCustomers(customerSearchKeyword) }"
            @update:search-value="handleCustomerSearch"
          />

          <SelectField
            id="payment-plan-contract"
            :model-value="form.contractId"
            class="payment-plan-form-dialog__field"
            label="所属合同"
            required
            :options="contractOptions"
            :placeholder="form.customerId === '' ? '请先选择客户' : contractsLoading ? '加载合同中...' : '请选择合同'"
            :disabled="contractsLoading || submitting || form.customerId === ''"
            :error="errors.contractId"
            @update:model-value="handleContractChange"
          />
        </template>

        <div class="payment-plan-form-dialog__grid">
          <InputField
            id="payment-plan-stage"
            v-model="form.stageName"
            class="payment-plan-form-dialog__field"
            label="阶段名称"
            required
            placeholder="如：首付款、尾款"
            :disabled="submitting"
            :error="errors.stageName"
          />

          <InputField
            id="payment-plan-amount"
            v-model="form.plannedAmount"
            class="payment-plan-form-dialog__field"
            label="计划金额"
            required
            type="number"
            inputmode="decimal"
            min="0"
            step="0.01"
            placeholder="请输入计划金额"
            :disabled="submitting"
            :error="errors.plannedAmount"
            :helper-text="amountHelperText"
          />
        </div>

        <DateField
          id="payment-plan-due-date"
          :model-value="parseLocalDate(form.dueDate)"
          class="payment-plan-form-dialog__field"
          label="计划日期"
          required
          placeholder="请选择计划日期"
          :disabled="submitting"
          :error="errors.dueDate"
          @update:model-value="handleDueDateChange"
        />

        <TextareaField
          id="payment-plan-notes"
          v-model="form.notes"
          class="payment-plan-form-dialog__field"
          label="备注"
          placeholder="请输入备注信息（可选）"
          :disabled="submitting"
        />

        </form>
      </div>


        <DialogFooter class="payment-plan-form-dialog__footer">
          <Button type="button" variant="outline" :disabled="submitting" @click="handleCancel">
            取消
          </Button>
          <Button type="submit" form="payment-plan-form" :disabled="submitting">
            {{ submitting ? '保存中...' : '保存' }}
          </Button>
        </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.payment-plan-form-dialog__form {
  display: flex;
  flex-direction: column;
  gap: $space-4;
}

.payment-plan-form-dialog__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: $space-3;
}

.payment-plan-form-dialog__field {
  display: flex;
  flex-direction: column;
  gap: $space-1;
  min-width: 0;
}

.payment-plan-form-dialog__footer {
  padding-top: $space-2;
}

@media (max-width: $bp-sm - 1) {
  .payment-plan-form-dialog__grid {
    grid-template-columns: 1fr;
  }
}
</style>

<style lang="scss">
@use '@/styles/tokens.scss' as *;

/* 非 scoped：DialogContent 经 Portal 渲染，scoped data 属性不随 class 传递 */
.payment-plan-form-dialog {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  max-height: min(90vh, 90dvh);
  overflow: hidden;
}

.payment-plan-form-dialog__body {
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
