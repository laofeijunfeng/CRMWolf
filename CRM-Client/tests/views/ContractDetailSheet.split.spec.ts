/**
 * 合同详情抽屉作为并排宿主（v2）：合同是一级，留作左栏目录；抬头「所属旅程」是二级，开在右栏
 * （路径 合同 › 旅程 › …，旅程宿主内部还能下钻一级）。手机沿用跳客户页，审批只读来源 / 内嵌从不并排。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, ref, type VNode } from 'vue'
import type { DealJourneyLink } from '@/types/dealJourneyLink'

const routerPush = vi.hoisted(() => vi.fn())

vi.mock('vue-router', () => ({ useRouter: () => ({ push: routerPush }) }))

import ContractDetailSheet from '@/components/panels/ContractDetailSheet.vue'

const journeyLink: DealJourneyLink = {
  customerId: 'cus_7f3e',
  journeyPublicId: 'djy_9a1c',
  journeyName: '星衡云年度授权',
  customerName: '云启信息技术有限公司',
}

const CONTRACT_ID = 31

/** 右栏里的旅程宿主：记录 back / navigate 调用；节点栈可变（旅程 › 合同） */
const hostCalls = { back: vi.fn(), navigate: vi.fn() }
const hostNodes = ref<{ label: string }[]>([])
const journeyHostStub = defineComponent({
  name: 'DealJourneyDetailHost',
  props: {
    customerId: { type: String, default: '' },
    customerName: { type: String, default: '' },
    journeyId: { type: String, default: '' },
    journeyName: { type: String, default: '' },
    hideHeader: Boolean,
    embedded: Boolean,
    maxDepth: { type: Number, default: 5 },
  },
  emits: ['close', 'refresh'],
  setup(_, { expose }) {
    expose({ nodes: hostNodes, back: hostCalls.back, navigate: hostCalls.navigate })
    return () => h('div', { 'data-testid': 'journey-host-stub' })
  },
})

/** 合同正文：抬头「所属旅程」发完整的链接（两把钥匙 + 两个名字），暴露 title / refresh */
const contentTitle = ref('')
const contentRefresh = vi.fn()
const contractContentStub = defineComponent({
  name: 'ContractDetailContent',
  props: {
    contractId: { type: Number, default: null },
    hideFooter: Boolean,
    readonly: Boolean,
    embedded: Boolean,
  },
  emits: ['back', 'close', 'approve', 'reject', 'view-journey', 'refresh'],
  setup(props, { expose, emit }) {
    expose({ title: contentTitle, refresh: contentRefresh })
    return () => h('div', {
      'data-testid': 'contract-content',
      'data-contract-id': String(props.contractId ?? ''),
      'data-hide-footer': String(props.hideFooter),
    }, [
      h('button', {
        'data-testid': 'contract-journey-link',
        onClick: () => emit('view-journey', journeyLink),
      }, '所属旅程 ›'),
    ])
  },
})

/** 抽屉外壳只留一个可读 split、可发 Esc 的透传壳；并排容器真实渲染（抬头路径是它画的） */
const surfaceStub = defineComponent({
  name: 'DetailSheetSurface',
  props: { open: Boolean, embedded: Boolean, elevated: Boolean, split: Boolean },
  emits: ['update:open', 'escape-key-down'],
  setup(props, { slots }) {
    return (): VNode => h('section', { 'data-testid': 'sheet-root', 'data-split': String(props.split) }, slots.default?.())
  },
})

const stubViewport = (matches: (query: string) => boolean): void => {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: matches(query),
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }))
}
const desktop = (): void => stubViewport((query) => query === '(min-width: 1280px)')
const mobile = (): void => stubViewport((query) => query === '(max-width: 767px)')

/** 右栏抬头里可点的上级段 + 当前段，按出现顺序（目录抬头是关闭行，没有路径） */
const pathText = (wrapper: VueWrapper): string[] => {
  const head = wrapper.get('[data-testid="split-focus"] .split-head')
  return head.findAll('.split-head__seg, .split-head__cur').map((segment) => segment.text())
}
const host = (wrapper: VueWrapper): VueWrapper => wrapper.findComponent({ name: 'DealJourneyDetailHost' })
const hostProps = (wrapper: VueWrapper): Record<string, unknown> => host(wrapper).props() as unknown as Record<string, unknown>

const delay = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms))

const mounted: VueWrapper[] = []

// 右栏退场走 <Transition>，收尾要等它的定时器跑完再卸载
const settle = async (): Promise<void> => {
  await flushPromises()
  await delay(10)
}

describe('ContractDetailSheet as a split host', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    contentTitle.value = ''
    hostNodes.value = []
    desktop()
  })

  afterEach(async () => {
    await settle()
    mounted.splice(0).forEach((wrapper) => wrapper.unmount())
    vi.unstubAllGlobals()
  })

  const mountSheet = (props: Record<string, unknown> = {}): VueWrapper => {
    const wrapper = mount(ContractDetailSheet, {
      props: { visible: true, contractId: CONTRACT_ID, ...props },
      attachTo: document.body,
      global: {
        stubs: {
          DetailSheetSurface: surfaceStub,
          DealJourneyDetailHost: journeyHostStub,
          ContractDetailContent: contractContentStub,
        },
      },
    })
    mounted.push(wrapper)
    return wrapper
  }

  const openJourney = async (wrapper: VueWrapper): Promise<void> => {
    await wrapper.get('[data-testid="contract-journey-link"]').trigger('click')
    await flushPromises()
  }

  it('starts as a single drawer: the contract with its footer, no right pane', () => {
    const wrapper = mountSheet()

    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('false')
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="contract-content"]').attributes('data-hide-footer')).toBe('false')
    expect(host(wrapper).exists()).toBe(false)
  })

  it('所属旅程 opens the journey host in the right pane with hide-header and max-depth 2; the contract stays as the directory without its footer', async () => {
    const wrapper = mountSheet()
    contentTitle.value = '框架服务合同'
    await flushPromises()

    await openJourney(wrapper)

    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('true')
    expect(wrapper.find('[data-testid="detail-split-sheet"]').exists()).toBe(true)
    expect(host(wrapper).exists()).toBe(true)
    expect(hostProps(wrapper)).toMatchObject({
      hideHeader: true,
      embedded: true,
      maxDepth: 2,
      customerId: journeyLink.customerId,
      customerName: journeyLink.customerName,
      journeyId: journeyLink.journeyPublicId,
      journeyName: journeyLink.journeyName,
    })
    // 同一份合同留在左栏（同一个实例），只是不带底栏
    expect(wrapper.get('[data-testid="contract-content"]').attributes('data-contract-id')).toBe(String(CONTRACT_ID))
    expect(wrapper.get('[data-testid="contract-content"]').attributes('data-hide-footer')).toBe('true')
    // 没有路由跳转，抽屉也没关
    expect(routerPush).not.toHaveBeenCalled()
    expect(wrapper.emitted('update:visible')).toBeUndefined()
  })

  it('level 2 draws no path (the contract is the left pane); drilled, the path is 合同名 › 旅程 › … with the root falling back to 「合同」 until loaded', async () => {
    const wrapper = mountSheet()
    await openJourney(wrapper)

    // 二级：一级就在左边，右栏抬头只有 ×
    hostNodes.value = [{ label: journeyLink.journeyName }]
    await flushPromises()
    expect(pathText(wrapper)).toEqual([])
    expect(wrapper.find('.split-head__title').exists()).toBe(false)

    // 三级：二级看不见了，路径第一段先是类型名
    hostNodes.value = [{ label: journeyLink.journeyName }, { label: '旅程合同' }]
    await flushPromises()
    expect(pathText(wrapper)).toEqual(['合同', journeyLink.journeyName, '旅程合同'])

    // 加载后：第一段换成合同自己的名字
    contentTitle.value = '框架服务合同'
    await flushPromises()
    expect(pathText(wrapper)).toEqual(['框架服务合同', journeyLink.journeyName, '旅程合同'])
  })

  it('a refresh inside the right pane reloads the contract and tells the page', async () => {
    const wrapper = mountSheet()
    await openJourney(wrapper)

    host(wrapper).vm.$emit('refresh')
    await flushPromises()

    expect(contentRefresh).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('refresh')).toHaveLength(1)
  })

  it('× closes the right pane and returns focus to the 所属旅程 link; the host close does the same', async () => {
    const wrapper = mountSheet()
    const link = wrapper.get('[data-testid="contract-journey-link"]')
    ;(link.element as HTMLButtonElement).focus()
    await openJourney(wrapper)
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(true)

    await wrapper.get('[data-testid="split-pane-back"]').trigger('click')
    await settle()

    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(document.activeElement).toBe(link.element)
    expect(wrapper.get('[data-testid="contract-content"]').attributes('data-hide-footer')).toBe('false')
    expect(wrapper.emitted('update:visible')).toBeUndefined()

    await openJourney(wrapper)
    host(wrapper).vm.$emit('close')
    await settle()
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
  })

  it('a drilled journey walks the path: 旅程 goes back into the host, 合同名 closes the pane', async () => {
    const wrapper = mountSheet()
    contentTitle.value = '框架服务合同'
    await openJourney(wrapper)
    hostNodes.value = [{ label: journeyLink.journeyName }, { label: '旅程合同' }]
    await flushPromises()

    expect(pathText(wrapper)).toEqual(['框架服务合同', journeyLink.journeyName, '旅程合同'])
    // 下钻了：行首是 ‹ 返回上一级
    expect(wrapper.get('[data-testid="split-pane-back"]').attributes('aria-label')).toBe('返回上一级')

    await wrapper.get('[aria-label="返回星衡云年度授权"]').trigger('click')
    await flushPromises()
    expect(hostCalls.navigate).toHaveBeenCalledWith(0)
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(true)

    await wrapper.get('[aria-label="返回框架服务合同"]').trigger('click')
    await settle()
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
  })

  it('Esc with the pane open is intercepted and goes back one level instead of closing the drawer', async () => {
    const wrapper = mountSheet()
    await openJourney(wrapper)
    hostNodes.value = [{ label: journeyLink.journeyName }, { label: '旅程合同' }]
    await flushPromises()

    const drilled = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true })
    const preventDrilled = vi.spyOn(drilled, 'preventDefault')
    wrapper.findComponent({ name: 'DetailSheetSurface' }).vm.$emit('escape-key-down', drilled)
    await flushPromises()
    // 宿主栈里还有上级：先退宿主，右栏不关
    expect(preventDrilled).toHaveBeenCalledTimes(1)
    expect(hostCalls.back).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(true)

    // 真宿主的 back() 会弹出一级；桩只记录调用，这里替它把栈退到旅程本身
    hostNodes.value = [{ label: journeyLink.journeyName }]
    await flushPromises()

    const root = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true })
    const preventRoot = vi.spyOn(root, 'preventDefault')
    wrapper.findComponent({ name: 'DetailSheetSurface' }).vm.$emit('escape-key-down', root)
    await settle()
    // 已经退到旅程本身：Esc 关右栏，抽屉整个留着
    expect(preventRoot).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(wrapper.emitted('update:visible')).toBeUndefined()
  })

  it('Esc with nothing open is left to the drawer itself', async () => {
    const wrapper = mountSheet()

    const escape = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true })
    const preventDefault = vi.spyOn(escape, 'preventDefault')
    wrapper.findComponent({ name: 'DetailSheetSurface' }).vm.$emit('escape-key-down', escape)
    await flushPromises()

    expect(preventDefault).not.toHaveBeenCalled()
  })

  it('the directory × closes the whole drawer', async () => {
    const wrapper = mountSheet()
    await openJourney(wrapper)

    await wrapper.get('[aria-label="关闭合同详情"]').trigger('click')

    expect(wrapper.emitted('update:visible')).toEqual([[false]])
  })

  it('re-opening the drawer after it closed with the pane open starts as a single drawer again', async () => {
    const wrapper = mountSheet()
    await openJourney(wrapper)
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(true)

    await wrapper.setProps({ visible: false })
    await settle()
    await wrapper.setProps({ visible: true })
    await flushPromises()

    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('false')
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(host(wrapper).exists()).toBe(false)
    expect(wrapper.get('[data-testid="contract-content"]').attributes('data-hide-footer')).toBe('false')
  })

  it('switching to another contract while open drops the pane: the new contract is level 1', async () => {
    const wrapper = mountSheet()
    await openJourney(wrapper)

    await wrapper.setProps({ contractId: CONTRACT_ID + 1 })
    await settle()

    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="contract-content"]').attributes('data-contract-id')).toBe(String(CONTRACT_ID + 1))
  })

  it('on mobile 所属旅程 still routes to the customer journeys tab and closes the drawer', async () => {
    mobile()
    const wrapper = mountSheet()

    await openJourney(wrapper)

    expect(routerPush).toHaveBeenCalledWith({
      path: '/customers',
      query: { customerId: journeyLink.customerId, tab: 'journeys', journeyId: journeyLink.journeyPublicId },
    })
    expect(wrapper.emitted('update:visible')).toEqual([[false]])
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
  })

  it.each([
    ['embedded', { embedded: true }],
    ['source-approval', { sourceApproval: { approvalLabel: '合同审批', applicationNumber: 'CON-2026-001' } }],
    ['embedded source-approval', { embedded: true, sourceApproval: { approvalLabel: '合同审批', applicationNumber: 'CON-2026-001' } }],
  ])('never splits in %s mode: the journey link does nothing', async (_label, props) => {
    const wrapper = mountSheet(props)

    await openJourney(wrapper)

    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('false')
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(host(wrapper).exists()).toBe(false)
    expect(routerPush).not.toHaveBeenCalled()
    expect(wrapper.emitted('update:visible')).toBeUndefined()
  })

  it('on a narrow desktop the journey replaces the sheet in place: level 2 is a bare ‹, drilled shows the same path as split', async () => {
    stubViewport((query) => query === '(max-width: 1279px)')
    const wrapper = mountSheet()
    contentTitle.value = '框架服务合同'
    await openJourney(wrapper)
    hostNodes.value = [{ label: journeyLink.journeyName }]
    await flushPromises()

    expect(wrapper.get('[data-testid="detail-split-replace"]').exists()).toBe(true)
    // 二级不画路径：行首「‹」退回合同
    expect(pathText(wrapper)).toEqual([])
    expect(wrapper.get('[data-testid="split-pane-back"]').attributes('aria-label')).toBe('返回上一级')

    hostNodes.value = [{ label: journeyLink.journeyName }, { label: '旅程合同' }]
    await flushPromises()
    expect(pathText(wrapper)).toEqual(['框架服务合同', journeyLink.journeyName, '旅程合同'])
  })
})
