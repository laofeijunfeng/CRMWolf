/**
 * useDetailSplitFocus：一级打开 › 二级并排 › 三级下钻 的右栏状态。
 * 模式切换、路径抬头、‹ × Esc 的退法、关右栏后的焦点还原——与具体右栏内容无关，这里用最小的宿主组件驱动。
 */
import { afterEach, describe, expect, it, vi, type Mock } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, nextTick, ref } from 'vue'
import {
  leafSplitShape,
  stackSplitShape,
  useDetailSplitFocus,
  type SplitFocusHost,
} from '@/composables/useDetailSplitFocus'
import type { DetailContextNode } from '@/types/detailContext'

type Focus = { kind: 'journey' } | { kind: 'leaf'; label: string }

interface Harness {
  nodes: DetailContextNode[]
  openJourney: () => void
  openLeaf: (label: string) => void
  close: () => Promise<void>
  stepBack: () => Promise<void>
  stepTo: (index: number) => Promise<void>
  escape: (event: KeyboardEvent) => void
  focus: Focus | null
  splitMode: string
  splitPath: { label: string; clickable?: boolean }[]
  splitDrilled: boolean
  closeHookCalls: number
}

const journeyNode: DetailContextNode = { type: 'journey', id: 'djy_1', label: '华东续约旅程', source: 'list' }
const recordNode: DetailContextNode = { type: 'contract', id: '31', label: '旅程合同', source: 'related-object' }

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
const wide = (): void => stubViewport((query) => query === '(min-width: 1280px)')
const narrow = (): void => stubViewport(() => false)
const mobile = (): void => stubViewport((query) => query === '(max-width: 767px)')

const back: Mock<() => Promise<void>> = vi.fn(async () => {})
const navigate: Mock<(index: number) => Promise<void>> = vi.fn(async () => {})

/** 最小宿主：右栏是「旅程栈」（节点数由测试改）或叶子；目录里一个按钮是打开它的触发元素 */
const mountHarness = (options: { disabled?: boolean; onClose?: boolean } = {}): VueWrapper<Harness> => {
  const disabled = options.disabled === true
  const closeHook = options.onClose === true
  let closeHookCalls = 0
  const Harness = defineComponent({
    setup(_, { expose }) {
      const nodes = ref<DetailContextNode[]>([journeyNode])
      const host: SplitFocusHost = { nodes: nodes.value, back, navigate }
      const split = useDetailSplitFocus<Focus>({
        disabled: () => disabled,
        onClose: () => { if (closeHook) closeHookCalls += 1 },
        shape: (current) => (current.kind === 'journey'
          ? stackSplitShape('宁德时代', host)
          : leafSplitShape('宁德时代', current.label)),
      })
      expose({
        nodes,
        openJourney: () => split.openFocus({ kind: 'journey' }),
        openLeaf: (label: string) => split.openFocus({ kind: 'leaf', label }),
        close: split.closeFocus,
        stepBack: split.handleBack,
        stepTo: split.handleNavigate,
        escape: (event: KeyboardEvent) => split.handleEscape(event),
        focus: split.focus,
        splitMode: split.splitMode,
        splitPath: split.splitPath,
        splitDrilled: split.splitDrilled,
        get closeHookCalls() { return closeHookCalls },
      })
      return () => h('button', { type: 'button', 'data-testid': 'trigger', onClick: () => split.openFocus({ kind: 'journey' }) }, 'open')
    },
  })
  return mount(Harness, { attachTo: document.body }) as unknown as VueWrapper<Harness>
}

afterEach(() => {
  vi.unstubAllGlobals()
  back.mockClear()
  navigate.mockClear()
  document.body.innerHTML = ''
})

describe('useDetailSplitFocus', () => {
  it('is a single drawer without a focus; opening one splits on wide viewports and replaces on narrow ones', async () => {
    wide()
    const wrapper = mountHarness()
    expect(wrapper.vm.focus).toBeNull()
    expect(wrapper.vm.splitMode).toBe('single')

    await wrapper.get('[data-testid="trigger"]').trigger('click')
    expect(wrapper.vm.splitMode).toBe('split')

    narrow()
    const narrowWrapper = mountHarness()
    narrowWrapper.vm.openJourney()
    await nextTick()
    expect(narrowWrapper.vm.splitMode).toBe('replace')
  })

  it('never splits on mobile or when the host disables it', async () => {
    mobile()
    const mobileWrapper = mountHarness()
    mobileWrapper.vm.openJourney()
    await nextTick()
    expect(mobileWrapper.vm.splitMode).toBe('single')

    wide()
    const readonlyWrapper = mountHarness({ disabled: true })
    readonlyWrapper.vm.openJourney()
    await nextTick()
    expect(readonlyWrapper.vm.splitMode).toBe('single')
  })

  it('a journey stack draws 根 › 旅程 › 记录名 and is drilled only past its root; a leaf draws one segment under the root', async () => {
    wide()
    const wrapper = mountHarness()
    wrapper.vm.openJourney()
    await nextTick()
    expect(wrapper.vm.splitPath).toEqual([{ label: '宁德时代', clickable: true }, { label: '华东续约旅程', clickable: false }])
    expect(wrapper.vm.splitDrilled).toBe(false)

    wrapper.vm.nodes.push(recordNode)
    await nextTick()
    expect(wrapper.vm.splitPath).toEqual([
      { label: '宁德时代', clickable: true },
      { label: '华东续约旅程', clickable: true },
      { label: '旅程合同', clickable: false },
    ])
    expect(wrapper.vm.splitDrilled).toBe(true)

    wrapper.vm.openLeaf('回款记录 #51')
    await nextTick()
    expect(wrapper.vm.splitPath).toEqual([{ label: '宁德时代', clickable: true }, { label: '回款记录 #51', clickable: false }])
    expect(wrapper.vm.splitDrilled).toBe(false)
  })

  it('‹ steps a drilled stack back through the host but closes an undrilled right pane', async () => {
    wide()
    const wrapper = mountHarness()
    wrapper.vm.openJourney()
    await nextTick()

    await wrapper.vm.stepBack()
    expect(back).not.toHaveBeenCalled()
    expect(wrapper.vm.focus).toBeNull()

    wrapper.vm.openJourney()
    wrapper.vm.nodes.push(recordNode)
    await nextTick()
    await wrapper.vm.stepBack()
    expect(back).toHaveBeenCalledOnce()
    expect(wrapper.vm.focus).not.toBeNull()
  })

  it('the first path segment closes the right pane; deeper segments go to the host', async () => {
    wide()
    const wrapper = mountHarness()
    wrapper.vm.openJourney()
    wrapper.vm.nodes.push(recordNode)
    await nextTick()

    await wrapper.vm.stepTo(0)
    expect(wrapper.vm.focus).toBeNull()
    expect(navigate).not.toHaveBeenCalled()

    wrapper.vm.openJourney()
    wrapper.vm.nodes.push(recordNode)
    await nextTick()
    await wrapper.vm.stepTo(1)
    expect(navigate).toHaveBeenCalledWith(0)
    expect(wrapper.vm.focus).not.toBeNull()
  })

  it('Esc is consumed and steps the right pane back while it can split; it is let through otherwise', async () => {
    wide()
    const wrapper = mountHarness()
    wrapper.vm.openJourney()
    await nextTick()
    expect(wrapper.vm.splitMode).toBe('split')

    const pressed = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true })
    wrapper.vm.escape(pressed)
    expect(pressed.defaultPrevented).toBe(true)
    expect(wrapper.vm.focus).toBeNull()

    mobile()
    const mobileWrapper = mountHarness()
    mobileWrapper.vm.openJourney()
    await nextTick()
    // 手机：没有右栏可退，Esc 放行（抽屉照常关闭）
    const mobilePressed = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true })
    mobileWrapper.vm.escape(mobilePressed)
    expect(mobilePressed.defaultPrevented).toBe(false)
    expect(mobileWrapper.vm.focus).not.toBeNull()
  })

  it('restores focus to the element that opened the right pane, and runs the close hook once per close', async () => {
    wide()
    const wrapper = mountHarness({ onClose: true })
    const trigger = wrapper.get('[data-testid="trigger"]').element as HTMLButtonElement
    trigger.focus()
    await wrapper.get('[data-testid="trigger"]').trigger('click')
    await nextTick()

    wrapper.vm.openLeaf('回款记录 #51')
    await nextTick()
    expect(wrapper.vm.focus).toEqual({ kind: 'leaf', label: '回款记录 #51' })

    await wrapper.vm.close()
    await flushPromises()
    expect(wrapper.vm.focus).toBeNull()
    expect(document.activeElement).toBe(trigger)
    expect(wrapper.vm.closeHookCalls).toBe(1)
  })
})
