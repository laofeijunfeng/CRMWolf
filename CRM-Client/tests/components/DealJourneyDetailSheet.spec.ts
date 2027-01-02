import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h, type PropType } from 'vue'
import type { DetailContextNode } from '@/types/detailContext'

/**
 * 宿主暴露给外壳的状态：节点栈与并排模式都是 ref，测试直接改它们。
 * vi.hoisted 先于静态 import 执行，工厂里只能动态取 vue 的 ref（与各 spec 的 vi.mock 工厂同一取舍）。
 */
const hostState = await vi.hoisted(async () => {
  const { ref } = await import('vue')
  const journeyNode = { type: 'journey', id: 'djy_test', label: '华东续约旅程', source: 'list' } as DetailContextNode
  return {
    nodes: ref<DetailContextNode[]>([journeyNode]),
    splitMode: ref<'single' | 'split' | 'replace'>('single'),
    back: vi.fn(async () => {}),
    navigate: vi.fn(async () => {}),
    journeyNode,
  }
})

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
      props: { split: { type: Boolean, default: false } },
      emits: ['escape-key-down'],
      setup: (props, { slots, emit }) => () => h('div', {
        'data-testid': 'sheet-content',
        'data-split': String(props.split),
        onEscapeKeyDown: (event: KeyboardEvent) => emit('escape-key-down', event),
      }, slots.default?.()),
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
      layout: { type: String as PropType<'stack' | 'split'>, default: 'stack' },
      maxDepth: { type: Number, default: 5 },
    },
    emits: ['close', 'refresh', 'view-customer'],
    setup(_props, { expose }) {
      expose({
        back: hostState.back,
        navigate: hostState.navigate,
        nodes: hostState.nodes,
        splitMode: hostState.splitMode,
      })
      return () => h('div', { 'data-testid': 'journey-host' })
    },
  }),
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

const stubWideViewport = (): void => {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query === '(min-width: 1280px)',
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }))
}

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

afterEach(() => {
  vi.unstubAllGlobals()
  hostState.nodes.value = [hostState.journeyNode]
  hostState.splitMode.value = 'single'
  hostState.back.mockClear()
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

  it('on desktop the journey is level 1: records open beside it (split host, 3 path segments, no customer prefix)', () => {
    stubWideViewport()
    const wrapper = mountSheet()
    const host = wrapper.getComponent(DealJourneyDetailHost)

    expect(host.props('layout')).toBe('split')
    // 电脑端只用到两段（旅程 › 单据）；多留一段给从手机宽度拉宽、本来就停在更深一层的情况
    expect(host.props('maxDepth')).toBe(3)
    // 旅程就是一级，路径不再带「客户」段（客户经抬头「所属客户 ›」去）
    expect(host.props('contextPrefix')).toEqual([])
    // 旅程本身不开右栏：外壳还是单抽屉
    expect(wrapper.get('[data-testid="sheet-content"]').attributes('data-split')).toBe('false')
  })

  it('widens the shell only while the host is in split mode', async () => {
    stubWideViewport()
    const wrapper = mountSheet()
    hostState.splitMode.value = 'split'
    await flushPromises()

    expect(wrapper.get('[data-testid="sheet-content"]').attributes('data-split')).toBe('true')

    hostState.splitMode.value = 'replace'
    await flushPromises()
    expect(wrapper.get('[data-testid="sheet-content"]').attributes('data-split')).toBe('false')
  })

  it('Esc steps the right pane back one level instead of closing the sheet (desktop)', async () => {
    stubWideViewport()
    const wrapper = mountSheet()
    const content = wrapper.get('[data-testid="sheet-content"]')

    // 右栏开着（栈里不止旅程）：拦住 Esc，交给宿主退一级
    hostState.nodes.value = [...hostState.nodes.value, { type: 'contract', id: '31', label: '旅程合同', source: 'related-object' }]
    await flushPromises()
    const drilled = new KeyboardEvent('escape-key-down', { key: 'Escape', bubbles: true, cancelable: true })
    content.element.dispatchEvent(drilled)
    expect(drilled.defaultPrevented).toBe(true)
    expect(hostState.back).toHaveBeenCalledOnce()

    // 回到旅程本身：Esc 放行，抽屉照常关闭
    hostState.nodes.value = [hostState.journeyNode]
    await flushPromises()
    const atRoot = new KeyboardEvent('escape-key-down', { key: 'Escape', bubbles: true, cancelable: true })
    content.element.dispatchEvent(atRoot)
    expect(atRoot.defaultPrevented).toBe(false)
    expect(hostState.back).toHaveBeenCalledOnce()
  })

  it('keeps the mobile 5-level drill-down stack without a path header prefix', async () => {
    stubMobileViewport()
    const wrapper = mountSheet()
    await flushPromises()

    const host = wrapper.getComponent(DealJourneyDetailHost)
    expect(host.props('layout')).toBe('stack')
    expect(host.props('contextPrefix')).toEqual([])
    expect(host.props('maxDepth')).toBe(5)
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

    host.vm.$emit('close')
    host.vm.$emit('refresh')
    host.vm.$emit('view-customer', 'cus_test')
    await flushPromises()

    expect(wrapper.emitted('update:visible')).toEqual([[false]])
    expect(wrapper.emitted('refresh')).toHaveLength(1)
    expect(wrapper.emitted('view-customer')).toEqual([['cus_test']])
  })
})
