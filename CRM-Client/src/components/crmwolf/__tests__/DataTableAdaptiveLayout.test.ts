import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { h } from 'vue'
import DataTable from '../DataTable.vue'
import { defineListFields } from '../listFieldCatalog'
import { findOverflowTooltipCandidate } from '../dataTableOverflow'

const mountedWrappers: VueWrapper[] = []

function trackMount<T extends VueWrapper>(wrapper: T): T {
  mountedWrappers.push(wrapper)
  return wrapper
}

afterEach(() => {
  while (mountedWrappers.length > 0) {
    mountedWrappers.pop()?.unmount()
  }
  vi.restoreAllMocks()
})

describe('dataTableOverflow.findOverflowTooltipCandidate', () => {
  it('returns candidate only when element genuinely overflows and skips detail trigger / hover cards / copyable / native title', () => {
    const tbody = document.createElement('tbody')
    const tr = document.createElement('tr')
    const td = document.createElement('td')
    td.className = 'data-table-cell'

    const detailBtn = document.createElement('button')
    detailBtn.className = 'data-table-row-detail-trigger'
    detailBtn.textContent = '查看客户详情'
    Object.defineProperty(detailBtn, 'clientWidth', { configurable: true, value: 1 })
    Object.defineProperty(detailBtn, 'clientHeight', { configurable: true, value: 1 })
    Object.defineProperty(detailBtn, 'scrollWidth', { configurable: true, value: 120 })

    const truncatedSpan = document.createElement('span')
    truncatedSpan.className = 'truncate'
    truncatedSpan.style.overflowX = 'hidden'
    truncatedSpan.textContent = '厦门极光跨境物流信息科技有限公司'
    Object.defineProperty(truncatedSpan, 'clientWidth', { configurable: true, value: 180 })
    Object.defineProperty(truncatedSpan, 'clientHeight', { configurable: true, value: 20 })
    Object.defineProperty(truncatedSpan, 'scrollWidth', { configurable: true, value: 280 })

    const shortSpan = document.createElement('span')
    shortSpan.className = 'truncate'
    shortSpan.style.overflowX = 'hidden'
    shortSpan.textContent = '无锡'
    Object.defineProperty(shortSpan, 'clientWidth', { configurable: true, value: 80 })
    Object.defineProperty(shortSpan, 'clientHeight', { configurable: true, value: 20 })
    Object.defineProperty(shortSpan, 'scrollWidth', { configurable: true, value: 32 })

    const hoverCardTrigger = document.createElement('button')
    hoverCardTrigger.className = 'customer-deal-journey-trigger'
    const hoverCardText = document.createElement('span')
    hoverCardText.style.overflowX = 'hidden'
    hoverCardText.textContent = '跟进中 · 新购'
    Object.defineProperty(hoverCardText, 'clientWidth', { configurable: true, value: 40 })
    Object.defineProperty(hoverCardText, 'clientHeight', { configurable: true, value: 20 })
    Object.defineProperty(hoverCardText, 'scrollWidth', { configurable: true, value: 140 })
    hoverCardTrigger.appendChild(hoverCardText)

    const nativeTitleWrapper = document.createElement('span')
    nativeTitleWrapper.setAttribute('title', '张三、李四')
    const nativeTitleText = document.createElement('span')
    nativeTitleText.style.overflowX = 'hidden'
    nativeTitleText.textContent = '张三 +1'
    Object.defineProperty(nativeTitleText, 'clientWidth', { configurable: true, value: 40 })
    Object.defineProperty(nativeTitleText, 'clientHeight', { configurable: true, value: 20 })
    Object.defineProperty(nativeTitleText, 'scrollWidth', { configurable: true, value: 90 })
    nativeTitleWrapper.appendChild(nativeTitleText)

    const rekaTrigger = document.createElement('span')
    rekaTrigger.setAttribute('data-grace-area-trigger', '')
    const rekaTriggerText = document.createElement('span')
    rekaTriggerText.style.overflowX = 'hidden'
    rekaTriggerText.textContent = '自动化运行日志摘要非常长'
    Object.defineProperty(rekaTriggerText, 'clientWidth', { configurable: true, value: 40 })
    Object.defineProperty(rekaTriggerText, 'clientHeight', { configurable: true, value: 20 })
    Object.defineProperty(rekaTriggerText, 'scrollWidth', { configurable: true, value: 180 })
    rekaTrigger.appendChild(rekaTriggerText)

    const titledOnlyTd = document.createElement('td')
    titledOnlyTd.className = 'data-table-cell'
    const outerWrap = document.createElement('div')
    outerWrap.className = 'data-table-stacked-cell'
    const titledChild = document.createElement('span')
    titledChild.setAttribute('title', '完整原生提示')
    titledChild.style.overflowX = 'hidden'
    titledChild.textContent = '被裁切的原生提示文本'
    Object.defineProperty(titledChild, 'clientWidth', { configurable: true, value: 40 })
    Object.defineProperty(titledChild, 'clientHeight', { configurable: true, value: 20 })
    Object.defineProperty(titledChild, 'scrollWidth', { configurable: true, value: 160 })
    outerWrap.appendChild(titledChild)
    titledOnlyTd.appendChild(outerWrap)

    td.append(detailBtn, truncatedSpan, shortSpan, hoverCardTrigger, nativeTitleWrapper, rekaTrigger)
    tr.append(td, titledOnlyTd)
    tbody.appendChild(tr)
    document.body.appendChild(tbody)

    try {
      expect(findOverflowTooltipCandidate(detailBtn, tbody)).toBeNull()
      expect(findOverflowTooltipCandidate(shortSpan, tbody)).toBeNull()
      expect(findOverflowTooltipCandidate(hoverCardText, tbody)).toBeNull()
      expect(findOverflowTooltipCandidate(nativeTitleText, tbody)).toBeNull()
      expect(findOverflowTooltipCandidate(rekaTriggerText, tbody)).toBeNull()
      // Hovering outer wrapper around a native-titled clipped descendant must NOT duplicate tooltip
      expect(findOverflowTooltipCandidate(outerWrap, tbody)).toBeNull()

      const candidate = findOverflowTooltipCandidate(truncatedSpan, tbody)
      expect(candidate).not.toBeNull()
      expect(candidate?.element).toBe(truncatedSpan)
      expect(candidate?.text).toBe('厦门极光跨境物流信息科技有限公司')
    } finally {
      tbody.remove()
    }
  })
})

describe('DataTable adaptive scrollbar, shadows & overflow tooltip', () => {
  const fields = defineListFields([
    { key: 'account_name', label: '客户名称', type: 'text', column: { width: '224px', fixed: 'left' } },
    { key: 'status', label: '状态', type: 'text', column: { width: '160px' } },
    { key: 'amount', label: '金额', type: 'number', column: { width: '140px', align: 'right' }, summary: { kind: 'currency', defaultMetric: 'sum' } },
  ])

  const rows = [
    { id: 1, account_name: '厦门极光跨境物流信息科技有限公司', status: '跟进中', amount: 120000 },
  ]

  it('shows docked horizontal scrollbar when overflowing, syncs keyboard navigation, and toggles resting overflow edge vs active shadows', async () => {
    const wrapper = trackMount(
      mount(DataTable, {
        props: {
          fields,
          data: rows,
          rowKey: 'id',
          total: 1,
          page: 1,
          pageSize: 20,
          getRowActions: () => ({
            primaryActions: [{ label: '编辑', handler: vi.fn() }],
            secondaryActions: [],
          }),
        },
      }),
    )
    await flushPromises()

    // Not overflowing initially -> docked scrollbar hidden
    expect(wrapper.find('[data-testid="data-table-hscroll-bar"]').exists()).toBe(false)

    const contentEl = wrapper.get('.data-table-content').element as HTMLElement
    Object.defineProperty(contentEl, 'clientWidth', { configurable: true, value: 600 })
    Object.defineProperty(contentEl, 'scrollWidth', { configurable: true, value: 1100 })
    contentEl.scrollLeft = 0
    await wrapper.get('.data-table-content').trigger('scroll')
    await flushPromises()

    // Overflowing at scrollLeft=0 -> docked scrollbar visible, left fixed has is-overflow-edge, right actions has has-shadow
    const hscroll = wrapper.get('[data-testid="data-table-hscroll-bar"]')
    expect(hscroll.attributes('role')).toBe('scrollbar')
    expect(hscroll.attributes('aria-valuemax')).toBe('500')

    const leftCell = wrapper.get('tbody tr td.fixed-left')
    const actionsCell = wrapper.get('tbody tr td.data-table-actions-cell')
    expect(leftCell.classes()).toContain('is-overflow-edge')
    expect(leftCell.classes()).not.toContain('has-shadow')
    expect(actionsCell.classes()).toContain('has-shadow')

    // Keyboard End scrolls to maxScrollLeft -> left fixed gains has-shadow, right actions clears has-shadow
    await hscroll.trigger('keydown', { key: 'End' })
    await flushPromises()
    expect(contentEl.scrollLeft).toBe(500)
    expect(leftCell.classes()).toContain('has-shadow')
    expect(leftCell.classes()).not.toContain('is-overflow-edge')
    expect(actionsCell.classes()).not.toContain('has-shadow')

    // Keyboard Home returns to 0
    await hscroll.trigger('keydown', { key: 'Home' })
    await flushPromises()
    expect(contentEl.scrollLeft).toBe(0)
    expect(leftCell.classes()).toContain('is-overflow-edge')
    expect(actionsCell.classes()).toContain('has-shadow')
  })

  it('places docked horizontal scrollbar inside summary dock when summary row is visible, preserving 3-child card order', async () => {
    const wrapper = trackMount(
      mount(DataTable, {
        props: {
          fields,
          data: rows,
          rowKey: 'id',
          total: 1,
          page: 1,
          pageSize: 20,
          summaryEnabled: true,
          summaryData: {
            total: 1,
            hidden_columns: [],
            columns: {
              amount: { kind: 'currency', sum: 120000, avg: 120000, min: 120000, max: 120000, filled_count: 1, empty_count: 0 },
            },
          },
        },
      }),
    )
    await flushPromises()

    const contentEl = wrapper.get('.data-table-content').element as HTMLElement
    Object.defineProperty(contentEl, 'clientWidth', { configurable: true, value: 500 })
    Object.defineProperty(contentEl, 'scrollWidth', { configurable: true, value: 900 })
    await wrapper.get('.data-table-content').trigger('scroll')
    await flushPromises()

    // Docked scrollbar lives inside .data-table-summary-dock so .data-table-card keeps 3-tier order
    expect(wrapper.find('.data-table-summary-dock [data-testid="data-table-hscroll-bar"]').exists()).toBe(true)
    const cardChildren = Array.from(wrapper.get('.data-table-card').element.children)
    const stageIdx = cardChildren.findIndex((el) => el.classList.contains('data-table-scroll-stage'))
    const summaryIdx = cardChildren.findIndex((el) => el.classList.contains('data-table-summary-dock'))
    const footerIdx = cardChildren.findIndex((el) => el.classList.contains('data-table-footer'))
    expect(summaryIdx).toBe(stageIdx + 1)
    expect(footerIdx).toBe(summaryIdx + 1)
  })

  it('does not render docked horizontal scrollbar in embedded mode', async () => {
    const wrapper = trackMount(
      mount(DataTable, {
        props: {
          fields,
          data: rows,
          rowKey: 'id',
          total: 1,
          page: 1,
          pageSize: 20,
          embedded: true,
        },
      }),
    )
    await flushPromises()

    const contentEl = wrapper.get('.data-table-content').element as HTMLElement
    Object.defineProperty(contentEl, 'clientWidth', { configurable: true, value: 300 })
    Object.defineProperty(contentEl, 'scrollWidth', { configurable: true, value: 900 })
    await wrapper.get('.data-table-content').trigger('scroll')
    await flushPromises()

    expect(wrapper.find('[data-testid="data-table-hscroll-bar"]').exists()).toBe(false)
  })

  it('triggers delegated overflow tooltip on keyboard focus of a clipped cell and closes on scroll', async () => {
    const wrapper = trackMount(
      mount(DataTable, {
        attachTo: document.body,
        props: {
          fields,
          data: rows,
          rowKey: 'id',
          total: 1,
          page: 1,
          pageSize: 20,
        },
        slots: {
          'cell-account_name': ({ row }: { row: Record<string, unknown> }) =>
            h('button', { type: 'button', class: 'clipped-name-btn truncate', style: 'overflow-x: hidden;' }, String(row['account_name'])),
        },
      }),
    )
    await flushPromises()

    const btn = wrapper.get('.clipped-name-btn').element as HTMLElement
    Object.defineProperty(btn, 'clientWidth', { configurable: true, value: 140 })
    Object.defineProperty(btn, 'clientHeight', { configurable: true, value: 20 })
    Object.defineProperty(btn, 'scrollWidth', { configurable: true, value: 300 })
    vi.spyOn(btn, 'getBoundingClientRect').mockReturnValue({
      left: 100,
      top: 120,
      width: 140,
      height: 20,
      right: 240,
      bottom: 140,
      x: 100,
      y: 120,
      toJSON: () => ({}),
    })

    await wrapper.get('.clipped-name-btn').trigger('focusin')
    await flushPromises()
    const tooltipEl = document.body.querySelector('[data-testid="data-table-overflow-tooltip"]')
    expect(tooltipEl).not.toBeNull()
    expect(tooltipEl?.querySelector('[role="tooltip"]')?.textContent?.trim() ?? tooltipEl?.textContent?.trim()).toBe(
      '厦门极光跨境物流信息科技有限公司',
    )

    await wrapper.get('.data-table-content').trigger('scroll')
    await flushPromises()
    expect(document.body.querySelector('[data-testid="data-table-overflow-tooltip"]')).toBeNull()

    // Re-open on focusin, then verify pointerdown dismisses immediately
    await wrapper.get('.clipped-name-btn').trigger('focusin')
    await flushPromises()
    expect(document.body.querySelector('[data-testid="data-table-overflow-tooltip"]')).not.toBeNull()
    await wrapper.get('.data-table-body').trigger('pointerdown')
    await flushPromises()
    expect(document.body.querySelector('[data-testid="data-table-overflow-tooltip"]')).toBeNull()
  })

  it('offsets floating batch bar above docked horizontal scrollbar when overflowing without summary row', async () => {
    const wrapper = trackMount(
      mount(DataTable, {
        props: {
          fields,
          data: rows,
          rowKey: 'id',
          total: 1,
          page: 1,
          pageSize: 20,
          selectable: true,
          selectedRowKeys: [1],
        },
        slots: {
          'batch-bar': () => h('div', { 'data-testid': 'mock-batch-bar' }, '已选 1 项'),
        },
      }),
    )
    await flushPromises()

    const contentEl = wrapper.get('.data-table-content').element as HTMLElement
    Object.defineProperty(contentEl, 'clientWidth', { configurable: true, value: 420 })
    Object.defineProperty(contentEl, 'scrollWidth', { configurable: true, value: 900 })
    await wrapper.get('.data-table-content').trigger('scroll')
    await flushPromises()

    const batchBar = wrapper.get('.data-table-batch-bar')
    expect(batchBar.classes()).toContain('data-table-batch-bar--above-floating-footer')
    expect(batchBar.classes()).toContain('is-above-hscroll')
  })
})
