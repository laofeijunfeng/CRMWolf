import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, nextTick, ref } from 'vue'
import ContractsPanel from '@/components/panels/ContractsPanel.vue'
import DealJourneyDetailContent from '@/components/panels/DealJourneyDetailContent.vue'
import { LicenseType, OpportunityStatus, PurchaseType, type Opportunity } from '@/api/opportunity'
import type { DealJourney } from '@/api/dealJourney'

const dealJourneyApi = vi.hoisted(() => ({
  getDetail: vi.fn(),
  getByCustomer: vi.fn(),
  listByCustomer: vi.fn(),
}))
const opportunityApi = vi.hoisted(() => ({
  getOpportunity: vi.fn(),
}))
const contractApi = vi.hoisted(() => ({
  getContractByOpportunity: vi.fn(),
}))
const approvalGenericApi = vi.hoisted(() => ({
  submitApproval: vi.fn(),
}))
const customerApi = vi.hoisted(() => ({
  getCustomerDetail: vi.fn(),
  getCustomerMembers: vi.fn(),
}))
const paymentApi = vi.hoisted(() => ({
  getPaymentPlans: vi.fn(),
  deletePaymentPlan: vi.fn(),
}))
const invoiceApi = vi.hoisted(() => ({
  getInvoiceApplications: vi.fn(),
}))
const licenseApplicationApi = vi.hoisted(() => ({
  list: vi.fn(),
}))
const deploymentApi = vi.hoisted(() => ({
  list: vi.fn(),
}))
const followUpTaskApi = vi.hoisted(() => ({
  list: vi.fn(),
}))
const collaborationNoteApi = vi.hoisted(() => ({
  get: vi.fn(),
}))
const customerTimelineApi = vi.hoisted(() => ({
  getCustomerTimeline: vi.fn(),
  getJourneyTimeline: vi.fn(),
}))
const handleApiError = vi.hoisted(() => vi.fn())
const confirmDelete = vi.hoisted(() => vi.fn())
const downloadResolvedInvoice = vi.hoisted(() => vi.fn())
const downloadLicenseApplication = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
  warning: vi.fn(),
  info: vi.fn(),
}))
const stageStepper = vi.hoisted(() => ({
  advanceToNext: vi.fn(),
  setCanAdvance: (_canAdvance: boolean): void => {},
}))

vi.mock('vue-router', () => ({
  RouterLink: defineComponent({
    name: 'RouterLink',
    props: { to: [String, Object] },
    setup: (_, { slots }) => () => h('a', slots.default?.()),
  }),
}))
vi.mock('@/api/dealJourney', () => ({ dealJourneyApi, default: dealJourneyApi }))
vi.mock('@/api/opportunity', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>()
  return {
    ...actual,
    opportunityApi,
  }
})
vi.mock('@/api/contract', () => ({ default: contractApi }))
vi.mock('@/api/approvalGeneric', () => ({ default: approvalGenericApi }))
vi.mock('@/api/customer', () => ({ default: customerApi }))
vi.mock('@/api/payment', () => ({ default: paymentApi }))
vi.mock('@/api/invoice', () => ({ default: invoiceApi }))
vi.mock('@/api/licenseApplication', () => ({ default: licenseApplicationApi }))
vi.mock('@/api/deployment', () => ({ default: deploymentApi }))
vi.mock('@/api/followUpTask', () => ({ followUpTaskApi }))
vi.mock('@/api/collaborationNote', () => ({ collaborationNoteApi }))
vi.mock('@/api/customerTimeline', () => ({ default: customerTimelineApi }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError }))
vi.mock('@/utils/confirmDialog', () => ({ confirmDelete }))
vi.mock('@/utils/licenseDownload', () => ({ downloadLicenseApplication }))
vi.mock('@/utils/invoiceDownload', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  downloadResolvedInvoice,
}))
vi.mock('vue-sonner', () => ({ toast }))
/** 权限码集合按用例可变：缺省「全有」，CRM-302 的协作成员用例按角色收窄 */
const permissionState = vi.hoisted(() => ({
  codes: null as string[] | null,
  loadState: 'ready',
  fetchPermissions: vi.fn(),
}))
vi.mock('@/stores/permissions', () => ({
  usePermissionStore: () => ({
    get loadState(): string { return permissionState.loadState },
    fetchPermissions: permissionState.fetchPermissions,
    hasPermission: (code: string): boolean =>
      permissionState.loadState === 'ready' && (permissionState.codes === null || permissionState.codes.includes(code)),
    hasAnyPermission: (codes: string[]): boolean =>
      permissionState.loadState === 'ready'
        && (permissionState.codes === null || codes.some((code) => permissionState.codes?.includes(code))),
  }),
}))
vi.mock('@/stores/user', () => ({
  useUserStore: () => ({ userInfo: { id: '9' } }),
}))

vi.mock('@/components/crmwolf', async () => ({
  StatusBadge: (await import('@/components/crmwolf/StatusBadge.vue')).default,
  AmountText: defineComponent({
    name: 'AmountText',
    props: { value: [Number, String] },
    setup: (props) => () => h('span', String(props.value ?? '')),
  }),
  ContextTabs: defineComponent({
    name: 'ContextTabs',
    props: {
      tabs: { type: Array, default: () => [] },
      activeTab: { type: String, default: 'overview' },
    },
    emits: ['update:activeTab'],
    setup: (props, { emit }) => () => h(
      'div',
      { 'data-testid': 'journey-context-tabs' },
      (props.tabs as { key: string; label: string }[]).map((tab) =>
        h('button', {
          key: tab.key,
          type: 'button',
          'data-testid': `journey-tab-${tab.key}`,
          onClick: () => emit('update:activeTab', tab.key),
        }, tab.label)
      ),
    ),
  }),
  HoverInfo: defineComponent({
    name: 'HoverInfo',
    setup: (_, { slots }) => () => h('div', [slots.trigger?.(), slots.default?.()]),
  }),
  PersonAvatar: defineComponent({
    name: 'PersonAvatar',
    props: {
      name: { type: String, default: undefined },
      avatarUrl: { type: String, default: undefined },
      seed: { type: [String, Number], default: undefined },
      size: { type: String, default: 'xs' },
      showName: { type: Boolean, default: true },
      emptyText: { type: String, default: '-' },
    },
    setup: (props, { attrs }) => () => {
      const normalized = (props.name ?? '').trim()
      return h('span', attrs, normalized !== '' ? (props.showName ? normalized : '') : props.emptyText)
    },
  }),
}))
vi.mock('@/components/ui/card', () => {
  const passthrough = (name: string) => defineComponent({ name, setup: (_, { slots }) => () => h('div', slots.default?.()) })
  return {
    Card: passthrough('Card'),
    CardHeader: passthrough('CardHeader'),
    CardContent: passthrough('CardContent'),
  }
})
vi.mock('@/components/ui/badge', () => ({
  Badge: defineComponent({ name: 'Badge', setup: (_, { slots }) => () => h('span', slots.default?.()) }),
}))
vi.mock('@/components/ui/button', () => ({
  Button: defineComponent({
    name: 'Button',
    props: { type: String, variant: String, size: String, disabled: Boolean },
    setup: (props, { slots, attrs }) => () => h('button', {
      ...attrs,
      type: props.type ?? 'button',
      disabled: props.disabled,
      class: [attrs.class, props.variant, props.size].filter(Boolean).join(' '),
    }, slots.default?.()),
  }),
}))
vi.mock('@/components/ui/scroll-area', () => ({
  ScrollArea: defineComponent({ name: 'ScrollArea', setup: (_, { slots }) => () => h('div', slots.default?.()) }),
}))
vi.mock('@/components/ui/accordion', () => {
  const passthrough = (name: string) => defineComponent({ name, setup: (_, { slots }) => () => h('div', slots.default?.()) })
  return {
    Accordion: passthrough('Accordion'),
    AccordionItem: passthrough('AccordionItem'),
    AccordionTrigger: passthrough('AccordionTrigger'),
    AccordionContent: passthrough('AccordionContent'),
  }
})
vi.mock('@/components/ui/breadcrumb', () => {
  const passthrough = (name: string) => defineComponent({ name, setup: (_, { slots }) => () => h('div', slots.default?.()) })
  return {
    Breadcrumb: passthrough('Breadcrumb'),
    BreadcrumbList: passthrough('BreadcrumbList'),
    BreadcrumbItem: passthrough('BreadcrumbItem'),
    BreadcrumbLink: passthrough('BreadcrumbLink'),
    BreadcrumbPage: passthrough('BreadcrumbPage'),
    BreadcrumbSeparator: passthrough('BreadcrumbSeparator'),
  }
})
vi.mock('@/components/ui/alert-dialog', () => {
  const passthrough = (name: string) => defineComponent({ name, setup: (_, { slots }) => () => h('div', slots.default?.()) })
  return {
    AlertDialog: passthrough('AlertDialog'),
    AlertDialogCancel: passthrough('AlertDialogCancel'),
    AlertDialogContent: passthrough('AlertDialogContent'),
    AlertDialogDescription: passthrough('AlertDialogDescription'),
    AlertDialogFooter: passthrough('AlertDialogFooter'),
    AlertDialogHeader: passthrough('AlertDialogHeader'),
    AlertDialogTitle: passthrough('AlertDialogTitle'),
  }
})
vi.mock('@/components/OpportunityStageStepper.vue', () => {
  // 与真实组件一致：defineExpose 暴露的 ref 经组件实例代理解包成布尔
  const canAdvanceToNext = ref(true)
  stageStepper.setCanAdvance = (canAdvance: boolean): void => {
    canAdvanceToNext.value = canAdvance
  }
  return {
    default: defineComponent({
      name: 'OpportunityStageStepper',
      setup(_, { expose }) {
        expose({ advanceToNext: stageStepper.advanceToNext, canAdvanceToNext })
        return () => h('div', 'stage stepper')
      },
    }),
  }
})
vi.mock('@/components/ApprovalProcessGeneric.vue', () => ({
  default: defineComponent({ name: 'ApprovalProcessGeneric', setup: () => () => h('div', 'approval') }),
}))
vi.mock('@/components/dialogs/OpportunityFormDialog.vue', () => ({
  default: defineComponent({
    name: 'OpportunityFormDialog',
    props: { open: Boolean, copySource: { type: Object, default: null } },
    setup: (props) => () => h('div', {
      'data-testid': 'opportunity-form-dialog',
      'data-mode': props.copySource === null ? 'edit' : 'copy',
      'data-open': String(props.open),
    }),
  }),
}))
vi.mock('@/components/dialogs/OpportunityWinDialog.vue', () => ({
  default: defineComponent({
    name: 'OpportunityWinDialog',
    props: { open: Boolean },
    setup: (props) => () => h('div', { 'data-testid': 'opportunity-win-dialog', 'data-open': String(props.open) }),
  }),
}))
vi.mock('@/components/dialogs/OpportunityLoseDialog.vue', () => ({
  default: defineComponent({
    name: 'OpportunityLoseDialog',
    props: { open: Boolean },
    setup: (props) => () => h('div', { 'data-testid': 'opportunity-lose-dialog', 'data-open': String(props.open) }),
  }),
}))
vi.mock('@/components/dialogs/PaymentPlanFormDialog.vue', () => ({
  default: defineComponent({ name: 'PaymentPlanFormDialog', setup: () => () => null }),
}))
vi.mock('@/components/dialogs/PaymentRecordDialog.vue', () => ({
  default: defineComponent({ name: 'PaymentRecordDialog', setup: () => () => null }),
}))
vi.mock('@/components/dialogs/InvoiceApplicationFormDialog.vue', () => ({
  default: defineComponent({ name: 'InvoiceApplicationFormDialog', setup: () => () => null }),
}))
vi.mock('@/components/dialogs/LicenseApplicationFormDialog.vue', () => ({
  default: defineComponent({
    name: 'LicenseApplicationFormDialog',
    props: { opportunityId: String },
    setup: (props) => () => h('div', {
      'data-testid': 'journey-license-dialog',
      'data-opportunity-id': props.opportunityId ?? '',
    }),
  }),
}))
const contractViewPayload = vi.hoisted(() => ({
  id: 31,
  contract_number: 'CON-31',
  contract_name: '旅程合同',
  customer_id: 'cus_test_19',
  customer_name: '上海测试客户',
  opportunity_id: 'opp_test_88',
  opportunity_name: 'CRM 升级项目',
  signing_contact_id: 1,
  user_count: 20,
  total_amount: '320000',
  license_type: 'SUBSCRIPTION',
  subscription_years: 1,
  standard_unit_price: '16000',
  status: 'SIGNED',
  approval_phase: 'approved',
  signing_date: '2026-09-01',
  effective_date: null,
  expiry_date: null,
  owner_id: '9',
  creator_id: '9',
  created_time: '2026-09-01T00:00:00',
  last_modified_time: '2026-09-01T00:00:00',
}))
vi.mock('@/components/crmwolf/FilePreviewDialog.vue', () => ({
  default: defineComponent({
    name: 'FilePreviewDialog',
    props: { open: Boolean, file: { type: Object, default: null } },
    setup: (props) => () => (props.open ? h('div', { 'data-testid': 'voucher-preview' }, String((props.file as { name?: string } | null)?.name ?? '')) : null),
  }),
}))
vi.mock('@/components/panels/CustomerTimelinePanel.vue', () => ({
  default: defineComponent({
    name: 'CustomerTimelinePanel',
    props: {
      customerId: String,
      lockedJourneyId: { type: String, default: null },
      lockedJourneyName: { type: String, default: '' },
      targetDiscussionId: { type: String, default: null },
    },
    setup: (props) => () => h('div', {
      'data-testid': 'journey-timeline-panel',
      'data-locked-journey-id': props.lockedJourneyId ?? '',
      'data-target-discussion-id': props.targetDiscussionId ?? '',
    }),
  }),
}))
vi.mock('@/components/discussions/DiscussionCreateDialog.vue', () => ({
  default: defineComponent({ name: 'DiscussionCreateDialog', setup: () => () => null }),
}))
vi.mock('@/components/todo/CollaborationTodoCreateDialog.vue', () => ({
  default: defineComponent({ name: 'CollaborationTodoCreateDialog', setup: () => () => null }),
}))

const JOURNEY_PUBLIC_ID = 'djy_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
const OPPORTUNITY_PUBLIC_ID = 'opp_test_88'
const CUSTOMER_PUBLIC_ID = 'cus_test_19'

const journeyFixture = (overrides: Partial<DealJourney> = {}): DealJourney => ({
  id: JOURNEY_PUBLIC_ID,
  public_id: JOURNEY_PUBLIC_ID,
  name: 'CRM 升级项目',
  status: 'OPEN',
  current_board_stage: 'closing_soon',
  current_board_stage_label: '即将签约',
  cumulative_progress_percent: 75,
  amount: 320000,
  purchase_type: 'NEW',
  started_at: '2026-07-15T00:00:00',
  closed_at: null,
  last_event_at: '2026-07-15T00:00:00',
  primary_opportunity: {
    public_id: OPPORTUNITY_PUBLIC_ID,
    opportunity_name: 'CRM 升级项目',
    status: 0,
    approval_phase: 'approved',
    win_probability: 50,
    expected_closing_date: '2026-08-30',
    product_name: 'CRM',
  },
  ...overrides,
})

const opportunityFixture = (overrides: Partial<Opportunity> = {}): Opportunity => ({
  id: OPPORTUNITY_PUBLIC_ID,
  public_id: OPPORTUNITY_PUBLIC_ID,
  opportunity_number: 'OPP-88',
  opportunity_name: 'CRM 升级项目',
  customer_id: CUSTOMER_PUBLIC_ID,
  customer_name: '上海测试客户',
  procurement_method_id: null,
  total_amount: 320000,
  user_count: 20,
  unit_price: 16000,
  license_type: LicenseType.SUBSCRIPTION,
  subscription_years: 1,
  purchase_type: PurchaseType.NEW,
  decision_maker_count: 1,
  expected_closing_date: '2026-08-30',
  procurement_stage_id: 1,
  stage_name: '方案沟通',
  win_probability: 50,
  owner_id: '9',
  status: OpportunityStatus.FOLLOW_UP,
  approval_phase: 'approved',
  creator_id: '9',
  created_time: '2026-07-15T00:00:00.000Z',
  updated_time: '2026-07-15T00:00:00.000Z',
  version: 1,
  customer_info: {
    id: CUSTOMER_PUBLIC_ID,
    account_name: '上海测试客户',
  },
  ...overrides,
})

const detailFixture = (journey: DealJourney = journeyFixture(), primaryOpportunity: Opportunity | null = opportunityFixture()) => ({
  journey,
  primary_opportunity: primaryOpportunity,
  contract_summary: { count: 1, signed_count: 1, amount: 320000 },
  payment_summary: { plan_count: 1, record_count: 1, planned_amount: 320000, paid_amount: 200000, remaining_amount: 120000 },
  contract_amount: 320000 as number | null,
  payment_remaining_amount: 120000 as number | null,
  payment_progress: 60 as number | null,
  hidden_metrics: [] as ('contract' | 'payment')[],
})

const plan = (id: number, overrides: Record<string, unknown> = {}) => ({
  id, contract_id: 31, stage_name: `第${id}期`, status: 'PENDING', planned_amount: 120000, paid_amount: 0,
  due_date: '2026-12-31', payment_records: [], created_time: '', last_modified_time: '', ...overrides,
})
const paymentRecord = (id: number, overrides: Record<string, unknown> = {}) => ({
  id, actual_amount: 200000, actual_payer_name: '上海测试客户', payment_date: '2026-10-08', confirmation_status: 'CONFIRMED', created_time: '', ...overrides,
})
const invoice = (id: number, overrides: Record<string, unknown> = {}) => ({
  id, application_number: `INV-${id}`, invoice_number: `NO-${id}`, invoice_type: 'VAT_SPECIAL', invoice_amount: '288000', invoice_title_text: '上海测试客户',
  status: 'ISSUED', customer_name: '上海测试客户', invoice_file_path: `invoices/${id}.pdf`, ...overrides,
})
const license = (id: number, overrides: Record<string, unknown> = {}) => ({
  id, application_number: `LIC-${id}`, status: 'ISSUED', license_type: 'OFFICIAL', deployment_info_id: null, product_name: '私有化版',
  expiry_date: null, is_permanent: true, authorized_users: 20, ...overrides,
})
/** 赢单 + 合同已签署：六类单据的卡片都在 */
const signedJourney = (): void => {
  dealJourneyApi.getDetail.mockResolvedValue(detailFixture(
    journeyFixture(),
    opportunityFixture({ status: OpportunityStatus.WON, win_probability: 100 }),
  ))
  contractApi.getContractByOpportunity.mockResolvedValue(contractViewPayload)
}

async function mountDetail(props: Record<string, unknown> = {}, options: { attachTo?: boolean } = {}) {
  const wrapper = mount(DealJourneyDetailContent, {
    ...(options.attachTo ? { attachTo: document.body } : {}),
    props: {
      journeyId: JOURNEY_PUBLIC_ID,
      customerId: CUSTOMER_PUBLIC_ID,
      embedded: true,
      canEditCustomerBilling: true,
      ...props,
    },
  })
  await flushPromises()
  await nextTick()
  return wrapper
}

/** 桌面各张白卡的标题（不含条数与旁边的徽标） */
const cardTitle = (section: { find: VueWrapper['find'] }): string => {
  const title = section.find('.grp__title > span:not(.grp__icon)')
  return title.exists() ? title.text().split(' ·')[0] ?? '' : ''
}
const card = (wrapper: VueWrapper, title: string) =>
  wrapper.findAll('section.grp').find((section) => cardTitle(section) === title)
const getCard = (wrapper: VueWrapper, title: string) => {
  const found = card(wrapper, title)
  if (found === undefined) throw new Error(`Expected the ${title} card`)
  return found
}
/** 卡片里的记录行（1 行 = 1 条） */
const rowsOf = (wrapper: VueWrapper, title: string) => getCard(wrapper, title).findAll('[data-list-card-row-id]')
const rowOf = (wrapper: VueWrapper, title: string, name: string) => {
  const row = rowsOf(wrapper, title).find((item) => item.get('.rec__name').text() === name)
  if (row === undefined) throw new Error(`Expected a row named ${name} in the ${title} card`)
  return row
}
const moreBar = (wrapper: VueWrapper, title: string) => getCard(wrapper, title).find('[data-testid="detail-more-bar"]')
/** 一行行尾的动作按钮，按读屏名称或文字 */
const actionsOf = (row: { findAll: (selector: string) => { attributes: (name: string) => string | undefined; text: () => string }[] }) =>
  row.findAll('.rec__end button').map((button) => button.attributes('aria-label') ?? button.text())

const addLabels = (wrapper: VueWrapper): string[] =>
  wrapper.findAll('button').map((button) => button.text()).filter((text) => text.startsWith('添加'))

const stubMobileViewport = (): void => {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query === '(max-width: 767px)',
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }))
}

describe('DealJourneyDetailContent fulfillment workbench', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    permissionState.codes = null
    permissionState.loadState = 'ready'
    stageStepper.setCanAdvance(true)
    dealJourneyApi.getDetail.mockResolvedValue(detailFixture())
    contractApi.getContractByOpportunity.mockRejectedValue({ response: { status: 404 } })
    customerApi.getCustomerDetail.mockResolvedValue({
      id: CUSTOMER_PUBLIC_ID,
      account_name: '上海测试客户',
      owner_id: '9',
    })
    customerApi.getCustomerMembers.mockResolvedValue([])
    paymentApi.getPaymentPlans.mockResolvedValue([])
    invoiceApi.getInvoiceApplications.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 100 })
    licenseApplicationApi.list.mockResolvedValue([])
    deploymentApi.list.mockResolvedValue([])
    followUpTaskApi.list.mockResolvedValue({ items: [], total: 0 })
    collaborationNoteApi.get.mockResolvedValue({
      entity_type: 'DEAL_JOURNEY',
      entity_id: JOURNEY_PUBLIC_ID,
      customer_id: CUSTOMER_PUBLIC_ID,
      scope_type: 'CUSTOMER',
      scope_id: CUSTOMER_PUBLIC_ID,
      scope_label: '客户长期笔记',
      exists: false,
      title: '',
      content: '',
      version: 0,
      can_view: true,
      can_edit: true,
      can_refine: true,
      can_restore: true,
      has_refine_context: true,
      last_source_type: 'MANUAL',
      last_trigger_summary: null,
      context_summary: { activity_count: 0, journey_count: 1, discussion_count: 0 },
      version_count: 0,
      refine_status: 'IDLE',
      refine_trigger_reason: null,
      refine_error: null,
      refine_updated_at: null,
      updated_by_id: null,
      updated_by_name: null,
      updated_at: null,
    })
    customerTimelineApi.getJourneyTimeline.mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 50,
      total_pages: 0,
      counts: { all: 0, activity: 0, discussion: 0, journey: 0 },
      journey_options: [],
      unfiltered_total: 0,
      status_band: null,
    })
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('loads the unified detail envelope without customer-scoped or opportunity detail reads', async () => {
    const wrapper = await mountDetail()

    expect(dealJourneyApi.getDetail).toHaveBeenCalledWith(JOURNEY_PUBLIC_ID)
    expect(dealJourneyApi.getByCustomer).not.toHaveBeenCalled()
    expect(opportunityApi.getOpportunity).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('CRM 升级项目')
    expect(wrapper.text()).toContain('上海测试客户')
  })
  it('renders pure fulfillment single page with CollaborationNoteCard and zero timeline tabs or panels (CRM-332)', async () => {
    const wrapper = await mountDetail({ targetTab: 'overview' })

    expect(collaborationNoteApi.get).toHaveBeenCalledWith({ entityType: 'DEAL_JOURNEY', entityId: JOURNEY_PUBLIC_ID })
    expect(wrapper.find('[data-testid="journey-tab-overview"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="journey-tab-timeline"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="journey-timeline-panel"]').exists()).toBe(false)
    expect(customerTimelineApi.getJourneyTimeline).not.toHaveBeenCalled()
  })

  it('shows board stage and purchase type in the header and keeps win/lose text out of it', async () => {
    const wrapper = await mountDetail()

    const root = wrapper.get('[data-testid="deal-journey-detail"]')
    const header = wrapper.get('[data-testid="deal-journey-header"]')
    expect(header.text()).toContain('即将签约')
    expect(header.text()).toContain('新购')
    expect(header.text()).toContain('CRM 升级项目')
    expect(header.text()).not.toContain('跟进中')
    expect(header.text()).not.toContain('赢单')
    expect(header.text()).not.toContain('输单')
    // v2 图 72：阶段轨没有分组标题（轨本身的断言在 OpportunityStageStepper.rail.spec.ts）
    expect(root.text()).toContain('审批进度')
    expect(root.text()).not.toContain('审批流程')
    expect(root.text()).not.toContain('采购阶段')
  })
  it('shows paused zero progress while the journey approval is rejected', async () => {
    dealJourneyApi.getDetail.mockResolvedValue(detailFixture(
      journeyFixture({
        current_board_stage: 'approval_rejected',
        current_board_stage_label: '已驳回',
      }),
      opportunityFixture({ approval_phase: 'rejected', win_probability: 80 }),
    ))

    const wrapper = await mountDetail()

    expect(wrapper.text()).toContain('已驳回')
    expect(wrapper.text()).not.toContain('审批未通过')
    expect(wrapper.text()).toContain('暂停销售推进')
    expect(wrapper.text()).toContain('0%')
    expect(wrapper.text()).not.toContain('80%')
  })

  it('summarises stage, win rate, contract, and payment in the four summary cells', async () => {
    const wrapper = await mountDetail()

    const cells = wrapper.findAll('.strip__cell').map((cell) => cell.text().replace(/\s+/g, ''))
    expect(cells).toHaveLength(4)
    expect(cells[0]).toContain('阶段即将签约进度75%')
    expect(cells[1]).toContain('赢率50%方案沟通')
    expect(cells[2]).toContain('合同')
    expect(cells[3]).toContain('回款')
  })

  it('moves opportunity actions into the footer: advance / win / lose on the left, edit far right', async () => {
    const wrapper = await mountDetail()

    expect(wrapper.find('[data-testid="journey-opportunity-actions"]').exists()).toBe(false)
    // 手机专用的「复制」仍留在 DOM（≥768px 由样式隐藏）；桌面底栏是其余四个按钮
    const footer = wrapper.get('[data-testid="deal-journey-detail-footer"]')
    expect(footer.get('[data-testid="copy-deal-journey-opportunity"]').classes()).toContain('sm:hidden')
    const buttons = footer.findAll('button').filter((button) => button.attributes('data-testid') !== 'copy-deal-journey-opportunity')
    expect(buttons.map((button) => button.text())).toEqual(['推进阶段', '赢单', '输单', '编辑'])
    expect(buttons.map((button) => button.classes())).toEqual([
      expect.arrayContaining(['default']),
      expect.arrayContaining(['outline']),
      expect.arrayContaining(['outline-danger']),
      expect.arrayContaining(['outline']),
    ])
    expect(buttons.map((button) => button.attributes('aria-label'))).toEqual([
      undefined,
      '赢单 CRM 升级项目',
      '输单 CRM 升级项目',
      '编辑商机 CRM 升级项目',
    ])

    await buttons[1]?.trigger('click')
    await buttons[2]?.trigger('click')
    await buttons[3]?.trigger('click')
    expect(wrapper.get('[data-testid="opportunity-win-dialog"]').attributes('data-open')).toBe('true')
    expect(wrapper.get('[data-testid="opportunity-lose-dialog"]').attributes('data-open')).toBe('true')
    expect(wrapper.get('[data-testid="opportunity-form-dialog"][data-mode="edit"]').attributes('data-open')).toBe('true')
  })

  it('advances the stage through the stepper and hides the button once no stage is left', async () => {
    const wrapper = await mountDetail()

    await wrapper.get('[data-testid="advance-deal-journey-stage"]').trigger('click')
    expect(stageStepper.advanceToNext).toHaveBeenCalledTimes(1)

    stageStepper.setCanAdvance(false)
    await nextTick()
    expect(wrapper.find('[data-testid="advance-deal-journey-stage"]').exists()).toBe(false)
  })

  it('lays every document of the deal out as one column of cards in the agreed order (CRM-340)', async () => {
    signedJourney()
    const wrapper = await mountDetail()

    expect(wrapper.findAll('section.grp').map(cardTitle).filter((title) => title !== '')).toEqual(['商机', '合同', '回款计划', '回款记录', '发票', '授权', '档案', '客户长期笔记', '审批进度'])
    // 0 条压成卡头一行，添加入口还在行尾
    expect(getCard(wrapper, '回款计划').get('[role="status"]').text()).toBe('还没有回款计划')
    expect(getCard(wrapper, '回款记录').get('[role="status"]').text()).toBe('还没有回款记录')
    expect(getCard(wrapper, '发票').get('[role="status"]').text()).toBe('还没有发票申请')
  })

  it('opened straight from a link: waits for the permissions instead of showing 还没有合同', async () => {
    signedJourney()
    permissionState.loadState = 'loading'
    permissionState.fetchPermissions.mockImplementation(async () => { permissionState.loadState = 'ready' })
    const wrapper = await mountDetail()

    expect(permissionState.fetchPermissions).toHaveBeenCalledTimes(1)
    expect(contractApi.getContractByOpportunity).toHaveBeenCalledTimes(1)
    expect(paymentApi.getPaymentPlans).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).not.toContain('还没有合同')
  })

  it('copies the opportunity from its own row without opening it', async () => {
    const wrapper = await mountDetail()
    const row = rowOf(wrapper, '商机', 'CRM 升级项目')
    // 审批通过后行上写赢率，不再重复审批状态
    expect(row.text()).toContain('赢率 50%')

    const copyButton = row.get('[data-testid="copy-deal-journey-opportunity-entry"]')
    expect(copyButton.attributes('aria-label')).toBe('复制商机 CRM 升级项目')
    await copyButton.trigger('click')
    expect(wrapper.get('[data-testid="opportunity-form-dialog"][data-mode="copy"]').attributes('data-open')).toBe('true')
    expect(wrapper.emitted('view-opportunity')).toBeUndefined()
  })

  it('shows the approval state instead of a win rate until the opportunity is approved', async () => {
    dealJourneyApi.getDetail.mockResolvedValue(detailFixture(journeyFixture(), opportunityFixture({ approval_phase: 'pending_review' })))
    const row = rowOf(await mountDetail(), '商机', 'CRM 升级项目')
    expect(row.text()).toContain('审批中')
    expect(row.text()).not.toContain('赢率')
  })

  it('opens each document from its own row', async () => {
    signedJourney()
    const record = paymentRecord(51)
    const plans = [plan(41, { stage_name: '首款', payment_records: [record] })]
    const invoices = [invoice(9)]
    const licenses = [license(7)]
    paymentApi.getPaymentPlans.mockResolvedValue(plans)
    invoiceApi.getInvoiceApplications.mockResolvedValue({ items: invoices, total: 1, page: 1, page_size: 100 })
    licenseApplicationApi.list.mockResolvedValue(licenses)
    const wrapper = await mountDetail()

    expect(licenseApplicationApi.list).toHaveBeenCalledWith(CUSTOMER_PUBLIC_ID, OPPORTUNITY_PUBLIC_ID)
    expect(wrapper.get('[data-testid="journey-license-dialog"]').attributes('data-opportunity-id')).toBe(OPPORTUNITY_PUBLIC_ID)

    const opportunityRow = rowOf(wrapper, '商机', 'CRM 升级项目')
    expect(opportunityRow.attributes('role')).toBe('button')
    await opportunityRow.trigger('click')
    const contractRow = rowOf(wrapper, '合同', '旅程合同')
    expect(contractRow.text()).toContain('CON-31')
    expect(contractRow.text()).toContain('¥320,000.00')
    expect(contractRow.text()).toContain('已签署')
    await contractRow.trigger('click')
    await rowOf(wrapper, '回款计划', '首款').trigger('click')
    await rowOf(wrapper, '回款记录', '首款').trigger('click')
    await rowOf(wrapper, '发票', 'NO-9').trigger('click')
    await rowOf(wrapper, '授权', 'LIC-7').trigger('click')

    expect(wrapper.emitted('view-opportunity')?.[0]?.[0]).toMatchObject({ id: OPPORTUNITY_PUBLIC_ID, opportunity_name: 'CRM 升级项目' })
    expect(wrapper.emitted('view-contract')).toEqual([[contractViewPayload]])
    expect(wrapper.emitted('view-payment-plan')).toEqual([[41, plans[0]]])
    expect(wrapper.emitted('view-payment-record')).toEqual([[record, plans[0]]])
    expect(wrapper.emitted('view-invoice')).toEqual([[invoices[0]]])
    expect(wrapper.emitted('view-license')).toEqual([[licenses[0]]])
  })

  it('lists the plans still to be collected first, two at a time, and unfolds the rest in place', async () => {
    signedJourney()
    paymentApi.getPaymentPlans.mockResolvedValue([
      plan(41, { stage_name: '首款', status: 'COMPLETED', planned_amount: 200000, paid_amount: 200000, due_date: '2026-09-30' }),
      plan(42, { stage_name: '二期款', status: 'PARTIAL', planned_amount: 80000, paid_amount: 30000, due_date: '2026-11-30' }),
      plan(43, { stage_name: '尾款', due_date: '2026-12-31' }),
    ])
    const wrapper = await mountDetail()

    const names = () => rowsOf(wrapper, '回款计划').map((row) => row.get('.rec__name').text())
    expect(names()).toEqual(['二期款', '尾款'])
    expect(rowOf(wrapper, '回款计划', '二期款').text()).toContain('2026-11-30 · 已回 ¥30,000.00')
    expect(moreBar(wrapper, '回款计划').text()).toBe('展开其余 1 期回款计划')
    // 两条以内的卡片没有折叠条
    expect(moreBar(wrapper, '合同').exists()).toBe(false)

    await moreBar(wrapper, '回款计划').trigger('click')
    expect(names()).toEqual(['二期款', '尾款', '首款'])
    expect(moreBar(wrapper, '回款计划').text()).toBe('收起')
    await moreBar(wrapper, '回款计划').trigger('click')
    expect(names()).toEqual(['二期款', '尾款'])
  })

  it('highlights the record open on the right and unfolds the list when that record is folded away', async () => {
    signedJourney()
    paymentApi.getPaymentPlans.mockResolvedValue([plan(41), plan(42), plan(43)])
    const wrapper = await mountDetail({ activeRecord: { kind: 'payment-plan', id: '43' } })

    expect(rowOf(wrapper, '回款计划', '第43期').attributes('aria-current')).toBe('true')
    expect(wrapper.findAll('[aria-current="true"]')).toHaveLength(1)

    await wrapper.setProps({ activeRecord: { kind: 'contract', id: contractViewPayload.id } })
    expect(rowOf(wrapper, '合同', '旅程合同').attributes('aria-current')).toBe('true')
    expect(wrapper.findAll('[aria-current="true"]')).toHaveLength(1)
  })

  it('starts folded again on another journey', async () => {
    signedJourney()
    paymentApi.getPaymentPlans.mockResolvedValue([plan(41), plan(42), plan(43)])
    const wrapper = await mountDetail()
    await moreBar(wrapper, '回款计划').trigger('click')
    expect(rowsOf(wrapper, '回款计划')).toHaveLength(3)

    await wrapper.setProps({ journeyId: 'djy_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb' })
    await flushPromises()
    expect(rowsOf(wrapper, '回款计划')).toHaveLength(2)
  })

  it('keeps the add buttons in the card heads under the same gates the panels used', async () => {
    dealJourneyApi.getDetail.mockResolvedValue(detailFixture(
      journeyFixture(),
      opportunityFixture({ status: OpportunityStatus.WON, win_probability: 100 }),
    ))

    // 赢单且尚无合同：可以添加合同与授权
    const withoutContract = await mountDetail()
    expect(addLabels(withoutContract)).toEqual(['添加合同', '添加授权'])

    // 已有生效合同：合同不再可添加，回款计划与发票出现
    contractApi.getContractByOpportunity.mockResolvedValue(contractViewPayload)
    const withContract = await mountDetail()
    expect(addLabels(withContract)).toEqual(['添加回款计划', '添加发票', '添加授权'])
  })

  describe('row actions (CRM-340)', () => {
    it('edits and deletes a draft contract from its row, and offers neither once it is signed', async () => {
      signedJourney()
      expect(actionsOf(rowOf(await mountDetail(), '合同', '旅程合同'))).toEqual([])

      const draft = { ...contractViewPayload, status: 'DRAFT', approval_phase: 'draft' }
      contractApi.getContractByOpportunity.mockResolvedValue(draft)
      const wrapper = await mountDetail()
      const row = rowOf(wrapper, '合同', '旅程合同')
      expect(actionsOf(row)).toEqual(['编辑合同 旅程合同', '删除合同 旅程合同'])
      await row.get('[aria-label="编辑合同 旅程合同"]').trigger('click')
      await row.get('[aria-label="删除合同 旅程合同"]').trigger('click')
      expect(wrapper.emitted('edit-contract')).toEqual([[draft]])
      expect(wrapper.emitted('delete-contract')).toEqual([[draft]])
      expect(wrapper.emitted('view-contract')).toBeUndefined()
    })

    it('registers, edits and deletes an open plan; a plan with records cannot be deleted; a settled or void one offers nothing to change', async () => {
      signedJourney()
      paymentApi.getPaymentPlans.mockResolvedValue([
        plan(41, { stage_name: '未收' }),
        plan(42, { stage_name: '收了一半', status: 'PARTIAL', paid_amount: 30000, payment_records: [paymentRecord(51)] }),
        plan(43, { stage_name: '结清', status: 'COMPLETED', paid_amount: 120000 }),
        plan(44, { stage_name: '作废', status: 'INVALIDATED' }),
      ])
      const wrapper = await mountDetail()
      await moreBar(wrapper, '回款计划').trigger('click')

      const actions = (name: string) => actionsOf(rowOf(wrapper, '回款计划', name))
      expect(actions('未收')).toEqual(['为 未收 登记回款', '编辑回款计划 未收', '删除回款计划 未收'])
      expect(actions('收了一半')).toEqual(['为 收了一半 登记回款', '编辑回款计划 收了一半'])
      expect(actions('结清')).toEqual([])
      expect(actions('作废')).not.toContain('编辑回款计划 作废')
      expect(actions('作废')).not.toContain('删除回款计划 作废')
    })

    it('hides each plan action without its own permission', async () => {
      signedJourney()
      paymentApi.getPaymentPlans.mockResolvedValue([plan(41)])
      const view = ['contract:view:own', 'payment:view:own']
      const actionsWith = async (code: string) => {
        permissionState.codes = [...view, code]
        return actionsOf(rowOf(await mountDetail(), '回款计划', '第41期'))
      }
      expect(await actionsWith('payment:confirm')).toEqual(['为 第41期 登记回款'])
      expect(await actionsWith('payment:plan:edit')).toEqual(['编辑回款计划 第41期'])
      expect(await actionsWith('payment:plan:delete')).toEqual(['删除回款计划 第41期'])
      expect(await actionsWith('payment:view:own')).toEqual([])
    })

    it('deletes a plan only after confirming, then tells the host which record is gone', async () => {
      signedJourney()
      paymentApi.getPaymentPlans.mockResolvedValue([plan(41, { stage_name: '尾款' })])
      paymentApi.deletePaymentPlan.mockResolvedValue(undefined)
      const wrapper = await mountDetail()
      const remove = () => rowOf(wrapper, '回款计划', '尾款').get('[aria-label="删除回款计划 尾款"]').trigger('click')

      confirmDelete.mockResolvedValueOnce(false)
      await remove()
      await flushPromises()
      expect(paymentApi.deletePaymentPlan).not.toHaveBeenCalled()

      confirmDelete.mockResolvedValueOnce(true)
      await remove()
      await flushPromises()
      expect(paymentApi.deletePaymentPlan.mock.calls).toEqual([[41]])
      expect(wrapper.emitted('record-deleted')).toEqual([['payment-plan', 41]])
      expect(wrapper.emitted('refresh')).toHaveLength(1)
      expect(wrapper.emitted('view-payment-plan')).toBeUndefined()
    })

    it('previews the voucher on the row that has one, latest payment first', async () => {
      signedJourney()
      paymentApi.getPaymentPlans.mockResolvedValue([
        plan(41, { stage_name: '首款', payment_records: [paymentRecord(51, { payment_date: '2026-10-08', proof_attachment: 'https://files.example.com/pay/%E9%A6%96%E6%AC%BE.png' })] }),
        plan(42, { stage_name: '尾款', payment_records: [paymentRecord(52, { payment_date: '2026-12-20', confirmation_status: 'PENDING' })] }),
      ])
      const wrapper = await mountDetail()

      const rows = rowsOf(wrapper, '回款记录')
      expect(rows.map((row) => row.get('.rec__sub').text())).toEqual(['2026-12-20 · 上海测试客户', '2026-10-08 · 上海测试客户'])
      expect(rows.map((row) => actionsOf(row).length)).toEqual([0, 1])

      await rows[1]?.get('button').trigger('click')
      expect(wrapper.get('[data-testid="voucher-preview"]').text()).toBe('首款.png')
      expect(wrapper.emitted('view-payment-record')).toBeUndefined()
    })

    it('downloads the invoice that is valid now: the reissued one, never the red-offset original', async () => {
      signedJourney()
      invoiceApi.getInvoiceApplications.mockResolvedValue({
        items: [
          invoice(71, { current_invoice_number: 'NEW-71', current_invoice_file_path: 'invoices/new.pdf', current_invoice_file_kind: 'reissue_new', current_reissue_id: 3 }),
          invoice(72, { invoice_effective_status: 'RED_OFFSET' }),
          invoice(73, { status: 'PENDING', invoice_number: null, invoice_file_path: null }),
        ],
        total: 3, page: 1, page_size: 100,
      })
      const wrapper = await mountDetail()
      await moreBar(wrapper, '发票').trigger('click')

      const reissued = rowOf(wrapper, '发票', 'NEW-71')
      await reissued.get('button').trigger('click')
      await flushPromises()
      expect(downloadResolvedInvoice.mock.calls).toEqual([[expect.objectContaining({ kind: 'reissue_new', reissueId: 3 })]])
      expect(actionsOf(rowOf(wrapper, '发票', 'NO-72'))).toEqual([])
      expect(actionsOf(rowOf(wrapper, '发票', 'INV-73'))).toEqual([])
      expect(wrapper.emitted('view-invoice')).toBeUndefined()
    })

    it('downloads an issued license from its row; a draft can only be deleted', async () => {
      const issued = license(7)
      licenseApplicationApi.list.mockResolvedValue([issued, license(8, { status: 'DRAFT' })])
      const wrapper = await mountDetail()

      expect(actionsOf(rowOf(wrapper, '授权', 'LIC-7'))).toEqual(['下载授权 LIC-7'])
      expect(actionsOf(rowOf(wrapper, '授权', 'LIC-8'))).toEqual(['删除授权申请 LIC-8'])
      await rowOf(wrapper, '授权', 'LIC-7').get('button').trigger('click')
      await flushPromises()
      expect(downloadLicenseApplication.mock.calls).toEqual([[issued, { fallbackCustomerName: '上海测试客户' }]])
      expect(wrapper.emitted('view-license')).toBeUndefined()
    })

    it('a failed license load is one line with a retry, not「还没有授权」', async () => {
      licenseApplicationApi.list.mockRejectedValueOnce(new Error('network'))
      const wrapper = await mountDetail()
      expect(getCard(wrapper, '授权').text()).toContain('加载失败')
      expect(getCard(wrapper, '授权').text()).not.toContain('还没有授权')

      await getCard(wrapper, '授权').get('[aria-label="重试加载授权"]').trigger('click')
      await flushPromises()
      expect(getCard(wrapper, '授权').text()).toContain('还没有授权')
    })
  })

  it('keeps loss enabled for a won opportunity without an active contract', async () => {
    dealJourneyApi.getDetail.mockResolvedValue(detailFixture(
      journeyFixture(),
      opportunityFixture({
        status: OpportunityStatus.WON,
        loss_unavailable_reason: null,
      }),
    ))

    const wrapper = await mountDetail()
    const loseButton = wrapper.get('[aria-label="输单 CRM 升级项目"]')

    expect(loseButton.attributes('disabled')).toBeUndefined()
  })

  it('keeps loss visible but disabled for a won opportunity with an active contract', async () => {
    const reason = '该商机已有合同，请先处理合同后再标记输单'
    dealJourneyApi.getDetail.mockResolvedValue(detailFixture(
      journeyFixture(),
      opportunityFixture({
        status: OpportunityStatus.WON,
        loss_unavailable_reason: reason,
      }),
    ))

    const wrapper = await mountDetail()
    const reasonWrapper = wrapper.get(`[aria-label="输单不可用：${reason}"]`)
    const loseButton = reasonWrapper.get('button')

    expect(loseButton.attributes('aria-label')).toBe(`输单（${reason}）`)
    expect(reasonWrapper.attributes('tabindex')).toBe('0')
    expect(loseButton.attributes('disabled')).toBeDefined()
    expect(reasonWrapper.text()).toContain(reason)
  })


  it('does not fetch contracts when primary_opportunity is null', async () => {
    dealJourneyApi.getDetail.mockResolvedValue(detailFixture(
      journeyFixture({
        primary_opportunity: null,
        purchase_type: null,
        amount: 0,
      }),
      null
    ))

    const wrapper = await mountDetail()

    expect(opportunityApi.getOpportunity).not.toHaveBeenCalled()
    expect(contractApi.getContractByOpportunity).not.toHaveBeenCalled()
    expect(licenseApplicationApi.list).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('还没有主商机')
    expect(wrapper.find('[data-testid="journey-opportunity-actions"]').exists()).toBe(false)
    // 授权卡片恒渲染（无主商机时仍可见），只是不能添加
    expect(getCard(wrapper, '授权').text()).toContain('还没有授权')
    expect(addLabels(wrapper)).toEqual([])
    expect(getCard(wrapper, '审批进度').text()).toContain('还没有主商机')
  })

  it('keeps the mobile layout untouched: inline opportunity actions, approval before progress, no footer while embedded', async () => {
    stubMobileViewport()
    const wrapper = await mountDetail()

    // 手机沿用分行皮肤，不画电脑端的记录行
    expect(wrapper.findAll('.rec')).toHaveLength(0)
    expect(wrapper.find('[data-testid="deal-journey-detail-footer"]').exists()).toBe(false)
    const actions = wrapper.get('[data-testid="journey-opportunity-actions"]').findAll('button')
    expect(actions.map((button) => button.attributes('aria-label'))).toEqual([
      '编辑商机 CRM 升级项目',
      '赢单 CRM 升级项目',
      '输单 CRM 升级项目',
    ])
    const titles = wrapper.findAll('h3').map((title) => title.text())
    expect(titles.findIndex((text) => text.includes('审批进度'))).toBeLessThan(titles.findIndex((text) => text.includes('商机进度')))
  })

  describe('customer collaborators read contracts only (CRM-302)', () => {
    const wonDetail = detailFixture(
      journeyFixture(),
      opportunityFixture({ status: OpportunityStatus.WON, win_probability: 100 }),
    )
    /** 商机也不归当前用户: 协作成员看的是别人负责的单子 */
    const othersWonDetail = detailFixture(
      journeyFixture(),
      opportunityFixture({ status: OpportunityStatus.WON, win_probability: 100, owner_id: '7', creator_id: '7' }),
    )

    beforeEach(() => {
      dealJourneyApi.getDetail.mockResolvedValue(wonDetail)
      permissionState.codes = []
    })

    it('a presales collaborator without any contract permission sees the contract and nothing to act on', async () => {
      dealJourneyApi.getDetail.mockResolvedValue(othersWonDetail)
      contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, owner_id: '7', creator_id: '7' })
      const wrapper = await mountDetail({ customerMemberLevel: 'VIEW' })

      const contractRow = rowOf(wrapper, '合同', '旅程合同')
      expect(contractRow.text()).toContain('¥320,000.00')
      expect(contractRow.text()).toContain('已签署')
      expect(actionsOf(contractRow)).toEqual([])
      // 申请授权是客户开票部署权 (成员 EDIT / 宿主给的 billing 权)，与合同只读无关，照旧保留
      expect(addLabels(wrapper)).toEqual(['添加授权'])
      expect(card(wrapper, '回款计划')).toBeUndefined()
      expect(card(wrapper, '发票')).toBeUndefined()
      expect(paymentApi.getPaymentPlans).not.toHaveBeenCalled()

      await contractRow.trigger('click')
      expect(wrapper.emitted('view-contract')?.[0]?.[0]).toMatchObject({ id: 31 })
    })

    it('resolves membership from the customer member list before asking for the contract when the host does not know it', async () => {
      contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, owner_id: '7', creator_id: '7' })
      customerApi.getCustomerMembers.mockResolvedValue([
        { id: 1, customer_id: CUSTOMER_PUBLIC_ID, user_id: '7', member_role: 'SALES', access_level: 'EDIT', created_by: '7', created_time: '2026-09-01T00:00:00', updated_time: '2026-09-01T00:00:00' },
        { id: 2, customer_id: CUSTOMER_PUBLIC_ID, user_id: '9', member_role: 'PRESALES', access_level: 'FOLLOW_UP', created_by: '7', created_time: '2026-09-01T00:00:00', updated_time: '2026-09-01T00:00:00' },
      ])
      const wrapper = await mountDetail({ canEditCustomerBilling: null })

      expect(card(wrapper, '合同')).toBeDefined()
      expect(contractApi.getContractByOpportunity).toHaveBeenCalledOnce()
      expect(customerApi.getCustomerMembers.mock.invocationCallOrder[0]).toBeLessThan(
        contractApi.getContractByOpportunity.mock.invocationCallOrder[0],
      )
    })

    it('a non-member without contract permission still sees no contract row and never asks for the contract', async () => {
      contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, owner_id: '7', creator_id: '7' })
      customerApi.getCustomerMembers.mockResolvedValue([
        { id: 1, customer_id: CUSTOMER_PUBLIC_ID, user_id: '7', member_role: 'SALES', access_level: 'EDIT', created_by: '7', created_time: '2026-09-01T00:00:00', updated_time: '2026-09-01T00:00:00' },
      ])
      const wrapper = await mountDetail({ canEditCustomerBilling: null })

      expect(card(wrapper, '合同')).toBeUndefined()
      expect(contractApi.getContractByOpportunity).not.toHaveBeenCalled()
    })

    it('trusts the host when it already knows the viewer is not a member', async () => {
      const wrapper = await mountDetail({ customerMemberLevel: null })

      expect(customerApi.getCustomerMembers).not.toHaveBeenCalled()
      expect(card(wrapper, '合同')).toBeUndefined()
      expect(contractApi.getContractByOpportunity).not.toHaveBeenCalled()
    })

    it('a refresh of the same journey keeps the contract row while the member list reloads', async () => {
      dealJourneyApi.getDetail.mockResolvedValue(othersWonDetail)
      const memberRow = { id: 2, customer_id: CUSTOMER_PUBLIC_ID, user_id: '9', member_role: 'PRESALES', access_level: 'VIEW', created_by: '7', created_time: '2026-09-01T00:00:00', updated_time: '2026-09-01T00:00:00' }
      customerApi.getCustomerMembers.mockResolvedValue([memberRow])
      contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, owner_id: '7', creator_id: '7' })
      const wrapper = await mountDetail({ canEditCustomerBilling: null })
      expect(card(wrapper, '合同')).toBeDefined()

      let releaseMembers: () => void = () => undefined
      customerApi.getCustomerMembers.mockReturnValue(new Promise((resolve): void => {
        releaseMembers = (): void => resolve([memberRow])
      }))
      // 挂载后的 vm 在测试工具里解析不出类型；这里只用组件对外暴露的 refresh。
      const content = wrapper.vm as unknown as { refresh: () => Promise<boolean> }
      void content.refresh()
      await flushPromises()
      expect(card(wrapper, '合同')).toBeDefined()
      releaseMembers()
      await flushPromises()
      expect(contractApi.getContractByOpportunity).toHaveBeenCalledTimes(2)
    })

    it('a sales collaborator who owns sales permissions but not the contract gets no write entry and no payment or invoice block', async () => {
      dealJourneyApi.getDetail.mockResolvedValue(othersWonDetail)
      permissionState.codes = [
        'contract:view:own', 'contract:edit:own', 'contract:delete:own', 'contract:create', 'contract:submit', 'contract:cancel',
        'payment:view:own', 'payment:plan:create', 'invoice:view:own', 'invoice:create',
      ]
      contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, status: 'DRAFT', approval_phase: 'draft', owner_id: '7', creator_id: '7' })
      const wrapper = await mountDetail({ customerMemberLevel: 'EDIT' })

      expect(card(wrapper, '合同')).toBeDefined()
      expect(actionsOf(rowOf(wrapper, '合同', '旅程合同'))).toEqual([])
      expect(card(wrapper, '回款计划')).toBeUndefined()
      expect(card(wrapper, '发票')).toBeUndefined()
      expect(paymentApi.getPaymentPlans).not.toHaveBeenCalled()
      expect(invoiceApi.getInvoiceApplications).not.toHaveBeenCalled()
    })

    it('the contract owner keeps every entry exactly as before', async () => {
      permissionState.codes = [
        'contract:view:own', 'contract:edit:own', 'contract:delete:own', 'contract:submit', 'contract:create',
        'payment:view:own', 'payment:plan:create', 'invoice:view:own', 'invoice:create',
      ]
      // 还没有合同：负责人能添加合同
      contractApi.getContractByOpportunity.mockRejectedValue({ response: { status: 404 } })
      const withoutContract = await mountDetail({ customerMemberLevel: null })
      expect(addLabels(withoutContract)).toEqual(expect.arrayContaining(['添加合同']))

      // 已签署：回款计划、发票区块与添加入口照旧
      vi.clearAllMocks()
      dealJourneyApi.getDetail.mockResolvedValue(wonDetail)
      permissionState.codes = ['contract:view:own', 'payment:view:own', 'payment:plan:create', 'invoice:view:own', 'invoice:create']
      contractApi.getContractByOpportunity.mockResolvedValue(contractViewPayload)
      const signed = await mountDetail({ customerMemberLevel: null })
      expect(card(signed, '回款计划')).toBeDefined()
      expect(card(signed, '发票')).toBeDefined()
      expect(addLabels(signed)).toEqual(expect.arrayContaining(['添加回款计划', '添加发票']))
    })

    it('a collaborator who holds contract:create does not get 添加合同 while the customer has no contract', async () => {
      dealJourneyApi.getDetail.mockResolvedValue(othersWonDetail)
      permissionState.codes = ['contract:view:own', 'contract:create']
      contractApi.getContractByOpportunity.mockRejectedValue({ response: { status: 404 } })

      const collaborator = await mountDetail({ customerMemberLevel: 'EDIT' })
      expect(addLabels(collaborator)).not.toContain('添加合同')
    })

    it('a collaborator whose role sees every payment keeps the payment and invoice blocks, still without contract write entries', async () => {
      dealJourneyApi.getDetail.mockResolvedValue(othersWonDetail)
      permissionState.codes = [
        'contract:view:own', 'contract:edit:own', 'contract:delete:own',
        'payment:view:all', 'payment:plan:create', 'invoice:view:all', 'invoice:create',
      ]
      contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, owner_id: '7', creator_id: '7' })
      const wrapper = await mountDetail({ customerMemberLevel: 'EDIT' })

      expect(card(wrapper, '回款计划')).toBeDefined()
      expect(card(wrapper, '发票')).toBeDefined()
      expect(paymentApi.getPaymentPlans).toHaveBeenCalledWith(31)
      expect(actionsOf(rowOf(wrapper, '合同', '旅程合同'))).toEqual([])
    })

    it('an owner who is also a customer member is not treated as read-only: payment and invoice blocks and 添加合同 stay', async () => {
      permissionState.codes = [
        'contract:view:own', 'contract:edit:own', 'contract:delete:own', 'contract:create',
        'payment:view:own', 'payment:plan:create', 'invoice:view:own', 'invoice:create',
      ]
      // 合同负责人兼成员 (商机归别人): 回款 / 发票区块照旧
      dealJourneyApi.getDetail.mockResolvedValue(othersWonDetail)
      contractApi.getContractByOpportunity.mockResolvedValue(contractViewPayload)
      const signed = await mountDetail({ customerMemberLevel: 'EDIT' })
      expect(card(signed, '回款计划')).toBeDefined()
      expect(card(signed, '发票')).toBeDefined()
      expect(paymentApi.getPaymentPlans).toHaveBeenCalledWith(31)
      expect(addLabels(signed)).toEqual(expect.arrayContaining(['添加回款计划', '添加发票']))

      // 商机负责人兼成员 (商机尚无合同): 添加合同照旧
      vi.clearAllMocks()
      dealJourneyApi.getDetail.mockResolvedValue(wonDetail)
      permissionState.codes = ['contract:view:own', 'contract:create']
      contractApi.getContractByOpportunity.mockRejectedValue({ response: { status: 404 } })
      expect(addLabels(await mountDetail({ customerMemberLevel: 'EDIT' }))).toContain('添加合同')
    })

    it('an opportunity owner who is a member but does not own the contract gets neither write entry nor payment / invoice block', async () => {
      permissionState.codes = [
        'contract:view:own', 'contract:edit:own', 'contract:delete:own', 'contract:create',
        'payment:view:own', 'payment:plan:create', 'invoice:view:own', 'invoice:create',
      ]
      contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, owner_id: '7', creator_id: '7' })
      const wrapper = await mountDetail({ customerMemberLevel: 'EDIT' })

      expect(card(wrapper, '合同')).toBeDefined()
      expect(card(wrapper, '回款计划')).toBeUndefined()
      expect(card(wrapper, '发票')).toBeUndefined()
      expect(addLabels(wrapper)).not.toContain('添加回款计划')
      expect(actionsOf(rowOf(wrapper, '合同', '旅程合同'))).toEqual([])
    })

    describe('mobile contract card', () => {
      const cardFlags = (wrapper: VueWrapper) => {
        const { contracts, canEdit, canSubmitApproval, canWithdrawApproval, canDelete, showAdd } = wrapper.getComponent(ContractsPanel).props()
        const allows = (predicate?: ((contract: (typeof contracts)[number]) => boolean) | null): boolean =>
          contracts.some((contract) => predicate?.(contract) === true)
        return {
          edit: allows(canEdit),
          submit: allows(canSubmitApproval),
          withdraw: allows(canWithdrawApproval),
          delete: allows(canDelete),
          add: showAdd,
        }
      }

      beforeEach(() => {
        stubMobileViewport()
        dealJourneyApi.getDetail.mockResolvedValue(othersWonDetail)
        contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, status: 'DRAFT', approval_phase: 'draft', owner_id: '7', creator_id: '7' })
      })

      it('the owner edits, submits and deletes their draft', async () => {
        permissionState.codes = ['contract:view:own', 'contract:edit:own', 'contract:delete:own', 'contract:submit', 'contract:create']
        contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, status: 'DRAFT', approval_phase: 'draft' })

        expect(cardFlags(await mountDetail({ customerMemberLevel: null }))).toEqual({ edit: true, submit: true, withdraw: false, delete: true, add: false })
      })

      it('a sales collaborator gets none of the write actions on the owner draft', async () => {
        permissionState.codes = ['contract:view:own', 'contract:edit:own', 'contract:delete:own', 'contract:submit', 'contract:cancel', 'contract:create']

        expect(cardFlags(await mountDetail({ customerMemberLevel: 'EDIT' }))).toEqual({ edit: false, submit: false, withdraw: false, delete: false, add: false })
      })

      it('the write actions stay hidden when the member list cannot be loaded', async () => {
        permissionState.codes = ['contract:view:own', 'contract:edit:own', 'contract:delete:own', 'contract:submit', 'contract:cancel', 'contract:create']
        customerApi.getCustomerMembers.mockRejectedValue(new Error('network'))

        expect(cardFlags(await mountDetail({ canEditCustomerBilling: null }))).toEqual({ edit: false, submit: false, withdraw: false, delete: false, add: false })
      })

      it('a collaborator who submitted the pending review cannot withdraw it', async () => {
        permissionState.codes = ['contract:view:own', 'contract:submit', 'contract:cancel']
        contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, status: 'PENDING_REVIEW', approval_phase: 'pending_review', owner_id: '7' })

        expect(cardFlags(await mountDetail({ customerMemberLevel: 'EDIT' }))).toEqual({ edit: false, submit: false, withdraw: false, delete: false, add: false })

        // 同一个人是合同负责人时照常能撤回
        contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, status: 'PENDING_REVIEW', approval_phase: 'pending_review' })
        expect(cardFlags(await mountDetail({ customerMemberLevel: 'EDIT' }))).toMatchObject({ withdraw: true })
      })
    })
  })
})
