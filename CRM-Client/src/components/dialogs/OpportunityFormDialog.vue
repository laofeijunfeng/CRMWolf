<script setup lang="ts">
import { ref, computed, watch, onMounted } from 'vue'
import { Field, useForm } from 'vee-validate'
import { toTypedSchema } from '@vee-validate/zod'
import { z } from 'zod'
import { toast } from 'vue-sonner'
import { AlertTriangle, Copy } from 'lucide-vue-next'
import type { FormSuccessPayload } from '@/types/actionOutcome'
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
  FieldHelpTip,
  InputField,
  MultiSelect,
  SearchableSelectField,
  SegmentedChoiceControl,
  SelectField,
} from '@/components/crmwolf'
import { handleApiError } from '@/utils/errorHandler'
import { useDialogCloseGuard } from '@/composables/useDialogCloseGuard'
import { opportunityApi, type Opportunity, type OpportunityCreate, type OpportunityUpdate, LicenseType, PurchaseType } from '@/api/opportunity'
import procurementApi, { type ProcurementMethodOption } from '@/api/procurement'
import customerApi, {
  type CustomerResponse,
  type CustomerDetailResponse,
  type TradePartyResponse,
} from '@/api/customer'
import productApi from '@/api/product'
import type { ProductResponse } from '@/schemas/product'
import { formatLocalDate } from '@/utils/format'
import { EMPTY_CATALOG_MESSAGE } from '@/composables/useProductCatalog'
import { confirmDialog } from '@/utils/confirmDialog'

// Zod schema for form validation
const schema = toTypedSchema(
  z.object({
    customer_id: z.string().min(1, '请选择客户'),
    trade_party_customer_id: z.string().nullable(),
    product_public_id: z.string().min(1, '请选择产品'),
    product_module_public_ids: z.array(z.string().min(1)).min(1, '请至少选择一个产品模块'),
    total_amount: z.coerce.number().gt(0, '商机金额必须大于0'),
    user_count: z.coerce.number().int('用户数必须为整数').min(1, '用户数至少为1'),
    license_type: z.nativeEnum(LicenseType, { errorMap: () => ({ message: '请选择授权类型' }) }),
    subscription_years: z.coerce.number().int('订阅年限必须为整数').min(1, '订阅年限至少为1年').optional().nullable(),
    purchase_type: z.nativeEnum(PurchaseType, { errorMap: () => ({ message: '请选择采购类型' }) }),
    expected_closing_date: z.string().min(1, '请选择预计成交日期'),
    procurement_method_id: z.coerce.number().optional().nullable()
  }).superRefine((values, ctx) => {
    if (values.license_type === LicenseType.SUBSCRIPTION && values.subscription_years == null) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['subscription_years'],
        message: '订阅制下订阅年限必须大于0'
      })
    }
  })
)

interface Props {
  elevated?: boolean
  customerId?: string | undefined
  customerName?: string | undefined
  customerLocked?: boolean
  opportunity?: Opportunity | null
  copySource?: Opportunity | null
  open: boolean
  dialogTitle?: string | undefined
  submitText?: string | undefined
  successMessage?: string | null | undefined
  /** 新建时预填的产品，例如从授权卡「发起续费」进入 */
  defaultProductPublicId?: string | null | undefined
  /** 新建时预填的采购类型；其余字段照常由人填写 */
  defaultPurchaseType?: PurchaseType | null | undefined
}

interface Emits {
  (e: 'update:open', value: boolean): void
  (e: 'success', payload?: FormSuccessPayload): void
}

const props = withDefaults(defineProps<Props>(), {
  customerId: undefined,
  customerName: undefined,
  customerLocked: false,
  opportunity: null,
  copySource: null,
  open: false,
  dialogTitle: undefined,
  submitText: undefined,
  successMessage: undefined,
  defaultProductPublicId: null,
  defaultPurchaseType: null
})
const emit = defineEmits<Emits>()

// Get default date (30 days from now)
function getDefaultDate(): string {
  const date = new Date()
  date.setDate(date.getDate() + 30)
  return formatLocalDate(date)
}

// VeeValidate form setup
const { handleSubmit, resetForm, values, setFieldValue, errors, submitCount } = useForm({
  validationSchema: schema,
  initialValues: {
    customer_id: '',
    product_public_id: '',
    product_module_public_ids: [],
    total_amount: 0,
    user_count: 1,
    license_type: LicenseType.SUBSCRIPTION,
    subscription_years: 1,
    purchase_type: PurchaseType.NEW,
    expected_closing_date: getDefaultDate(),
    procurement_method_id: null,
    trade_party_customer_id: null,
  }
})

// State
const submitting = ref(false)
const isDirty = ref(false)
const procurementMethods = ref<ProcurementMethodOption[]>([])
const loadingMethods = ref(false)
const customers = ref<CustomerOption[]>([])
const loadingCustomers = ref(false)
const customerSearchKeyword = ref('')
const products = ref<ProductResponse[]>([])
const loadingProducts = ref(false)
const hasDisabledCatalogReset = ref(false)
const copyResetDate = ref('')
const tradeParties = ref<TradePartyResponse[]>([])
const loadingTradeParties = ref(false)
/** 用户是否单独改过交易主体；改过之后换客户要先确认 */
const tradePartyTouched = ref(false)
const tradePartyRequestGeneration = ref(0)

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

// Computed property for edit mode
const isEdit = computed(() => !!props.opportunity)
const isCopy = computed(() => !isEdit.value && props.copySource !== null)
const resolvedDialogTitle = computed(() => props.dialogTitle ?? (isEdit.value ? '编辑商机' : isCopy.value ? '复制商机' : '新建商机'))
const resolvedSubmitText = computed(() => props.submitText ?? (isCopy.value ? '创建商机' : '确定'))
const copySourceLabel = computed<string>(() => {
  const source = props.copySource
  if (source === null) return ''
  const displayName = source.opportunity_name?.trim()
    || [source.customer_info?.account_name ?? source.customer_name, source.product_name].filter(Boolean).join(' · ')
    || `商机 ${source.id}`
  return `${displayName}（${source.id}）`
})
const isExpectedClosingDateReset = computed<boolean>(() =>
  isCopy.value && copyResetDate.value !== '' && String(values.expected_closing_date ?? '') === copyResetDate.value,
)
const resolvedSuccessMessage = computed(() => {
  if (props.successMessage !== undefined) return props.successMessage
  return isEdit.value ? '商机更新成功' : '商机创建成功'
})

// License type options
const licenseTypeOptions = [
  { value: LicenseType.SUBSCRIPTION, label: '订阅制', tone: 'warning' as const },
  { value: LicenseType.PERPETUAL, label: '买断制', tone: 'success' as const },
]

const purchaseTypeOptions = [
  { value: PurchaseType.NEW, label: '新购', tone: 'warning' as const },
  { value: PurchaseType.RENEWAL, label: '续购', tone: 'success' as const },
  { value: PurchaseType.EXPANSION, label: '增购', tone: 'primary' as const },
]
const customerSelectOptions = computed(() =>
  customers.value.map(customer => ({
    value: customer.id,
    label: customer.account_name,
  }))
)
const procurementMethodOptions = computed(() =>
  procurementMethods.value.map(method => ({
    value: method.id,
    label: method.name,
  }))
)
const productOptions = computed(() =>
  products.value
    .filter(product => product.is_active || product.public_id === String(values.product_public_id ?? ''))
    .map(product => ({
      value: product.public_id,
      label: product.name,
    }))
)
const selectedProduct = computed(() =>
  products.value.find(product => product.public_id === String(values.product_public_id ?? '')) ?? null
)
const moduleOptions = computed(() =>
  (selectedProduct.value?.modules ?? [])
    .filter(module => module.is_active)
    .map(module => ({
      value: module.public_id,
      label: module.name,
    }))
)
const productError = computed(() => submitCount.value > 0 ? (errors.value.product_public_id ?? '') : '')

function defaultModulePublicIds(product: ProductResponse): string[] {
  const activeModules = (product.modules ?? []).filter(module => module.is_active)
  const baseModule = activeModules.find(module => module.module_role === 'BASE')
  if (baseModule !== undefined) return [baseModule.public_id]
  const firstModule = activeModules[0]
  return firstModule === undefined ? [] : [firstModule.public_id]
}

function firstActiveProduct(): ProductResponse | undefined {
  return products.value.find(product => product.is_active)
}

function applyDefaultProductSelection(): void {
  const selectedProductId = String(values.product_public_id ?? '')
  if (selectedProductId === '') {
    const firstProduct = firstActiveProduct()
    if (firstProduct === undefined) return
    setFieldValue('product_public_id', firstProduct.public_id)
    setFieldValue('product_module_public_ids', defaultModulePublicIds(firstProduct))
    return
  }

  const selected = products.value.find(product => product.public_id === selectedProductId)
  if (selected === undefined) return
  const selectedModuleIds = Array.isArray(values.product_module_public_ids) ? values.product_module_public_ids : []
  if (selectedModuleIds.length === 0) {
    setFieldValue('product_module_public_ids', defaultModulePublicIds(selected))
  }
}

interface CustomerOption {
  id: string
  account_name: string
}

type CustomerListResponse = CustomerResponse[] | { data?: { items?: CustomerResponse[] }; items?: CustomerResponse[] }

const toCustomerOption = (customer: CustomerOption): CustomerOption => ({
  id: customer.id,
  account_name: customer.account_name,
})

const normalizeCustomerList = (response: CustomerListResponse): CustomerOption[] => {
  if (Array.isArray(response)) {
    return response.map(toCustomerOption)
  }
  const items = response.items ?? response.data?.items ?? []
  return items.map(toCustomerOption)
}

const isLicenseType = (value: string | null | undefined): value is LicenseType => (
  value === LicenseType.SUBSCRIPTION || value === LicenseType.PERPETUAL
)

const isPurchaseType = (value: string | null | undefined): value is PurchaseType => (
  value === PurchaseType.NEW || value === PurchaseType.RENEWAL || value === PurchaseType.EXPANSION
)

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

const getOpportunityCustomerOption = (opportunity: Opportunity): CustomerOption => ({
  id: opportunity.customer_id,
  account_name: opportunity.customer_info?.account_name ?? opportunity.customer_name ?? `客户 #${opportunity.customer_id}`
})

const selectedCustomerName = computed<string>(() => {
  if (props.customerLocked) {
    const lockedCustomer = getLockedCustomerOption()
    if (lockedCustomer !== null) return lockedCustomer.account_name
  }

  const customerId = String(values.customer_id ?? '')
  const selectedCustomer = customers.value.find((customer) => customer.id === customerId)
  if (selectedCustomer !== undefined) return selectedCustomer.account_name

  return ''
})

// ==================== 交易主体 ====================
const TRADE_PARTY_HELP = '默认带出所属客户的默认交易主体；在这里修改只影响这一单。'

interface TradePartyOption {
  value: string
  label: string
}

const selectedCustomerId = computed<string>(() => String(values.customer_id ?? ''))

/** 编辑态里商机当前的主体即使已不在客户卡片上，也要仍然可选。 */
const currentTradePartyOption = computed<TradePartyOption | null>(() => {
  const opportunity = props.opportunity
  if (opportunity === null) return null
  const id = opportunity.trade_party_customer_id
  if (id === undefined || id === null || id === '') return null
  return { value: id, label: opportunity.trade_party_name ?? id }
})

const tradePartyOptions = computed<TradePartyOption[]>(() => {
  const options: TradePartyOption[] = []
  const customerId = selectedCustomerId.value
  if (customerId !== '') {
    const name = selectedCustomerName.value.trim()
    options.push({ value: customerId, label: name !== '' ? name : '客户自己' })
  }
  const current = currentTradePartyOption.value
  if (
    current !== null
    && current.value !== customerId
    && !tradeParties.value.some(item => item.trade_party.id === current.value)
  ) {
    options.push(current)
  }
  for (const item of tradeParties.value) {
    if (item.trade_party.id !== customerId) {
      options.push({ value: item.trade_party.id, label: item.trade_party.account_name })
    }
  }
  return options
})

/** 编辑态里主体对当前用户不可见：不展示选择器，也不提交这个字段。 */
const tradePartyHidden = computed<boolean>(() => props.opportunity?.trade_party_hidden === true)

async function fetchTradeParties(customerId: string): Promise<void> {
  const generation = ++tradePartyRequestGeneration.value
  loadingTradeParties.value = true
  try {
    const items = customerId === '' ? [] : await customerApi.getCustomerTradeParties(customerId)
    if (generation !== tradePartyRequestGeneration.value) return
    tradeParties.value = items
  } catch (error) {
    if (generation === tradePartyRequestGeneration.value) handleApiError(error, '获取交易主体')
  } finally {
    if (generation === tradePartyRequestGeneration.value) loadingTradeParties.value = false
  }
}

function defaultTradePartyValue(customerId: string): string {
  const defaultItem = tradeParties.value.find(item => item.is_default)
  return defaultItem?.trade_party.id ?? customerId
}

/** 新建或复制时切换客户：没单独改过主体就按新客户默认重新带出；改过且新客户也能用则保留并先确认。 */
async function applyCustomerChange(nextCustomerId: string): Promise<void> {
  if (nextCustomerId === selectedCustomerId.value) return
  const previousSelection = values.trade_party_customer_id ?? null
  const previousOption = tradePartyOptions.value.find(option => option.value === previousSelection) ?? null
  setFieldValue('customer_id', nextCustomerId)
  tradeParties.value = []
  setFieldValue('trade_party_customer_id', null)
  await fetchTradeParties(nextCustomerId)
  if (selectedCustomerId.value !== nextCustomerId) return
  const canKeep = previousSelection !== null
    && (previousSelection === nextCustomerId || tradeParties.value.some(item => item.trade_party.id === previousSelection))
  const handPicked = tradePartyTouched.value && previousSelection !== null && previousOption !== null
  if (handPicked && canKeep) {
    const customerName = selectedCustomerName.value.trim() || '新客户'
    const keep = await confirmDialog(
      `所属客户已改为「${customerName}」，这一单仍使用你单独选择的交易主体「${previousOption.label}」。`,
      '保留交易主体？',
      { confirmText: '保留', cancelText: '用新客户默认' },
    )
    if (selectedCustomerId.value !== nextCustomerId) return
    if (keep) {
      setFieldValue('trade_party_customer_id', previousSelection)
      return
    }
  } else if (handPicked) {
    // 交易主体只能从新客户配置过的主体里选，原来手选的那个跟不过去，说明一声再回落默认。
    toast.warning(`新客户没有配置交易主体「${previousOption.label}」，这一单将改用新客户的默认交易主体。`)
  }
  tradePartyTouched.value = false
  setFieldValue('trade_party_customer_id', nextCustomerId === '' ? null : defaultTradePartyValue(nextCustomerId))
}

function handleCustomerChange(value: unknown): Promise<void> {
  return applyCustomerChange(value === undefined || value === null ? '' : String(value))
}

function handleTradePartyChange(value: unknown): void {
  tradePartyTouched.value = true
  setFieldValue('trade_party_customer_id', value === undefined || value === null || value === '' ? null : String(value))
}

// Fetch procurement methods
async function fetchProcurementMethods(): Promise<void> {
  loadingMethods.value = true
  try {
    procurementMethods.value = await procurementApi.getProcurementMethodOptions()
  } catch (error) {
    handleApiError(error, '获取采购方式')
  } finally {
    loadingMethods.value = false
  }
}

async function fetchProducts(): Promise<void> {
  loadingProducts.value = true
  try {
    products.value = await productApi.list()
  } catch (error) {
    handleApiError(error, '获取产品')
  } finally {
    loadingProducts.value = false
  }
}

function handleProductChange(productId: string): void {
  if (productId === String(values.product_public_id ?? '')) return
  const nextProduct = products.value.find(product => product.public_id === productId)
  setFieldValue('product_public_id', productId)
  setFieldValue('product_module_public_ids', nextProduct === undefined ? [] : defaultModulePublicIds(nextProduct))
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

const initializeForm = async (): Promise<void> => {
  customerSearchKeyword.value = ''
  hasDisabledCatalogReset.value = false
  copyResetDate.value = ''
  tradePartyTouched.value = false
  tradeParties.value = []
  const productsPromise = fetchProducts()
  let loadedCustomerDetail: CustomerDetailResponse | null = null

  if (isEdit.value && props.opportunity) {
    const opp = props.opportunity
    resetForm({
      values: {
        customer_id: String(opp.customer_id),
        product_public_id: opp.product_public_id ?? '',
        product_module_public_ids: [...(opp.product_module_public_ids ?? [])],
        total_amount: opp.total_amount,
        user_count: opp.user_count,
        license_type: opp.license_type,
        subscription_years: opp.subscription_years ?? 1,
        purchase_type: opp.purchase_type,
        expected_closing_date: opp.expected_closing_date,
        procurement_method_id: opp.procurement_method_id
      }
    })

    customers.value = [getOpportunityCustomerOption(opp)]

    if (props.customerLocked && props.customerId !== undefined) {
      setLockedCustomerOption()
      setFieldValue('customer_id', String(props.customerId))
    } else {
      try {
        const customerDetail: CustomerDetailResponse = await customerApi.getCustomerDetail(opp.customer_id)
        customers.value = [toCustomerOption(customerDetail)]
      } catch (error) {
        handleApiError(error, '获取客户详情')
      }
    }
  } else if (isCopy.value && props.copySource !== null) {
    const source = props.copySource
    const resetDate = getDefaultDate()
    copyResetDate.value = resetDate
    const resolvedCustomerId = props.customerLocked && props.customerId !== undefined
      ? String(props.customerId)
      : String(source.customer_id)

    resetForm({
      values: {
        customer_id: resolvedCustomerId,
        product_public_id: '',
        product_module_public_ids: [],
        total_amount: source.total_amount,
        user_count: source.user_count,
        license_type: source.license_type,
        subscription_years: source.license_type === LicenseType.SUBSCRIPTION ? (source.subscription_years ?? 1) : null,
        purchase_type: source.purchase_type,
        expected_closing_date: resetDate,
        procurement_method_id: source.procurement_method_id ?? null
      }
    })

    if (props.customerLocked && props.customerId !== undefined) {
      setLockedCustomerOption()
      setFieldValue('customer_id', String(props.customerId))
    } else {
      const sourceCustomerOption = getOpportunityCustomerOption(source)
      customers.value = [sourceCustomerOption]
      await fetchCustomers()
      if (!customers.value.some((customer) => customer.id === sourceCustomerOption.id)) {
        customers.value = [sourceCustomerOption, ...customers.value]
      }
    }
  } else {
    const initialCustomerId = props.customerId === undefined ? '' : String(props.customerId)
    resetForm({
      values: {
        customer_id: initialCustomerId,
        product_public_id: '',
        product_module_public_ids: [],
        total_amount: 0,
        user_count: 1,
        license_type: LicenseType.SUBSCRIPTION,
        subscription_years: 1,
        purchase_type: props.defaultPurchaseType ?? PurchaseType.NEW,
        expected_closing_date: getDefaultDate(),
        procurement_method_id: null
      }
    })

    if (props.customerId === undefined) {
      await fetchCustomers()
    } else {
      if (props.customerLocked) {
        setLockedCustomerOption()
        setFieldValue('customer_id', String(props.customerId))
      }
      try {
        loadedCustomerDetail = await customerApi.getCustomerDetail(props.customerId)
        customers.value = [toCustomerOption(loadedCustomerDetail)]
        setFieldValue('customer_id', String(loadedCustomerDetail.id))

        if (loadedCustomerDetail.default_opportunity) {
          setFieldValue('total_amount', loadedCustomerDetail.default_opportunity.total_amount ?? 0)
          setFieldValue('user_count', loadedCustomerDetail.default_opportunity.user_count ?? 1)
          setFieldValue(
            'license_type',
            isLicenseType(loadedCustomerDetail.default_opportunity.license_type)
              ? loadedCustomerDetail.default_opportunity.license_type
              : LicenseType.SUBSCRIPTION
          )
          setFieldValue('subscription_years', loadedCustomerDetail.default_opportunity.subscription_years ?? 1)
          setFieldValue(
            'purchase_type',
            isPurchaseType(loadedCustomerDetail.default_opportunity.purchase_type)
              ? loadedCustomerDetail.default_opportunity.purchase_type
              : PurchaseType.NEW
          )
          if (loadedCustomerDetail.default_opportunity.expected_closing_date !== null) {
            setFieldValue('expected_closing_date', loadedCustomerDetail.default_opportunity.expected_closing_date)
          }
          if (loadedCustomerDetail.default_opportunity.procurement_method_id !== null) {
            setFieldValue('procurement_method_id', loadedCustomerDetail.default_opportunity.procurement_method_id)
          }
        }
        if (props.defaultPurchaseType !== null && props.defaultPurchaseType !== undefined) {
          setFieldValue('purchase_type', props.defaultPurchaseType)
        }
        if (loadedCustomerDetail.default_procurement_method_id !== null) {
          setFieldValue('procurement_method_id', loadedCustomerDetail.default_procurement_method_id)
        }
      } catch (error) {
        if (props.customerLocked) {
          setLockedCustomerOption()
          setFieldValue('customer_id', String(props.customerId))
        }
        handleApiError(error, '获取客户详情')
      }
    }
  }

  // 交易主体：编辑态沿用商机快照（主体不可见时不展示也不提交）；新建和复制按客户当前默认重新带出。
  const activeCustomerId = String(values.customer_id ?? '')
  if (isEdit.value && tradePartyHidden.value) {
    setFieldValue('trade_party_customer_id', null)
  } else {
    await fetchTradeParties(activeCustomerId)
    if (isEdit.value && props.opportunity !== null) {
      setFieldValue('trade_party_customer_id', props.opportunity.trade_party_customer_id ?? activeCustomerId)
    } else {
      setFieldValue('trade_party_customer_id', activeCustomerId === '' ? null : defaultTradePartyValue(activeCustomerId))
    }
  }

  await productsPromise
  if (isEdit.value) {
    applyDefaultProductSelection()
  } else if (isCopy.value && props.copySource !== null) {
    const sourceProductId = props.copySource.product_public_id ?? ''
    const sourceModuleIds = props.copySource.product_module_public_ids ?? []
    if (sourceProductId === '') {
      const fallbackProduct = firstActiveProduct()
      setFieldValue('product_public_id', fallbackProduct?.public_id ?? '')
      setFieldValue(
        'product_module_public_ids',
        fallbackProduct === undefined ? [] : defaultModulePublicIds(fallbackProduct),
      )
    } else {
      const matchedProduct = products.value.find(product => product.public_id === sourceProductId)
      if (matchedProduct === undefined || !matchedProduct.is_active) {
        setFieldValue('product_public_id', '')
        setFieldValue('product_module_public_ids', [])
        hasDisabledCatalogReset.value = true
      } else {
        setFieldValue('product_public_id', matchedProduct.public_id)
        const activeModuleIds = new Set(
          (matchedProduct.modules ?? [])
            .filter(module => module.is_active)
            .map(module => module.public_id),
        )
        const validModuleIds = sourceModuleIds.filter(moduleId => activeModuleIds.has(moduleId))
        if (validModuleIds.length < sourceModuleIds.length) {
          hasDisabledCatalogReset.value = true
        }
        setFieldValue('product_module_public_ids', validModuleIds)
      }
    }
  } else {
    const customerDetail = loadedCustomerDetail
    const customerProduct = customerDetail === null
      ? undefined
      : products.value.find(product =>
        product.public_id === customerDetail.product_public_id && product.is_active
      )
    const prefilledProduct = props.defaultProductPublicId === null || props.defaultProductPublicId === undefined
      ? undefined
      : products.value.find(product =>
        product.public_id === props.defaultProductPublicId && product.is_active
      )
    const defaultProduct = prefilledProduct ?? customerProduct ?? firstActiveProduct()
    setFieldValue('product_public_id', defaultProduct?.public_id ?? '')
    setFieldValue(
      'product_module_public_ids',
      defaultProduct === undefined ? [] : defaultModulePublicIds(defaultProduct),
    )
  }
  isDirty.value = false
}

// Reset form when dialog opens
watch(() => props.open, (newOpen) => {
  if (!newOpen) {
    if (closeGuard.handleParentClose()) return
    return
  }

  if (newOpen) {
    closeGuard.reset()
    void initializeForm()
  }
}, { immediate: true })

onMounted(() => {
  fetchProcurementMethods()
})

const onSubmit = handleSubmit(async (formValues) => {
  submitting.value = true
  try {
    const data: OpportunityCreate | OpportunityUpdate = {
      customer_id: formValues['customer_id'],
      product_public_id: formValues['product_public_id'],
      product_module_public_ids: [...formValues['product_module_public_ids']],
      total_amount: formValues['total_amount'],
      user_count: formValues['user_count'],
      license_type: formValues['license_type'],
      subscription_years: formValues['license_type'] === LicenseType.SUBSCRIPTION ? formValues['subscription_years'] ?? null : null,
      purchase_type: formValues['purchase_type'],
      expected_closing_date: formValues['expected_closing_date'],
      procurement_method_id: formValues['procurement_method_id'] ?? null
    }
    // 选了客户自己就存成 null（= 客户自己）；主体对当前用户不可见时不改这个字段。
    if (!tradePartyHidden.value) {
      const tradePartyValue = formValues['trade_party_customer_id'] ?? null
      data.trade_party_customer_id = tradePartyValue === formValues['customer_id'] ? null : tradePartyValue
    }

    let entityId: string
    let operation: FormSuccessPayload['operation']
    if (isEdit.value && props.opportunity) {
      const updatedOpportunity = await opportunityApi.updateOpportunity(props.opportunity.id, data)
      entityId = updatedOpportunity.id
      operation = 'update'
    } else {
      const createdOpportunity = await opportunityApi.createOpportunity(data as OpportunityCreate)
      entityId = createdOpportunity.id
      operation = 'create'
    }

    if (resolvedSuccessMessage.value !== null && resolvedSuccessMessage.value !== '') {
      toast.success(resolvedSuccessMessage.value)
    }

    isDirty.value = false
    closeGuard.approveClose()
    visible.value = false
    emit('success', {
      entityType: 'opportunity',
      entityId,
      operation,
      outcome: 'success',
      stateSyncRequested: true,
    })
  } catch (error) {
    handleApiError(error, isEdit.value ? '更新商机' : '创建商机')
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
    <DialogContent size="lg" v-bind="elevated ? { elevated: true } : {}" class="opportunity-form-dialog">
      <DialogHeader>
        <DialogTitle>{{ resolvedDialogTitle }}</DialogTitle>
        <DialogDescription :class="isCopy ? 'text-caption text-muted-foreground' : 'sr-only'">
          {{ isCopy ? '复用原商机配置 · 提交后自动生成新业务旅程' : '填写商机金额、授权和预计成交信息' }}
        </DialogDescription>
      </DialogHeader>

      <div class="opportunity-form-dialog__body">
      <div
        v-if="isCopy && props.copySource"
        data-testid="opportunity-copy-source-banner"
        class="flex items-start gap-2 rounded-lg border border-border bg-muted/50 px-3 py-2.5 text-caption text-muted-foreground"
      >
        <Copy class="mt-0.5 h-3.5 w-3.5 shrink-0 text-brand" aria-hidden="true" />
        <span>
          复制自 <span class="font-medium text-foreground">{{ copySourceLabel }}</span>，历史进度/审批/合同/回款不带入
        </span>
      </div>

      <div
        v-if="isCopy && hasDisabledCatalogReset"
        role="alert"
        data-testid="opportunity-copy-disabled-catalog-alert"
        class="flex items-start gap-2 rounded-lg border border-warning/40 bg-warning/10 px-3 py-2.5 text-caption text-foreground"
      >
        <AlertTriangle class="mt-0.5 h-3.5 w-3.5 shrink-0 text-tone-warning" aria-hidden="true" />
        <span>原商机的产品或模块已停用，请重新选择</span>
      </div>

      <form id="opportunity-form" class="space-y-4" @submit="onSubmit">
        <!-- Customer (required) -->
        <Field v-slot="{ value, errorMessage }" name="customer_id">
          <InputField
            v-if="customerLocked === true"
            id="opportunity-customer-locked"
            :model-value="selectedCustomerName"
            label="所属客户"
            required
            readonly
            control-class="bg-muted text-foreground"
            aria-readonly="true"
            :error="errorMessage ?? ''"
          />
          <SearchableSelectField
            v-else
            id="opportunity-customer"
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
            :error="errorMessage ?? ''"
            @update:model-value="handleCustomerChange"
            @update:open="(open: boolean) => { if (open) fetchCustomers(customerSearchKeyword) }"
            @update:search-value="handleCustomerSearch"
          />
        </Field>

        <!-- 交易主体：默认带出客户默认，只影响这一单 -->
        <InputField
          v-if="tradePartyHidden"
          id="opportunity-trade-party-hidden"
          :model-value="'无权查看'"
          label="交易主体"
          readonly
          control-class="bg-muted text-foreground"
          aria-readonly="true"
        />
        <Field v-else v-slot="{ value, errorMessage }" name="trade_party_customer_id">
          <SelectField
            id="opportunity-trade-party"
            :model-value="String(value ?? '')"
            label="交易主体"
            :options="tradePartyOptions"
            :placeholder="loadingTradeParties ? '加载交易主体中...' : '请选择交易主体'"
            :disabled="loadingTradeParties || selectedCustomerId === ''"
            :error="errorMessage ?? ''"
            @update:model-value="handleTradePartyChange"
          >
            <template #label-action>
              <FieldHelpTip label="交易主体说明">{{ TRADE_PARTY_HELP }}</FieldHelpTip>
            </template>
          </SelectField>
        </Field>

        <div class="grid gap-1">
          <p id="opportunity-product-label" class="flex h-5 items-center text-caption font-medium text-foreground">
            产品 <span class="text-danger" aria-hidden="true">*</span>
          </p>
          <p v-if="loadingProducts" class="text-sm text-muted-foreground">加载产品中...</p>
          <p v-else-if="productOptions.length === 0" class="text-sm text-muted-foreground">{{ EMPTY_CATALOG_MESSAGE }}</p>
          <SegmentedChoiceControl
            v-else
            :model-value="String(values.product_public_id ?? '')"
            :options="productOptions"
            labelled-by="opportunity-product-label"
            id-prefix="opportunity-product"
            :invalid="Boolean(productError)"
            described-by="opportunity-product-error"
            :style="{ '--segmented-choice-columns': String(Math.min(Math.max(productOptions.length, 1), 4)) }"
            @update:model-value="handleProductChange"
          />
          <p v-if="productError" id="opportunity-product-error" class="m-0 text-caption font-medium text-danger" role="alert">{{ productError }}</p>
        </div>

        <Field v-slot="{ value, handleChange, errorMessage }" name="product_module_public_ids">
          <div class="grid gap-1">
            <p id="opportunity-modules-label" class="flex h-5 items-center text-caption font-medium text-foreground">
              产品模块 <span class="text-danger" aria-hidden="true">*</span>
            </p>
            <MultiSelect
              :model-value="Array.isArray(value) ? value : []"
              :options="moduleOptions"
              placeholder="请选择产品模块"
              :disabled="!values.product_public_id || moduleOptions.length === 0"
              @update:model-value="handleChange"
            />
            <p v-if="errorMessage" class="m-0 text-caption font-medium text-danger" role="alert">{{ errorMessage }}</p>
          </div>
        </Field>

        <!-- Total Amount (required) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="total_amount">
          <InputField
            id="opportunity-total-amount"
            :model-value="Number(value ?? 0)"
            label="总金额"
            required
            type="number"
            inputmode="decimal"
            step="0.01"
            min="0"
            placeholder="请输入总金额"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
          />
        </Field>

        <!-- User Count (required) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="user_count">
          <InputField
            id="opportunity-user-count"
            :model-value="Number(value ?? 1)"
            label="用户数"
            required
            type="number"
            min="1"
            placeholder="请输入用户数"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
          />
        </Field>

        <Field v-slot="{ value, handleChange, errorMessage }" name="license_type">
          <div class="grid gap-1">
            <p id="opportunity-license-type-label" class="flex h-5 items-center text-caption font-medium text-foreground">
              授权类型 <span class="text-danger" aria-hidden="true">*</span>
            </p>
            <SegmentedChoiceControl
              id="opportunity-license-type"
              :model-value="String(value ?? '')"
              :options="licenseTypeOptions"
              labelled-by="opportunity-license-type-label"
              id-prefix="opportunity-license-type"
              :invalid="Boolean(errorMessage)"
              :described-by="errorMessage ? 'opportunity-license-type-error' : undefined"
              style="--segmented-choice-columns: 2"
              @update:model-value="handleChange"
            />
            <p v-if="errorMessage" id="opportunity-license-type-error" class="m-0 text-caption font-medium text-danger" role="alert">{{ errorMessage }}</p>
          </div>
        </Field>

        <!-- Subscription Years (required, only for SUBSCRIPTION) -->
        <Field v-if="values.license_type === LicenseType.SUBSCRIPTION" v-slot="{ value, handleChange, errorMessage }" name="subscription_years">
          <InputField
            id="opportunity-subscription-years"
            :model-value="Number(value ?? 1)"
            label="订阅年限"
            required
            type="number"
            min="1"
            max="10"
            placeholder="请输入订阅年限"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
          />
        </Field>

        <Field v-slot="{ value, handleChange, errorMessage }" name="purchase_type">
          <div class="grid gap-1">
            <p id="opportunity-purchase-type-label" class="flex h-5 items-center text-caption font-medium text-foreground">
              采购类型 <span class="text-danger" aria-hidden="true">*</span>
            </p>
            <SegmentedChoiceControl
              id="opportunity-purchase-type"
              :model-value="String(value ?? '')"
              :options="purchaseTypeOptions"
              labelled-by="opportunity-purchase-type-label"
              id-prefix="opportunity-purchase-type"
              :invalid="Boolean(errorMessage)"
              :described-by="errorMessage ? 'opportunity-purchase-type-error' : undefined"
              style="--segmented-choice-columns: 3"
              @update:model-value="handleChange"
            />
            <p v-if="errorMessage" id="opportunity-purchase-type-error" class="m-0 text-caption font-medium text-danger" role="alert">{{ errorMessage }}</p>
          </div>
        </Field>

        <!-- Expected Closing Date (required) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="expected_closing_date">
          <DateField
            id="opportunity-expected-closing-date"
            :model-value="value ? new Date(String(value)) : null"
            label="预计成交日期"
            required
            placeholder="请选择预计成交日期"
            :control-class="isExpectedClosingDateReset ? 'border-brand/50 bg-brand/5' : undefined"
            :error="errorMessage ?? ''"
            @update:model-value="(date: Date | null) => handleChange(date ? formatLocalDate(date) : '')"
          >
            <template v-if="isCopy" #label-action>
              <span
                data-testid="copy-expected-closing-date-hint"
                class="inline-flex items-center rounded-md bg-brand/10 px-2 py-0.5 text-caption font-medium text-brand"
              >
                已重置为 30 天后
              </span>
            </template>
          </DateField>
        </Field>

        <!-- Procurement Method (optional) -->
        <Field v-slot="{ value, handleChange, errorMessage }" name="procurement_method_id">
          <SelectField
            id="opportunity-procurement-method"
            :model-value="String(value ?? '')"
            label="采购方式"
            :options="procurementMethodOptions"
            :placeholder="loadingMethods ? '加载采购方式中...' : '请选择采购方式'"
            :disabled="loadingMethods"
            :error="errorMessage ?? ''"
            @update:model-value="handleChange"
          />
        </Field>

        <!-- DialogFooter -->
        </form>
      </div>


        <DialogFooter class="opportunity-form-dialog__footer">
          <span v-if="isCopy" class="mr-auto text-caption text-muted-foreground">
            提交后进入初始阶段并走商机审批
          </span>
          <Button variant="outline" type="button" :disabled="submitting" @click="handleCancel">
            取消
          </Button>
          <Button type="submit" form="opportunity-form" :loading="submitting">
            {{ resolvedSubmitText }}
          </Button>
        </DialogFooter>
    </DialogContent>
  </Dialog>

</template>

<style lang="scss">
@use '@/styles/tokens.scss' as *;

/* 非 scoped：DialogContent 经 Portal 渲染，scoped data 属性不随 class 传递 */
.opportunity-form-dialog {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  max-height: min(90vh, 90dvh);
  overflow: hidden;
}

.opportunity-form-dialog__body {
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
