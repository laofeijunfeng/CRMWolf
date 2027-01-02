<script setup lang="ts">
import { computed, nextTick, ref, watch, type Component } from 'vue'
import { useMediaQuery } from '@vueuse/core'
import { toast } from 'vue-sonner'
import DealJourneyDetailContent from '@/components/panels/DealJourneyDetailContent.vue'
import DetailContextHost from '@/components/crmwolf/DetailContextHost.vue'
import DetailSplitSheet from '@/components/ui/detail-sheet/DetailSplitSheet.vue'
import { SPLIT_DRAWER_QUERY, type DetailSplitMode, type DetailSplitPathSegment } from '@/components/ui/detail-sheet/detailSplit'
import { DetailSheetAddMenu, type DetailSheetAddMenuItem } from '@/components/ui/detail-sheet'
import ContractDetailContent from '@/components/panels/ContractDetailContent.vue'
import PaymentPlanDetailContent from '@/components/panels/PaymentPlanDetailContent.vue'
import PaymentRecordDetailContent from '@/components/panels/PaymentRecordDetailContent.vue'
import InvoiceDetailSheet from '@/components/panels/InvoiceDetailSheet.vue'
import LicenseApplicationDetailContent from '@/components/panels/LicenseApplicationDetailContent.vue'
import OpportunityDetailContent from '@/components/panels/OpportunityDetailContent.vue'
import ContractFormDialog from '@/components/dialogs/ContractFormDialog.vue'
import EditRecordDialog from '@/components/dialogs/EditRecordDialog.vue'
import contractApi, { type ContractListResponse, type ContractResponse } from '@/api/contract'
import approvalGenericApi from '@/api/approvalGeneric'
import paymentApi, {
  type ApprovalInfo,
  type ApprovalInfoLite,
  type PaymentPlanResponse,
  type PaymentRecordInfo,
  type PaymentRecordUpdate,
} from '@/api/payment'
import type { CustomerMemberAccessLevel } from '@/api/customer'
import type { DealJourney } from '@/api/dealJourney'
import type { Opportunity } from '@/api/opportunity'
import { useDetailContextStack } from '@/composables/useDetailContextStack'
import type { InvoiceApplicationResponse } from '@/api/invoice'
import type { LicenseApplicationResponse } from '@/api/licenseApplication'
import type { DetailContextNode } from '@/types/detailContext'
import { useApprovalStore } from '@/stores/approval'
import { confirmDelete } from '@/utils/confirmDialog'
import { handleApiError } from '@/utils/errorHandler'
import AskAssistantButton from '@/components/agent/AskAssistantButton.vue'
import CollaborationNoteSplitPane from '@/components/notes/CollaborationNoteSplitPane.vue'
import CollaborationNoteHeaderBar from '@/components/notes/CollaborationNoteHeaderBar.vue'
import type { CollaborationNotePaneHeaderRef } from '@/components/notes/noteFormat'
import CollaborationNoteModal from '@/components/notes/CollaborationNoteModal.vue'
import type { CollaborationNoteResponse } from '@/api/collaborationNote'
import { ListFilter, MoreHorizontal } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import AddToCampaignDialog from '@/components/campaigns/AddToCampaignDialog.vue'

interface Props {
  elevated?: boolean
  customerId: string
  customerName?: string | undefined
  journeyId: string
  journeyName?: string
  journey?: DealJourney | null
  targetTab?: 'overview' | 'timeline' | null | undefined
  targetDiscussionId?: string | null | undefined
  embedded?: boolean
  canEditCustomerBilling?: boolean | null
  /** 当前用户在旅程客户的协作成员级别 (CRM-302)：null = 已确认不是成员；不传 = 未知，由旅程内容自己拉成员列表 */
  customerMemberLevel?: CustomerMemberAccessLevel | null | undefined
  contextPrefix?: readonly DetailContextNode[]
  /** v2 并排右栏：隐藏自带的面包屑抬头，路径由并排容器画 */
  hideHeader?: boolean
  /**
   * 内部下钻栈的最大节点数（含旅程）：并排右栏传 2（路径最多三段：客户 › 旅程 › 单据）；
   * 独立旅程抽屉的并排传 3，电脑端实际只用到两段——回款记录在旅程里有自己的卡片，不必先进回款计划。
   */
  maxDepth?: number
  /**
   * stack：单栏，旅程与记录互相替换（手机 5 层面包屑栈 / 并排右栏里的旅程宿主，后者再配 hideHeader）；
   * split：旅程留在左栏做目录，记录开在右栏——一级打开 › 二级并排 › 三级下钻（独立旅程抽屉的电脑端）。
   */
  layout?: DetailJourneyHostLayout
}

interface ContractOpportunityContext {
  id: string
  opportunity_name: string
  customer_id: string
  customer_name?: string
  total_amount: number
  user_count: number
  license_type: string
  subscription_years: number | null
  trade_party_customer_id?: string | null
  trade_party_name?: string | null
  trade_party_hidden?: boolean
}

interface CreateContractPayload {
  opportunityId: string
  customerId: string
  customerName: string
  opportunityName: string
  totalAmount: number
  userCount: number
  licenseType: string
  subscriptionYears: number | null
  tradePartyCustomerId: string | null
  tradePartyName: string | null
  tradePartyHidden: boolean
}

interface JourneyContentExpose {
  refresh: () => Promise<boolean>
  /** 财务权（与旅程里「删除授权」的门控同源）：授权详情底栏的「删除」按它显隐 */
  canDeleteLicenseApplication: boolean
  /** 内容加载到的旅程名（旧桩没有这个字段） */
  journeyName?: string
  refreshNote?: () => Promise<void>
  syncDealNote?: (saved: CollaborationNoteResponse) => void
  refreshCampaignBacklinks?: () => Promise<void>
  guardClose?: () => Promise<boolean>
  hasMobileAddTarget?: boolean
  mobileAddItems?: DetailSheetAddMenuItem[]
  handleMobileAddSelect?: (id: string) => void
}

/** 右栏里的单据暴露给本宿主的三样：重读，以及商机 / 合同才有的「问助手」 */
interface FocusRecordExpose {
  refresh?: () => Promise<unknown>
  canAskAssistant?: boolean
  askAssistant?: () => void
}

interface SelectedPaymentRecord {
  record: PaymentRecordInfo
  stageName: string
  approval: ApprovalInfo | ApprovalInfoLite | null
}

interface ShellExpose {
  focusBackButton?: () => void
}

type DetailJourneyHostLayout = 'stack' | 'split'

const props = withDefaults(defineProps<Props>(), {
  customerName: '',
  journeyName: '',
  journey: null,
  targetTab: null,
  targetDiscussionId: null,
  embedded: false,
  canEditCustomerBilling: null,
  customerMemberLevel: undefined,
  contextPrefix: () => [],
  hideHeader: false,
  maxDepth: 5,
  layout: 'stack',
})

const emit = defineEmits<{
  close: []
  refresh: []
  'view-customer': [customerId: string]
  'note-saved': [note: CollaborationNoteResponse]
}>()

const approvalStore = useApprovalStore()
const journeyContentRef = ref<JourneyContentExpose | null>(null)
const journeyContentContainerRef = ref<HTMLElement | null>(null)
const shellRef = ref<ShellExpose | null>(null)

/** 右栏里正打开的单据（六类共用一个引用，同一时刻只有一份） */
const focusRecordRef = ref<FocusRecordExpose | null>(null)
const notePaneRef = ref<CollaborationNotePaneHeaderRef | null>(null)
const openedNoteSnapshot = ref<CollaborationNoteResponse | null>(null)
const noteForceReadonly = ref(false)
const noteInitialShowHistory = ref(false)
const noteModalOpen = ref(false)
const contractDialogOpen = ref(false)
const editingContract = ref<ContractResponse | null>(null)
const fixedContractOpportunity = ref<ContractOpportunityContext | null>(null)
const selectedPaymentRecord = ref<SelectedPaymentRecord | null>(null)
const selectedLicense = ref<LicenseApplicationResponse | null>(null)
const recordEditDialogOpen = ref(false)
const recordEditSubmitting = ref(false)
const isRecordResubmitMode = ref(false)
const addToCampaignOpen = ref(false)

const detailContextStack = useDetailContextStack(props.maxDepth)
const contextTriggers = new Map<string, HTMLElement>()
const planSnapshots = new Map<string, PaymentPlanResponse>()
// 最近打开过的记录：‹ 回旅程后它那一行仍高亮，换旅程或这条被删掉才清
const lastRecordNode = ref<DetailContextNode | null>(null)

const journeyLabel = (): string => {
  const fromProps = props.journeyName?.trim()
  if (fromProps !== undefined && fromProps !== '') return fromProps
  const fromJourney = props.journey?.name?.trim()
  if (fromJourney !== undefined && fromJourney !== '') return fromJourney
  return '业务旅程'
}
const nodeKey = (node: DetailContextNode): string => `${node.type}:${node.id}`

function createJourneyNode(): DetailContextNode {
  return {
    type: 'journey',
    id: props.journeyId,
    label: journeyLabel(),
    source: 'list',
  }
}

// 路径末段是记录名（v3 图 75）：合同名 / 期次 / 发票号 / 申请编号 / 商机名，不写泛称
const firstText = (...values: (string | null | undefined)[]): string =>
  values.find(value => value !== undefined && value !== null && value.trim() !== '')?.trim() ?? ''

const planName = (plan: PaymentPlanResponse): string => firstText(plan.stage_name, plan.plan_number, `回款计划 #${plan.id}`)
const invoiceName = (application: InvoiceApplicationResponse): string =>
  firstText(application.invoice_number, application.application_number, '发票')
const recordName = (record: PaymentRecordInfo): string => `回款记录 #${record.id}`

function createContractNode(contractId: number, parentId: string, label: string | null | undefined): DetailContextNode {
  return {
    type: 'contract',
    id: String(contractId),
    label: firstText(label, `合同 #${contractId}`),
    parentType: 'journey',
    parentId,
    source: 'related-object',
  }
}

function createPlanNode(plan: PaymentPlanResponse, contractId: string): DetailContextNode {
  return {
    type: 'payment-plan',
    id: String(plan.id),
    label: planName(plan),
    parentType: 'contract',
    parentId: contractId,
    source: 'related-object',
  }
}

function createRecordNode(record: PaymentRecordInfo, planId: string): DetailContextNode {
  return {
    type: 'payment-record',
    id: String(record.id),
    label: recordName(record),
    parentType: 'payment-plan',
    parentId: planId,
    source: 'related-object',
  }
}

function createInvoiceNode(application: InvoiceApplicationResponse, journeyNodeId: string): DetailContextNode {
  return {
    type: 'invoice',
    id: String(application.id),
    label: invoiceName(application),
    parentType: 'journey',
    parentId: journeyNodeId,
    source: 'related-object',
  }
}

function createLicenseNode(application: LicenseApplicationResponse, journeyNodeId: string): DetailContextNode {
  return {
    type: 'license',
    id: String(application.id),
    label: firstText(application.application_number, `授权 #${application.id}`),
    parentType: 'journey',
    parentId: journeyNodeId,
    source: 'related-object',
  }
}

function createOpportunityNode(opportunity: Opportunity, journeyNodeId: string): DetailContextNode {
  return {
    type: 'opportunity',
    id: opportunity.id,
    label: firstText(opportunity.opportunity_name, '商机'),
    parentType: 'journey',
    parentId: journeyNodeId,
    source: 'related-object',
  }
}

function createDealNoteNode(journeyNodeId: string): DetailContextNode {
  return {
    type: 'deal-note',
    id: props.journeyId,
    label: '客户长期笔记',
    parentType: 'journey',
    parentId: journeyNodeId,
    source: 'related-object',
  }
}

/** 路径里旅程那一段的名字：入参给的 › 内容加载到的 › 泛称 */
const resolvedJourneyLabel = computed<string>(() =>
  firstText(props.journeyName, props.journey?.name, journeyContentRef.value?.journeyName, '业务旅程'))
const displayNodes = computed<DetailContextNode[]>(() => [
  ...props.contextPrefix,
  ...detailContextStack.nodes.value.map(node =>
    node.type === 'journey' ? { ...node, label: resolvedJourneyLabel.value } : node),
])
const currentNode = computed<DetailContextNode | null>(() => detailContextStack.current.value)
const currentContractId = computed<number | null>(() =>
  currentNode.value?.type === 'contract' ? Number(currentNode.value.id) : null)
const currentPlanId = computed<number | null>(() =>
  currentNode.value?.type === 'payment-plan' ? Number(currentNode.value.id) : null)
const currentRecordId = computed<number | null>(() =>
  currentNode.value?.type === 'payment-record' ? Number(currentNode.value.id) : null)
const currentInvoiceId = computed<number | null>(() =>
  currentNode.value?.type === 'invoice' ? Number(currentNode.value.id) : null)
const currentLicenseId = computed<number | null>(() =>
  currentNode.value?.type === 'license' ? Number(currentNode.value.id) : null)
const currentOpportunityId = computed<string | null>(() =>
  currentNode.value?.type === 'opportunity' ? currentNode.value.id : null)
const isDealNoteFocused = computed<boolean>(() => currentNode.value?.type === 'deal-note')
const licenseCanDelete = computed<boolean>(() => journeyContentRef.value?.canDeleteLicenseApplication === true)
const showContextHeader = computed<boolean>(() =>
  !props.hideHeader && !isSplitLayout.value && (props.contextPrefix.length > 0 || detailContextStack.depth.value > 1))
type RecordNodeType = Exclude<DetailContextNode['type'], 'customer' | 'journey' | 'deal-note'>
const isRecordNode = (node: DetailContextNode | null): node is DetailContextNode & { type: RecordNodeType } =>
  node !== null && node.type !== 'customer' && node.type !== 'journey' && node.type !== 'deal-note'

// ==================== 并排布局（layout="split"）：旅程是目录，记录是焦点 ====================
const isSplitLayout = computed<boolean>(() => props.layout === 'split')
const isWideViewport = useMediaQuery(SPLIT_DRAWER_QUERY)
/** 旅程本身不开右栏；打开一条记录后才并排（≥1280）或原地替换（768–1279） */
const splitMode = computed<DetailSplitMode>(() => {
  if (!isSplitLayout.value || detailContextStack.depth.value <= 1) return 'single'
  return isWideViewport.value ? 'split' : 'replace'
})
/** 路径 = 栈里的节点（旅程 › 记录名 › 记录的下一级），上级段可点 */
const splitPath = computed<DetailSplitPathSegment[]>(() =>
  displayNodes.value.map((node, index) => ({ label: node.label, clickable: index < displayNodes.value.length - 1 })))
/** 右栏比它的根（第一条记录）深了一层：回款计划里再点一条回款记录 */
const splitDrilled = computed<boolean>(() => detailContextStack.depth.value > 2)
/** 旅程做目录时不带底栏（整屏只留右栏那一条） */
const hideJourneyFooter = computed<boolean>(() => isSplitLayout.value && detailContextStack.depth.value > 1)
const shellComponent = computed<Component>(() => (isSplitLayout.value ? DetailSplitSheet : DetailContextHost))
const shellBindings = computed<Record<string, unknown>>(() => (isSplitLayout.value
  ? { mode: splitMode.value, path: splitPath.value, drilled: splitDrilled.value, closeLabel: '关闭业务旅程详情' }
  : { nodes: displayNodes.value, canGoBack: canGoBack.value, showHeader: showContextHeader.value }))

// 右栏正打开（或最近打开过）的那条记录：旅程里的记录行按它高亮，‹ 回旅程后仍认得出刚看的是哪条；
// 右栏是长期笔记时只高亮笔记卡
const activeRecord = computed(() => {
  if (isDealNoteFocused.value) return null
  const node = isRecordNode(currentNode.value) ? currentNode.value : lastRecordNode.value
  return isRecordNode(node) ? { kind: node.type, id: node.id } : null
})
const canGoBack = computed<boolean>(() => showContextHeader.value)
/** 右栏里的商机 / 合同能带进助手：「问助手」放在右栏抬头行尾，由画那条抬头的一层来放（本宿主，或外层抽屉） */
const canAskAssistant = computed<boolean>(() => !isDealNoteFocused.value && focusRecordRef.value?.canAskAssistant === true)
const askAssistant = (): void => { focusRecordRef.value?.askAssistant?.() }

function resetContextState(): void {
  detailContextStack.reset([createJourneyNode()])
  contextTriggers.clear()
  planSnapshots.clear()
  selectedPaymentRecord.value = null
  selectedLicense.value = null
  lastRecordNode.value = null
  isRecordResubmitMode.value = false
  recordEditDialogOpen.value = false
  openedNoteSnapshot.value = null
  noteForceReadonly.value = false
  noteModalOpen.value = false
  addToCampaignOpen.value = false
}

function prefixIdentity(nodes: readonly DetailContextNode[]): string {
  return nodes.map(node => `${node.type}:${node.id}`).join('|')
}

watch(
  [
    (): string => props.journeyId,
    (): string => journeyLabel(),
    (): string => prefixIdentity(props.contextPrefix),
  ] as const,
  () => { resetContextState() },
  { immediate: true },
)

watch(currentNode, (node) => {
  if (isRecordNode(node)) lastRecordNode.value = node
}, { immediate: true })

function rememberTrigger(node: DetailContextNode): void {
  const activeElement = document.activeElement
  if (activeElement instanceof HTMLElement) {
    contextTriggers.set(nodeKey(node), activeElement)
  }
}

function forgetTriggers(nodes: readonly DetailContextNode[]): void {
  for (const node of nodes) {
    contextTriggers.delete(nodeKey(node))
  }
}

function restoreFocus(removedNodes: readonly DetailContextNode[]): void {
  for (const node of removedNodes) {
    const trigger = contextTriggers.get(nodeKey(node))
    if (trigger !== undefined && trigger.isConnected) {
      trigger.focus()
      return
    }
  }
  if (showContextHeader.value || isSplitLayout.value) {
    shellRef.value?.focusBackButton?.()
    return
  }
  journeyContentContainerRef.value?.focus()
}

async function guardDirtyNote(kind: 'close' | 'leave' = 'close'): Promise<boolean> {
  if (!isDealNoteFocused.value || notePaneRef.value === null) return true
  return await notePaneRef.value.guardDiscard(kind)
}

async function handleOpenDealNote(
  snapshot: CollaborationNoteResponse | null,
  forceReadonly = false,
  showHistory = false,
): Promise<void> {
  if (isDealNoteFocused.value && noteForceReadonly.value === forceReadonly) {
    if (showHistory) {
      notePaneRef.value?.openHistory()
    }
    return
  }
  if (!(await guardDirtyNote('leave'))) return
  openedNoteSnapshot.value = snapshot
  noteForceReadonly.value = forceReadonly
  noteInitialShowHistory.value = showHistory
  if (!isSplitLayout.value) {
    noteModalOpen.value = true
    return
  }
  const journeyNode = detailContextStack.nodes.value[0]
  if (journeyNode === undefined || journeyNode.type !== 'journey') return
  const noteNode = createDealNoteNode(journeyNode.id)
  rememberTrigger(noteNode)
  detailContextStack.reset([journeyNode])
  detailContextStack.push(noteNode)
}

function handleNoteSaved(saved: CollaborationNoteResponse): void {
  openedNoteSnapshot.value = saved
  journeyContentRef.value?.syncDealNote?.(saved)
  emit('note-saved', saved)
}

function handleNoteUpdated(updated: CollaborationNoteResponse): void {
  openedNoteSnapshot.value = updated
  journeyContentRef.value?.syncDealNote?.(updated)
}

async function handleNotePaneClose(): Promise<void> {
  if (detailContextStack.depth.value > 1) {
    const removedNodes = detailContextStack.nodes.value.slice(-1)
    detailContextStack.pop()
    await nextTick()
    restoreFocus(removedNodes)
    forgetTriggers(removedNodes)
  }
}

async function handleViewContract(contract: ContractListResponse): Promise<void> {
  if (isDealNoteFocused.value && !(await guardDirtyNote('leave'))) return
  const internalNodes = detailContextStack.nodes.value
  const journeyNode = internalNodes[0]
  if (journeyNode === undefined || journeyNode.type !== 'journey') return
  const contractNode = createContractNode(contract.id, journeyNode.id, contract.contract_name)
  rememberTrigger(contractNode)
  detailContextStack.reset([journeyNode])
  detailContextStack.push(contractNode)
}

// 旅程卡片里点一行，右栏直接换成那份单据，路径末段是记录名
async function handleViewInvoice(application: InvoiceApplicationResponse): Promise<void> {
  if (isDealNoteFocused.value && !(await guardDirtyNote('leave'))) return
  const journeyNode = detailContextStack.nodes.value[0]
  if (journeyNode === undefined || journeyNode.type !== 'journey') return
  const invoiceNode = createInvoiceNode(application, journeyNode.id)
  rememberTrigger(invoiceNode)
  detailContextStack.reset([journeyNode])
  detailContextStack.push(invoiceNode)
}

async function handleViewLicense(application: LicenseApplicationResponse): Promise<void> {
  if (isDealNoteFocused.value && !(await guardDirtyNote('leave'))) return
  const journeyNode = detailContextStack.nodes.value[0]
  if (journeyNode === undefined || journeyNode.type !== 'journey') return
  selectedLicense.value = application
  const licenseNode = createLicenseNode(application, journeyNode.id)
  rememberTrigger(licenseNode)
  detailContextStack.reset([journeyNode])
  detailContextStack.push(licenseNode)
}

/** 一条记录被删掉了：右栏正开着它就退回旅程，左栏也不再高亮它 */
function forgetDeletedRecord(type: RecordNodeType, id: string): void {
  if (lastRecordNode.value?.type === type && lastRecordNode.value.id === id) lastRecordNode.value = null
  const node = currentNode.value
  const journeyNode = detailContextStack.nodes.value[0]
  if (node?.type !== type || node.id !== id || journeyNode === undefined) return
  detailContextStack.reset([journeyNode])
}

/** 从右栏底栏删的（授权草稿、回款计划）：旅程自己还不知道，退回后重读 */
async function handleFocusRecordDeleted(): Promise<void> {
  const node = currentNode.value
  if (!isRecordNode(node)) return
  forgetDeletedRecord(node.type, node.id)
  await refreshJourneyAfterChildAction()
}

function handleInvoiceVisibleChange(open: boolean): void {
  if (!open) void handleContextBack()
}

// 商机行：点行直接进商机详情（路径 客户 › 旅程 › 商机名）
async function handleViewOpportunity(opportunity: Opportunity): Promise<void> {
  if (isDealNoteFocused.value && !(await guardDirtyNote('leave'))) return
  const journeyNode = detailContextStack.nodes.value[0]
  if (journeyNode === undefined || journeyNode.type !== 'journey') return
  const opportunityNode = createOpportunityNode(opportunity, journeyNode.id)
  rememberTrigger(opportunityNode)
  detailContextStack.reset([journeyNode])
  detailContextStack.push(opportunityNode)
}

async function handleViewPaymentPlan(planId: number, plan?: PaymentPlanResponse): Promise<void> {
  if (isDealNoteFocused.value && !(await guardDirtyNote('leave'))) return
  const paymentPlan = plan === undefined ? null : (plan.id === planId ? plan : { ...plan, id: planId })
  if (paymentPlan === null) return
  const internalNodes = detailContextStack.nodes.value
  const journeyNode = internalNodes[0]
  if (journeyNode === undefined || journeyNode.type !== 'journey') return
  const contractNodeId = String(paymentPlan.contract_id)
  const existingContract = internalNodes[1]
  const contractNode = existingContract?.type === 'contract' && existingContract.id === contractNodeId
    ? existingContract
    : createContractNode(paymentPlan.contract_id, journeyNode.id, paymentPlan.contract_name)
  const planNode = createPlanNode(paymentPlan, contractNode.id)
  rememberTrigger(planNode)
  planSnapshots.set(planNode.id, paymentPlan)
  // 路径模型（最多三段：并排右栏 / 独立旅程抽屉的并排）：回款计划直接接在旅程后面；
  // 只有旧 5 层面包屑栈（手机）才在它前面插入合同节点
  detailContextStack.reset(props.maxDepth <= 3 ? [journeyNode] : [journeyNode, contractNode])
  detailContextStack.push(planNode)
}

function selectPaymentRecord(record: PaymentRecordInfo, plan: PaymentPlanResponse | null, stageName: string): void {
  selectedPaymentRecord.value = {
    record,
    stageName,
    approval: record.approval
      ?? (plan?.latest_record_id === record.id ? plan.latest_approval : null)
      ?? null,
  }
}

// 「回款记录」卡的一行：直接进回款记录详情，不先经过它的回款计划
async function handleViewPaymentRecord(record: PaymentRecordInfo, plan: PaymentPlanResponse): Promise<void> {
  if (isDealNoteFocused.value && !(await guardDirtyNote('leave'))) return
  const journeyNode = detailContextStack.nodes.value[0]
  if (journeyNode === undefined || journeyNode.type !== 'journey') return
  selectPaymentRecord(record, plan, plan.stage_name)
  const recordNode = createRecordNode(record, String(plan.id))
  rememberTrigger(recordNode)
  detailContextStack.reset([journeyNode])
  detailContextStack.push(recordNode)
}

// 手机：在回款计划详情里点它的一条回款记录，再往下一层
function handlePaymentRecord(record: PaymentRecordInfo): void {
  // 已到深度上限：记录行只保留行内操作，不再往下点
  if (detailContextStack.depth.value >= props.maxDepth) return
  const planNode = detailContextStack.current.value
  if (planNode?.type !== 'payment-plan') return
  const plan = planSnapshots.get(planNode.id) ?? null
  selectPaymentRecord(record, plan, plan?.stage_name ?? planNode.label)
  const recordNode = createRecordNode(record, planNode.id)
  rememberTrigger(recordNode)
  detailContextStack.push(recordNode)
}

// 回款计划抬头点「合同」：右栏换成那份合同（不叠第 4 层），路径仍是 客户 › 旅程 › 合同名
function handlePlanViewContract(contractId: number, plan?: PaymentPlanResponse): void {
  const internalNodes = detailContextStack.nodes.value
  const journeyNode = internalNodes[0]
  if (journeyNode === undefined || journeyNode.type !== 'journey') return
  const contractNodeId = String(contractId)
  const existingContract = internalNodes[1]
  const contractNode = existingContract?.type === 'contract' && existingContract.id === contractNodeId
    ? existingContract
    : createContractNode(contractId, journeyNode.id, plan?.contract_name)
  rememberTrigger(contractNode)
  detailContextStack.reset([journeyNode, contractNode])
}

async function handleContextBack(): Promise<void> {
  if (isDealNoteFocused.value && !(await guardDirtyNote('close'))) return
  if (detailContextStack.depth.value > 1) {
    const removedNodes = detailContextStack.nodes.value.slice(-1)
    detailContextStack.pop()
    await nextTick()
    restoreFocus(removedNodes)
    forgetTriggers(removedNodes)
    return
  }
  const prefixLength = props.contextPrefix.length
  if (prefixLength > 0) {
    const lastPrefix = props.contextPrefix[prefixLength - 1]
    emit('view-customer', lastPrefix?.id ?? props.customerId)
  }
}

async function handleContextNavigate(displayIndex: number): Promise<void> {
  if (isDealNoteFocused.value && !(await guardDirtyNote('leave'))) return
  if (displayIndex < props.contextPrefix.length) {
    emit('view-customer', props.contextPrefix[displayIndex]?.id ?? props.customerId)
    return
  }
  const internalIndex = displayIndex - props.contextPrefix.length
  const internalNodes = detailContextStack.nodes.value
  if (internalIndex < 0 || internalIndex >= internalNodes.length) return
  const removedNodes = internalNodes.slice(internalIndex + 1)
  detailContextStack.reset(internalNodes.slice(0, internalIndex + 1))
  await nextTick()
  restoreFocus(removedNodes)
  forgetTriggers(removedNodes)
}

async function handleContextClose(): Promise<void> {
  if (isDealNoteFocused.value && !(await guardDirtyNote('close'))) return
  emit('close')
}

/** 单据抬头的「所属旅程」：栈里第一格就是本旅程，直接退回去 */
function handleContentViewJourney(): void {
  void handleContextNavigate(props.contextPrefix.length)
}

defineExpose({
  back: handleContextBack,
  navigate: handleContextNavigate,
  guardClose: async (): Promise<boolean> => {
    if (!(await guardDirtyNote('close'))) return false
    if (journeyContentRef.value?.guardClose && !(await journeyContentRef.value.guardClose())) return false
    return true
  },
  nodes: displayNodes,
  canAskAssistant,
  askAssistant,
  /** 并排布局下外壳要跟着变宽（DetailSheetContent 的 split）；单栏栈永远是 single */
  splitMode,
})

/** 右栏开着的那份单据重读一次 */
async function refreshFocusRecord(): Promise<void> {
  if (!isRecordNode(currentNode.value)) return
  await focusRecordRef.value?.refresh?.()
}

/** 在左栏的行上办完了事（登记回款、编辑计划、推进阶段……）：右栏开着的单据跟着重读，不留旧数字 */
async function handleJourneyRefresh(): Promise<void> {
  emit('refresh')
  await refreshFocusRecord()
}

async function refreshJourneyAfterChildAction(): Promise<boolean> {
  try {
    const refreshed = await journeyContentRef.value?.refresh()
    if (refreshed === false) return false
    emit('refresh')
    return true
  } catch (error) {
    handleApiError(error, '刷新业务旅程详情')
    return false
  }
}

function handleCreateContract(payload: CreateContractPayload): void {
  editingContract.value = null
  fixedContractOpportunity.value = {
    id: payload.opportunityId,
    opportunity_name: payload.opportunityName,
    customer_id: payload.customerId,
    customer_name: payload.customerName,
    total_amount: payload.totalAmount,
    user_count: payload.userCount,
    license_type: payload.licenseType,
    subscription_years: payload.subscriptionYears,
    trade_party_customer_id: payload.tradePartyCustomerId,
    trade_party_name: payload.tradePartyName,
    trade_party_hidden: payload.tradePartyHidden,
  }
  contractDialogOpen.value = true
}

async function handleEditContract(contract: ContractListResponse): Promise<void> {
  try {
    editingContract.value = await contractApi.getContract(contract.id)
    fixedContractOpportunity.value = null
    contractDialogOpen.value = true
  } catch (error) {
    handleApiError(error, '获取合同详情')
  }
}

function handleContractDialogOpenChange(open: boolean): void {
  contractDialogOpen.value = open
  if (!open) {
    editingContract.value = null
    fixedContractOpportunity.value = null
  }
}

async function handleContractSuccess(): Promise<void> {
  contractDialogOpen.value = false
  editingContract.value = null
  fixedContractOpportunity.value = null
  await Promise.all([refreshJourneyAfterChildAction(), refreshFocusRecord()])
}

async function handleDeleteContract(contract: ContractListResponse): Promise<void> {
  const confirmed = await confirmDelete(`合同 "${contract.contract_name}"`)
  if (!confirmed) return

  try {
    await contractApi.deleteContract(contract.id)
    forgetDeletedRecord('contract', String(contract.id))
    toast.success('合同删除成功')
    await refreshJourneyAfterChildAction()
  } catch (error) {
    handleApiError(error, '删除合同')
  }
}

async function handleSubmitContractApproval(contract: ContractListResponse): Promise<void> {
  try {
    await approvalGenericApi.submitApproval('CONTRACT', contract.id)
    toast.success('合同已提交审批')
    await refreshJourneyAfterChildAction()
  } catch (error) {
    handleApiError(error, '提交审批')
  }
}

async function handleWithdrawContractApproval(contract: ContractListResponse): Promise<void> {
  try {
    await approvalGenericApi.cancelApproval('CONTRACT', contract.id)
    toast.success('合同审批已撤回')
    await refreshJourneyAfterChildAction()
  } catch (error) {
    handleApiError(error, '撤回审批')
  }
}

function handlePaymentPlanViewCustomer(customerId: string): void {
  emit('view-customer', customerId)
}

async function handlePaymentRecordRefresh(): Promise<void> {
  const selected = selectedPaymentRecord.value
  if (selected !== null) {
    const recordId = selected.record.id
    try {
      const detail = await paymentApi.getPaymentRecordDetail(recordId)
      if (selectedPaymentRecord.value === selected) {
        selectedPaymentRecord.value = {
          record: detail,
          stageName: detail.payment_plan.stage_name,
          approval: detail.approval ?? null,
        }
      }
    } catch (error) {
      handleApiError(error, '刷新回款记录详情')
    }
  }

  await refreshJourneyAfterChildAction()
}

function handleRecordEdit(): void {
  if (selectedPaymentRecord.value === null) return
  isRecordResubmitMode.value = false
  recordEditDialogOpen.value = true
}

function handleRecordResubmit(): void {
  if (selectedPaymentRecord.value === null) return
  isRecordResubmitMode.value = true
  recordEditDialogOpen.value = true
}

function handleRecordEditDialogOpenChange(open: boolean): void {
  recordEditDialogOpen.value = open
  if (!open) isRecordResubmitMode.value = false
}

async function handleRecordEditSubmit(recordId: number, payload: PaymentRecordUpdate): Promise<void> {
  recordEditSubmitting.value = true
  try {
    await paymentApi.updatePaymentRecord(recordId, payload)
    if (isRecordResubmitMode.value) {
      const response = await approvalStore.submitEntity('PAYMENT', recordId)
      toast.success(response.approval_id === 0 ? '未配置审批流，已转为财务确认' : '已重新提交审批')
    } else {
      toast.success('回款记录更新成功')
    }
    recordEditDialogOpen.value = false
    isRecordResubmitMode.value = false
    await handlePaymentRecordRefresh()
  } catch (error) {
    handleApiError(error, isRecordResubmitMode.value ? '重新提交审批' : '更新回款记录')
  } finally {
    recordEditSubmitting.value = false
  }
}

function handleCampaignAdded(): void {
  void journeyContentRef.value?.refreshCampaignBacklinks?.()
}
</script>

<template>
  <!-- 单栏栈：DetailContextHost（面包屑抬头）；并排：DetailSplitSheet（旅程目录 | 记录焦点）——内容只写一份 -->
  <component
    :is="shellComponent"
    ref="shellRef"
    v-bind="shellBindings"
    @back="handleContextBack"
    @navigate="handleContextNavigate"
    @close="handleContextClose"
  >
    <template
      v-if="!isSplitLayout && embedded && currentNode?.type === 'journey' && journeyContentRef?.hasMobileAddTarget"
      #mobile-right
    >
      <DetailSheetAddMenu
        :items="journeyContentRef?.mobileAddItems ?? []"
        @select="journeyContentRef?.handleMobileAddSelect?.($event)"
      />
    </template>
    <template v-if="isSplitLayout && !embedded" #bar-extra>
      <DropdownMenu>
        <DropdownMenuTrigger as-child>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            class="size-control-sm rounded-pill text-muted-foreground hover:text-foreground"
            aria-label="更多操作"
            data-testid="deal-journey-detail-more-btn"
          >
            <MoreHorizontal class="size-4" aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" class="min-w-menu">
          <DropdownMenuItem
            data-testid="deal-journey-detail-add-campaign"
            @select="addToCampaignOpen = true"
          >
            <ListFilter class="size-4 text-brand" aria-hidden="true" />
            加入专题清单
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </template>

    <template #directory>
    <div v-show="isSplitLayout || currentNode?.type === 'journey'" ref="journeyContentContainerRef" class="contents">
      <DealJourneyDetailContent v-bind="elevated ? { elevated: true } : {}"
        ref="journeyContentRef"
        :customer-id="customerId"
        :journey-id="journeyId"
        :journey="journey ?? null"
        :embedded="embedded ?? false"
        :show-breadcrumb="false"
        :hide-footer="hideJourneyFooter"
        :customer-context="{ customerId, customerName }"
        :can-edit-customer-billing="canEditCustomerBilling ?? null"
        :customer-member-level="customerMemberLevel"
        :active-record="activeRecord"
        :note-active-in-split="isSplitLayout && isDealNoteFocused"
        @back="emit('close')"
        @close="handleContextClose"
        @refresh="handleJourneyRefresh"
        @create-contract="handleCreateContract"
        @edit-contract="handleEditContract"
        @delete-contract="handleDeleteContract"
        @submit-contract-approval="handleSubmitContractApproval"
        @withdraw-contract-approval="handleWithdrawContractApproval"
        @view-contract="handleViewContract"
        @view-payment-plan="handleViewPaymentPlan"
        @view-payment-record="handleViewPaymentRecord"
        @view-invoice="handleViewInvoice"
        @view-license="handleViewLicense"
        @view-opportunity="handleViewOpportunity"
        @record-deleted="(kind, id) => forgetDeletedRecord(kind, String(id))"
        @open-note="handleOpenDealNote($event, false, false)"
        @open-note-history="handleOpenDealNote($event, false, true)"
      />
    </div>
    </template>

    <template v-if="isDealNoteFocused" #focus-title>
      <CollaborationNoteHeaderBar part="title" :pane="notePaneRef" />
    </template>

    <template v-if="isDealNoteFocused || canAskAssistant" #focus-extra>
      <CollaborationNoteHeaderBar v-if="isDealNoteFocused" part="actions" :pane="notePaneRef" />
      <AskAssistantButton v-else @click="askAssistant" />
    </template>

    <template #focus>
    <CollaborationNoteSplitPane
      v-if="isDealNoteFocused"
      ref="notePaneRef"
      :key="`journey-note-${journeyId}-${noteForceReadonly ? 'ro' : 'rw'}`"
      entity-type="DEAL_JOURNEY"
      :entity-id="journeyId"
      :initial-note="openedNoteSnapshot"
      :initial-show-history="noteInitialShowHistory"
      :force-readonly="noteForceReadonly"
      :elevated="elevated"
      @saved="handleNoteSaved"
      @updated="handleNoteUpdated"
      @close="handleNotePaneClose"
    />

    <OpportunityDetailContent v-bind="elevated ? { elevated: true } : {}"
      ref="focusRecordRef"
      v-if="currentOpportunityId !== null"
      :key="`opportunity-${currentOpportunityId}`"
      :opportunity-id="currentOpportunityId"
      embedded
      :show-breadcrumb="false"
      hide-journey-link
      @back="handleContextBack"
      @close="handleContextClose"
      @refresh="refreshJourneyAfterChildAction"
      @view-journey="handleContentViewJourney"
    />

    <ContractDetailContent v-bind="elevated ? { elevated: true } : {}"
      ref="focusRecordRef"
      v-if="currentContractId !== null"
      :key="`contract-${currentContractId}`"
      :contract-id="currentContractId"
      embedded
      :show-breadcrumb="false"
      hide-journey-link
      @refresh="refreshJourneyAfterChildAction"
      @approve="refreshJourneyAfterChildAction"
      @reject="refreshJourneyAfterChildAction"
      @view-journey="handleContentViewJourney"
      @close="handleContextClose"
    />

    <PaymentPlanDetailContent v-bind="elevated ? { elevated: true } : {}"
      ref="focusRecordRef"
      v-if="currentNode?.type === 'payment-plan'"
      :key="`plan-${currentPlanId}`"
      :plan-id="currentPlanId"
      :plan-number="planSnapshots.get(String(currentPlanId))?.plan_number"
      :visible="true"
      embedded
      hide-journey-link
      @refresh="refreshJourneyAfterChildAction"
      @deleted="handleFocusRecordDeleted"
      @record-click="handlePaymentRecord"
      @view-approval="handlePaymentRecord"
      @view-contract="handlePlanViewContract"
      @view-customer="handlePaymentPlanViewCustomer"
      @view-journey="handleContentViewJourney"
      @close="handleContextClose"
    />

    <InvoiceDetailSheet
      ref="focusRecordRef"
      v-if="currentInvoiceId !== null"
      :key="`invoice-${currentInvoiceId}`"
      :invoice-id="currentInvoiceId"
      :visible="true"
      embedded
      hide-journey-link
      @refresh="refreshJourneyAfterChildAction"
      @back="handleContextBack"
      @update:visible="handleInvoiceVisibleChange"
    />

    <LicenseApplicationDetailContent
      ref="focusRecordRef"
      v-if="currentLicenseId !== null"
      :key="`license-${currentLicenseId}`"
      :application-id="currentLicenseId"
      :application="selectedLicense"
      :can-delete="licenseCanDelete"
      @refresh="refreshJourneyAfterChildAction"
      @deleted="handleFocusRecordDeleted"
      @close="handleContextClose"
    />

    <PaymentRecordDetailContent
      ref="focusRecordRef"
      v-if="currentNode?.type === 'payment-record'"
      :key="`record-${currentRecordId}`"
      :record-id="currentRecordId"
      :visible="true"
      embedded
      hide-journey-link
      :record="selectedPaymentRecord?.record ?? null"
      :stage-name="selectedPaymentRecord?.stageName ?? ''"
      :approval="selectedPaymentRecord?.approval ?? null"
      @refresh="handlePaymentRecordRefresh"
      @edit="handleRecordEdit"
      @resubmit="handleRecordResubmit"
      @view-journey="handleContentViewJourney"
      @close="handleContextClose"
    />
    </template>
  </component>

  <ContractFormDialog v-bind="elevated ? { elevated: true } : {}"
    :customer-id="customerId"
    :customer-name="customerName"
    :customer-locked="true"
    :open="contractDialogOpen"
    :contract="editingContract"
    :fixed-opportunity="fixedContractOpportunity"
    @update:open="handleContractDialogOpenChange"
    @success="handleContractSuccess"
  />

  <EditRecordDialog v-bind="elevated ? { elevated: true } : {}"
    :open="recordEditDialogOpen"
    :record="selectedPaymentRecord?.record ?? null"
    :submitting="recordEditSubmitting"
    @update:open="handleRecordEditDialogOpenChange"
    @submit="handleRecordEditSubmit"
  />

  <CollaborationNoteModal
    :open="noteModalOpen"
    entity-type="DEAL_JOURNEY"
    :entity-id="journeyId"
    :initial-note="openedNoteSnapshot"
    :initial-show-history="noteInitialShowHistory"
    :force-readonly="noteForceReadonly"
    :elevated="true"
    @update:open="noteModalOpen = $event"
    @saved="handleNoteSaved"
    @updated="handleNoteUpdated"
  />

  <AddToCampaignDialog
    v-if="isSplitLayout && !embedded && journeyId"
    v-model:open="addToCampaignOpen"
    entity-type="DEAL_JOURNEY"
    :entity-ids="[journeyId]"
    elevated
    @added="handleCampaignAdded"
  />
</template>
