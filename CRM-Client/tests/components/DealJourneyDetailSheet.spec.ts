import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h, type PropType } from 'vue'
import type { DetailContextNode } from '@/types/detailContext'

vi.mock('@/components/ui/sheet', () => {
  const passthrough = (name: string) => defineComponent({ name, setup: (_, { slots }) => () => h('div', slots.default?.()) })
  return {
    Sheet: defineComponent({
      name: 'Sheet',
      props: { open: Boolean },
      emits: ['update:open'],
      setup: (_, { slots }) => () => h('section', slots.default?.()),
    }),
    SheetContent: passthrough('SheetContent'),
    SheetHeader: passthrough('SheetHeader'),
    SheetTitle: defineComponent({
      name: 'SheetTitle',
      setup: (_, { slots }) => () => h('h2', slots.default?.()),
    }),
    SheetDescription: passthrough('SheetDescription'),
    SheetFooter: passthrough('SheetFooter'),
  }
})
vi.mock('@/components/ui/detail-sheet', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>()
  return {
    ...actual,
    DetailSheetContent: defineComponent({
      name: 'DetailSheetContent',
      setup: (_, { slots }) => () => h('div', slots.default?.()),
    }),
    MobileDetailBar: defineComponent({
      name: 'MobileDetailBar',
      props: { title: String, backLabel: String },
      emits: ['back'],
      setup: (props, { slots }) => () => h('div', { class: 'detail-sheet-mobile-bar' }, [props.title, slots.right?.()]),
    }),
  }
})
vi.mock('@/components/business-journey/DealJourneyDetailHost.vue', () => ({
  default: defineComponent({
    name: 'DealJourneyDetailHost',
    props: {
      customerId: String,
      customerName: String,
      journeyId: String,
      journeyName: String,
      contextPrefix: { type: Array as PropType<readonly DetailContextNode[]>, default: () => [] },
      maxDepth: { type: Number, default: 5 },
      headerMinNodes: { type: Number, default: 1 },
    },
    emits: ['close', 'refresh', 'view-customer'],
    setup: props => () => h('div', {
      'data-customer-id': props.customerId,
      'data-journey-id': props.journeyId,
      'data-path-depth': String(props.maxDepth),
      'data-header-from': String(props.headerMinNodes),
    }),
  }),
}))
vi.mock('@/components/panels/CustomerDetailSheet.vue', () => ({
  default: defineComponent({ name: 'CustomerDetailSheet', setup: () => () => h('div') }),
}))

import DealJourneyDetailSheet from '@/components/panels/DealJourneyDetailSheet.vue'
import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'

function mountSheet() {
  return mount(DealJourneyDetailSheet, {
    props: {
      customerId: 'cus_test',
      customerName: '测试客户',
      journeyId: 'djy_test',
      journeyName: '华东续约旅程',
      visible: true,
    },
  })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('DealJourneyDetailSheet', () => {
  it('wraps the Host directly and never renders CustomerDetailSheet', () => {
    const wrapper = mountSheet()

    expect(wrapper.findComponent(DealJourneyDetailHost).exists()).toBe(true)
    expect(wrapper.getComponent(DealJourneyDetailHost).props()).toMatchObject({
      customerId: 'cus_test',
      customerName: '测试客户',
      journeyId: 'djy_test',
      journeyName: '华东续约旅程',
    })
    expect(wrapper.findComponent(CustomerDetailSheet).exists()).toBe(false)
  })

  it('on desktop opens a record in place of the drawer under the path 客户 › 旅程 › 记录名 (v3 图 96–97)', () => {
    const wrapper = mountSheet()
    const host = wrapper.getComponent(DealJourneyDetailHost)

    expect(host.props('contextPrefix')).toEqual([
      { type: 'customer', id: 'cus_test', label: '测试客户', source: 'customer-detail' },
    ])
    // 路径最多三级：不再走 5 层面包屑下钻
    expect(host.props('maxDepth')).toBe(2)
    // 旅程本身不带抬头（客户 › 旅程 两段），打开一条记录后才出路径
    expect(host.props('headerMinNodes')).toBe(3)
  })

  it('keeps the mobile 5-level drill-down stack without a path header prefix', async () => {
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
    const wrapper = mountSheet()
    await flushPromises()

    const host = wrapper.getComponent(DealJourneyDetailHost)
    expect(host.props('contextPrefix')).toEqual([])
    expect(host.props('maxDepth')).toBe(5)
    expect(host.props('headerMinNodes')).toBe(1)
  })

  it('unmounts the Sheet boundary and Host when hidden', async () => {
    const wrapper = mountSheet()

    await wrapper.setProps({ visible: false })

    expect(wrapper.findComponent({ name: 'Sheet' }).exists()).toBe(false)
    expect(wrapper.findComponent(DealJourneyDetailHost).exists()).toBe(false)
  })

  it('closes the sheet from the Host and forwards refresh and customer events', async () => {
    const wrapper = mountSheet()
    const host = wrapper.getComponent(DealJourneyDetailHost)

    host.vm.$emit('refresh')
    host.vm.$emit('view-customer', 'cus_other')
    host.vm.$emit('close')
    await wrapper.vm.$nextTick()

    expect(wrapper.emitted('refresh')).toHaveLength(1)
    expect(wrapper.emitted('view-customer')).toEqual([['cus_other']])
    expect(wrapper.emitted('update:visible')).toEqual([[false]])
  })
})
