import { describe, expect, it } from 'vitest'
import { h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { Briefcase } from 'lucide-vue-next'
import EntryRow from '@/components/ui/detail-sheet/EntryRow.vue'

const TooltipStub = {
  template: '<div><slot /><slot name="content" /></div>',
}

const mountRow = (props: Record<string, unknown> = {}, slots: Record<string, unknown> = {}) =>
  mount(EntryRow, {
    props: { label: '商机', summary: '星衡采购 · 方案报价', ...props },
    slots,
    global: {
      stubs: {
        Tooltip: TooltipStub,
        TooltipTrigger: { template: '<div><slot /></div>' },
        TooltipContent: { template: '<span class="tip"><slot /></span>' },
      },
    },
  })

describe('EntryRow', () => {
  it('renders icon, label and a one-line summary', () => {
    const wrapper = mountRow({ icon: Briefcase })

    expect(wrapper.get('.entry__label').text()).toBe('商机')
    expect(wrapper.get('.entry__summary').text()).toBe('星衡采购 · 方案报价')
    expect(wrapper.find('.entry__icon svg').exists()).toBe(true)
    expect(wrapper.get('.entry').attributes('role')).toBeUndefined()
  })

  it('paints the icon tile with the object tone and leaves it grey without one', () => {
    expect(mountRow({ icon: Briefcase, tone: 'success' }).get('.entry__icon').attributes('data-tone')).toBe('success')
    expect(mountRow({ icon: Briefcase, tone: 'neutral' }).get('.entry__icon').attributes('data-tone')).toBe('neutral')
    expect(mountRow({ icon: Briefcase }).get('.entry__icon').attributes('data-tone')).toBeUndefined()
  })

  it('interactive rows are buttons for keyboard users and swallow clicks that come from nested controls', async () => {
    const wrapper = mountRow({ interactive: true, addable: true, addLabel: '添加商机' })
    const row = wrapper.get('.entry')

    expect(row.attributes('role')).toBe('button')
    expect(row.attributes('tabindex')).toBe('0')
    expect(row.attributes('aria-label')).toBe('商机，星衡采购 · 方案报价')

    await wrapper.get('.entry__add').trigger('click')
    await row.trigger('click')
    await row.trigger('keydown', { key: 'Enter' })
    await row.trigger('keydown', { key: ' ' })

    expect(wrapper.emitted('add')).toHaveLength(1)
    expect(wrapper.emitted('click')).toHaveLength(3)
  })

  it('an add-only row keeps the ＋ but drops the arrow (the whole row adds, it does not open a list)', () => {
    const empty = mountRow({ interactive: true, addable: true, summary: '还没有', addOnly: true })
    expect(empty.find('.entry__chev').exists()).toBe(false)
    expect(empty.get('.entry__add').exists()).toBe(true)
    expect(empty.get('.entry').attributes('role')).toBe('button')
    // 仍然可点：点了发 click（宿主据此弹添加框）
    expect(mountRow({ interactive: true, addable: true, addOnly: true }).find('.entry__chev').exists()).toBe(false)
    expect(mountRow({ interactive: true }).find('.entry__chev').exists()).toBe(true)
  })

  it('hides the ＋ entirely without permission and shows its tooltip with the add label', () => {
    const forbidden = mountRow({ addable: false })
    expect(forbidden.find('.entry__add').exists()).toBe(false)
    expect(forbidden.find('.entry__chev').exists()).toBe(false)

    const allowed = mountRow({ addable: true, addLabel: '添加商机' })
    expect(allowed.get('.entry__add').attributes('aria-label')).toBe('添加商机')
    expect(allowed.get('.tip').text()).toBe('添加商机')
  })

  it('marks the open row with aria-current', () => {
    expect(mountRow({ interactive: true, highlighted: true }).get('.entry').attributes('aria-current')).toBe('true')
    expect(mountRow({ interactive: true }).get('.entry').attributes('aria-current')).toBeUndefined()
  })

  it('does nothing when a non-interactive row or a control inside #actions is clicked', async () => {
    const wrapper = mountRow({ interactive: false }, {
      actions: () => h('button', { type: 'button', class: 'notice-btn' }, '未标决策人'),
    })

    await wrapper.get('.notice-btn').trigger('click')
    await wrapper.get('.entry').trigger('click')
    await wrapper.get('.entry').trigger('keydown', { key: 'Enter' })

    expect(wrapper.emitted('click')).toBeUndefined()
  })

  it('an expandable row toggles its inline records block instead of emitting click; ＋ still adds', async () => {
    const mounted = mount(EntryRow, {
      props: { label: '合同', summary: '年度授权合同 · ¥112万 · 生效中', countLabel: '2 份', expandable: true, expanded: false, addable: true, addLabel: '添加合同' },
      slots: { records: () => h('button', { type: 'button', class: 'menu-record' }, '补充协议') },
      global: {
        stubs: {
          Tooltip: TooltipStub,
          TooltipTrigger: { template: '<div><slot /></div>' },
          TooltipContent: { template: '<span class="tip"><slot /></span>' },
        },
      },
    })
    const row = mounted.get('.entry')
    expect(row.attributes('role')).toBe('button')
    expect(row.attributes('aria-expanded')).toBe('false')
    // 收起：记录块在 DOM 里（高度 0fr 才有过渡）但 inert，不可聚焦
    expect(row.classes()).not.toContain('is-expanded')
    expect(mounted.get('.entry__expander').classes()).not.toContain('is-open')
    expect(mounted.get('.entry__expander-inner').attributes('inert')).toBe('true')
    expect(row.get('.entry__summary').text()).toBe('年度授权合同 · ¥112万 · 生效中')

    await mounted.get('.entry__add').trigger('click')
    expect(mounted.emitted('add')).toHaveLength(1)
    expect(mounted.emitted('toggle')).toBeUndefined()

    await row.trigger('click')
    await row.trigger('keydown', { key: 'Enter' })
    expect(mounted.emitted('click')).toBeUndefined()
    expect(mounted.emitted('toggle')).toHaveLength(2)

    // 收起时 ↓ 直接展开
    await row.trigger('keydown', { key: 'ArrowDown' })
    expect(mounted.emitted('toggle')).toHaveLength(3)

    await mounted.setProps({ expanded: true })
    expect(row.attributes('aria-expanded')).toBe('true')
    expect(row.classes()).toContain('is-expanded')
    expect(mounted.get('.entry__expander').classes()).toContain('is-open')
    expect(mounted.get('.entry__expander-inner').attributes('inert')).toBe('false')
    // 展开时摘要换成数量
    expect(row.get('.entry__summary').text()).toBe('2 份')
    expect(row.attributes('aria-label')).toBe('合同，2 份')

    mounted.unmount()
  })

  it('does not render the records block when the row is not expandable', () => {
    const wrapper = mountRow({ interactive: true }, {
      records: () => h('button', { type: 'button' }, '补充协议'),
    })
    expect(wrapper.find('.entry__expander').exists()).toBe(false)
    expect(wrapper.find('.entry__records').exists()).toBe(false)
  })

  it('lets hosts hang an inline notice next to the ＋ through the actions slot', () => {
    const wrapper = mountRow({ interactive: true, addable: true }, {
      actions: () => h('span', { 'data-testid': 'notice' }, '未标决策人'),
    })

    expect(wrapper.get('[data-testid="notice"]').text()).toBe('未标决策人')
    expect(wrapper.get('.entry__acts').text()).toContain('未标决策人')
  })
})
