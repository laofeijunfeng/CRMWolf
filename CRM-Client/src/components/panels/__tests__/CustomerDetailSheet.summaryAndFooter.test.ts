import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, type Component, type VNode } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'
import customerApi, { type CustomerDetailResponse } from '@/api/customer'
import customerActivityApi from '@/api/customerActivity'
import customerTimelineApi from '@/api/customerTimeline'
import { dealJourneyApi } from '@/api/dealJourney'
import invoiceApi from '@/api/invoice'
import deploymentApi from '@/api/deployment'
import { followUpTaskApi } from '@/api/followUpTask'
import { collaborationNoteApi } from '@/api/collaborationNote'
import { internalDiscussionApi } from '@/api/internalDiscussion'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import type * as ConfirmDialogModule from '@/utils/confirmDialog'

const confirmDiscardChanges = vi.hoisted(() => vi.fn())
vi.mock('@/utils/confirmDialog', async (importOriginal) => ({
  ...(await importOriginal<typeof ConfirmDialogModule>()),
  confirmDiscardChanges,
}))

const makeCustomer = (overrides: Record<string, unknown> = {}): CustomerDetailResponse => ({
  id: 'cust-1',
  public_id: 'cust-1',
  account_name: '测试客户有限公司',
  industry: null,
  city: '上海',
  address: null,
  company_size: null,
  owner_id: '1',
  creator_id: '1',
  created_time: '2026-09-01T00:00:00Z',
  last_modified_time: '2026-09-01T00:00:00Z',
  contacts: [],
  days_since_last_touchpoint: 5,
  has_overdue_followup: 'NO',
  touchpoint_count_30d: 3,
  avg_activity_score_30d: 4.5,
  open_opportunity_count: 2,
  open_opportunity_amount: 100000,
  highest_opportunity_stage: '方案报价',
  won_opportunity_count: 1,
  contract_count: 1,
  total_contract_amount: 500000,
  pending_payment_amount: 0,
  overdue_payment_amount: 0,
  license_type: 'OFFICIAL',
  days_until_license_expiry: 180,
  contact_count: 2,
  has_decision_maker: 'YES',
  ...overrides,
} as unknown as CustomerDetailResponse)

/** 相对今天的到期日，和后端的「剩余天数」口径一致。 */
const isoDateFromToday = (offsetDays: number): string => {
  const date = new Date()
  date.setDate(date.getDate() + offsetDays)
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

const passthroughStub = (name: string): Component =>
  defineComponent({
    name,
    inheritAttrs: true,
    setup(_, { slots, attrs }) {
      return (): VNode => h('div', attrs, slots['default']?.())
    },
  })

const TooltipContentStub = defineComponent({
  name: 'TooltipContent',
  setup(_, { slots }) {
    return (): VNode => h('div', { 'data-testid': 'tooltip-content', role: 'tooltip' }, slots['default']?.())
  },
})

const ContextTabsStub = defineComponent({
  name: 'ContextTabs',
  props: {
    tabs: { type: Array, required: true },
    activeTab: { type: String, required: true },
  },
  emits: ['update:activeTab'],
  setup(props, { emit }) {
    return (): VNode =>
      h('div', { 'data-testid': 'context-tabs' }, [
        ...(props.tabs as { key: string; label: string; count?: number }[]).map((tab) =>
          h(
            'button',
            {
              key: tab.key,
              type: 'button',
              'data-testid': `tab-${tab.key}`,
              onClick: () => emit('update:activeTab', tab.key),
            },
            tab.count === undefined ? tab.label : `${tab.label} ${tab.count}`,
          ),
        ),
      ])
  },
})

const CustomerTimelinePanelStub = defineComponent({
  name: 'CustomerTimelinePanel',
  props: {
    canCreate: { type: Boolean, default: false },
    showQuickInput: { type: Boolean, default: false },
  },
  emits: ['quick-input-dirty-change'],
  setup(props, { emit }) {
    return (): VNode =>
      h('div', {
        'data-testid': 'customer-timeline-panel',
        'data-can-create': String(props.canCreate),
        'data-show-quick-input': String(props.showQuickInput),
      }, [
        h('button', {
          type: 'button',
          'data-testid': 'stub-quick-input-type',
          onClick: () => emit('quick-input-dirty-change', true),
        }),
      ])
  },
})

interface MountSheetOptions {
  /** Mount the real CustomerTimelinePanel (with its inline composer) instead of the stub. */
  realTimelinePanel?: boolean
}

describe('CustomerDetailSheet 4-dim summary risk tips and desktop/mobile footer', () => {
  beforeEach(() => {
    confirmDiscardChanges.mockReset()
    vi.spyOn(customerApi, 'getCustomerMembers').mockResolvedValue([])
    vi.spyOn(customerApi, 'getCustomerRelations').mockResolvedValue([])
    vi.spyOn(customerApi, 'getCustomerTradeParties').mockResolvedValue([])
    vi.spyOn(dealJourneyApi, 'listByCustomer').mockResolvedValue([])
    vi.spyOn(dealJourneyApi, 'listTradePartyByCustomer').mockResolvedValue([])
    vi.spyOn(invoiceApi, 'getInvoiceTitles').mockResolvedValue({ invoice_titles: [] })
    vi.spyOn(deploymentApi, 'list').mockResolvedValue([])
    vi.spyOn(followUpTaskApi, 'list').mockResolvedValue({ items: [], total: 0 } as never)
    vi.spyOn(collaborationNoteApi, 'get').mockResolvedValue({
      available: true,
      unavailable_reason: null,
      exists: false,
      public_id: null,
      scope_type: 'CUSTOMER',
      scope_label: '客户长期笔记',
      scope_badge: '客户级',
      shared_scope_label: '全客户共用',
      entity_type: 'CUSTOMER',
      entity_id: 'cust-1',
      customer_public_id: 'cust-1',
      customer_name: '测试客户有限公司',
      deal_journey_public_id: null,
      deal_journey_name: null,
      primary_opportunity_number: null,
      title: '客户长期笔记',
      content: '',
      excerpt: '',
      version: 0,
      can_edit: true,
      readonly_reason: null,
      created_by: null,
      updated_by: null,
      created_time: null,
      updated_time: null,
      recent_activities: [],
      last_source_type: null,
      last_trigger_summary: null,
      context_summary: null,
      version_count: 0,
      can_refine: true,
      can_restore: true,
      has_refine_context: false,
      refine_status: 'IDLE',
      refine_trigger_reason: null,
      refine_error: null,
      refine_updated_at: null,
    })
    vi.spyOn(internalDiscussionApi, 'listMentionCandidates').mockResolvedValue({
      entity_type: 'CUSTOMER',
      entity_id: 'cust-1',
      customer_public_id: 'cust-1',
      customer_name: '测试客户有限公司',
      can_grant_collaborator: false,
      customer_team: [],
      authorized_team: [],
      unauthorized_team: [],
    })
    vi.spyOn(customerTimelineApi, 'getCustomerTimeline').mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 50,
      total_pages: 0,
      counts: { all: 0, activity: 0, discussion: 0, journey: 0 },
      journey_options: [],
      unfiltered_total: 7,
      status_band: null,
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  const mountSheet = (permissions: string[] = [
    'customer:profile_edit:all',
    'customer:contact_manage:all',
    'customer:billing_edit:all',
    'customer:follow_up:all',
    'invoice:title:create',
    'opportunity:create',
  ], { realTimelinePanel = false }: MountSheetOptions = {}): VueWrapper => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const userStore = useUserStore()
    userStore.userInfo = { id: 1, name: '测试用户' } as never
    const permissionStore = usePermissionStore()
    vi.spyOn(permissionStore, 'hasPermission').mockImplementation((p: string) => permissions.includes(p))
    vi.spyOn(permissionStore, 'hasAnyPermission').mockImplementation((ps: string[]) => ps.some((p) => permissions.includes(p)))

    return mount(CustomerDetailSheet, {
      props: { customerId: 'cust-1', visible: true },
      global: {
        plugins: [pinia],
        stubs: {
          DetailSheetSurface: passthroughStub('DetailSheetSurface'),
          DetailSheetFooter: passthroughStub('DetailSheetFooter'),
          ScrollArea: passthroughStub('ScrollArea'),
          TooltipProvider: passthroughStub('TooltipProvider'),
          Tooltip: passthroughStub('Tooltip'),
          TooltipTrigger: passthroughStub('TooltipTrigger'),
          TooltipContent: TooltipContentStub,
          ContextTabs: ContextTabsStub,
          ...(realTimelinePanel ? {} : { CustomerTimelinePanel: CustomerTimelinePanelStub }),
          ContactsPanel: defineComponent({
            name: 'ContactsPanel',
            setup(_, { slots }) {
              return (): VNode => h('div', slots['headerExtra']?.())
            },
          }),
          CustomerRelationsPanel: true,
          DealJourneysPanel: true,
          InvoicesPanel: true,
          TradePartyDealJourneysPanel: true,
          LicensePanel: true,
          CustomerMembersPanel: true,
          DealJourneyDetailHost: true,
          CustomerFormDialog: true,
          ContactFormDialog: true,
          OpportunityFormDialog: true,
          InvoiceTitleFormDialog: true,
          DeploymentInfoFormDialog: true,
          CustomerRelationDialog: true,
          ApprovalSourceHeader: true,
          ApprovalSourceFooter: true,
          ErrorState: true,
          StatusBadge: true,
        },
      },
    })
  }

  it('removes summary header/badge and renders inline risk tips for all 5 risk rules without native title', async () => {
    vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue(
      makeCustomer({
        days_since_last_touchpoint: 45,
        has_overdue_followup: 'YES',
        overdue_payment_amount: 120000,
        days_until_license_expiry: -5,
        license_expiry_date: isoDateFromToday(-5),
        licenses: [{
          source: 'APPLICATION',
          license_type: 'OFFICIAL',
          is_permanent: false,
          expiry_date: isoDateFromToday(-5),
          authorized_users: 120,
          issued_on: isoDateFromToday(-370),
          application_count: 1,
          product_public_id: 'prd_dp',
          product_name: '数据平台',
        }],
        contact_count: 3,
        has_decision_maker: 'NO',
      }),
    )

    const wrapper = mountSheet()
    await flushPromises()

    const summary = wrapper.find('[data-testid="customer-analysis-summary"]')
    expect(summary.exists()).toBe(true)
    expect(wrapper.find('[data-testid="customer-analysis-risk-badge"]').exists()).toBe(false)
    expect(summary.find('.customer-analysis-summary__header').exists()).toBe(false)
    expect(summary.find('[title]').exists()).toBe(false)

    // 1. touchpoint primary & secondary (danger)
    const tpPrimary = wrapper.find('[data-testid="customer-analysis-risk-tip-touchpoint-primary"]')
    expect(tpPrimary.exists()).toBe(true)
    expect(tpPrimary.attributes('aria-label')).toBe('已 45 天未触达')

    const tpSecondary = wrapper.find('[data-testid="customer-analysis-risk-tip-touchpoint-secondary"]')
    expect(tpSecondary.exists()).toBe(true)
    expect(tpSecondary.attributes('aria-label')).toBe('有逾期跟进')

    // 2. opportunity has no risk tips
    expect(wrapper.find('[data-testid="customer-analysis-cell-opportunity"] .customer-analysis-summary__risk-trigger').exists()).toBe(false)

    // 3. contract_payment secondary (danger)
    const contractSecondary = wrapper.find('[data-testid="customer-analysis-risk-tip-contract_payment-secondary"]')
    expect(contractSecondary.exists()).toBe(true)
    expect(contractSecondary.attributes('aria-label')).toContain('逾期回款')

    // 4. license_relationship primary (expired -> danger) & secondary (missing decision maker -> warning)
    const licensePrimary = wrapper.find('[data-testid="customer-analysis-risk-tip-license_relationship-primary"]')
    expect(licensePrimary.exists()).toBe(true)
    // CRM-298：提示写明是哪个产品
    expect(licensePrimary.attributes('aria-label')).toBe('数据平台 授权已过期 5 天')
    expect(
      wrapper.find('[data-testid="customer-analysis-cell-license_relationship"] .customer-analysis-summary__primary').attributes('data-tone'),
    ).toBe('danger')

    const licenseSecondary = wrapper.find('[data-testid="customer-analysis-risk-tip-license_relationship-secondary"]')
    expect(licenseSecondary.exists()).toBe(true)
    expect(licenseSecondary.attributes('aria-label')).toBe('有联系人但未标决策人')
    expect(
      wrapper.find('[data-testid="customer-analysis-cell-license_relationship"] .customer-analysis-summary__secondary').attributes('data-tone'),
    ).toBe('warning')
  })

  it('uses warning tone for expiring-soon license and renders zero risk tips for healthy customer', async () => {
    vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValueOnce(
      makeCustomer({
        days_since_last_touchpoint: null,
        license_type: 'TRIAL',
        days_until_license_expiry: 10,
        license_expiry_date: isoDateFromToday(10),
        licenses: [{
          source: 'APPLICATION',
          license_type: 'TRIAL',
          is_permanent: false,
          expiry_date: isoDateFromToday(10),
          authorized_users: 10,
          issued_on: isoDateFromToday(-20),
          application_count: 1,
          product_public_id: 'prd_office',
          product_name: '协同办公',
        }],
      }),
    )

    const wrapper = mountSheet()
    await flushPromises()

    expect(wrapper.find('[data-testid="customer-analysis-risk-tip-touchpoint-primary"]').attributes('aria-label')).toBe('从未触达')
    const licensePrimary = wrapper.find('[data-testid="customer-analysis-risk-tip-license_relationship-primary"]')
    expect(licensePrimary.attributes('aria-label')).toBe('协同办公 试用授权剩 10 天到期')
    expect(
      wrapper.find('[data-testid="customer-analysis-cell-license_relationship"] .customer-analysis-summary__primary').attributes('data-tone'),
    ).toBe('warning')

    wrapper.unmount()

    vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValueOnce(makeCustomer())
    const healthyWrapper = mountSheet()
    await flushPromises()
    expect(healthyWrapper.findAll('.customer-analysis-summary__risk-trigger')).toHaveLength(0)
  })

  it('keeps only 编辑 in footer across tabs and removes duplicate mobile 记跟进 / 新建商机 buttons (CRM-338)', async () => {
    vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue(makeCustomer())

    const wrapper = mountSheet()
    await flushPromises()

    // customer-info tab: only 编辑; no 新建联系人/新建抬头/新建部署; no tab-bar add action
    expect(wrapper.find('[data-testid="tab-followup"]').text()).toBe('客户动态 7')
    expect(wrapper.find('[data-testid="customer-detail-add-activity"]').exists()).toBe(false)
    const footer = wrapper.find('.customer-detail-sheet__footer')
    expect(footer.exists()).toBe(true)
    expect(footer.classes()).not.toContain('customer-detail-sheet__footer--desktop-empty')
    expect(footer.text()).toContain('编辑')
    expect(footer.text()).not.toContain('新建联系人')
    expect(footer.text()).not.toContain('新建抬头')
    expect(footer.text()).not.toContain('新建部署')

    // followup tab: desktop records via the inline composer; mobile uses topbar + button (no duplicate footer button)
    await wrapper.find('[data-testid="tab-followup"]').trigger('click')
    await flushPromises()
    // 仅保留 3 个正式页签：客户信息 / 客户动态 / 业务旅程（无内部协作）
    expect(wrapper.findAll('[data-testid="context-tabs"] button').map((b) => b.attributes('data-testid')))
      .toEqual(['tab-customer-info', 'tab-followup', 'tab-journeys'])
    const panel = wrapper.find('[data-testid="customer-timeline-panel"]')
    expect(panel.attributes('data-can-create')).toBe('true')
    expect(panel.attributes('data-show-quick-input')).toBe('true')
    expect(wrapper.find('[data-testid="customer-detail-add-activity"]').exists()).toBe(false)
    const followupFooter = wrapper.find('.customer-detail-sheet__footer')
    expect(followupFooter.classes()).not.toContain('customer-detail-sheet__footer--desktop-empty')
    expect(followupFooter.text()).toContain('编辑')
    expect(followupFooter.text()).not.toContain('记跟进')

    // journeys tab: same 编辑 footer; no duplicate mobile footer 新建商机
    await wrapper.find('[data-testid="tab-journeys"]').trigger('click')
    await flushPromises()
    const journeysFooter = wrapper.find('.customer-detail-sheet__footer')
    expect(journeysFooter.classes()).not.toContain('customer-detail-sheet__footer--desktop-empty')
    expect(journeysFooter.text()).toContain('编辑')
    expect(journeysFooter.text()).not.toContain('新建商机')
  })

  it('puts a single number on the phone 客户动态 tab and leaves the 业务旅程 total to its card title (CRM-338)', async () => {
    vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue(makeCustomer())
    vi.spyOn(dealJourneyApi, 'listByCustomer').mockResolvedValue([{ public_id: 'journey-1' }] as never)

    const wrapper = mountSheet()
    await flushPromises()

    const phoneTabs = wrapper.findAll('.customer-mobile-tabs [role="tab"]').map((tab) => tab.text())
    expect(phoneTabs).toEqual(['客户信息', '客户动态7', '业务旅程'])
    expect(wrapper.find('[data-testid="tab-journeys"]').text()).toBe('业务旅程 1')
  })

  it('asks before a tab switch drops an unsaved inline follow-up draft', async () => {
    vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue(makeCustomer())
    const wrapper = mountSheet()
    await flushPromises()
    await wrapper.find('[data-testid="tab-followup"]').trigger('click')
    await flushPromises()

    // Clean composer: switching never prompts.
    await wrapper.find('[data-testid="tab-journeys"]').trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).not.toHaveBeenCalled()
    await wrapper.find('[data-testid="tab-followup"]').trigger('click')
    await flushPromises()

    await wrapper.find('[data-testid="stub-quick-input-type"]').trigger('click')
    confirmDiscardChanges.mockResolvedValueOnce(false)
    await wrapper.find('[data-testid="tab-journeys"]').trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).toHaveBeenCalledWith('leave')
    expect(wrapper.find('[data-testid="customer-timeline-panel"]').exists()).toBe(true)

    confirmDiscardChanges.mockResolvedValueOnce(true)
    await wrapper.find('[data-testid="tab-journeys"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="customer-timeline-panel"]').exists()).toBe(false)
  })

  /** 客户动态页签 → 三合一快捷框选「电话」→ 写内容。 */
  const typePhoneDraft = async (wrapper: VueWrapper, content: string): Promise<void> => {
    await wrapper.find('[data-testid="tab-followup"]').trigger('click')
    await flushPromises()
    const expandBtn = wrapper.find('[data-testid="timeline-quick-collapsed-activity"]')
    if (expandBtn.exists()) {
      await expandBtn.trigger('click')
      await flushPromises()
    }
    await wrapper.find('[data-testid="timeline-quick-input-method-PHONE_FOLLOW_UP"]').trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="timeline-quick-activity-textarea"]').setValue(content)
  }

  it('does not ask to discard after the inline composer saves the first follow-up of an empty timeline', async () => {
    vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue(makeCustomer())
    vi.spyOn(customerActivityApi, 'createActivity').mockResolvedValue({} as never)
    const wrapper = mountSheet(undefined, { realTimelinePanel: true })
    await flushPromises()
    await typePhoneDraft(wrapper, '电话沟通了两句')
    expect(wrapper.find('[data-testid="timeline-empty"]').exists()).toBe(true)

    await wrapper.find('form[data-testid="timeline-quick-activity-form"]').trigger('submit')
    // vee-validate debounces its schema validation, so wait for the request itself.
    await vi.waitFor(() => expect(customerActivityApi.createActivity).toHaveBeenCalledTimes(1))
    await flushPromises()

    // The reload swaps the empty timeline for a skeleton and unmounts the composer with it.
    await wrapper.find('[data-testid="tab-journeys"]').trigger('click')
    await flushPromises()

    expect(confirmDiscardChanges).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="customer-timeline-panel"]').exists()).toBe(false)
  })

  it('keeps asking while an inline draft is open and stops asking once the draft is dropped', async () => {
    vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue(makeCustomer())
    const wrapper = mountSheet(undefined, { realTimelinePanel: true })
    await flushPromises()
    await typePhoneDraft(wrapper, '还没写完')

    // 继续编辑 keeps the draft and the tab.
    confirmDiscardChanges.mockResolvedValueOnce(false)
    await wrapper.find('[data-testid="tab-journeys"]').trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).toHaveBeenCalledWith('leave')
    expect(wrapper.find('form[data-testid="timeline-quick-activity-form"]').exists()).toBe(true)
    expect((wrapper.find('[data-testid="timeline-quick-activity-textarea"]').element as HTMLTextAreaElement).value).toBe('还没写完')

    // 放弃更改 leaves, and the dropped draft must not ask again.
    confirmDiscardChanges.mockResolvedValueOnce(true)
    await wrapper.find('[data-testid="tab-journeys"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="customer-timeline-panel"]').exists()).toBe(false)

    confirmDiscardChanges.mockClear()
    await wrapper.find('[data-testid="tab-followup"]').trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="tab-journeys"]').trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).not.toHaveBeenCalled()
  })
})
