<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { Field, useForm } from 'vee-validate'
import { toTypedSchema } from '@vee-validate/zod'
import { z } from 'zod'
import { toast } from 'vue-sonner'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import {
  DateField,
  FileAttachment,
  InputField,
  SearchableSelectField,
  SegmentedChoiceControl,
  SelectField,
} from '@/components/crmwolf'
import { handleApiError } from '@/utils/errorHandler'
import { useDialogCloseGuard } from '@/composables/useDialogCloseGuard'
import contractApi, { type ContractCreate, type ContractUpdate, type ContractResponse, type LicenseType } from '@/api/contract'
import { opportunityApi } from '@/api/opportunity'
import customerApi, { type ContactResponse, type CustomerResponse, type CustomerDetailResponse } from '@/api/customer'
import { formatLocalDate } from '@/utils/format'
import type { FileAttachmentItem } from '@/types/fileAttachment'
import type { FormSuccessPayload } from '@/types/actionOutcome'

// Zod schema for form validation - use coerce for number fields
const schema = toTypedSchema(
  z.object({
    customer_id: z.string().min(1, '请选择客户'),
    contract_name: z.string().min(1, '请输入合同名称').max(100, '合同名称不能超过100字'),
    opportunity_id: z.string().min(1, '请选择商机'),
    signing_contact_id: z.coerce.number().min(1, '请选择签署联系人'),
    user_count: z.coerce.number().int('用户数必须为整数').min(1, '用户数至少为1'),
    total_amount: z.coerce.number().min(0, '金额不能为负数'),
    license_type: z.enum(['SUBSCRIPTION', 'PERPETUAL'], { errorMap: () => ({ message: '请选择授权类型' }) }),
    subscription_years: z.coerce.number().int('订阅年限必须为整数').min(1, '订阅年限至少为1年').optional().nullable(),
    signing_date: z.string().optional().nullable(),
    effective_date: z.string().optional().nullable()
  })
)

interface Props {
  elevated?: boolean
  customerId?: string | undefined
  customerName?: string | undefined
  customerLocked?: boolean
  fixedOpportunity?: ContractOpportunityOption | null
  open: boolean
  contract?: ContractResponse | null
}

interface Emits {
  (e: 'update:open', value: boolean): void
  (e: 'success', payload?: FormSuccessPayload): void
}

const props = withDefaults(defineProps<Props>(), {
  customerId: undefined,
  customerName: undefined,
  customerLocked: false,
  fixedOpportunity: null,
  open: false,
  contract: null
})
const emit = defineEmits<Emits>()

// VeeValidate form setup
const { handleSubmit, resetForm, setValues, setFieldValue, values } = useForm({
  validationSchema: schema,
  initialValues: {
    customer_id: '',
    contract_name: '',
    user_count: 1,
    total_amount: 0,
    license_type: 'SUBSCRIPTION',
    subscription_years: 1
  }
})

// State
const submitting = ref(false)
const isDirty = ref(false)
const opportunities = ref<ContractOpportunityOption[]>([])
const contacts = ref<ContactResponse[]>([])
const loadingOpportunities = ref(false)
const loadingContacts = ref(false)
const customers = ref<CustomerOption[]>([])
const loadingCustomers = ref(false)
const customerSearchKeyword = ref('')
const contractNameManuallyEdited = ref(false)
const isApplyingGeneratedName = ref(false)
const lastGeneratedContractName = ref('')
const selectedContractFile = ref<File | null>(null)

interface CustomerOption {
  id: string
  account_name: string
}

interface ContractOpportunityOption {
  id: string
  opportunity_name: string
  customer_id: string
  customer_name?: string
  total_amount: number
  user_count: number
  license_type: string
  subscription_years: number | null
  contract_unavailable_reason?: string | null
  trade_party_customer_id?: string | null
  trade_party_name?: string | null
  trade_party_hidden?: boolean
}

const NO_OPPORTUNITY_VALUE = '__contract_no_opportunity__'
const NO_OPPORTUNITY_LABEL = '没有商机'


type CustomerListResponse = CustomerResponse[] | { data?: { items?: CustomerResponse[] }; items?: CustomerResponse[] }

const normalizeCustomerList = (response: CustomerListResponse): CustomerOption[] => {
  if (Array.isArray(response)) {
    return response.map(c => ({ id: c.id, account_name: c.account_name }))
  }
  const items = response.items ?? response.data?.items ?? []
  return items.map(c => ({ id: c.id, account_name: c.account_name }))
}

const getLockedCustomerOption = (): CustomerOption | null => {
  if (props.customerId === undefined) return null
  const trimmedName = props.customerName?.trim()
  return {
    id: props.customerId,
    account_name: trimmedName !== undefined && trimmedName !== '' ? trimmedName : `客户 #${props.customerId}`,
  }
}

const setLockedCustomerOption = (): void => {
  const lockedCustomer = getLockedCustomerOption()
  if (lockedCustomer === null) return
  customers.value = [lockedCustomer]
}

// Computed property for edit mode
const isEdit = computed(() => !!props.contract)
const hasFixedOpportunity = computed(() => props.fixedOpportunity !== null && props.fixedOpportunity !== undefined)
const canSubmit = computed(() => !submitting.value && (isEdit.value || selectedContractFile.value !== null))
const selectedContractFileItems = computed<FileAttachmentItem[]>(() => {
  if (selectedContractFile.value === null) return []
  const fileName = selectedContractFile.value.name
  return [{
    id: fileName,
    name: fileName,
    size: selectedContractFile.value.size,
    mimeType: selectedContractFile.value.type,
    extension: getFileExtension(fileName),
    status: 'idle'
  }]
})

// Computed property for dialog visibility
const visible = computed({
  get: () => props.open,
  set: (val) => emit('update:open', val)
})

const closeGuard = useDialogCloseGuard({
  isDirty: isDirty,
  submitting,
  emitOpen: (open) => emit('update:open', open),
})

// License type options
const licenseTypeOptions = [
  { value: 'SUBSCRIPTION', label: '订阅制', tone: 'warning' as const },
  { value: 'PERPETUAL', label: '买断制', tone: 'success' as const },
]

const selectedOpportunity = computed<ContractOpportunityOption | null>(() => {
  if (props.fixedOpportunity !== null) return props.fixedOpportunity

  const opportunityId = String(values.opportunity_id ?? '')
  if (opportunityId === '') return null

  return opportunities.value.find((opportunity) => opportunity.id === opportunityId) ?? null
})

/**
 * 签署联系人的来源客户：商机或合同指定了交易主体时取交易主体的联系人，否则取合同客户；
 * 主体对当前用户不可见时不加载联系人，提交会被「请选择签署联系人」拦下。
 */
const signingContactSource = computed<{ customerId: string | null; helperText: string }>(() => {
  const contract = props.contract
  if (isEdit.value && contract) {
    if (contract.trade_party_hidden === true) {
      return { customerId: null, helperText: '无权查看交易主体的联系人' }
    }
    const tradePartyId = contract.trade_party_customer_id ?? ''
    if (tradePartyId !== '') {
      const name = contract.trade_party_info?.account_name ?? ''
      return { customerId: tradePartyId, helperText: `签约人从交易主体「${name}」的联系人中选择` }
    }
  } else {
    const opportunity = selectedOpportunity.value
    if (opportunity !== null) {
      if (opportunity.trade_party_hidden === true) {
        return { customerId: null, helperText: '无权查看交易主体的联系人' }
      }
      const tradePartyId = opportunity.trade_party_customer_id ?? ''
      if (tradePartyId !== '') {
        const name = opportunity.trade_party_name ?? ''
        return { customerId: tradePartyId, helperText: `签约人从交易主体「${name}」的联系人中选择` }
      }
    }
  }
  const customerId = String(values.customer_id ?? '').trim()
  return { customerId: customerId === '' ? null : customerId, helperText: '' }
})

let loadedContactsCustomerId: string | null = null

async function loadSigningContacts(customerId: string | null): Promise<void> {
  if (customerId === null) {
    loadedContactsCustomerId = null
    contacts.value = []
    return
  }
  if (customerId === loadedContactsCustomerId) return
  await fetchContacts(customerId)
  loadedContactsCustomerId = customerId
}

watch(() => signingContactSource.value.customerId, (sourceId) => {
  void loadSigningContacts(sourceId)
})

const selectedCustomerName = computed<string>(() => {
  const customerId = String(values.customer_id ?? '')
  const selectedCustomer = customers.value.find((customer) => customer.id === customerId)
  const opportunityCustomerName = selectedOpportunity.value?.customer_name?.trim()

  if (selectedCustomer !== undefined) return selectedCustomer.account_name
  if (opportunityCustomerName !== undefined && opportunityCustomerName !== '') return opportunityCustomerName
  if (props.customerName !== undefined && props.customerName.trim() !== '') return props.customerName.trim()

  return ''
})

const opportunitySelectDisabled = computed<boolean>(() => {
  if (hasFixedOpportunity.value) return true
  return String(values.customer_id ?? '').trim() === ''
})

const opportunitySelectPlaceholder = computed<string>(() => {
  if (String(values.customer_id ?? '').trim() === '') return '请先选择客户'
  return loadingOpportunities.value ? '加载商机中...' : '请选择商机'
})
const customerSelectOptions = computed(() =>
  customers.value.map(customer => ({
    value: customer.id,
    label: customer.account_name,
  }))
)
const opportunitySelectOptions = computed(() => {
  if (opportunities.value.length === 0) {
    return [{
      value: NO_OPPORTUNITY_VALUE,
      label: NO_OPPORTUNITY_LABEL,
      disabled: true,
    }]
  }
  return opportunities.value.map(opportunity => {
    const reason = opportunity.contract_unavailable_reason?.trim() ?? ''
    return {
      value: opportunity.id,
      label: opportunity.opportunity_name,
      disabled: reason !== '',
      ...(reason === '' ? {} : { disabledReason: reason }),
    }
  })
})
const contactSelectOptions = computed(() =>
  contacts.value.map(contact => {
    const position = contact.position?.trim()
    return {
      value: contact.id,
      label: `${contact.name}${position !== undefined && position !== '' ? ` (${position})` : ''}`,
    }
  })
)

// Fetch available opportunities for this customer
async function fetchOpportunities(customerId: string): Promise<void> {
  loadingOpportunities.value = true
  try {
    opportunities.value = await opportunityApi.getAvailableForContract(customerId)
    if (props.fixedOpportunity !== null && !opportunities.value.some((item) => item.id === props.fixedOpportunity?.id)) {
      opportunities.value = [props.fixedOpportunity, ...opportunities.value]
    }
  } catch (error) {
    if (props.fixedOpportunity !== null) {
      opportunities.value = [props.fixedOpportunity]
    }
    handleApiError(error, '获取商机列表')
  } finally {
    loadingOpportunities.value = false
  }
}

// Fetch contacts for this customer
async function fetchContacts(customerId: string): Promise<void> {
  loadingContacts.value = true
  try {
    contacts.value = await customerApi.getContacts(customerId)
  } catch (error) {
    handleApiError(error, '获取联系人列表')
  } finally {
    loadingContacts.value = false
  }
}

// Fetch customers for dropdown
async function fetchCustomers(keyword?: string): Promise<void> {
  loadingCustomers.value = true
  try {
    const params: { limit: number; keyword?: string } = { limit: 50 }
    const normalizedKeyword = keyword?.trim()
    if (normalizedKeyword !== undefined && normalizedKeyword !== '') {
      params.keyword = normalizedKeyword
    }
    const response = await customerApi.getCustomers(params)
    customers.value = normalizeCustomerList(response)
  } catch (error) {
    handleApiError(error, '获取客户列表')
  } finally {
    loadingCustomers.value = false
  }
}

// Handle customer search
async function handleCustomerSearch(keyword: string | number): Promise<void> {
  const normalizedKeyword = String(keyword).trim()
  customerSearchKeyword.value = normalizedKeyword
  await fetchCustomers(normalizedKeyword || undefined)
}

// Watch for form changes
watch(values, () => {
  isDirty.value = true
}, { deep: true, flush: 'sync' })

watch(() => values.contract_name, (contractName) => {
  if (isApplyingGeneratedName.value) return
  contractNameManuallyEdited.value = contractName !== lastGeneratedContractName.value
})

function normalizeLicenseType(value: string): LicenseType {
  return value === 'PERPETUAL' ? 'PERPETUAL' : 'SUBSCRIPTION'
}

function getFileExtension(fileName: string): string {
  return fileName.toLowerCase().split('?')[0]?.split('.').pop() ?? ''
}

function isAllowedContractFile(file: File): boolean {
  return ['pdf', 'docx'].includes(getFileExtension(file.name))
}

function handleContractFileUpload(files: File[]): void {
  const file = files[0]
  if (file === undefined) return
  if (!isAllowedContractFile(file)) {
    toast.error('仅支持上传 PDF 或 DOCX 文件，旧版 DOC 请转存后上传')
    return
  }
  selectedContractFile.value = file
  isDirty.value = true
}

function handleContractFileRemove(): void {
  selectedContractFile.value = null
  isDirty.value = true
}

function handleContractFileError(message: string): void {
  toast.error(message)
}

function buildContractName(opportunity: ContractOpportunityOption): string {
  const customerName = selectedCustomerName.value || '客户'
  const userCount = Number(opportunity.user_count) || 1
  const licenseType = normalizeLicenseType(opportunity.license_type)

  if (licenseType === 'PERPETUAL') {
    return `${customerName}-${userCount}人-买断`
  }

  const years = Number(opportunity.subscription_years ?? 1) || 1
  return `${customerName}-${userCount}人-订阅${years}年`
}

function setGeneratedContractName(name: string): void {
  isApplyingGeneratedName.value = true
  lastGeneratedContractName.value = name
  contractNameManuallyEdited.value = false
  setFieldValue('contract_name', name)
  setTimeout(() => {
    isApplyingGeneratedName.value = false
  }, 0)
}

function applyOpportunityDefaults(opportunity: ContractOpportunityOption, options: { forceName: boolean }): void {
  const licenseType = normalizeLicenseType(opportunity.license_type)

  setFieldValue('opportunity_id', opportunity.id)
  setFieldValue('user_count', opportunity.user_count)
  setFieldValue('total_amount', opportunity.total_amount)
  setFieldValue('license_type', licenseType)
  setFieldValue('subscription_years', licenseType === 'SUBSCRIPTION' ? opportunity.subscription_years ?? 1 : null)

  const generatedName = buildContractName(opportunity)
  if (options.forceName || !contractNameManuallyEdited.value || values.contract_name === lastGeneratedContractName.value) {
    setGeneratedContractName(generatedName)
  } else {
    lastGeneratedContractName.value = generatedName
  }
}

function handleOpportunityChange(value: unknown): void {
  const opportunityId = String(value ?? '')
  if (opportunityId === '' || opportunityId === NO_OPPORTUNITY_VALUE) return

  const previousSourceId = signingContactSource.value.customerId
  const opportunity = opportunities.value.find((item) => item.id === opportunityId)
  if ((opportunity?.contract_unavailable_reason?.trim() ?? '') !== '') return
  setFieldValue('opportunity_id', opportunityId)
  if (previousSourceId !== signingContactSource.value.customerId) {
    // 主体换了，原来从客户里选的签约人不再有效
    setFieldValue('signing_contact_id', undefined as unknown as number)
  }
  if (opportunity !== undefined) {
    applyOpportunityDefaults(opportunity, { forceName: true })
  }
}

// Reset or populate form when dialog opens
watch(() => props.open, async (newOpen) => {
  if (!newOpen) {
    if (closeGuard.handleParentClose()) return
    return
  }

  if (newOpen) {
    customerSearchKeyword.value = ''

    closeGuard.reset()

    if (props.contract) {
      selectedContractFile.value = null
      // Edit mode: populate form with contract data
      setValues({
        customer_id: props.contract.customer_id.toString(),
        contract_name: props.contract.contract_name,
        opportunity_id: props.contract.opportunity_id ?? '',
        signing_contact_id: props.contract.signing_contact_id,
        user_count: props.contract.user_count,
        total_amount: parseFloat(props.contract.total_amount),
        license_type: props.contract.license_type,
        subscription_years: props.contract.subscription_years ?? null,
        signing_date: props.contract.signing_date ?? null,
        effective_date: props.contract.effective_date ?? null
      })

      // Fetch customer for display
      if (props.contract.customer_id) {
        try {
          const customerDetail: CustomerDetailResponse = await customerApi.getCustomerDetail(props.contract.customer_id)
          customers.value = [{ id: customerDetail.id, account_name: customerDetail.account_name }]
        } catch (error) {
          handleApiError(error, '获取客户详情')
        }
      }

      // Fetch opportunities for this customer
      await fetchOpportunities(props.contract.customer_id)
    } else {
      // Create mode: reset form
      const initialCustomerId = props.customerId === undefined ? '' : String(props.customerId)

      const initialValues = {
        customer_id: initialCustomerId,
        contract_name: '',
        user_count: 1,
        total_amount: 0,
        license_type: 'SUBSCRIPTION' as const,
        subscription_years: 1
      }
      resetForm({
        values: props.fixedOpportunity === null
          ? initialValues
          : { ...initialValues, opportunity_id: props.fixedOpportunity.id }
      })
      contractNameManuallyEdited.value = false
      lastGeneratedContractName.value = ''
      selectedContractFile.value = null

      if (props.customerLocked && props.customerId !== undefined) {
        setLockedCustomerOption()
        await fetchOpportunities(props.customerId)
      } else if (props.customerId === undefined) {
        await fetchCustomers()
      } else {
        // customerId provided but not locked - fetch customer detail and dependent data
        try {
          const customerDetail: CustomerDetailResponse = await customerApi.getCustomerDetail(props.customerId)
          customers.value = [{ id: customerDetail.id, account_name: customerDetail.account_name }]
          await fetchOpportunities(props.customerId)

          // Auto-fill contract name based on customer
          setFieldValue('contract_name', `${customerDetail.account_name}合同`)
        } catch (error) {
          if (props.customerLocked) {
            setLockedCustomerOption()
          }
          handleApiError(error, '获取客户详情')
        }
      }

      if (props.fixedOpportunity !== null && (props.fixedOpportunity.contract_unavailable_reason?.trim() ?? '') === '') {
        applyOpportunityDefaults(props.fixedOpportunity, { forceName: true })
      }
    }

    // Reset dirty state after form is populated/reset
    setTimeout(() => {
      isDirty.value = false
    }, 100)
  }
})

// Watch customer_id changes to fetch opportunities and contacts
watch(() => values.customer_id, async (newCustomerId) => {
  const customerId = String(newCustomerId ?? '').trim()
  if (customerId !== '' && !props.customerLocked && !hasFixedOpportunity.value) {
    // Clear previous selections
    setFieldValue('opportunity_id', undefined as unknown as string)
    setFieldValue('signing_contact_id', undefined as unknown as number)
    opportunities.value = []

    // Fetch dependent data
    await fetchOpportunities(customerId)
  }
})

// Form submission
const onSubmit = handleSubmit(async (formValues) => {
  submitting.value = true
  try {
    let entityId: number
    let operation: FormSuccessPayload['operation']
    if (isEdit.value && props.contract) {
      // Edit mode: use update
      const data: ContractUpdate = {
        contract_name: formValues['contract_name'] ?? null,
        signing_contact_id: formValues['signing_contact_id'] ?? null,
        user_count: formValues['user_count'] ?? null,
        total_amount: formValues['total_amount'] ?? null,
        license_type: formValues['license_type'] ?? null,
        subscription_years: formValues['license_type'] === 'SUBSCRIPTION' ? formValues['subscription_years'] ?? null : null,
        signing_date: formValues['signing_date'] ?? null,
        effective_date: formValues['effective_date'] ?? null
      }
      const updatedContract = await contractApi.updateContract(props.contract.id, data)
      entityId = updatedContract.id
      operation = 'update'
      toast.success('合同更新成功')
    } else {
      if (selectedContractFile.value === null) {
        toast.warning('请上传合同邮件附件')
        return
      }

      // Create mode
      const data: ContractCreate = {
        contract_name: formValues['contract_name'],
        customer_id: formValues['customer_id'],
        opportunity_id: formValues['opportunity_id'],
        signing_contact_id: formValues['signing_contact_id'],
        user_count: formValues['user_count'],
        total_amount: formValues['total_amount'],
        license_type: formValues['license_type'] as LicenseType,
        subscription_years: formValues['license_type'] === 'SUBSCRIPTION' ? formValues['subscription_years'] ?? null : null,
        signing_date: formValues['signing_date'] ?? null,
        effective_date: formValues['effective_date'] ?? null
      }
      const createdContract = await contractApi.createContract({
        data,
        file: selectedContractFile.value
      })
      entityId = createdContract.id
      operation = 'create'
      toast.success('合同创建成功')
    }

    isDirty.value = false
    closeGuard.approveClose()
    visible.value = false
    emit('success', {
      entityType: 'contract',
      entityId,
      operation,
      outcome: 'success',
      stateSyncRequested: true,
    })
  } catch (error) {
    handleApiError(error, isEdit.value ? '更新合同' : '创建合同')
  } finally {
    submitting.value = false
  }
})

// Cancel operation
function handleOpenChange(open: boolean): void {
  closeGuard.handleOpenChange(open)
}

function handleCancel(): void {
  closeGuard.requestClose()
}
</script>

<template>
  <Dialog :open="props.open" @update:open="handleOpenChange">
    <DialogContent size="lg" v-bind="elevated ? { elevated: true } : {}" class="contract-form-dialog">
      <DialogHeader>
        <DialogTitle>{{ isEdit ? '编辑合同' : '新建合同' }}</DialogTitle>
        <DialogDescription class="sr-only">填写合同基本信息、授权信息和签署日期</DialogDescription>
      </DialogHeader>

      <div class="contract-form-dialog__body">

      <form id="contract-form" class="space-y-4" @submit="onSubmit">
        <!-- Customer (required, only in create mode) -->
        <Field v-if="!isEdit" v-slot="{ value, handleChange, errorMessage }" name="customer_id">
          <InputField
            v-if="customerLocked === true"
            id="contract-customer-locked"
            :error="errorMessage ?? ''"
            :model-value="selectedCustomerName"
            label="所属客户"
            required
            readonly
            control-class="bg-muted text-foreground"
            aria-readonly="true"
          />
          <SearchableSelectField
            v-else
            id="contract-customer"
            :error="errorMessage ?? ''"
            :model-value="String(value ?? '')"
            label="所属客户"
            required
            :options="customerSelectOptions"
            :search-value="customerSearchKeyword"
            placeholder="请选择客户"
            search-placeholder="搜索客户名称"
            :loading="loadingCustomers"
            loading-text="加载中..."
            empty-text="暂无客户"
            @update:model-value="handleChange"
            @update:open="(open: boolean) => { if (open) fetchCustomers(customerSearchKeyword) }"
            @update:search-value="handleCustomerSearch"
          />
        </Field>

        <!-- Opportunity (required, only in create mode) -->
        <Field v-if="!isEdit" v-slot="{ value, errorMessage }" name="opportunity_id">
          <SelectField
            id="contract-opportunity"
            :error="errorMessage ?? ''"
            :model-value="value !== undefined && value !== null ? String(value) : ''"
            label="关联商机"
            required
            :options="opportunitySelectOptions"
            :placeholder="opportunitySelectPlaceholder"
            :disabled="opportunitySelectDisabled"
            @update:model-value="handleOpportunityChange"
          />
        </Field>

        <!-- Contract Name (required) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="contract_name">
          <InputField
            id="contract-name"
            :error="errorMessage ?? ''"
            :model-value="String(value ?? '')"
            label="合同名称"
            required
            placeholder="选择商机后自动生成，可手动修改"
            @update:model-value="handleChange"
          />
        </Field>

        <FileAttachment
          v-if="!isEdit"
          title="合同邮件附件"
          description="仅支持 PDF 或 DOCX，旧版 DOC 请转存后上传"
          mode="manage"
          accept=".pdf,.docx"
          required
          :files="selectedContractFileItems"
          :multiple="false"
          :allow-preview="false"
          :disabled="submitting"
          empty-text="点击上传合同邮件附件"
          @upload="handleContractFileUpload"
          @remove="handleContractFileRemove"
          @error="handleContractFileError"
        />

        <!-- Signing Contact (required) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="signing_contact_id">
          <SelectField
            id="contract-signing-contact"
            :error="errorMessage ?? ''"
            :model-value="value !== undefined && value !== null ? String(value) : ''"
            label="签署联系人"
            required
            :options="contactSelectOptions"
            :placeholder="loadingContacts ? '加载联系人中...' : '请选择签署联系人'"
            :helper-text="signingContactSource.helperText"
            :disabled="loadingContacts || signingContactSource.customerId === null"
            @update:model-value="handleChange"
          />
        </Field>

        <!-- User Count (required) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="user_count">
          <InputField
            id="contract-user-count"
            :error="errorMessage ?? ''"
            :model-value="Number(value ?? 1)"
            label="用户数"
            required
            type="number"
            min="1"
            placeholder="请输入用户数"
            @update:model-value="handleChange"
          />
        </Field>

        <!-- Total Amount (required) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="total_amount">
          <InputField
            id="contract-total-amount"
            :error="errorMessage ?? ''"
            :model-value="Number(value ?? 0)"
            label="总金额"
            required
            type="number"
            inputmode="decimal"
            step="0.01"
            min="0"
            placeholder="请输入总金额"
            @update:model-value="handleChange"
          />
        </Field>

        <Field v-slot="{ value, handleChange, errorMessage }" name="license_type">
          <div class="grid gap-1">
            <p id="contract-license-type-label" class="text-caption font-medium text-foreground">
              授权类型 <span class="text-danger" aria-hidden="true">*</span>
            </p>
            <SegmentedChoiceControl
              id="contract-license-type"
              :model-value="String(value ?? '')"
              :options="licenseTypeOptions"
              labelled-by="contract-license-type-label"
              id-prefix="contract-license-type"
              :invalid="Boolean(errorMessage)"
              :described-by="errorMessage ? 'contract-license-type-error' : undefined"
              style="--segmented-choice-columns: 2"
              @update:model-value="handleChange"
            />
            <p v-if="errorMessage" id="contract-license-type-error" class="text-caption text-tone-danger" role="alert">{{ errorMessage }}</p>
          </div>
        </Field>

        <!-- Subscription Years (optional, only for SUBSCRIPTION) -->
        <Field v-if="values.license_type === 'SUBSCRIPTION'" v-slot="{ value, handleChange, errorMessage }" name="subscription_years">
          <InputField
            id="contract-subscription-years"
            :error="errorMessage ?? ''"
            :model-value="Number(value ?? 1)"
            label="订阅年限"
            type="number"
            min="1"
            max="10"
            placeholder="请输入订阅年限"
            @update:model-value="handleChange"
          />
        </Field>

        <!-- Signing Date (optional) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="signing_date">
          <DateField
            id="contract-signing-date"
            :error="errorMessage ?? ''"
            :model-value="value ? new Date(String(value)) : null"
            label="签署日期"
            placeholder="请选择签署日期"
            @update:model-value="(date: Date | null) => handleChange(date ? formatLocalDate(date) : null)"
          />
        </Field>

        <!-- Effective Date (optional) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="effective_date">
          <DateField
            id="contract-effective-date"
            :error="errorMessage ?? ''"
            :model-value="value ? new Date(String(value)) : null"
            label="生效日期"
            placeholder="请选择生效日期"
            @update:model-value="(date: Date | null) => handleChange(date ? formatLocalDate(date) : null)"
          />
        </Field>

        <!-- DialogFooter -->
        </form>
      </div>


        <DialogFooter class="contract-form-dialog__footer">
          <Button variant="outline" type="button" :disabled="submitting" @click="handleCancel">
            取消
          </Button>
          <Button type="submit" form="contract-form" :loading="submitting" :disabled="!canSubmit">
            确定
          </Button>
        </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

<style lang="scss">
@use '@/styles/tokens.scss' as *;

/* 非 scoped：DialogContent 经 Portal 渲染，scoped data 属性不随 class 传递 */
.contract-form-dialog {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  max-height: min(90vh, 90dvh);
  overflow: hidden;
}

.contract-form-dialog__body {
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
