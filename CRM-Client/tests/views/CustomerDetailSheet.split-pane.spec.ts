/**
 * 客户抽屉并排（v2，≥1280px）：客户页留在左栏，右栏换内容；路径、‹ / Esc 逐级退。
 * 手机端整块替换的下钻栈见 CustomerDetailSheet.opportunity-drilldown.spec.ts。
 */
import { flushPromises, shallowMount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, ref, type Component, type VNode } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'
import CustomerInfoEntryList from '@/components/panels/CustomerInfoEntryList.vue'
import DealJourneysPanel from '@/components/panels/DealJourneysPanel.vue'
import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'
import DetailSplitSheet from '@/components/ui/detail-sheet/DetailSplitSheet.vue'
import { DetailFieldTable, DetailRecordMeta } from '@/components/ui/detail-sheet'
import CustomerMembersPanel from '@/components/panels/CustomerMembersPanel.vue'
import customerApi, { type CustomerDetailResponse } from '@/api/customer'
import customerTimelineApi from '@/api/customerTimeline'
import { dealJourneyApi, type DealJourney } from '@/api/dealJourney'
import invoiceApi from '@/api/invoice'
import deploymentApi from '@/api/deployment'
import { useUserStore } from '@/stores/user'
import { usePermissionStore } from '@/stores/permissions'
import type * as VueUse from '@vueuse/core'

// vi.mock 工厂被提升到 import 之上，拿不到顶层 import 的绑定，只能在工厂里动态 import。
const viewport = vi.hoisted(() => ({ wide: null as unknown }))

vi.mock('@vueuse/core', async () => {
  const actual = await vi.importActual<typeof VueUse>('@vueuse/core')
  const { ref } = await import('vue')
  return {
    ...actual,
    useMediaQuery: (query: string) => {
      if (query !== '(min-width: 1280px)') return ref(false)
      // 所有挂载共用同一个「宽视口」开关，用例可以在挂载前后拨动它
      if (viewport.wide === null) viewport.wide = ref(true)
      return viewport.wide
    },
  }
})
vi.mock('@/composables/useMobileViewport', async () => {
  const { ref } = await import('vue')
  return { useMobileViewport: () => ref(false) }
})

const passthroughStub = (name: string): Component =>
  defineComponent({
    name,
    inheritAttrs: true,
    setup(_, { slots, attrs }) {
      return (): VNode => h('div', attrs, slots.default?.())
    },
  })

/** 并排容器：目录和焦点都渲染出来，但保留组件实例好读 props、发事件 */
const splitSheetStub = defineComponent({
  name: 'DetailSplitSheet',
  props: {
    mode: { type: String, default: 'single' },
    path: { type: Array, default: () => [] },
    drilled: { type: Boolean, default: true },
  },
  emits: ['back', 'navigate', 'close'],
  setup(_, { slots }) {
    return (): VNode => h('div', { 'data-testid': 'split-stub', 'data-mode': 'split' }, [
      ...(slots.directory?.() ?? []),
      ...(slots.focus?.() ?? []),
      ...(slots['focus-extra']?.() ?? []),
    ])
  },
})

/** 右栏旅程宿主：节点可变（旅程 › 合同），记录 back / navigate 调用 */
const hostCalls = { back: vi.fn(), navigate: vi.fn() }
const hostNodes = ref<{ label: string }[]>([])
const journeyHostStub = defineComponent({
  name: 'DealJourneyDetailHost',
  props: {
    journeyId: { type: String, default: '' },
    hideHeader: Boolean,
    maxDepth: { type: Number, default: 5 },
  },
  emits: ['close', 'refresh', 'view-customer'],
  setup(_, { expose }) {
    expose({ nodes: hostNodes, back: hostCalls.back, navigate: hostCalls.navigate })
    return () => h('div', { 'data-testid': 'journey-host-stub' })
  },
})

/** 客户动态面板：宿主在右栏读，面板只发 open-reading、暴露当前读的那一条 */
const timelineStub = defineComponent({
  name: 'CustomerTimelinePanel',
  props: { reader: { type: String, default: 'dialog' } },
  emits: ['open-reading'],
  setup(props, { expose, emit }) {
    const readingItem = ref<{ id: string; activity: { id: number } } | null>(null)
    expose({
      readingItem,
      openReading: (itemId: string) => {
        readingItem.value = { id: itemId, activity: { id: 2 } }
        emit('open-reading', itemId)
      },
      readingIndex: 0,
      readingTotal: 0,
      readingCanDelete: false,
      readingCanProcess: false,
      readingHasNext: false,
      closeReading: () => { readingItem.value = null },
      showPrevReading: () => undefined,
      showNextReading: async () => undefined,
      processReading: () => undefined,
      deleteReading: () => undefined,
    })
    return () => h('div', { 'data-testid': 'timeline-stub', 'data-reader': props.reader })
  },
})

const customer = {
  id: 'cust-1',
  public_id: 'cust-1',
  account_name: '云启信息技术有限公司',
  owner_id: '1',
  contacts: [{ id: 9, name: '周远', position: '采购总监', is_primary: true }],
} as unknown as CustomerDetailResponse

const journey: DealJourney = {
  id: 'djy_own',
  public_id: 'djy_own',
  name: '云启信息-25人-订阅1年',
  status: 'ACTIVE',
  current_board_stage: 'active_progress',
  current_board_stage_label: '持续推进',
  cumulative_progress_percent: 10,
  amount: 320000,
  purchase_type: 'NEW',
  started_at: null,
  closed_at: null,
  last_event_at: null,
  primary_opportunity: null,
}

interface SplitProps {
  mode: string
  path: { label: string; clickable?: boolean }[]
  drilled: boolean
}

const split = (wrapper: VueWrapper): SplitProps =>
  wrapper.findComponent(DetailSplitSheet).props() as unknown as SplitProps

describe('CustomerDetailSheet split pane (desktop ≥1280)', () => {
  beforeEach(() => {
    vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue(customer)
    vi.spyOn(customerApi, 'getCustomerMembers').mockResolvedValue([])
    vi.spyOn(customerApi, 'getCustomerRelations').mockResolvedValue([])
    vi.spyOn(customerApi, 'getCustomerTradeParties').mockResolvedValue([])
    vi.spyOn(dealJourneyApi, 'listByCustomer').mockResolvedValue([journey])
    vi.spyOn(dealJourneyApi, 'listTradePartyByCustomer').mockResolvedValue([])
    vi.spyOn(invoiceApi, 'getInvoiceTitles').mockResolvedValue({ invoice_titles: [] })
    vi.spyOn(deploymentApi, 'list').mockResolvedValue([])
    vi.spyOn(customerTimelineApi, 'getCustomerTimeline').mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 50,
      total_pages: 0,
      counts: { all: 0, activity: 0, journey: 0 },
      journey_options: [],
      unfiltered_total: 0,
      status_band: null,
    })
  })

  const mounted: VueWrapper[] = []

  // 右栏退场走 <Transition>，收尾要等它的定时器跑完再卸载
  const settle = async (): Promise<void> => {
    await flushPromises()
    await new Promise((resolve) => setTimeout(resolve, 10))
  }

  afterEach(async () => {
    await settle()
    mounted.splice(0).forEach((wrapper) => wrapper.unmount())
    vi.restoreAllMocks()
    hostCalls.back.mockReset()
    hostCalls.navigate.mockReset()
    hostNodes.value = []
    viewport.wide.value = true
  })

  const mountSheet = (): VueWrapper => {
    const pinia = createPinia()
    setActivePinia(pinia)
    useUserStore().userInfo = { id: 1, name: '测试用户' } as never
    const wrapper = shallowMount(CustomerDetailSheet, {
      props: { customerId: 'cust-1', visible: true },
      attachTo: document.body,
      global: {
        stubs: {
          DetailSheetSurface: passthroughStub('DetailSheetSurface'),
          DetailSplitSheet: splitSheetStub,
          DealJourneyDetailHost: journeyHostStub,
          CustomerTimelinePanel: timelineStub,
          DetailSheetHead: passthroughStub('DetailSheetHead'),
          ScrollArea: passthroughStub('ScrollArea'),
        },
      },
    })
    mounted.push(wrapper)
    return wrapper
  }

  const switchTo = async (wrapper: VueWrapper, tab: string): Promise<void> => {
    wrapper.findComponent({ name: 'ContextTabs' }).vm.$emit('update:activeTab', tab)
    await flushPromises()
  }

  it('starts as a single drawer whose customer-info tab is the entry list', async () => {
    const wrapper = mountSheet()
    await flushPromises()

    expect(split(wrapper).mode).toBe('single')
    expect(wrapper.findComponent(CustomerInfoEntryList).exists()).toBe(true)
    expect(wrapper.find('[data-testid="customer-focus-pane"]').exists()).toBe(false)
    expect(wrapper.findComponent(DealJourneyDetailHost).exists()).toBe(false)
  })

  it('opens a customer-info list in the right pane with the path 客户 › 清单; no header ＋ without permission', async () => {
    const wrapper = mountSheet()
    await flushPromises()

    wrapper.findComponent(CustomerInfoEntryList).vm.$emit('open', 'contacts')
    await flushPromises()

    expect(split(wrapper).mode).toBe('split')
    // 图 73 / v3 图 94：清单右栏抬头 = 标题 · 计数，面板里不再重复分组标题
    expect(split(wrapper).path).toEqual([{ label: '联系人 · 1', clickable: false }])
    expect(wrapper.find('[data-testid="customer-focus-pane"]').exists()).toBe(true)
    expect(wrapper.findComponent(CustomerInfoEntryList).exists()).toBe(true)
    expect(wrapper.findComponent({ name: 'ContextTabs' }).exists()).toBe(true)
    expect(wrapper.find('[data-testid="customer-focus-add"]').exists()).toBe(false)
  })

  it('every customer-info list opens as the same paper table: titled 标题 · N, the panel draws no group title of its own', async () => {
    // 团队成员：有成员才开右栏清单；空的时候整行就是添加（见下一条）
    vi.spyOn(customerApi, 'getCustomerMembers').mockResolvedValue([
      { id: 1, customer_id: 'cust-1', user_id: 'u1', member_role: 'SALES', access_level: 'EDIT', created_time: '2026-10-01T00:00:00', updated_time: '2026-10-01T00:00:00', can_manage: true, user_info: { id: 'u1', name: '周远' } },
    ] as never)
    const wrapper = mountSheet()
    await flushPromises()

    wrapper.findComponent(CustomerInfoEntryList).vm.$emit('open', 'members')
    await flushPromises()
    expect(split(wrapper).path).toEqual([{ label: '团队成员 · 1', clickable: false }])
    // 右栏里那个是纸面清单（表结构）；目录里（手机分支）仍是分组形态
    const focusPane = wrapper.find('[data-testid="customer-focus-pane"]')
    expect(focusPane.findComponent(CustomerMembersPanel).props('paper')).toBe(true)

    // 档案是字段表 + 记录信息行，不是清单：没有计数
    wrapper.findComponent(CustomerInfoEntryList).vm.$emit('open', 'archive')
    await flushPromises()
    expect(split(wrapper).path).toEqual([{ label: '档案', clickable: false }])
    // 档案替换掉清单面板本身：字段表 + 底下一行记录信息
    expect(wrapper.findComponent(DetailFieldTable).exists()).toBe(true)
    expect(wrapper.findComponent(DetailRecordMeta).exists()).toBe(true)
  })

  it('an empty entry row is the add action itself: clicking it opens the create dialog instead of an empty second-level list', async () => {
    // 联系人清空：还没有联系人 → 点行不开右栏，直接弹「添加联系人」框
    vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue({ ...customer, contacts: [] } as unknown as CustomerDetailResponse)
    const wrapper = mountSheet()
    await flushPromises()
    // 有「管理联系人」权限：空行 = 添加，整行可点（没有箭头也没有「＋」也能点）
    const permissionStore = usePermissionStore()
    permissionStore.loadState = 'ready'
    permissionStore.permissions = [{ code: 'customer:contact_manage:own' }] as typeof permissionStore.permissions
    await flushPromises()
    const dialog = wrapper.findComponent({ name: 'ContactFormDialog' })
    expect(dialog.exists()).toBe(true)
    expect(dialog.props('open')).toBe(false)

    wrapper.findComponent(CustomerInfoEntryList).vm.$emit('open', 'contacts')
    await flushPromises()
    expect(split(wrapper).mode).toBe('single')
    expect(wrapper.findComponent({ name: 'ContactFormDialog' }).props('open')).toBe(true)
  })

  it('opens a journey in the right pane and hands the pane back / Esc to the customer page without closing the sheet', async () => {
    const wrapper = mountSheet()
    await flushPromises()
    await switchTo(wrapper, 'journeys')

    wrapper.findComponent(DealJourneysPanel).vm.$emit('view', journey.public_id)
    await flushPromises()

    expect(split(wrapper).mode).toBe('split')
    // 宿主栈只有旅程一格时，路径是 客户 › 旅程
    hostNodes.value = [{ label: '云启信息-25人-订阅1年' }]
    await flushPromises()
    expect(split(wrapper).path).toEqual([
      { label: '云启信息技术有限公司', clickable: true },
      { label: '云启信息-25人-订阅1年', clickable: false },
    ])
    const host = wrapper.findComponent(DealJourneyDetailHost)
    expect(host.exists()).toBe(true)
    expect(host.props('hideHeader')).toBe(true)
    expect(host.props('maxDepth')).toBe(2)
    expect(wrapper.findComponent({ name: 'ContextTabs' }).exists()).toBe(true)
    // 没下钻（右栏就是旅程本身）：行首是「×」关闭右栏，不是「‹」
    expect(split(wrapper).drilled).toBe(false)

    const escape = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true }) as KeyboardEvent
    const preventDefault = vi.spyOn(escape, 'preventDefault')
    wrapper.findComponent({ name: 'DetailSheetSurface' }).vm.$emit('escapeKeyDown', escape)
    await flushPromises()
    expect(preventDefault).toHaveBeenCalledTimes(1)
    expect(split(wrapper).mode).toBe('single')
    expect(wrapper.emitted('update:visible')).toBeUndefined()

    wrapper.findComponent(DealJourneysPanel).vm.$emit('view', journey.public_id)
    await flushPromises()
    expect(split(wrapper).mode).toBe('split')

    wrapper.findComponent(DetailSplitSheet).vm.$emit('back')
    await flushPromises()
    expect(split(wrapper).mode).toBe('single')
  })

  it('Esc with nothing open is left to the sheet itself', async () => {
    const wrapper = mountSheet()
    await flushPromises()

    const escape = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true }) as KeyboardEvent
    const preventDefault = vi.spyOn(escape, 'preventDefault')
    wrapper.findComponent({ name: 'DetailSheetSurface' }).vm.$emit('escapeKeyDown', escape)
    await flushPromises()

    expect(preventDefault).not.toHaveBeenCalled()
  })

  it('walks a three-segment path: 客户 closes the pane, 旅程 goes to the host, ‹ steps the host back first', async () => {
    const wrapper = mountSheet()
    await flushPromises()
    await switchTo(wrapper, 'journeys')
    wrapper.findComponent(DealJourneysPanel).vm.$emit('view', journey.public_id)
    await flushPromises()
    // 右栏从旅程换到合同（宿主栈两格）
    hostNodes.value = [{ label: '云启信息-25人-订阅1年' }, { label: '合同' }]
    await flushPromises()

    expect(split(wrapper).path).toEqual([
      { label: '云启信息技术有限公司', clickable: true },
      { label: '云启信息-25人-订阅1年', clickable: true },
      { label: '合同', clickable: false },
    ])
    // 下钻到合同：行首才是「‹」返回上一级
    expect(split(wrapper).drilled).toBe(true)

    // 点路径里的「旅程」：宿主下标 = 路径下标 - 1，右栏不关
    wrapper.findComponent(DetailSplitSheet).vm.$emit('navigate', 1)
    await flushPromises()
    expect(hostCalls.navigate).toHaveBeenCalledWith(0)
    expect(split(wrapper).mode).toBe('split')

    // ‹ / Esc：宿主栈里还有上级就先退宿主
    wrapper.findComponent(DetailSplitSheet).vm.$emit('back')
    await flushPromises()
    expect(hostCalls.back).toHaveBeenCalledTimes(1)
    expect(split(wrapper).mode).toBe('split')

    // 点路径里的「客户」：关右栏
    wrapper.findComponent(DetailSplitSheet).vm.$emit('navigate', 0)
    await flushPromises()
    expect(split(wrapper).mode).toBe('single')
    expect(hostCalls.back).toHaveBeenCalledTimes(1)
  })

  it('on a narrow desktop the pane replaces in place and ‹ returns to the customer page', async () => {
    viewport.wide.value = false
    const wrapper = mountSheet()
    await flushPromises()

    wrapper.findComponent(CustomerInfoEntryList).vm.$emit('open', 'archive')
    await flushPromises()
    expect(split(wrapper).mode).toBe('replace')
    expect(split(wrapper).path.map((segment) => segment.label)).toEqual(['档案'])

    wrapper.findComponent(DetailSplitSheet).vm.$emit('back')
    await flushPromises()
    expect(split(wrapper).mode).toBe('single')
  })

  it('ignores a click on an entry the user has no permission to open', async () => {
    const wrapper = mountSheet()
    await flushPromises()

    wrapper.findComponent(CustomerInfoEntryList).vm.$emit('open', 'invoice-titles')
    await flushPromises()

    expect(split(wrapper).mode).toBe('single')
  })

  it('reads a timeline item in the right pane and collapses the pane when that item goes away', async () => {
    const wrapper = mountSheet()
    await flushPromises()
    await switchTo(wrapper, 'followup')
    const panel = wrapper.findComponent({ name: 'CustomerTimelinePanel' })
    expect(panel.attributes('data-reader')).toBe('external')
    const exposed = (panel.vm as unknown as { $: { exposed: Record<string, unknown> } }).$.exposed as {
      openReading: (itemId: string) => void
      closeReading: () => void
    }

    exposed.openReading('activity:2')
    await flushPromises()
    expect(split(wrapper).mode).toBe('split')
    // 图 69：阅读抽屉抬头只有「客户动态」，不写公司名称
    expect(split(wrapper).path.map((segment) => segment.label)).toEqual(['客户动态'])

    // 读着的那一条被删掉 / 被筛掉：右栏自己收起
    exposed.closeReading()
    await flushPromises()
    expect(split(wrapper).mode).toBe('single')
  })

  it('closes the right pane when the tab changes', async () => {
    const wrapper = mountSheet()
    await flushPromises()
    wrapper.findComponent(CustomerInfoEntryList).vm.$emit('open', 'archive')
    await flushPromises()
    expect(split(wrapper).mode).toBe('split')

    await switchTo(wrapper, 'followup')

    expect(split(wrapper).mode).toBe('single')
  })
})
