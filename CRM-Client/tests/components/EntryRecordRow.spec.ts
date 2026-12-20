import { describe, expect, it } from 'vitest'
import { h } from 'vue'
import { mount } from '@vue/test-utils'
import { FileText } from 'lucide-vue-next'
import EntryRecordRow from '@/components/ui/detail-sheet/EntryRecordRow.vue'

const mountRow = (props: Record<string, unknown> = {}, slots: Record<string, unknown> = {}) =>
  mount(EntryRecordRow, {
    props: { icon: FileText, label: '年度授权合同', meta: 'HT-2026-0131 · ¥1,120,000.00', status: '生效中', tone: 'success', ...props },
    slots,
  })

describe('EntryRecordRow', () => {
  it('is a flat 40px record line: name, grey meta on the right, status as tinted text (no badge)', () => {
    const wrapper = mountRow()
    const row = wrapper.get('.erecord')

    expect(row.attributes('role')).toBe('button')
    expect(row.attributes('tabindex')).toBe('0')
    expect(row.attributes('aria-label')).toBe('年度授权合同，HT-2026-0131 · ¥1,120,000.00，生效中')
    expect(wrapper.get('.erecord__name').text()).toBe('年度授权合同')
    expect(wrapper.get('.erecord__meta').text()).toBe('HT-2026-0131 · ¥1,120,000.00')
    const status = wrapper.get('.erecord__status')
    expect(status.text()).toBe('生效中')
    expect(status.attributes('data-tone')).toBe('success')
    expect(wrapper.find('.erecord__icon svg').exists()).toBe(true)
    expect(wrapper.find('.erecord__chev').exists()).toBe(true)
  })

  it('opens on click, Enter and Space; a control in #actions keeps its own click', async () => {
    const wrapper = mountRow({}, { actions: () => h('button', { type: 'button', class: 'row-edit' }, '编辑') })
    const row = wrapper.get('.erecord')

    expect(row.classes()).toContain('has-actions')
    await wrapper.get('.row-edit').trigger('click')
    expect(wrapper.emitted('open')).toBeUndefined()

    await row.trigger('click')
    await row.trigger('keydown', { key: 'Enter' })
    await row.trigger('keydown', { key: ' ' })
    expect(wrapper.emitted('open')).toHaveLength(3)
  })

  it('marks the open record with aria-current and omits meta / status when not given', () => {
    const highlighted = mountRow({ highlighted: true })
    expect(highlighted.get('.erecord').attributes('aria-current')).toBe('true')

    const bare = mountRow({ meta: null, status: null, tone: undefined })
    expect(bare.find('.erecord__meta').exists()).toBe(false)
    expect(bare.find('.erecord__status').exists()).toBe(false)
    expect(bare.get('.erecord').attributes('aria-label')).toBe('年度授权合同')
    expect(bare.get('.erecord').attributes('aria-current')).toBeUndefined()
  })
})
