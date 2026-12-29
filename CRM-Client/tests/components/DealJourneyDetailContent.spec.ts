import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, nextTick, ref } from 'vue'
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
vi.mock('vue-sonner', () => ({ toast }))
/** 权限码集合按用例可变：缺省「全有」，CRM-302 的协作成员用例按角色收窄 */
const permissionState = vi.hoisted(() => ({ codes: null as string[] | null }))
vi.mock('@/stores/permissions', () => ({
  usePermissionStore: () => ({
    hasPermission: (code: string): boolean => permissionState.codes === null || permissionState.codes.includes(code),
    hasAnyPermission: (codes: string[]): boolean =>
      permissionState.codes === null || codes.some((code) => permissionState.codes?.includes(code)),
  }),
}))
vi.mock('@/stores/user', () => ({
  useUserStore: () => ({ userInfo: { id: '9' } }),
}))

vi.mock('@/components/crmwolf', () => ({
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
vi.mock('@/components/panels/ContractsPanel.vue', () => ({
  default: defineComponent({
    name: 'ContractsPanel',
    props: {
      contracts: { type: Array, default: () => [] },
      showAdd: { type: Boolean, default: true },
      canEdit: { type: Function, default: () => false },
      canSubmitApproval: { type: Function, default: () => false },
      canWithdrawApproval: { type: Function, default: () => false },
      canDelete: { type: Function, default: () => false },
    },
    emits: ['view', 'add'],
    setup: (props, { emit }) => () => h('div', {
      'data-testid': 'contracts-panel',
      'data-can-edit': String(props.contracts.some((contract: { id: number }) => props.canEdit(contract))),
      'data-can-submit': String(props.contracts.some((contract: { id: number }) => props.canSubmitApproval(contract))),
      'data-can-delete': String(props.contracts.some((contract: { id: number }) => props.canDelete(contract))),
      'data-can-withdraw': String(props.contracts.some((contract: { id: number }) => props.canWithdrawApproval(contract))),
    }, [
      h('button', {
        type: 'button',
        'data-testid': 'contracts-view',
        onClick: () => emit('view', contractViewPayload.id),
      }, 'view contract'),
      ...(props.showAdd ? [h('button', { type: 'button', 'data-testid': 'contracts-add', onClick: () => emit('add') }, 'add contract')] : []),
    ]),
  }),
}))
vi.mock('@/components/panels/PaymentsPanel.vue', () => ({
  default: defineComponent({ name: 'PaymentsPanel', setup: () => () => h('div', 'payments') }),
}))
vi.mock('@/components/panels/InvoicesPanel.vue', () => ({
  default: defineComponent({ name: 'InvoicesPanel', setup: () => () => h('div', 'invoices') }),
}))
vi.mock('@/components/panels/LicensePanel.vue', () => ({
  default: defineComponent({
    name: 'LicensePanel',
    props: {
      customerId: String,
      licenseApplications: { type: Array, default: () => [] },
    },
    setup: (props) => () => h('div', {
      'data-testid': 'journey-license-panel',
      'data-customer-id': props.customerId ?? '',
      'data-license-count': String(props.licenseApplications.length),
    }, 'license'),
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
vi.mock('@/components/dialogs/FollowUpFormDialog.vue', () => ({
  default: defineComponent({ name: 'FollowUpFormDialog', setup: () => () => null }),
}))
vi.mock('@/components/discussions/DiscussionCreateDialog.vue', () => ({
  default: defineComponent({ name: 'DiscussionCreateDialog', setup: () => () => null }),
}))
vi.mock('@/components/todo/CollaborationTodoCreateDialog.vue', () => ({
  default: defineComponent({ name: 'CollaborationTodoCreateDialog', setup: () => () => null }),
}))
vi.mock('@/components/discussions/DiscussionInboxTrigger.vue', () => ({
  default: defineComponent({ name: 'DiscussionInboxTrigger', setup: () => () => null }),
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

const addLabels = (wrapper: VueWrapper): (string | undefined)[] =>
  wrapper.findAll('button[aria-label^="添加"]').map((button) => button.attributes('aria-label'))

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
  it('splits into 旅程概览 and 旅程动态 tabs, loads unified long-term note via DEAL_JOURNEY view (Q1=1A), and mounts locked journey timeline', async () => {
    const wrapper = await mountDetail({ targetTab: 'overview' })

    expect(collaborationNoteApi.get).toHaveBeenCalledWith({ entityType: 'DEAL_JOURNEY', entityId: JOURNEY_PUBLIC_ID })
    expect(wrapper.find('[data-testid="journey-tab-overview"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="journey-tab-timeline"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="journey-timeline-panel"]').exists()).toBe(false)

    await wrapper.get('[data-testid="journey-tab-timeline"]').trigger('click')
    await flushPromises()
    const panel = wrapper.get('[data-testid="journey-timeline-panel"]')
    expect(panel.attributes('data-locked-journey-id')).toBe(JOURNEY_PUBLIC_ID)
    expect(customerTimelineApi.getJourneyTimeline).toHaveBeenCalledWith(
      JOURNEY_PUBLIC_ID,
      expect.objectContaining({ type: 'all', skip: 0 }),
    )
  })

  it('auto-switches to 旅程动态 when opened with targetDiscussionId', async () => {
    const wrapper = await mountDetail({ targetDiscussionId: 'dsc_target_1' })
    const panel = wrapper.get('[data-testid="journey-timeline-panel"]')
    expect(panel.attributes('data-target-discussion-id')).toBe('dsc_target_1')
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

  it('keeps copy on the opportunity entry row and opens the copy dialog from there', async () => {
    const wrapper = await mountDetail()

    const copyButton = wrapper.get('[data-testid="copy-deal-journey-opportunity-entry"]')
    expect(copyButton.attributes('aria-label')).toBe('复制商机 CRM 升级项目')
    const opportunityRow = wrapper.findAll('.entry').find((row) => row.text().includes('商机'))
    if (opportunityRow === undefined) throw new Error('Expected the opportunity entry row')
    // v2 图 72：商机入口行摘要 = 商机名 · 赢率（审批通过后）
    expect(opportunityRow.text()).toContain('CRM 升级项目 · 赢率 50%')

    await copyButton.trigger('click')
    expect(wrapper.get('[data-testid="opportunity-form-dialog"][data-mode="copy"]').attributes('data-open')).toBe('true')
    // 复制按钮自己处理点击，不冒泡成「打开商机」
    expect(wrapper.emitted('view-opportunity')).toBeUndefined()
  })

  it('the opportunity entry row opens the opportunity itself (v3 图 86: 点行直接进商机详情)', async () => {
    const wrapper = await mountDetail()
    const opportunityRow = wrapper.findAll('.entry').find((row) => row.text().includes('商机'))
    if (opportunityRow === undefined) throw new Error('Expected the opportunity entry row')

    expect(opportunityRow.attributes('role')).toBe('button')
    await opportunityRow.trigger('click')
    expect(wrapper.emitted('view-opportunity')?.[0]?.[0]).toMatchObject({ id: OPPORTUNITY_PUBLIC_ID, opportunity_name: 'CRM 升级项目' })
  })

  it('an entry row with exactly one record opens that document directly (图 75)', async () => {
    dealJourneyApi.getDetail.mockResolvedValue(detailFixture(
      journeyFixture(),
      opportunityFixture({ win_probability: 100 }),
    ))
    contractApi.getContractByOpportunity.mockResolvedValue(contractViewPayload)
    const wrapper = await mountDetail()

    const contractRow = wrapper.findAll('.entry').find((row) => row.text().includes('合同'))
    if (contractRow === undefined) throw new Error('Expected the contract entry row')
    expect(contractRow.text()).toContain('旅程合同 · ¥320,000.00 · 已签署')
    // 一份记录：不是展开开关（没有 aria-expanded），行下也没有原地的记录清单
    expect(contractRow.attributes('aria-expanded')).toBeUndefined()
    expect(wrapper.find('[data-testid^="journey-record-"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="contracts-panel"]').exists()).toBe(false)

    await contractRow.trigger('click')
    expect(wrapper.emitted('view-contract')).toEqual([[contractViewPayload]])
  })

  it('a single-record entry row is itself the open record, so it is the one that gets highlighted', async () => {
    dealJourneyApi.getDetail.mockResolvedValue(detailFixture(
      journeyFixture(),
      opportunityFixture({ win_probability: 100 }),
    ))
    contractApi.getContractByOpportunity.mockResolvedValue(contractViewPayload)
    const wrapper = await mountDetail({ activeRecord: { kind: 'contract', id: contractViewPayload.id } })
    await flushPromises()

    const contractRow = wrapper.findAll('.entry').find((row) => row.text().includes('合同'))
    if (contractRow === undefined) throw new Error('Expected the contract entry row')
    expect(contractRow.attributes('aria-current')).toBe('true')
  })

  it('an entry row with several records expands in place: pick a record and the host swaps the pane (v3 方案 A)', async () => {
    dealJourneyApi.getDetail.mockResolvedValue(detailFixture(
      journeyFixture(),
      opportunityFixture({ status: OpportunityStatus.WON, win_probability: 100 }),
    ))
    contractApi.getContractByOpportunity.mockResolvedValue(contractViewPayload)
    paymentApi.getPaymentPlans.mockResolvedValue([
      { id: 41, stage_name: '首款', status: 'COMPLETED', planned_amount: '200000', paid_amount: '200000', due_date: '2026-09-30' },
      { id: 42, stage_name: '尾款', status: 'PENDING', planned_amount: '120000', paid_amount: '0', due_date: '2026-12-31' },
    ])
    const wrapper = await mountDetail()

    const planRow = wrapper.findAll('.entry').find((row) => row.text().includes('回款计划'))
    if (planRow === undefined) throw new Error('Expected the payment plan entry row')
    expect(planRow.attributes('aria-expanded')).toBe('false')
    expect(planRow.text()).toContain('2 期')
    // 收起时记录行在 DOM 里但不可聚焦（inert）
    expect(planRow.element.nextElementSibling?.firstElementChild?.getAttribute('inert')).toBe('true')

    // 点行只切换展开，不直接换右栏
    await planRow.trigger('click')
    expect(wrapper.emitted('view-payment-plan')).toBeUndefined()
    expect(planRow.attributes('aria-expanded')).toBe('true')
    // 展开时摘要换成数量；记录信息只在记录行出现一次
    expect(planRow.text()).toContain('2 份')
    expect(planRow.text()).not.toContain('2 期')
    expect(planRow.element.nextElementSibling?.firstElementChild?.getAttribute('inert')).toBe('false')

    // 行下原地平铺记录行（不是浮层）：名称 | 日期 · 金额 | 状态文字
    const rows = wrapper.findAll('[data-testid^="journey-record-plan-"]')
    expect(rows.map((row) => row.text())).toEqual([
      '首款2026-09-30 · ¥200,000.00已登记',
      '尾款2026-12-31 · ¥120,000.00待登记',
    ])
    expect(rows[0]?.get('.erecord__status').attributes('data-tone')).toBe('success')
    expect(rows[1]?.get('.erecord__status').attributes('data-tone')).toBe('warning')
    expect(rows[0]?.find('[class*="badge"]').exists()).toBe(false)
    // 单份记录的合同行仍是普通导航行
    expect(wrapper.findAll('.entry').find((row) => row.text().includes('合同'))?.attributes('aria-expanded')).toBeUndefined()

    await rows[1]?.trigger('click')
    expect(wrapper.emitted('view-payment-plan')).toHaveLength(1)
    const [planId, plan] = wrapper.emitted('view-payment-plan')?.[0] ?? []
    expect(planId).toBe(42)
    expect(plan.stage_name).toBe('尾款')
    // 选了一条以后展开块保持（‹ 回旅程时还在）
    expect(planRow.attributes('aria-expanded')).toBe('true')
  })

  it('only one entry row is expanded at a time; the active record keeps its block open and highlighted', async () => {
    dealJourneyApi.getDetail.mockResolvedValue(detailFixture(
      journeyFixture(),
      opportunityFixture({ status: OpportunityStatus.WON, win_probability: 100 }),
    ))
    contractApi.getContractByOpportunity.mockResolvedValue(contractViewPayload)
    paymentApi.getPaymentPlans.mockResolvedValue([
      { id: 41, stage_name: '首款', status: 'COMPLETED', planned_amount: '200000', paid_amount: '200000', due_date: '2026-09-30' },
      { id: 42, stage_name: '尾款', status: 'PENDING', planned_amount: '120000', paid_amount: '0', due_date: '2026-12-31' },
    ])
    invoiceApi.getInvoiceApplications.mockResolvedValue({
      items: [
        { id: 71, application_number: 'INV-71', invoice_number: null, invoice_amount: '1000', invoice_title_text: '上海测试客户', status: 'PENDING', invoice_type: 'VAT_NORMAL' },
        { id: 72, application_number: 'INV-72', invoice_number: 'NO-2026-0072', invoice_amount: '2000', invoice_title_text: '上海测试客户', status: 'ISSUED', invoice_type: 'VAT_NORMAL' },
      ],
      total: 2, page: 1, page_size: 100,
    })
    // 右栏已经打开了「尾款」：路径末段是它，‹ 回旅程时展开块保留、那行高亮；
    // 入口行不带选中底色（展开 ≠ 选中，同 Finder / VS Code：只有开在右栏的那一行是选中的）
    const wrapper = await mountDetail({ activeRecord: { kind: 'payment-plan', id: 42 } }, { attachTo: true })
    const entryRow = (label: string) => {
      const row = wrapper.findAll('.entry').find((candidate) => candidate.text().includes(label))
      if (row === undefined) throw new Error(`Expected the ${label} entry row`)
      return row
    }
    expect(entryRow('回款计划').attributes('aria-expanded')).toBe('true')
    expect(entryRow('回款计划').attributes('aria-current')).toBeUndefined()
    const tailRow = wrapper.get('[data-testid="journey-record-plan-42"]')
    expect(tailRow.attributes('aria-current')).toBe('true')
    expect(wrapper.get('[data-testid="journey-record-plan-41"]').attributes('aria-current')).toBeUndefined()

    // 展开别的入口行：回款计划收起
    await entryRow('发票').trigger('click')
    expect(entryRow('发票').attributes('aria-expanded')).toBe('true')
    expect(entryRow('回款计划').attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('[data-testid="journey-record-invoice-72"]').text()).toBe('NO-2026-0072¥2,000.00 · 上海测试客户已开票')

    // 焦点在展开块里按 Esc：先收起展开块，焦点回到入口行
    await wrapper.get('[data-testid="journey-record-invoice-72"]').trigger('keydown', { key: 'Escape' })
    expect(entryRow('发票').attributes('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(entryRow('发票').element)
  })


  it('collapses every expanded entry row when the journey changes', async () => {
    dealJourneyApi.getDetail.mockResolvedValue(detailFixture(
      journeyFixture(),
      opportunityFixture({ status: OpportunityStatus.WON, win_probability: 100 }),
    ))
    contractApi.getContractByOpportunity.mockResolvedValue(contractViewPayload)
    paymentApi.getPaymentPlans.mockResolvedValue([
      { id: 41, stage_name: '首款', status: 'COMPLETED', planned_amount: '200000', paid_amount: '200000', due_date: '2026-09-30' },
      { id: 42, stage_name: '尾款', status: 'PENDING', planned_amount: '120000', paid_amount: '0', due_date: '2026-12-31' },
    ])
    const wrapper = await mountDetail({ activeRecord: { kind: 'payment-plan', id: 42 } })
    const planRow = wrapper.findAll('.entry').find((row) => row.text().includes('回款计划'))
    if (planRow === undefined) throw new Error('Expected the payment plan entry row')
    expect(planRow.attributes('aria-expanded')).toBe('true')

    await wrapper.setProps({ journeyId: 'djy_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb' })
    await flushPromises()
    const reloadedPlanRow = wrapper.findAll('.entry').find((row) => row.text().includes('回款计划'))
    if (reloadedPlanRow === undefined) throw new Error('Expected the payment plan entry row after the journey change')
    expect(reloadedPlanRow.attributes('aria-expanded')).toBe('false')
    expect(reloadedPlanRow.text()).toContain('2 期')
  })

  it('keeps the add buttons in the section titles under the same gates the panels used', async () => {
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
    // 许可证申请入口恒渲染（无主商机时仍可见）；没有记录时不再铺面板自己的空态
    // v2：入口行没有分组标题，许可证申请在入口行里叫「授权」
    expect(wrapper.findAll('.entry__label').some((label) => label.text() === '授权')).toBe(true)
    expect(wrapper.text()).toContain('还没有授权')
    expect(wrapper.find('[data-testid="journey-license-panel"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="添加授权"]').exists()).toBe(false)
  })

  it('the single license application opens directly and the invoice entry opens the invoice', async () => {
    dealJourneyApi.getDetail.mockResolvedValue(detailFixture(
      journeyFixture(),
      opportunityFixture({ win_probability: 100 })
    ))
    contractApi.getContractByOpportunity.mockResolvedValue(contractViewPayload)
    licenseApplicationApi.list.mockResolvedValue([
      { id: 7, application_number: 'LIC-7', status: 'ISSUED', contract_id: 999 },
    ])
    invoiceApi.getInvoiceApplications.mockResolvedValue({
      items: [{ id: 9, application_number: 'INV-9', invoice_type: 'VAT_SPECIAL', invoice_amount: '288000', status: 'ISSUED', customer_name: '上海测试客户' }],
      total: 1, page: 1, page_size: 100,
    })
    const wrapper = await mountDetail()

    expect(licenseApplicationApi.list).toHaveBeenCalledWith(CUSTOMER_PUBLIC_ID, OPPORTUNITY_PUBLIC_ID)
    expect(wrapper.get('[data-testid="journey-license-dialog"]').attributes('data-opportunity-id')).toBe(OPPORTUNITY_PUBLIC_ID)

    const rowOf = (label: string) => {
      const row = wrapper.findAll('.entry').find((item) => item.find('.entry__label').text() === label)
      if (row === undefined) throw new Error(`Expected the ${label} entry row`)
      return row
    }
    await rowOf('授权').trigger('click')
    expect(wrapper.emitted('view-license')?.[0]?.[0]).toMatchObject({ id: 7 })

    await rowOf('发票').trigger('click')
    expect(wrapper.emitted('view-invoice')?.[0]?.[0]).toMatchObject({ id: 9 })
  })

  it('keeps the mobile layout untouched: inline opportunity actions, approval before progress, no footer while embedded', async () => {
    stubMobileViewport()
    const wrapper = await mountDetail()

    expect(wrapper.findAll('.entry')).toHaveLength(0)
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
    const entryRow = (wrapper: VueWrapper, label: string) =>
      wrapper.findAll('.entry').find((row) => row.text().includes(label))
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

    it('a presales collaborator without any contract permission sees the contract row and nothing to act on', async () => {
      dealJourneyApi.getDetail.mockResolvedValue(othersWonDetail)
      contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, owner_id: '7', creator_id: '7' })
      const wrapper = await mountDetail({ customerMemberLevel: 'VIEW' })

      const contractRow = entryRow(wrapper, '合同')
      if (contractRow === undefined) throw new Error('Expected the contract entry row for a collaborator')
      expect(contractRow.text()).toContain('旅程合同 · ¥320,000.00 · 已签署')
      expect(wrapper.find('[aria-label="编辑合同"]').exists()).toBe(false)
      expect(wrapper.find('[aria-label="删除合同"]').exists()).toBe(false)
      // 申请授权是客户开票部署权 (成员 EDIT / 宿主给的 billing 权)，与合同只读无关，照旧保留
      expect(addLabels(wrapper)).toEqual(['添加授权'])
      expect(entryRow(wrapper, '回款计划')).toBeUndefined()
      expect(entryRow(wrapper, '发票')).toBeUndefined()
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

      expect(entryRow(wrapper, '合同')).toBeDefined()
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

      expect(entryRow(wrapper, '合同')).toBeUndefined()
      expect(contractApi.getContractByOpportunity).not.toHaveBeenCalled()
    })

    it('trusts the host when it already knows the viewer is not a member', async () => {
      const wrapper = await mountDetail({ customerMemberLevel: null })

      expect(customerApi.getCustomerMembers).not.toHaveBeenCalled()
      expect(entryRow(wrapper, '合同')).toBeUndefined()
      expect(contractApi.getContractByOpportunity).not.toHaveBeenCalled()
    })

    it('a refresh of the same journey keeps the contract row while the member list reloads', async () => {
      dealJourneyApi.getDetail.mockResolvedValue(othersWonDetail)
      const memberRow = { id: 2, customer_id: CUSTOMER_PUBLIC_ID, user_id: '9', member_role: 'PRESALES', access_level: 'VIEW', created_by: '7', created_time: '2026-09-01T00:00:00', updated_time: '2026-09-01T00:00:00' }
      customerApi.getCustomerMembers.mockResolvedValue([memberRow])
      contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, owner_id: '7', creator_id: '7' })
      const wrapper = await mountDetail({ canEditCustomerBilling: null })
      expect(entryRow(wrapper, '合同')).toBeDefined()

      let releaseMembers: () => void = () => undefined
      customerApi.getCustomerMembers.mockReturnValue(new Promise((resolve): void => {
        releaseMembers = (): void => resolve([memberRow])
      }))
      // 挂载后的 vm 在测试工具里解析不出类型；这里只用组件对外暴露的 refresh。
      const content = wrapper.vm as unknown as { refresh: () => Promise<boolean> }
      void content.refresh()
      await flushPromises()
      expect(entryRow(wrapper, '合同')).toBeDefined()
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

      expect(entryRow(wrapper, '合同')).toBeDefined()
      expect(wrapper.find('[aria-label="编辑合同"]').exists()).toBe(false)
      expect(wrapper.find('[aria-label="删除合同"]').exists()).toBe(false)
      expect(entryRow(wrapper, '回款计划')).toBeUndefined()
      expect(entryRow(wrapper, '发票')).toBeUndefined()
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
      expect(entryRow(signed, '回款计划')).toBeDefined()
      expect(entryRow(signed, '发票')).toBeDefined()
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

      expect(entryRow(wrapper, '回款计划')).toBeDefined()
      expect(entryRow(wrapper, '发票')).toBeDefined()
      expect(paymentApi.getPaymentPlans).toHaveBeenCalledWith(31)
      expect(wrapper.find('[aria-label="编辑合同"]').exists()).toBe(false)
      expect(wrapper.find('[aria-label="删除合同"]').exists()).toBe(false)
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
      expect(entryRow(signed, '回款计划')).toBeDefined()
      expect(entryRow(signed, '发票')).toBeDefined()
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

      expect(entryRow(wrapper, '合同')).toBeDefined()
      expect(entryRow(wrapper, '回款计划')).toBeUndefined()
      expect(entryRow(wrapper, '发票')).toBeUndefined()
      expect(addLabels(wrapper)).not.toContain('添加回款计划')
      expect(wrapper.find('[aria-label="编辑合同"]').exists()).toBe(false)
      expect(wrapper.find('[aria-label="删除合同"]').exists()).toBe(false)
    })

    describe('mobile contract card', () => {
      const cardFlags = (wrapper: VueWrapper) => {
        const card = wrapper.find('[data-testid="contracts-panel"]')
        return {
          edit: card.attributes('data-can-edit'),
          submit: card.attributes('data-can-submit'),
          withdraw: card.attributes('data-can-withdraw'),
          delete: card.attributes('data-can-delete'),
          add: wrapper.find('[data-testid="contracts-add"]').exists(),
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

        expect(cardFlags(await mountDetail({ customerMemberLevel: null }))).toEqual({ edit: 'true', submit: 'true', withdraw: 'false', delete: 'true', add: false })
      })

      it('a sales collaborator gets none of the write actions on the owner draft', async () => {
        permissionState.codes = ['contract:view:own', 'contract:edit:own', 'contract:delete:own', 'contract:submit', 'contract:cancel', 'contract:create']

        expect(cardFlags(await mountDetail({ customerMemberLevel: 'EDIT' }))).toEqual({ edit: 'false', submit: 'false', withdraw: 'false', delete: 'false', add: false })
      })

      it('the write actions stay hidden when the member list cannot be loaded', async () => {
        permissionState.codes = ['contract:view:own', 'contract:edit:own', 'contract:delete:own', 'contract:submit', 'contract:cancel', 'contract:create']
        customerApi.getCustomerMembers.mockRejectedValue(new Error('network'))

        expect(cardFlags(await mountDetail({ canEditCustomerBilling: null }))).toEqual({ edit: 'false', submit: 'false', withdraw: 'false', delete: 'false', add: false })
      })

      it('a collaborator who submitted the pending review cannot withdraw it', async () => {
        permissionState.codes = ['contract:view:own', 'contract:submit', 'contract:cancel']
        contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, status: 'PENDING_REVIEW', approval_phase: 'pending_review', owner_id: '7' })

        expect(cardFlags(await mountDetail({ customerMemberLevel: 'EDIT' }))).toEqual({ edit: 'false', submit: 'false', withdraw: 'false', delete: 'false', add: false })

        // 同一个人是合同负责人时照常能撤回
        contractApi.getContractByOpportunity.mockResolvedValue({ ...contractViewPayload, status: 'PENDING_REVIEW', approval_phase: 'pending_review' })
        expect(cardFlags(await mountDetail({ customerMemberLevel: 'EDIT' }))).toMatchObject({ withdraw: 'true' })
      })
    })
  })
})
