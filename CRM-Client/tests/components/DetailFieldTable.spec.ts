import { describe, expect, it } from 'vitest'
import { h } from 'vue'
import { mount } from '@vue/test-utils'
import DetailFieldTable from '@/components/ui/detail-sheet/DetailFieldTable.vue'
import DetailRecordMeta from '@/components/ui/detail-sheet/DetailRecordMeta.vue'

const items = [
  { key: 'party', label: '交易主体', value: '青岛民航凯亚系统集成有限公司' },
  { key: 'signed', label: '签订日期', value: '2026-12-03 11:30' },
  { key: 'owner', label: '负责销售' },
  { key: 'note', label: '备注', wide: true },
]

describe('DetailFieldTable', () => {
  it('renders every label with its value in order; empty values show a muted dash', () => {
    const wrapper = mount(DetailFieldTable, { props: { items } })

    expect(wrapper.findAll('.fields__label').map((label) => label.text())).toEqual(['交易主体', '签订日期', '负责销售', '备注'])
    expect(wrapper.findAll('.fields__value').map((value) => value.text())).toEqual(['青岛民航凯亚系统集成有限公司', '2026-12-03 11:30', '-', '-'])
    // 没有值、也没有插槽：是灰的「-」
    expect(wrapper.findAll('.fields__value')[2]!.classes()).toContain('is-empty')
    expect(wrapper.findAll('.fields__value')[3]!.classes()).toContain('is-empty')
    expect(wrapper.findAll('.fields__value')[0]!.classes()).not.toContain('is-empty')
    expect(wrapper.findAll('.fields__row')[3]!.classes()).toContain('fields__row--wide')
  })

  it('a per-key slot replaces the value (avatars, copyable numbers) and does not count as empty', () => {
    const wrapper = mount(DetailFieldTable, {
      props: { items },
      slots: { 'value-owner': () => h('span', { 'data-testid': 'avatar' }, '黄伟强') },
    })

    expect(wrapper.get('[data-testid="avatar"]').text()).toBe('黄伟强')
    expect(wrapper.findAll('.fields__value')[2]!.classes()).not.toContain('is-empty')
    expect(wrapper.findAll('.fields__value')[0]!.text()).toBe('青岛民航凯亚系统集成有限公司')
  })
})

describe('DetailRecordMeta', () => {
  it('is one quiet row: the slotted parts in order, no label of its own', () => {
    const wrapper = mount(DetailRecordMeta, {
      slots: {
        default: () => [
          h('span', { class: 'record-meta__who' }, '黄伟强'),
          h('span', '创建 · 2026-12-03 11:30'),
          h('span', { class: 'record-meta__sep' }, '·'),
          h('span', '最后修改 2026-12-06 16:30'),
        ],
      },
    })

    const row = wrapper.get('[aria-label="记录信息"]')
    expect(row.text()).toBe('黄伟强创建 · 2026-12-03 11:30·最后修改 2026-12-06 16:30')
    expect(row.element.tagName).toBe('DIV')
  })
})
