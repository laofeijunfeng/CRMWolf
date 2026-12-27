<script setup lang="ts">
import { ref, computed, nextTick, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useForm, useField, Field } from 'vee-validate'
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
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import {
  DataViewStatePanel,
  DateField,
  IndustryHierarchySelectField,
  InputField,
  ProductIntentPicker,
  SegmentedChoiceControl,
  SelectField,
  FormCollapsibleSection,
} from '@/components/crmwolf'
import FormErrorSummary from '@/components/crmwolf/FormErrorSummary.vue'
import FieldHelpTip from '@/components/crmwolf/FieldHelpTip.vue'
import { handleApiError, handleOutcomeUnknown, isOutcomeUnknown, reportReusedOperation, type ReusedOperationRecord } from '@/utils/errorHandler'
import { customerDetailRoute, isCustomerPublicId } from '@/utils/customerRoutes'
import { formatLocalDate } from '@/utils/format'
import { licenseDisplayStatus } from '@/utils/licenseStatus'
import { getStatusPresentation } from '@/utils/statusPresentation'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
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
import customerApi, {
  type CustomerCreate,
  type CustomerCreatePrefill,
  type CustomerDetailResponse,
  type CustomerResponse,
} from '@/api/customer'
import { CustomerResponseSchema } from '@/schemas/customer'
import procurementApi, { type ProcurementMethodOption } from '@/api/procurement'
import { buildCustomerUpdatePayload, type CustomerEditableSnapshot } from './customerFormDiff'
import {
  customerEditSchema,
  customerCreateSchema,
  companyScaleOptions,
  parseAuthorizedUsers,
  CUSTOMER_TRIAL_PERMANENT_ERROR,
  type CustomerForm,
  type CustomerEditForm,
  type CustomerCreateForm,
} from '@/schemas/customer-form'
import { useAcquisitionSourceOptions } from '@/composables/useAcquisitionSourceOptions'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import type { FormSuccessPayload } from '@/types/actionOutcome'

interface Props { open: boolean; mode: 'create' | 'edit'; customerId?: string; customer?: CustomerDetailResponse | null; elevated?: boolean; prefill?: CustomerCreatePrefill | null }
interface Emits {
  (e: 'update:open', value: boolean): void
  (e: 'success', payload?: FormSuccessPayload): void
}
const props = defineProps<Props>()
const emit = defineEmits<Emits>()
const schema = computed(() => props.mode === 'create' ? toTypedSchema(customerCreateSchema) : toTypedSchema(customerEditSchema))
interface CustomerEditFormValues {
  account_name: string
  city: string
  address: string
  company_scale?: string
  source_public_id?: string
  product_public_id: string
  default_procurement_method_id?: number
}

const { handleSubmit, resetForm, setValues, setFieldValue, setFieldError, setErrors, errors, values } = useForm<CustomerEditForm | CustomerCreateForm>({
  validationSchema: schema,
  initialValues: { account_name: '', city: '', address: '', company_scale: undefined, source_public_id: undefined, product_public_id: '', default_procurement_method_id: undefined, contact_name: '', contact_mobile: '', contact_position: '', contact_gender: undefined } as unknown as CustomerCreateForm,
})
const { value: contactGenderValue, errorMessage: contactGenderError } = useField<string>('contact_gender')
const genderOptions = [{ value: '男', label: '男', tone: 'primary' as const }, { value: '女', label: '女', tone: 'success' as const }]
function licenseTypeOption(
  value: 'TRIAL' | 'OFFICIAL',
  status: 'trial' | 'official',
): { value: 'TRIAL' | 'OFFICIAL'; label: string; tone: 'success' | 'warning' | 'danger' | 'muted' } {
  const { label, tone } = getStatusPresentation('licenseStatus', status)
  return { value, label, tone: tone === 'neutral' || tone === 'info' ? 'muted' as const : tone }
}
const customerLicenseTypeOptions = [licenseTypeOption('TRIAL', 'trial'), licenseTypeOption('OFFICIAL', 'official')]
const submitting = ref(false)
/** 新建客户的命令标识：结果未知时留着它查结果，同一个键重试不会建第二条。 */
const createCommandOptions = ref<CommandRequestOptions | null>(null)
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)
const submitError = ref<FeedbackError | null>(null)
const loadedVersion = ref<number | null>(null)
const procurementMethodsLoading = ref(false)
const procurementMethodsError = ref<FeedbackError | null>(null)
const procurementMethodOptions = ref<ProcurementMethodOption[]>([])
const procurementMethodSelectOptions = computed(() => procurementMethodOptions.value.map(option => ({ value: option.id, label: option.name })))
const companyScaleSelectOptions = computed<{ value: string; label: string }[]>(() => {
  const options: { value: string; label: string }[] = companyScaleOptions.map(option => ({ value: option.value, label: option.label }))
  const current = typeof values.company_scale === 'string' ? values.company_scale.trim() : ''
  if (current !== '' && !options.some(option => option.value === current)) options.push({ value: current, label: current })
  return options
})
const { formSelectOptions: sourceSelectOptions, loading: sourceOptionsLoading, loadFormOptions, ensureOption } = useAcquisitionSourceOptions()
const sourceOptionsError = ref<FeedbackError | null>(null)
const optionsLoading = computed(() => procurementMethodsLoading.value || sourceOptionsLoading.value)
const optionsError = computed(() => procurementMethodsError.value !== null || sourceOptionsError.value !== null)
const moreInfoOpen = ref(false)
const industryHierarchy = ref<import('@/schemas/customer').CustomerIndustryHierarchy>({})
const industryHierarchyLoading = ref(false)
const industryHierarchyError = ref<FeedbackError | null>(null)
const industryValue = ref('')
const industryBaseline = ref('')
const retainedIndustryInfo = ref<CustomerDetailResponse['industry_info']>(null)
const profileBaseline = ref<CustomerEditableSnapshot>(emptyEditableSnapshot())
const licenseTypeValue = ref<'TRIAL' | 'OFFICIAL' | null>(null)
const licenseExpiryDateValue = ref<string | null>(null)
const licenseTypeBaseline = ref<'TRIAL' | 'OFFICIAL' | null>(null)
const licenseExpiryDateBaseline = ref<string | null>(null)
const licenseIsPermanentValue = ref(false)
const licenseIsPermanentBaseline = ref(false)
const licenseAuthorizedUsersValue = ref('')
const licenseAuthorizedUsersBaseline = ref('')
/** 手填授权的产品：新建或改动手填授权时必填 */
const licenseProductValue = ref('')
const licenseProductBaseline = ref('')
const licenseProductError = ref('')
const LICENSE_PRODUCT_REQUIRED = '手填授权需要选择产品'
const LICENSE_USERS_REQUIRE_LICENSE = '手填授权需要先填写授权类型和到期日'

interface LicenseFormSource {
  license_type: string | null
  license_expiry_date: string | null
  license_is_permanent?: boolean
  license_authorized_users?: number | null
  licenses?: CustomerDetailResponse['licenses']
}

/** 表单里的授权块编辑的是客户唯一的手填授权行；没有手填行时为空。旧响应没有 licenses 时退回客户汇总列。 */
function manualLicenseOf(customer: LicenseFormSource): LicenseFormSource & { license_product_public_id: string | null } {
  if (customer.licenses === undefined) {
    return { ...customer, license_product_public_id: null }
  }
  const manual = customer.licenses.find((license) => license.source === 'MANUAL' && license.license_type != null)
  if (manual === undefined) {
    return { license_type: null, license_expiry_date: null, license_is_permanent: false, license_authorized_users: null, license_product_public_id: null }
  }
  return {
    license_type: manual.license_type ?? null,
    license_expiry_date: manual.expiry_date ?? null,
    license_is_permanent: manual.is_permanent === true,
    license_authorized_users: manual.authorized_users ?? null,
    license_product_public_id: manual.product_public_id ?? null,
  }
}

function licenseBlockHasValue(): boolean {
  return licenseTypeValue.value !== null || licenseExpiryDateValue.value !== null || licenseIsPermanentValue.value
}

function licenseBlockDirty(): boolean {
  return licenseTypeValue.value !== licenseTypeBaseline.value
    || licenseExpiryDateValue.value !== licenseExpiryDateBaseline.value
    || licenseIsPermanentValue.value !== licenseIsPermanentBaseline.value
    || trimmedAuthorizedUsers(licenseAuthorizedUsersValue.value) !== trimmedAuthorizedUsers(licenseAuthorizedUsersBaseline.value)
    || licenseProductValue.value !== licenseProductBaseline.value
}

/** 不选产品不能保存手填授权；只在授权栏被改动时要求，没动的历史未指定产品授权不拦别的保存。 */
function validateLicenseProduct(): string {
  if (licenseBlockHasValue() && licenseProductValue.value === '' && (props.mode === 'create' || licenseBlockDirty())) {
    return LICENSE_PRODUCT_REQUIRED
  }
  return ''
}

function handleLicenseProductChange(value: string): void {
  licenseProductValue.value = value
  if (value !== '') licenseProductError.value = ''
}

function syncLicenseProductFromSource(customer: LicenseFormSource): void {
  const manual = manualLicenseOf(customer)
  licenseProductValue.value = manual.license_product_public_id ?? ''
  licenseProductBaseline.value = licenseProductValue.value
}
const isDirty = ref(false)
const applyingFormValues = ref(false)
const writeSubmitting = computed(() => submitting.value)
const industryErrorMessage = computed(() => {
  const message = errors.value.industry
  return typeof message === 'string' ? message : ''
})
const closeGuard = useDialogCloseGuard({
  isDirty: computed(() => (
    isDirty.value
    || industryValue.value !== industryBaseline.value
    || licenseTypeValue.value !== licenseTypeBaseline.value
    || licenseExpiryDateValue.value !== licenseExpiryDateBaseline.value
    || licenseIsPermanentValue.value !== licenseIsPermanentBaseline.value
    || trimmedAuthorizedUsers(licenseAuthorizedUsersValue.value) !== trimmedAuthorizedUsers(licenseAuthorizedUsersBaseline.value)
  )),
  submitting: writeSubmitting,
  emitOpen: (open) => emit('update:open', open),
})
const fieldLabels: Record<string, string> = {
  account_name: '客户名称',
  city: '所在城市',
  address: '详细地址',
  company_scale: '公司规模',
  source_public_id: '获客来源',
  product_public_id: '产品',
  default_procurement_method_id: '采购方式',
  contact_name: '联系人姓名',
  contact_mobile: '联系电话',
  contact_position: '职位',
  contact_gender: '性别',
  industry: '行业',
  license_type: '授权类型',
  license_expiry_date: '授权到期日',
  license_is_permanent: '永久授权',
  license_authorized_users: '授权人数',
  license_product_public_id: '授权产品',
}
const contactFields = new Set(['contact_name', 'contact_mobile', 'contact_position', 'contact_gender'])
const progressiveFields = new Set(['industry', 'license_type', 'license_expiry_date', 'license_is_permanent', 'license_authorized_users'])
const errorSummary = computed(() => Object.entries(errors.value).flatMap(([field, message]) => {
  if (props.mode === 'edit' && contactFields.has(field)) return []
  if (typeof message !== 'string' || message === '') return []
  return [{ field, label: fieldLabels[field] ?? field, message, targetId: `customer-${field.split('_').join('-')}` }]
}))
const moreInfoCount = computed(() => {
  let count = 0
  if (industryValue.value !== '') count += 1
  if (licenseTypeValue.value !== null) count += 1
  if (licenseExpiryDateValue.value !== null || licenseIsPermanentValue.value) count += 1
  if (trimmedAuthorizedUsers(licenseAuthorizedUsersValue.value) !== '') count += 1
  return count
})
const authorizedUsersErrorMessage = computed(() => {
  const message = errors.value.license_authorized_users
  return typeof message === 'string' ? message : ''
})
const focusFirstError = async (): Promise<void> => {
  const firstError = errorSummary.value[0]
  if (firstError === undefined || typeof document === 'undefined') return
  if (progressiveFields.has(firstError.field)) moreInfoOpen.value = true
  await nextTick()
  const field = document.querySelector<HTMLElement>(`[name="${firstError.field}"], #customer-${firstError.field.split('_').join('-')}`)
  if (field === null) return
  field.scrollIntoView({ behavior: 'smooth', block: 'center' })
  field.focus({ preventScroll: true })
}
watch(values, () => { if (!applyingFormValues.value) { isDirty.value = true; submitError.value = null } }, { deep: true, flush: 'sync' })
async function fetchProcurementMethodOptions(): Promise<void> {
  if (procurementMethodOptions.value.length > 0 || procurementMethodsLoading.value) return
  procurementMethodsError.value = null
  procurementMethodsLoading.value = true
  try {
    procurementMethodOptions.value = await procurementApi.getProcurementMethodOptions()
  } catch (error) {
    procurementMethodsError.value = toFeedbackError(error, '采购方式', { operation: 'read' })
    handleApiError(error, '获取采购方式')
  } finally {
    procurementMethodsLoading.value = false
  }
}
async function fetchSourceOptions(): Promise<void> {
  sourceOptionsError.value = null
  try {
    await loadFormOptions({ throwOnError: true, notifyOnError: false })
  } catch (error) {
    sourceOptionsError.value = toFeedbackError(error, '获客来源', { operation: 'read' })
    handleApiError(error, '获取获客来源')
  }
}
function retryOptions(): void {
  if (procurementMethodsError.value !== null) void fetchProcurementMethodOptions()
  if (sourceOptionsError.value !== null) void fetchSourceOptions()
}
async function fetchIndustryHierarchy(): Promise<void> {
  if (industryHierarchyLoading.value) return
  industryHierarchyLoading.value = true
  industryHierarchyError.value = null
  try {
    industryHierarchy.value = await customerApi.getIndustryHierarchy()
  } catch (error) {
    industryHierarchyError.value = toFeedbackError(error, '行业', { operation: 'read' })
    handleApiError(error, '获取行业')
  } finally {
    industryHierarchyLoading.value = false
  }
}
function handleMoreInfoChange(open: boolean): void {
  moreInfoOpen.value = open
  if (open && Object.keys(industryHierarchy.value).length === 0 && industryHierarchyError.value === null) {
    void fetchIndustryHierarchy()
  }
}
function normalizeOptionalText(value: string | null | undefined): string | null {
  const normalized = value?.trim() ?? ''
  return normalized === '' ? null : normalized
}
function normalizeDateValue(value: string | null | undefined): string | null {
  return normalizeOptionalText(value)
}
function trimmedAuthorizedUsers(value: string | null | undefined): string {
  return value?.trim() ?? ''
}
function formatAuthorizedUsers(value: number | null | undefined): string {
  return typeof value === 'number' ? String(value) : ''
}
function currentAuthorizedUsers(): number | null {
  const parsed = parseAuthorizedUsers(licenseAuthorizedUsersValue.value)
  return typeof parsed === 'number' ? parsed : null
}
function normalizeCompanyScale(value: string | null): CustomerEditForm['company_scale'] | undefined {
  const normalized = value?.trim() ?? ''
  return normalized === '' ? undefined : normalized
}
function emptyEditableSnapshot(): CustomerEditableSnapshot {
  return {
    account_name: '',
    city: '',
    address: null,
    company_scale: null,
    source_public_id: null,
    product_public_id: null,
    default_procurement_method_id: null,
    industry: null,
    license_type: null,
    license_expiry_date: null,
    license_is_permanent: false,
    license_authorized_users: null,
    license_product_public_id: null,
  }
}
function editableLicenseType(value: string | null): 'TRIAL' | 'OFFICIAL' | null {
  return value === 'TRIAL' || value === 'OFFICIAL' ? value : null
}
function buildCustomerEditFormValues(customer: CustomerDetailResponse): CustomerEditFormValues {
  const formValues: CustomerEditFormValues = {
    account_name: customer.account_name,
    city: customer.city,
    address: customer.address ?? '',
    product_public_id: productPublicIdFromIntent(customer),
  }
  const companyScale = normalizeCompanyScale(customer.company_scale)
  if (companyScale !== undefined) formValues.company_scale = companyScale
  const sourcePublicId = customer.source_info?.public_id
  if (sourcePublicId !== undefined) formValues.source_public_id = sourcePublicId
  const procurementMethodId = customer.default_procurement_method_id ?? undefined
  if (procurementMethodId !== undefined) formValues.default_procurement_method_id = procurementMethodId
  return formValues
}
type CustomerProfileField = keyof CustomerEditFormValues
const customerProfileFields: readonly CustomerProfileField[] = ['account_name', 'city', 'address', 'company_scale', 'source_public_id', 'product_public_id', 'default_procurement_method_id']
function normalizeProfileValue(field: CustomerProfileField, value: unknown): string | number | null {
  if (field === 'default_procurement_method_id') {
    if (typeof value === 'number' && Number.isFinite(value)) return value
    if (typeof value === 'string' && value.trim() !== '') {
      const parsed = Number(value)
      return Number.isFinite(parsed) ? parsed : null
    }
    return null
  }
  if (typeof value !== 'string') return null
  const normalized = value.trim()
  return normalized === '' ? null : normalized
}
function hasProfileInputChanged(field: CustomerProfileField, current: Partial<CustomerEditFormValues>, baseline: CustomerEditableSnapshot): boolean {
  return normalizeProfileValue(field, current[field]) !== normalizeProfileValue(field, baseline[field])
}
function normalizeIndustryValue(value: string | null | undefined): string | null {
  return normalizeOptionalText(value)
}
function buildEditableSnapshot(customer: {
  account_name: string
  city: string
  address: string | null
  company_scale: string | null
  source_info?: { public_id?: string | null } | null
  product_public_id?: string | null
  default_procurement_method_id: number | null
  industry: string | null
  license_type: string | null
  license_expiry_date: string | null
  license_is_permanent?: boolean
  license_authorized_users?: number | null
  licenses?: CustomerDetailResponse['licenses']
}): CustomerEditableSnapshot {
  const manual = manualLicenseOf(customer)
  return {
    account_name: customer.account_name,
    city: customer.city,
    address: customer.address,
    company_scale: customer.company_scale,
    source_public_id: customer.source_info?.public_id ?? null,
    product_public_id: productPublicIdFromIntent(customer) || null,
    default_procurement_method_id: customer.default_procurement_method_id,
    industry: customer.industry,
    license_type: editableLicenseType(manual.license_type),
    license_expiry_date: manual.license_expiry_date,
    license_is_permanent: manual.license_is_permanent ?? false,
    license_authorized_users: manual.license_authorized_users ?? null,
    license_product_public_id: manual.license_product_public_id,
  }
}
function buildCurrentSnapshot(editData: CustomerEditForm): CustomerEditableSnapshot {
  return {
    account_name: editData.account_name,
    city: editData.city,
    address: editData.address ?? null,
    company_scale: editData.company_scale ?? null,
    source_public_id: editData.source_public_id ?? null,
    product_public_id: editData.product_public_id ?? null,
    default_procurement_method_id: editData.default_procurement_method_id ?? null,
    industry: normalizeIndustryValue(industryValue.value),
    license_type: licenseTypeValue.value,
    license_expiry_date: licenseExpiryDateValue.value,
    license_is_permanent: licenseIsPermanentValue.value,
    license_authorized_users: currentAuthorizedUsers(),
    license_product_public_id: licenseProductValue.value === '' ? null : licenseProductValue.value,
  }
}
function mergeCustomerProfileValues(latest: CustomerDetailResponse): CustomerEditFormValues {
  const latestValues = buildCustomerEditFormValues(latest)
  const currentValues = values as unknown as Partial<CustomerEditFormValues>
  const preservedFields = new Set(customerProfileFields.filter((field) => hasProfileInputChanged(field, currentValues, profileBaseline.value)))
  const formValues: CustomerEditFormValues = {
    account_name: preservedFields.has('account_name') ? currentValues.account_name ?? '' : latestValues.account_name,
    city: preservedFields.has('city') ? currentValues.city ?? '' : latestValues.city,
    address: preservedFields.has('address') ? currentValues.address ?? '' : latestValues.address,
    product_public_id: preservedFields.has('product_public_id') ? currentValues.product_public_id ?? '' : latestValues.product_public_id,
  }
  const companyScale = preservedFields.has('company_scale') ? currentValues.company_scale : latestValues.company_scale
  if (companyScale !== undefined) formValues.company_scale = companyScale
  const sourcePublicId = preservedFields.has('source_public_id') ? currentValues.source_public_id : latestValues.source_public_id
  if (sourcePublicId !== undefined) formValues.source_public_id = sourcePublicId
  const procurementMethodId = preservedFields.has('default_procurement_method_id') ? currentValues.default_procurement_method_id : latestValues.default_procurement_method_id
  if (procurementMethodId !== undefined) formValues.default_procurement_method_id = procurementMethodId
  return formValues
}
function mapContactGenderToApi(gender: string): '1' | '2' { return gender === '女' ? '2' : '1' }
function handleProcurementMethodChange(value: string, handleChange: (value: number | undefined) => void): void {
  const procurementMethodId = Number(value)
  handleChange(Number.isFinite(procurementMethodId) && procurementMethodId > 0 ? procurementMethodId : undefined)
}
function handleLicenseTypeChange(value: string | number): void {
  licenseTypeValue.value = value === 'TRIAL' || value === 'OFFICIAL' ? value : null
  if (licenseTypeValue.value !== 'OFFICIAL') licenseIsPermanentValue.value = false
}
// 永久与到期日互斥：切换任一方向都清空到期日。
function handleLicensePermanentChange(value: boolean): void {
  licenseIsPermanentValue.value = value
  licenseExpiryDateValue.value = null
}
function applyMoreInformationFromCustomer(customer: LicenseFormSource & {
  industry: string | null
  industry_info?: CustomerDetailResponse['industry_info']
}): void {
  const manual = manualLicenseOf(customer)
  industryValue.value = customer.industry ?? ''
  industryBaseline.value = customer.industry ?? ''
  retainedIndustryInfo.value = customer.industry_info ?? null
  licenseTypeValue.value = editableLicenseType(manual.license_type)
  licenseExpiryDateValue.value = manual.license_expiry_date
  licenseTypeBaseline.value = licenseTypeValue.value
  licenseExpiryDateBaseline.value = licenseExpiryDateValue.value
  licenseIsPermanentValue.value = manual.license_is_permanent ?? false
  licenseIsPermanentBaseline.value = licenseIsPermanentValue.value
  licenseAuthorizedUsersValue.value = formatAuthorizedUsers(manual.license_authorized_users)
  licenseAuthorizedUsersBaseline.value = licenseAuthorizedUsersValue.value
  syncLicenseProductFromSource(customer)
}
function resetCreateMoreInformation(): void {
  industryValue.value = ''
  industryBaseline.value = ''
  retainedIndustryInfo.value = null
  licenseTypeValue.value = null
  licenseExpiryDateValue.value = null
  licenseTypeBaseline.value = null
  licenseExpiryDateBaseline.value = null
  licenseIsPermanentValue.value = false
  licenseIsPermanentBaseline.value = false
  licenseAuthorizedUsersValue.value = ''
  licenseAuthorizedUsersBaseline.value = ''
  licenseProductValue.value = ''
  licenseProductBaseline.value = ''
  licenseProductError.value = ''
  profileBaseline.value = emptyEditableSnapshot()
  loadedVersion.value = null
}
async function applyCustomerDetail(customer: CustomerDetailResponse): Promise<void> {
  loadedVersion.value = customer.version
  ensureOption(customer.source_info)
  applyMoreInformationFromCustomer(customer)
  setErrors({})
  profileBaseline.value = buildEditableSnapshot(customer)
  submitError.value = null
  const formValues = buildCustomerEditFormValues(customer)
  applyingFormValues.value = true
  setValues(formValues as unknown as CustomerForm | CustomerCreateForm, false)
  resetForm({ values: formValues as unknown as CustomerForm | CustomerCreateForm, errors: {} }, { force: true })
  await nextTick()
  for (const field of ['account_name', 'city', 'address', 'company_scale', 'source_public_id', 'product_public_id', 'default_procurement_method_id', 'industry', 'license_type', 'license_expiry_date', 'license_is_permanent', 'license_authorized_users', 'contact_name', 'contact_mobile', 'contact_position', 'contact_gender'] as const) {
    setFieldError(field, undefined)
  }
  applyingFormValues.value = false
  isDirty.value = false
}
async function loadCustomerDetail(customerId: string): Promise<void> {
  loadError.value = null
  submitError.value = null
  loading.value = true
  try {
    await applyCustomerDetail(await customerApi.getCustomerDetail(customerId))
  } catch (error) {
    loadError.value = toFeedbackError(error, '客户详情', { operation: 'read' })
    handleApiError(error, '加载客户详情')
  } finally {
    loading.value = false
  }
}
function retryCustomerDetail(): void {
  if (props.mode === 'edit' && props.customerId !== undefined && !loading.value) void loadCustomerDetail(props.customerId)
}
watch(
  [(): boolean => props.open, (): string | undefined => props.customerId, (): string => props.mode],
  async ([open, customerId]): Promise<void> => {
    if (!open) {
      if (closeGuard.handleParentClose()) return
      return
    }
    void fetchProcurementMethodOptions()
    void fetchSourceOptions()
    closeGuard.reset()
    loadError.value = null
    submitError.value = null
    createCommandOptions.value = null
    moreInfoOpen.value = false
    industryHierarchyError.value = null
    if (props.mode === 'edit' && customerId !== undefined) {
      const prefetched = props.customer
      if (prefetched !== null && prefetched !== undefined && prefetched.id === customerId) await applyCustomerDetail(prefetched)
      else await loadCustomerDetail(customerId)
    } else if (props.mode === 'create') {
      applyingFormValues.value = true
      const prefill = props.prefill
      resetForm({
        values: {
          account_name: prefill?.account_name ?? '',
          city: prefill?.city ?? '',
          address: '',
          company_scale: undefined,
          source_public_id: undefined,
          product_public_id: prefill?.product_public_id ?? '',
          default_procurement_method_id: undefined,
          contact_name: '',
          contact_mobile: '',
          contact_position: '',
          contact_gender: undefined,
        } as unknown as CustomerCreateForm,
      })
      resetCreateMoreInformation()
      const prefillIndustry = prefill?.industry?.trim() ?? ''
      if (prefillIndustry !== '') {
        industryValue.value = prefillIndustry
        industryBaseline.value = prefillIndustry
      }
      isDirty.value = false
      await nextTick()
      applyingFormValues.value = false
    }
  },
  { immediate: true },
)
function clearFieldErrors(): void {
  setErrors({})
  for (const field of ['account_name', 'city', 'address', 'company_scale', 'source_public_id', 'product_public_id', 'default_procurement_method_id', 'industry', 'license_type', 'license_expiry_date', 'license_is_permanent', 'license_authorized_users', 'contact_name', 'contact_mobile', 'contact_position', 'contact_gender'] as const) {
    setFieldError(field, undefined)
  }
}
async function refreshConflict(preserveInput: boolean): Promise<void> {
  if (props.mode !== 'edit' || props.customerId === undefined || loading.value) return
  submitError.value = null
  loading.value = true

  try {
    const latest = await customerApi.getCustomerDetail(props.customerId)
    loadedVersion.value = latest.version
    if (!preserveInput) {
      await applyCustomerDetail(latest)
      return
    }

    const preservedIndustry = normalizeIndustryValue(industryValue.value) !== normalizeIndustryValue(industryBaseline.value)
    const preservedLicenseSnapshot = licenseTypeValue.value !== licenseTypeBaseline.value
      || licenseExpiryDateValue.value !== licenseExpiryDateBaseline.value
      || licenseIsPermanentValue.value !== licenseIsPermanentBaseline.value
    const preservedAuthorizedUsers = trimmedAuthorizedUsers(licenseAuthorizedUsersValue.value) !== trimmedAuthorizedUsers(licenseAuthorizedUsersBaseline.value)
    const previousLicenseType = licenseTypeValue.value
    const previousLicenseExpiryDate = licenseExpiryDateValue.value
    const previousLicenseIsPermanent = licenseIsPermanentValue.value
    const previousAuthorizedUsers = licenseAuthorizedUsersValue.value
    const mergedValues = mergeCustomerProfileValues(latest)
    const latestBaseline = buildEditableSnapshot(latest)
    const latestManual = manualLicenseOf(latest)
    const latestLicenseType = editableLicenseType(latestManual.license_type)

    ensureOption(latest.source_info)
    profileBaseline.value = latestBaseline
    industryBaseline.value = normalizeIndustryValue(latest.industry) ?? ''
    industryValue.value = preservedIndustry ? industryValue.value : latest.industry ?? ''
    retainedIndustryInfo.value = latest.industry_info ?? null
    const previousLicenseProduct = licenseProductValue.value
    const preservedLicenseProduct = previousLicenseProduct !== licenseProductBaseline.value
    licenseTypeBaseline.value = latestLicenseType
    licenseExpiryDateBaseline.value = latestManual.license_expiry_date ?? null
    licenseIsPermanentBaseline.value = latestManual.license_is_permanent ?? false
    licenseTypeValue.value = preservedLicenseSnapshot ? previousLicenseType : latestLicenseType
    licenseExpiryDateValue.value = preservedLicenseSnapshot ? previousLicenseExpiryDate : latestManual.license_expiry_date ?? null
    licenseIsPermanentValue.value = preservedLicenseSnapshot ? previousLicenseIsPermanent : latestManual.license_is_permanent ?? false
    licenseAuthorizedUsersBaseline.value = formatAuthorizedUsers(latestManual.license_authorized_users)
    licenseAuthorizedUsersValue.value = preservedAuthorizedUsers ? previousAuthorizedUsers : licenseAuthorizedUsersBaseline.value
    licenseProductBaseline.value = latestManual.license_product_public_id ?? ''
    licenseProductValue.value = preservedLicenseProduct ? previousLicenseProduct : licenseProductBaseline.value

    applyingFormValues.value = true
    setValues(mergedValues as unknown as CustomerForm | CustomerCreateForm, false)
    resetForm({ values: mergedValues as unknown as CustomerForm | CustomerCreateForm, errors: {} }, { force: true })
    await nextTick()
    clearFieldErrors()
    applyingFormValues.value = false
    const mergedProfileDirty = customerProfileFields.some((field) => hasProfileInputChanged(field, mergedValues, latestBaseline))
    const mergedIndustryDirty = normalizeIndustryValue(industryValue.value) !== normalizeIndustryValue(latestBaseline.industry)
    const mergedLicenseDirty = licenseTypeValue.value !== licenseTypeBaseline.value
      || licenseExpiryDateValue.value !== licenseExpiryDateBaseline.value
      || licenseIsPermanentValue.value !== licenseIsPermanentBaseline.value
    const mergedAuthorizedUsersDirty = trimmedAuthorizedUsers(licenseAuthorizedUsersValue.value) !== trimmedAuthorizedUsers(licenseAuthorizedUsersBaseline.value)
    const mergedLicenseProductDirty = licenseProductValue.value !== licenseProductBaseline.value
    isDirty.value = mergedProfileDirty || mergedIndustryDirty || mergedLicenseDirty || mergedAuthorizedUsersDirty || mergedLicenseProductDirty
  } catch (error) {
    submitError.value = toFeedbackError(error, '客户最新版本')
    handleApiError(error, '获取客户最新版本')
  } finally {
    loading.value = false
  }
}
function applySuccessfulWriteBaselines(customer: CustomerResponse): void {
  loadedVersion.value = customer.version
  profileBaseline.value = buildEditableSnapshot(customer)
  industryBaseline.value = customer.industry ?? ''
  industryValue.value = customer.industry ?? ''
  licenseTypeValue.value = editableLicenseType(customer.license_type)
  licenseExpiryDateValue.value = customer.license_expiry_date
  licenseTypeBaseline.value = licenseTypeValue.value
  licenseExpiryDateBaseline.value = licenseExpiryDateValue.value
  licenseIsPermanentValue.value = customer.license_is_permanent
  licenseIsPermanentBaseline.value = licenseIsPermanentValue.value
  licenseAuthorizedUsersValue.value = formatAuthorizedUsers(customer.license_authorized_users)
  licenseAuthorizedUsersBaseline.value = licenseAuthorizedUsersValue.value
  licenseProductValue.value = ''
  licenseProductBaseline.value = ''
  isDirty.value = false
}
function syncMoreInfoFormValues(): void {
  setFieldValue('industry', industryValue.value)
  setFieldValue('license_type', licenseTypeValue.value ?? '')
  setFieldValue('license_expiry_date', licenseExpiryDateValue.value ?? '')
  setFieldValue('license_is_permanent', licenseIsPermanentValue.value)
  setFieldValue('license_authorized_users', licenseAuthorizedUsersValue.value)
}

interface CreateRecovery {
  customerId: string | null
  keepCommand: boolean
}

function commandErrorMessage(error: Record<string, unknown> | null | undefined): string {
  const message = error?.['message']
  return typeof message === 'string' && message.length > 0 ? message : '请稍后重试'
}

/** 断网、超时或服务端说结果待确认时，只按操作号查结果，不重新提交。 */
const router = useRouter()

/** 那一次提交建成的客户：提示里叫它的名字，「查看」打开它的详情页。 */
function customerCreatedRecord(data: unknown): ReusedOperationRecord {
  const record = typeof data === 'object' && data !== null ? data : {}
  const id = 'id' in record ? record.id : undefined
  const accountName = 'account_name' in record ? record.account_name : undefined
  const publicId = typeof id === 'string' && isCustomerPublicId(id) ? id : null
  return {
    name: typeof accountName === 'string' && accountName.trim() !== '' ? accountName : '一个客户',
    href: publicId === null ? router.resolve({ name: 'Customers' }).href : router.resolve(customerDetailRoute(publicId)).href,
  }
}

async function recoverCustomerCreate(options: CommandRequestOptions): Promise<CreateRecovery> {
  try {
    const result: CommandExecutionResponse = await pollCommandStatus(options.operationId ?? '', {
      attempts: 8,
      intervalMs: 500,
    })
    if (result.status === 'SUCCEEDED') return { customerId: CustomerResponseSchema.parse(result.data).id, keepCommand: false }
    if (result.status === 'PENDING' || result.status === 'UNKNOWN') {
      handleOutcomeUnknown('新建客户')
      return { customerId: null, keepCommand: true }
    }
    toast.error('客户创建失败', { description: commandErrorMessage(result.error) })
    return { customerId: null, keepCommand: false }
  } catch {
    handleOutcomeUnknown('新建客户')
    return { customerId: null, keepCommand: true }
  }
}

function emitSuccessfulClose(entityId: string, operation: 'create' | 'update'): void {
  isDirty.value = false
  closeGuard.approveClose()
  emit('update:open', false)
  emit('success', { entityType: 'customer', entityId, operation, outcome: 'success', stateSyncRequested: true })
}
const submitForm = handleSubmit(async (formValues): Promise<void> => {
  licenseProductError.value = validateLicenseProduct()
  if (licenseProductError.value !== '') {
    document.getElementById('customer-license-product')?.scrollIntoView?.({ block: 'center' })
    return
  }
  // 授权人数依附于手填授权：只填人数、没有授权类型和到期日时没有可记录的对象。
  if (!licenseBlockHasValue() && trimmedAuthorizedUsers(licenseAuthorizedUsersValue.value) !== '' && licenseBlockDirty()) {
    setFieldError('license_authorized_users', LICENSE_USERS_REQUIRE_LICENSE)
    return
  }
  submitting.value = true
  try {
    if (props.mode === 'create') {
      const createData = formValues as CustomerCreateForm
      const createPayload: CustomerCreate = {
        account_name: createData.account_name,
        city: createData.city,
        address: normalizeOptionalText(createData.address),
        company_scale: createData.company_scale ?? null,
        source_public_id: createData.source_public_id,
        product_public_id: createData.product_public_id,
        default_procurement_method_id: createData.default_procurement_method_id ?? null,
        primary_contact: {
          name: createData.contact_name,
          mobile: createData.contact_mobile,
          position: createData.contact_position,
          gender: mapContactGenderToApi(createData.contact_gender),
          is_decision_maker: false,
        },
      }
      const createIndustry = normalizeIndustryValue(industryValue.value)
      if (createIndustry !== null) createPayload.industry = createIndustry
      const createExpiry = normalizeDateValue(licenseExpiryDateValue.value)
      if (licenseIsPermanentValue.value && licenseTypeValue.value === 'OFFICIAL') {
        createPayload.license_type = 'OFFICIAL'
        createPayload.license_expiry_date = null
        createPayload.license_is_permanent = true
      } else if (createExpiry !== null && licenseTypeValue.value !== null) {
        createPayload.license_type = licenseTypeValue.value
        createPayload.license_expiry_date = createExpiry
      }
      const createAuthorizedUsers = parseAuthorizedUsers(licenseAuthorizedUsersValue.value)
      if (typeof createAuthorizedUsers === 'number') createPayload.license_authorized_users = createAuthorizedUsers
      if (createPayload.license_type !== undefined) createPayload.license_product_public_id = licenseProductValue.value
      const options = createCommandOptions.value ?? createCommandRequestOptions()
      createCommandOptions.value = options
      let createdId: string | null = null
      let keepCommand = true
      try {
        const result = await customerApi.createCustomer(createPayload, options)
        if (result.status === 'SUCCEEDED') {
          createdId = CustomerResponseSchema.parse(result.data).id
        } else if (result.status === 'PENDING' || result.status === 'UNKNOWN') {
          const recovery = await recoverCustomerCreate(options)
          createdId = recovery.customerId
          keepCommand = recovery.keepCommand
        } else {
          // 确定失败：服务端给的原因原样给销售，改完可以重新提交。
          toast.error('客户创建失败', { description: commandErrorMessage(result.error) })
          keepCommand = false
        }
      } catch (error: unknown) {
        const reusedOperationId = reusedOperationIdFromError(error)
        if (reusedOperationId !== null) {
          if (await reportReusedOperation(reusedOperationId, customerCreatedRecord)) {
            // 那一条已经创建，这次改过的内容留在表单里；下一次按新的操作提交。
            createCommandOptions.value = null
          } else {
            // 那一条暂时读不到：结果仍未知，操作号留着，下一次同号提交会被再次指回那一条。
            handleOutcomeUnknown('新建客户')
          }
          return
        }
        const operationId = operationIdFromError(error)
        if (isNetworkOrTimeoutError(error) || operationId !== null || isOutcomeUnknown(error)) {
          const recovery = await recoverCustomerCreate(operationId === null ? options : { ...options, operationId })
          createdId = recovery.customerId
          keepCommand = recovery.keepCommand
        } else {
          // 服务端明确拒绝：操作号留着。上一次若已落地，改完再提会被指回那一次的结果；没有记录就是新的一次提交。
          throw error
        }
      }
      if (createdId === null) {
        // 结果未知时弹窗留着、内容都在，下次重试用同一个键；只有服务端记下确定失败才换新的一次提交。
        if (!keepCommand) createCommandOptions.value = null
        return
      }
      toast.success('客户创建成功')
      emitSuccessfulClose(createdId, 'create')
      return
    }

    if (props.customerId === undefined || loadedVersion.value === null) return
    const editData = formValues as CustomerEditForm
    const payload = buildCustomerUpdatePayload(buildCurrentSnapshot(editData), profileBaseline.value, loadedVersion.value)
    if (payload !== null) {
      const updatedCustomer = await customerApi.updateCustomer(props.customerId, payload)
      toast.success('客户更新成功')
      applySuccessfulWriteBaselines(updatedCustomer)
      emitSuccessfulClose(updatedCustomer.id, 'update')
      return
    }

    emitSuccessfulClose(props.customerId, 'update')
  } catch (error) {
    submitError.value = toFeedbackError(error, props.mode === 'create' ? '创建客户' : '更新客户', { operation: 'write' })
    for (const fieldError of submitError.value.fieldErrors ?? []) {
      if (fieldError.field in fieldLabels) setFieldError(fieldError.field as keyof CustomerForm | keyof CustomerCreateForm, fieldError.message)
    }
    if ((submitError.value.fieldErrors?.length ?? 0) > 0) await focusFirstError()
    if (submitError.value.kind !== 'validation' && submitError.value.kind !== 'conflict') handleApiError(error, props.mode === 'create' ? '创建客户' : '更新客户')
  } finally {
    submitting.value = false
  }
}, async () => { await focusFirstError() })
async function onSubmit(event: Event): Promise<void> {
  syncMoreInfoFormValues()
  await submitForm(event)
}
function handleOpenChange(open: boolean): void { closeGuard.handleOpenChange(open) }
function handleCancel(): void { closeGuard.requestClose() }
</script>


<template>
  <Dialog :open="props.open" @update:open="handleOpenChange">
    <DialogContent size="lg" v-bind="elevated ? { elevated: true } : {}" class="customer-form-dialog">
      <DialogHeader>
        <DialogTitle>{{ mode === 'create' ? '新建客户' : '编辑客户' }}</DialogTitle>
        <DialogDescription data-testid="customer-dialog-description" class="text-sm text-muted-foreground">
          {{ mode === 'create' ? '填写客户基础信息和联系人信息' : '先修改常用客户资料，更多信息按需展开' }}
        </DialogDescription>
      </DialogHeader>

      <div class="customer-form-dialog__body">

      <DataViewStatePanel v-if="loading" state="loading" loading-type="list" />

      <ErrorState
        v-else-if="loadError"
        :variant="loadError.kind === 'permission' ? 'forbidden' : 'error'"
        :title="loadError.title"
        :description="loadError.description"
      >
        <template #action>
          <Button type="button" variant="outline" @click="retryCustomerDetail">
            重新加载
          </Button>
        </template>
      </ErrorState>

      <form v-else id="customer-form" class="space-y-4" @submit="onSubmit">
        <div v-if="submitError" class="rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm" role="alert" aria-live="assertive">
          <p class="font-medium">{{ submitError.title }}</p>
          <p>{{ submitError.description }}</p>
          <div v-if="submitError.kind === 'conflict'" class="mt-2 flex flex-wrap gap-2">
            <Button type="button" variant="outline" size="sm" @click="refreshConflict(false)">
              使用最新数据
            </Button>
            <Button type="button" variant="outline" size="sm" @click="refreshConflict(true)">
              保留当前输入并继续编辑
            </Button>
          </div>
        </div>
        <FormErrorSummary :items="errorSummary" />
        <div
          v-if="optionsError"
          class="rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm text-tone-danger"
          role="alert"
        >
          <p>部分选项暂时无法加载，受影响字段已禁用，请重试后再保存。</p>
          <ul class="mt-1 list-inside list-disc">
            <li v-if="sourceOptionsError">获客来源</li>
            <li v-if="procurementMethodsError">采购方式</li>
          </ul>
          <Button class="mt-2" type="button" variant="outline" @click="retryOptions">
            重试选项加载
          </Button>
        </div>

        <!-- Basic Information Section -->
        <div v-if="mode === 'edit'" id="customer-basic-info-heading" class="flex items-center justify-between text-sm font-semibold text-foreground">
          <span>基础信息</span>
          <span class="text-xs font-medium text-muted-foreground">常用字段</span>
        </div>
        <div class="space-y-4">
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <!-- Customer Name (required) -->
            <Field v-slot="{ value, handleChange, errorMessage }" name="account_name">
              <InputField
                id="customer-account-name"
                :model-value="String(value ?? '')"
                label="客户名称"
                required
                autocomplete="organization"
                placeholder="请输入客户名称"
                :error="errorMessage ?? ''"
                @update:model-value="handleChange"
              />
            </Field>

            <!-- City (required) -->
            <Field v-slot="{ value, handleChange, errorMessage }" name="city">
              <InputField
                id="customer-city"
                :model-value="String(value ?? '')"
                label="所在城市"
                required
                autocomplete="address-level2"
                placeholder="请输入城市"
                :error="errorMessage ?? ''"
                @update:model-value="handleChange"
              />
            </Field>

            <Field v-slot="{ value, handleChange, errorMessage }" name="source_public_id">
              <SelectField
                id="customer-source"
                :model-value="String(value ?? '')"
                label="客户来源"
                required
                :options="sourceSelectOptions"
                placeholder="请选择来源"
                :disabled="sourceOptionsLoading || sourceOptionsError !== null"
                :error="errorMessage ?? ''"
                @update:model-value="handleChange"
              />
            </Field>

            <Field v-slot="{ value, handleChange, errorMessage }" name="product_public_id">
              <div class="grid gap-space-1 sm:col-span-2">
                <ProductIntentPicker
                  :model-value="String(value ?? '')"
                  id-prefix="customer-product"
                  :invalid="Boolean(errorMessage)"
                  @update:model-value="handleChange"
                />
                <p v-if="errorMessage" id="customer-product-error" class="text-caption text-tone-danger" role="alert">{{ errorMessage }}</p>
              </div>
            </Field>

            <!-- Company Scale -->
            <Field v-slot="{ value, handleChange, errorMessage }" name="company_scale">
              <div class="grid gap-space-1 sm:col-span-2">
                <p id="customer-company-scale-label" class="text-caption font-medium text-foreground">
                  公司规模 <span class="text-danger" aria-hidden="true">*</span>
                </p>
                <SegmentedChoiceControl
                  id="customer-company-scale"
                  :model-value="String(value ?? '')"
                  :options="companyScaleSelectOptions"
                  labelled-by="customer-company-scale-label"
                  id-prefix="customer-company-scale"
                  :invalid="Boolean(errorMessage)"
                  :described-by="errorMessage ? 'customer-company-scale-error' : undefined"
                  :style="{ '--segmented-choice-columns': String(companyScaleSelectOptions.length) }"
                  @update:model-value="handleChange"
                />
                <p v-if="errorMessage" id="customer-company-scale-error" class="text-caption text-tone-danger" role="alert">{{ errorMessage }}</p>
              </div>
            </Field>

            <!-- Default Procurement Method -->
            <Field v-slot="{ value, handleChange, errorMessage }" name="default_procurement_method_id">
              <SelectField
                id="customer-procurement-method"
                :model-value="String(value ?? '')"
                label="采购方式"
                required
                :options="procurementMethodSelectOptions"
                :placeholder="procurementMethodsLoading ? '采购方式加载中' : '请选择采购方式'"
                :disabled="procurementMethodsLoading || procurementMethodsError !== null"
                :error="errorMessage ?? ''"
                @update:model-value="(selectedValue) => handleProcurementMethodChange(selectedValue, handleChange)"
              />
            </Field>
          </div>

          <!-- Address (full width) -->
          <Field v-slot="{ value, handleChange, errorMessage }" name="address">
            <InputField
              id="customer-address"
              :model-value="String(value ?? '')"
              label="详细地址"
              autocomplete="street-address"
              placeholder="请输入详细地址"
              :error="errorMessage ?? ''"
              @update:model-value="handleChange"
            />
          </Field>
        </div>
        <div v-if="mode === 'create'" class="space-y-4 pt-4 border-t">
          <h3 class="text-sm font-medium text-muted-foreground">联系人信息</h3>

          <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field v-slot="{ value, handleChange, errorMessage }" name="contact_name">
              <InputField
                id="customer-contact-name"
                :model-value="String(value ?? '')"
                label="联系人姓名"
                required
                autocomplete="name"
                placeholder="请输入联系人姓名"
                :error="errorMessage ?? ''"
                @update:model-value="handleChange"
              />
            </Field>

            <Field v-slot="{ value, handleChange, errorMessage }" name="contact_mobile">
              <InputField
                id="customer-contact-mobile"
                :model-value="String(value ?? '')"
                label="联系电话"
                required
                type="tel"
                autocomplete="tel"
                placeholder="请输入联系电话"
                :error="errorMessage ?? ''"
                @update:model-value="handleChange"
              />
            </Field>

            <Field v-slot="{ value, handleChange, errorMessage }" name="contact_position">
              <InputField
                id="customer-contact-position"
                :model-value="String(value ?? '')"
                label="职位"
                required
                placeholder="请输入职位"
                :error="errorMessage ?? ''"
                @update:model-value="handleChange"
              />
            </Field>

            <div class="grid gap-1">
              <div id="customer-contact-gender-label" class="flex h-5 items-center text-caption font-medium text-foreground">
                性别 <span class="text-danger" aria-hidden="true">*</span>
              </div>
              <SegmentedChoiceControl
                v-model="contactGenderValue"
                :options="genderOptions"
                labelled-by="customer-contact-gender-label"
                id-prefix="customer-contact-gender"
              />
              <p v-if="contactGenderError" class="m-0 text-caption font-medium text-danger" role="alert">
                {{ contactGenderError }}
              </p>
            </div>
          </div>
        </div>

        <FormCollapsibleSection
          :open="moreInfoOpen"
          title="更多客户信息"
          :filled-count="moreInfoCount"
          trigger-id="customer-more-info-trigger"
          content-id="customer-more-info-content"
          :unmount-on-hide="false"
          @update:open="handleMoreInfoChange"
        >
          <div class="grid gap-4 px-1 pt-3">
            <div v-if="industryHierarchyError" class="rounded-md border border-destructive/30 bg-destructive/5 p-2 text-sm" role="alert">
              <span>{{ industryHierarchyError.description }}</span>
              <Button type="button" variant="outline" size="sm" class="ml-2" @click="fetchIndustryHierarchy">重试</Button>
            </div>
            <div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div class="grid gap-space-1 sm:col-span-2">
                <ProductIntentPicker
                  :model-value="licenseProductValue"
                  id-prefix="customer-license-product"
                  label="授权产品"
                  :required="licenseBlockHasValue()"
                  :invalid="licenseProductError !== ''"
                  :disabled="writeSubmitting"
                  @update:model-value="handleLicenseProductChange"
                />
                <p v-if="licenseProductError !== ''" id="customer-license-product-error" class="m-0 text-caption font-medium text-tone-danger" role="alert" data-testid="customer-license-product-error">{{ licenseProductError }}</p>
              </div>
              <IndustryHierarchySelectField
                id="customer-industry"
                v-model="industryValue"
                :hierarchy="industryHierarchy"
                :loading="industryHierarchyLoading"
                :error="industryHierarchyError?.description ?? industryErrorMessage"
                :disabled="industryHierarchyError !== null"
                :retained-industry-info="retainedIndustryInfo"
                label="行业"
              />
              <div class="grid gap-1">
                <p id="customer-license-type-label" class="m-0 flex h-5 items-center text-caption font-medium text-foreground">授权类型</p>
                <SegmentedChoiceControl
                  id="customer-license-type"
                  class="customer-license-type"
                  :model-value="licenseTypeValue ?? ''"
                  :options="customerLicenseTypeOptions"
                  :disabled="writeSubmitting"
                  labelled-by="customer-license-type-label"
                  id-prefix="customer-license-type"
                  style="--segmented-choice-columns: 2"
                  @update:model-value="handleLicenseTypeChange"
                />
              </div>
              <DateField
                id="customer-license-expiry-date"
                label="授权到期日"
                :model-value="licenseExpiryDateValue === null ? null : new Date(`${licenseExpiryDateValue}T00:00:00`)"
                :placeholder="licenseIsPermanentValue ? '永久有效' : '请选择日期'"
                :disabled="writeSubmitting || licenseIsPermanentValue"
                @update:model-value="licenseExpiryDateValue = $event === null ? null : formatLocalDate($event)"
              >
                <template #label-action>
                  <div class="customer-license-expiry__permanent">
                    <FieldHelpTip v-if="licenseTypeValue === 'TRIAL'" label="试用授权规则">{{ CUSTOMER_TRIAL_PERMANENT_ERROR }}</FieldHelpTip>
                    <Switch
                      id="customer-license-permanent"
                      size="sm"
                      :model-value="licenseIsPermanentValue"
                      :disabled="writeSubmitting || licenseTypeValue !== 'OFFICIAL'"
                      @update:model-value="handleLicensePermanentChange"
                    />
                    <Label for="customer-license-permanent" class="text-caption text-foreground">永久</Label>
                  </div>
                </template>
              </DateField>
              <InputField
                id="customer-license-authorized-users"
                name="license_authorized_users"
                :model-value="licenseAuthorizedUsersValue"
                label="授权人数"
                inputmode="numeric"
                autocomplete="off"
                :disabled="writeSubmitting"
                :error="authorizedUsersErrorMessage"
                @update:model-value="licenseAuthorizedUsersValue = String($event ?? '')"
              />
            </div>
            <p class="text-xs leading-relaxed text-muted-foreground">手填的授权记在这个产品名下，不创建 License 申请、不发起审批，也不修改正式 License 记录。</p>
            <p class="customer-license-status text-sm"><span class="font-medium">授权状态：</span><StatusBadge type="licenseStatus" :status="licenseDisplayStatus({ license_type: licenseTypeValue, license_expiry_date: licenseExpiryDateValue, license_is_permanent: licenseIsPermanentValue })" /></p>
          </div>
        </FormCollapsibleSection>
      </form>
      </div>

      <DialogFooter class="customer-form-dialog__footer">
        <Button variant="outline" type="button" :disabled="writeSubmitting" @click="handleCancel">
          取消
        </Button>
        <Button type="submit" form="customer-form" :loading="submitting" :disabled="writeSubmitting || optionsLoading || optionsError">
          {{ mode === 'create' ? '创建客户' : '保存客户资料' }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

<style lang="scss">
@use '@/styles/tokens.scss' as *;

/* 非 scoped：DialogContent 经 Portal 渲染，scoped data 属性不随 class 传递 */
.customer-form-dialog {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  max-height: min(90vh, 90dvh);
  overflow: hidden;
}

.customer-form-dialog__body {
  display: flex;
  min-height: 0;
  flex-direction: column;
  gap: $space-4;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding-inline: calc(2px + 2px);
  scroll-padding-bottom: calc($space-6 + var(--safe-bottom));
}

.customer-form-dialog__footer {
  gap: $space-2;
  padding-top: $space-4;
  border-top: 1px solid hsl(var(--border));
}

.customer-form-dialog .customer-license-expiry__permanent {
  display: flex;
  align-items: center;
  gap: $space-1;
}

.customer-form-dialog .customer-license-type {
  .segmented-choice__option--warning {
    --license-type-foreground: color-mix(in srgb, hsl(var(--status-warning)) var(--status-fg-mix), hsl(var(--foreground)));
    --license-type-background: color-mix(in srgb, hsl(var(--status-warning)) var(--status-bg-mix), transparent);
  }

  .segmented-choice__option--success {
    --license-type-foreground: color-mix(in srgb, hsl(var(--status-success)) var(--status-fg-mix), hsl(var(--foreground)));
    --license-type-background: color-mix(in srgb, hsl(var(--status-success)) var(--status-bg-mix), transparent);
  }

  .segmented-choice__option:not(:disabled) {
    color: var(--license-type-foreground);
  }

  .segmented-choice__option--active {
    border-color: var(--license-type-foreground);
    background: var(--license-type-background);
    box-shadow: inset 0 0 0 1px var(--license-type-foreground);
  }
}
</style>
