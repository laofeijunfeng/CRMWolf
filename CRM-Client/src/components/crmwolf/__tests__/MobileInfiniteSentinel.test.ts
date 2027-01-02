import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import MobileInfiniteSentinel from '../MobileInfiniteSentinel.vue'

interface ObservedRecord {
  root: Element | Document | null | undefined
  rootMargin: string | undefined
  callback: IntersectionObserverCallback
}

describe('MobileInfiniteSentinel', () => {
  const originalIntersectionObserver = globalThis.IntersectionObserver
  let records: ObservedRecord[] = []

  beforeEach(() => {
    records = []
    class MockIntersectionObserver implements IntersectionObserver {
      readonly root: Element | Document | null
      readonly rootMargin: string
      readonly thresholds: readonly number[] = [0.01]

      constructor(callback: IntersectionObserverCallback, options?: IntersectionObserverInit) {
        this.root = options?.root ?? null
        this.rootMargin = options?.rootMargin ?? '0px'
        records.push({
          root: options?.root,
          rootMargin: options?.rootMargin,
          callback,
        })
      }

      disconnect = vi.fn()
      observe = vi.fn()
      takeRecords = vi.fn(() => [])
      unobserve = vi.fn()
    }

    Object.defineProperty(globalThis, 'IntersectionObserver', {
      writable: true,
      configurable: true,
      value: MockIntersectionObserver,
    })
  })

  afterEach(() => {
    Object.defineProperty(globalThis, 'IntersectionObserver', {
      writable: true,
      configurable: true,
      value: originalIntersectionObserver,
    })
    document.body.innerHTML = ''
  })

  it('resolves the nearest scrollable ancestor as IntersectionObserver root', () => {
    const scrollContainer = document.createElement('div')
    scrollContainer.style.overflowY = 'auto'
    const inner = document.createElement('div')
    scrollContainer.appendChild(inner)
    document.body.appendChild(scrollContainer)

    const wrapper = mount(MobileInfiniteSentinel, {
      attachTo: inner,
      props: {
        loading: false,
        hasMore: true,
        total: 40,
      },
    })

    expect(records).toHaveLength(1)
    expect(records[0]?.root).toBe(scrollContainer)
    expect(records[0]?.rootMargin).toBe('0px 0px 200px 0px')
    wrapper.unmount()
  })

  it('re-checks viewport after loading transitions from true to false and emits load-more when still in range', async () => {
    const wrapper = mount(MobileInfiniteSentinel, {
      attachTo: document.body,
      props: {
        loading: true,
        hasMore: true,
        total: 40,
      },
    })

    vi.spyOn(wrapper.element, 'getBoundingClientRect').mockReturnValue({
      top: 500,
      bottom: 540,
      left: 0,
      right: 375,
      width: 375,
      height: 40,
      x: 0,
      y: 500,
      toJSON: () => ({}),
    })

    await wrapper.setProps({ loading: false })
    await nextTick()

    expect(wrapper.emitted('load-more')).toHaveLength(1)
    wrapper.unmount()
  })

  it('renders a manual fallback button when hasMore and not loading, and emits load-more on click', async () => {
    const wrapper = mount(MobileInfiniteSentinel, {
      props: {
        loading: false,
        hasMore: true,
        total: 40,
      },
    })

    const fallback = wrapper.get('[data-testid="mobile-infinite-load-more"]')
    expect(fallback.text()).toContain('加载更多')

    await fallback.trigger('click')
    expect(wrapper.emitted('load-more')).toHaveLength(1)

    await wrapper.setProps({ hasMore: false })
    expect(wrapper.find('[data-testid="mobile-infinite-load-more"]').exists()).toBe(false)
    expect(wrapper.find('.mobile-infinite-caption--done').exists()).toBe(true)
  })

  it('renders 已加载全部 without duplicating total when hideTotal is true (CRM-338)', () => {
    const wrapper = mount(MobileInfiniteSentinel, {
      props: {
        loading: false,
        hasMore: false,
        total: 40,
        hideTotal: true,
      },
    })
    const done = wrapper.get('.mobile-infinite-caption--done')
    expect(done.text()).toBe('已加载全部')
    expect(done.text()).not.toContain('40')
  })
})
