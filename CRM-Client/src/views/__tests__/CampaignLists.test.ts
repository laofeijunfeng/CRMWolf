import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, reactive, ref, type Component, type Ref, type VNode } from 'vue'
import CampaignLists from '@/views/CampaignLists.vue'
import type {
  CampaignEntityType,
  CampaignList,
  CampaignListCollection,
  CampaignListItemsResponse,
} from '@/schemas/campaignList'
import { useHeaderStore } from '@/stores/header'

const routeState = reactive<{ query: Record<string, string> }>({ query: {} })
const routerReplaceMock = vi.hoisted(() => vi.fn())
const listMock = vi.hoisted(() => vi.fn())
const listTemplatesMock = vi.hoisted(() => vi.fn())
const listItemsMock = vi.hoisted(() => vi.fn())

vi.mock('vue-router', () => ({
  useRoute: (): { query: Record<string, string> } => routeState,
  useRouter: (): { replace: typeof routerReplaceMock } => ({ replace: routerReplaceMock }),
  RouterLink: {
    props: { to: { type: [String, Object], required: true } },
    template: '<a><slot /></a>',
  },
}))

vi.mock('@/composables/usePageTitle', () => ({
  usePageTitle: (): void => undefined,
}))

vi.mock('@/composables/useMobileViewport', () => ({
  useMobileViewport: (): Ref<boolean> => ref(false),
}))

vi.mock('@/api/campaignList', () => ({
  campaignListApi: {
    list: listMock,
    listTemplates: listTemplatesMock,
    listItems: listItemsMock,
    patchItemCell: vi.fn(),
    archive: vi.fn(),
    restore: vi.fn(),
    removeItem: vi.fn(),
    exportItems: vi.fn(),
  },
}))

vi.mock('vue-sonner', () => ({
  toast: {
    error: vi.fn(),
    success: vi.fn(),
    info: vi.fn(),
  },
}))

const stubComponent = (name: string): Component =>
  defineComponent({
    name,
    render(): VNode {
      return h('div', { 'data-stub': name })
    },
  })

function buildList(
  id: string,
  name: string,
  entityType: CampaignEntityType,
  status: 'ACTIVE' | 'ARCHIVED' = 'ACTIVE',
): CampaignList {
  const labels: Record<CampaignEntityType, string> = {
    CUSTOMER: '客户',
    LEAD: '线索',
    DEAL_JOURNEY: '业务旅程',
  }
  return {
    id,
    public_id: id,
    name,
    description: null,
    entity_type: entityType,
    entity_type_label: labels[entityType],
    scope: 'TEAM',
    scope_label: '全员可见',
    status,
    template_key: null,
    owner_user_id: 'u_owner',
    owner_name: '林知微',
    visible_item_count: 12,
    columns: [
      {
        id: 'col_1',
        column_key: 'renewal_intent',
        name: '续费意向',
        field_type: 'SINGLE_SELECT',
        sort_order: 0,
        options: [
          { value: 'risk', label: '有风险', tone: 'danger' },
          { value: 'locked', label: '已锁定续费', tone: 'success' },
        ],
      },
      {
        id: 'col_2',
        column_key: 'support_owner',
        name: '协同支持',
        field_type: 'TEAM_MEMBER',
        sort_order: 1,
        options: [],
      },
      {
        id: 'col_3',
        column_key: 'weekly_blocker',
        name: '本周卡点',
        field_type: 'SHORT_TEXT',
        sort_order: 2,
        options: [],
      },
    ],
    can_manage: true,
    can_add_items: status === 'ACTIVE',
    can_edit_cells: status === 'ACTIVE',
    can_export: true,
    archived_at: status === 'ARCHIVED' ? '2026-12-20T00:00:00Z' : null,
    created_time: '2026-12-01T00:00:00Z',
    updated_time: '2026-12-28T00:00:00Z',
  }
}

function buildItemsResponse(list: CampaignList, ownerAvatarUrl: string): CampaignListItemsResponse {
  return {
    campaign_list: list,
    items: [
      {
        id: 'item_1',
        public_id: 'cmi_1',
        entity_type: list.entity_type,
        entity_public_id: 'ent_1',
        entity: {
          public_id: 'ent_1',
          entity_type: list.entity_type,
          name: '星海数科有限公司',
          subtitle: '新能源 · 华东大区',
          status: 1,
          status_label: '跟进中',
          status_tone: 'info',
          owner_id: 'u_1',
          owner_name: '陈思远',
          owner_avatar_url: ownerAvatarUrl,
          contact_name: '李明',
          contact_phone: '13800138000',
          source: '官网',
          is_converted: false,
          license_is_permanent: false,
          license_expiry_label: '剩 6 天',
          license_expiry_tone: 'danger',
          open_opportunity_amount: 380000,
          open_opportunity_amount_masked: false,
          customer_public_id: 'cus_1',
          customer_name: '星海数科有限公司',
          board_stage: 'payment_processing',
          board_stage_label: '回款中',
          cumulative_progress_percent: 76,
          opportunity_amount: 380000,
          contract_count: 1,
          contract_amount: 360000,
          contract_amount_masked: false,
          payment_plan_count: 1,
          payment_remaining_amount: 120000,
          payment_remaining_masked: false,
          is_active_journey: true,
        },
        custom_values: {
          renewal_intent: 'risk',
          support_owner: 'u_2',
          weekly_blocker: '法务确认补充条款',
        },
        custom_displays: {
          renewal_intent: { label: '有风险', tone: 'danger', is_legacy_option: false },
          support_owner: {
            label: '周明哲',
            tone: 'neutral',
            is_legacy_option: false,
            member: {
              id: 'u_2',
              name: '周明哲',
              avatar_url: 'https://cdn.example.com/zhou.png',
              is_active: true,
            },
          },
          weekly_blocker: { label: '法务确认补充条款', tone: 'neutral', is_legacy_option: false },
        },
        added_by: 'u_owner',
        added_by_name: '林知微',
        created_time: '2026-12-10T00:00:00Z',
        updated_time: '2026-12-28T00:00:00Z',
      },
    ],
    total: 24,
    page: 1,
    page_size: 20,
    focus_found: false,
    summary: {
      total_visible_count: 24,
      total_raw_count: 24,
      unit_label: list.entity_type === 'CUSTOMER' ? '家' : list.entity_type === 'LEAD' ? '条' : '个',
      expiring_30d_count: 9,
      open_opportunity_amount_total: 4820000,
      open_opportunity_amount_masked: false,
      converted_count: 4,
      active_lead_count: 20,
      active_journey_count: 15,
      owner_count: 4,
      average_progress_percent: 68,
      total_opportunity_amount: 4820000,
      total_contract_amount: 3200000,
      contract_amount_masked: false,
      total_payment_remaining_amount: 950000,
      payment_remaining_masked: false,
      columns: [
        {
          column_key: 'renewal_intent',
          name: '续费意向',
          field_type: 'SINGLE_SELECT',
          filled_count: 24,
          empty_count: 0,
          highlight_label: '有风险 4 家',
          highlight_tone: 'danger',
          counts_by_value: [],
        },
      ],
      status_chips: [
        { value: 'risk', label: '有风险', tone: 'danger', count: 4 },
        { value: 'locked', label: '已锁定续费', tone: 'success', count: 6 },
      ],
    },
    team_members: [
      { id: 'u_2', name: '周明哲', avatar_url: 'https://cdn.example.com/zhou.png', is_active: true },
    ],
    export_fields: [],
  }
}

describe('CampaignLists unified workbench (CRM-328)', () => {
  let wrappers: VueWrapper[] = []

  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    routeState.query = {}
    listTemplatesMock.mockResolvedValue([])
  })

  afterEach(() => {
    wrappers.forEach((w) => w.unmount())
    wrappers = []
  })

  function mountPage(): VueWrapper {
    const wrapper = mount(CampaignLists, {
      global: {
        stubs: {
          Tooltip: { template: '<div><slot /></div>' },
          TooltipTrigger: { template: '<div><slot /></div>' },
          TooltipContent: { template: '<div><slot /></div>' },
          TooltipProvider: { template: '<div><slot /></div>' },
          CampaignListFormDialog: stubComponent('CampaignListFormDialog'),
          CampaignAddItemsDialog: stubComponent('CampaignAddItemsDialog'),
          CollaborationTodoCreateDialog: stubComponent('CollaborationTodoCreateDialog'),
          LeadDetailSheet: stubComponent('LeadDetailSheet'),
          CustomerDetailSheet: stubComponent('CustomerDetailSheet'),
          DealJourneyDetailSheet: defineComponent({
            name: 'DealJourneyDetailSheet',
            props: {
              visible: { type: Boolean, default: false },
              customerId: { type: String, default: null },
              journeyId: { type: String, default: null },
            },
            setup(props) {
              return (): VNode => h('div', {
                'data-stub': 'DealJourneyDetailSheet',
                'data-visible': String(props.visible),
                'data-customer-id': props.customerId ?? '',
                'data-journey-id': props.journeyId ?? '',
              })
            },
          }),
        },
      },
    })
    wrappers.push(wrapper)
    return wrapper
  }

  it.each<CampaignEntityType>(['CUSTOMER', 'LEAD', 'DEAL_JOURNEY'])(
    'reuses TopBarTabs + DataTable, renders real owner avatarUrl, and removes promo banners in %s mode',
    async (entityType) => {
      const activeList = buildList(`cml_${entityType}`, `Q4 ${entityType} 专题`, entityType, 'ACTIVE')
      const archivedList = buildList('cml_arch', 'Q3 历史归档', 'CUSTOMER', 'ARCHIVED')
      const collection: CampaignListCollection = {
        items: [activeList, archivedList],
        active_count: 1,
        archived_count: 1,
        can_manage_team_lists: true,
        allowed_entity_types: ['LEAD', 'CUSTOMER', 'DEAL_JOURNEY'],
      }
      const expectedAvatar = `https://cdn.example.com/owner-${entityType.toLowerCase()}.png`
      listMock.mockResolvedValue(collection)
      listItemsMock.mockResolvedValue(buildItemsResponse(activeList, expectedAvatar))

      const wrapper = mountPage()
      await flushPromises()

      // 1. Registered in headerStore for TopBarTabs unification
      const headerStore = useHeaderStore()
      expect(headerStore.tabs?.map((t) => t.key)).toEqual([activeList.public_id, '__ARCHIVED__'])
      expect(wrapper.find('[data-testid="campaign-archived-tab"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="campaign-create-btn"]').exists()).toBe(true)

      // 2. Real owner avatarUrl passed to PersonAvatar (fixes N-01 across all 3 entity modes)
      const avatars = wrapper.findAllComponents({ name: 'PersonAvatar' })
      expect(avatars.some((a) => a.props('avatarUrl') === expectedAvatar)).toBe(true)
      expect(avatars.some((a) => a.props('avatarUrl') === 'https://cdn.example.com/zhou.png')).toBe(true)

      // 3. Standard DataTable pagination (no duplicate total-text when summary dock visible) + docked summary bar
      expect(wrapper.find('.data-table-footer').text()).not.toContain('共 24 条')
      expect(wrapper.find('.page-size-field').exists()).toBe(true)
      expect(wrapper.find('[data-testid="campaign-summary-bar"]').text()).toContain('全部 24')

      // 4. Custom columns visually separated from system columns
      const headers = wrapper.findAll('thead th')
      const firstCustomHeader = headers.find((th) => th.text().includes('续费意向'))
      expect(firstCustomHeader?.classes()).toContain('!text-brand')
      expect(firstCustomHeader?.classes()).toContain('![border-left-style:dashed]')

      // 5. All 3 promo banners & internal jargon removed
      const text = wrapper.text()
      expect(text).not.toContain('专题作战清单')
      expect(text).not.toContain('主档案零污染')
      expect(text).not.toContain('点格子行内即改')
      expect(text).not.toContain('同步详情反显')
      expect(text).not.toContain('系统实时数据')
    },
  )

  it('lists the other columns in the funnel and keeps the status chips working after it was opened (CRM-338)', async () => {
    const list = buildList('cml_customer', 'Q4 续费专题', 'CUSTOMER')
    listMock.mockResolvedValue({
      items: [list],
      active_count: 1,
      archived_count: 0,
      can_manage_team_lists: true,
      allowed_entity_types: ['CUSTOMER'],
    } satisfies CampaignListCollection)
    listItemsMock.mockResolvedValue(buildItemsResponse(list, 'https://cdn.example.com/owner.png'))
    const wrapper = mountPage()
    await flushPromises()

    await wrapper.get('[data-testid="campaign-filter-btn"]').trigger('click')
    await flushPromises()
    const fields = wrapper.findAllComponents({ name: 'SelectField' })
      .filter((field) => String(field.props('id')).startsWith('campaign-filter-col-'))
    expect(fields.map((field) => String(field.props('label')))).toEqual(['协同支持', '本周卡点'])
    expect(fields.every((field) => field.text().includes('全部'))).toBe(true)

    await wrapper.get('[data-testid="campaign-status-chip-risk"]').trigger('click')
    await flushPromises()
    expect(listItemsMock.mock.lastCall?.[1]).toMatchObject({ column_filters: { renewal_intent: 'risk' } })
  })

  it('triggers page-size reload and renders archived list as readonly', async () => {
    const activeList = buildList('cml_active', 'Q4 续费攻坚', 'CUSTOMER', 'ACTIVE')
    const archivedList = buildList('cml_arch', 'Q3 历史归档', 'CUSTOMER', 'ARCHIVED')
    listMock.mockResolvedValue({
      items: [activeList, archivedList],
      active_count: 1,
      archived_count: 1,
      can_manage_team_lists: true,
      allowed_entity_types: ['CUSTOMER'],
    })
    listItemsMock
      .mockResolvedValueOnce(buildItemsResponse(activeList, 'https://cdn.example.com/a.png'))
      .mockResolvedValueOnce(buildItemsResponse(archivedList, 'https://cdn.example.com/a.png'))

    const wrapper = mountPage()
    await flushPromises()
    // Switch to archived section via TopBarTabs / headerStore tab change
    const headerStore = useHeaderStore()
    headerStore.setActiveTab('__ARCHIVED__')
    await flushPromises()

    expect(wrapper.find('[data-testid="campaign-archived-readonly-badge"]').text()).toContain('已归档 · 只读')
    expect(wrapper.find('[data-testid="campaign-add-items-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="campaign-cell-ent_1-renewal_intent-trigger"]').exists()).toBe(false)
  })

  it('renders DEAL_JOURNEY columns, Q3=A summary, Q2=A financial masking, and opens DealJourneyDetailSheet', async () => {
    const journeyList = buildList('cml_dj', 'Q2 华东大单冲刺', 'DEAL_JOURNEY', 'ACTIVE')
    listMock.mockResolvedValue({
      items: [journeyList],
      active_count: 1,
      archived_count: 0,
      can_manage_team_lists: true,
      allowed_entity_types: ['LEAD', 'CUSTOMER', 'DEAL_JOURNEY'],
    })
    const fullResp = buildItemsResponse(journeyList, 'https://cdn.example.com/owner.png')
    listItemsMock.mockResolvedValueOnce(fullResp)

    const wrapper = mountPage()
    await flushPromises()

    const headerText = wrapper.findAll('thead th').map((th) => th.text()).join('|')
    expect(headerText).toContain('旅程与客户')
    expect(headerText).toContain('阶段与进度')
    expect(headerText).toContain('商机金额')
    expect(headerText).toContain('合同 / 待回款')
    expect(wrapper.find('[data-testid="campaign-summary-active-journeys"]').text()).toContain('进行中 15 个')
    expect(wrapper.find('[data-testid="campaign-summary-owner-count"]').text()).toContain('覆盖负责人 4 人')
    expect(wrapper.find('[data-testid="campaign-summary-avg-progress"]').text()).toContain('平均进度 68%')
    expect(wrapper.find('[data-testid="campaign-summary-contract-total"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="campaign-summary-payment-remaining-total"]').exists()).toBe(true)

    // Clicking journey row opens DealJourneyDetailSheet with customerId + journeyId
    await wrapper.get('[data-testid="campaign-open-entity-ent_1"]').trigger('click')
    const sheet = wrapper.get('[data-stub="DealJourneyDetailSheet"]')
    expect(sheet.attributes('data-visible')).toBe('true')
    expect(sheet.attributes('data-customer-id')).toBe('cus_1')
    expect(sheet.attributes('data-journey-id')).toBe('ent_1')
    wrapper.unmount()
    const maskedResp = buildItemsResponse(journeyList, 'https://cdn.example.com/owner.png')

    const maskedItem = maskedResp.items[0]
    if (maskedItem === undefined) throw new Error('expected masked item fixture')
    maskedItem.entity.contract_amount = null
    maskedItem.entity.contract_amount_masked = true
    maskedItem.entity.payment_remaining_amount = null
    maskedItem.entity.payment_remaining_masked = true
    maskedResp.summary.total_contract_amount = null
    maskedResp.summary.contract_amount_masked = true
    maskedResp.summary.total_payment_remaining_amount = null
    maskedResp.summary.payment_remaining_masked = true
    listItemsMock.mockResolvedValueOnce(maskedResp)

    const maskedWrapper = mountPage()
    await flushPromises()
    expect(maskedWrapper.find('[data-testid="campaign-masked-journey-finance"]').text()).toBe('—')
    expect(maskedWrapper.find('[data-testid="campaign-summary-contract-total"]').exists()).toBe(false)
    expect(maskedWrapper.find('[data-testid="campaign-summary-payment-remaining-total"]').exists()).toBe(false)
  })
})
