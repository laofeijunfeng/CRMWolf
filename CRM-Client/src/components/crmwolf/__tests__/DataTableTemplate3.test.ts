import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import DataTable from '../DataTable.vue'
import type { ListFieldDefinition } from '../listFieldCatalog'

const fields: ListFieldDefinition[] = [
  {
    key: 'name',
    label: '名称',
    column: { width: '200px' },
    filter: false,
    filterDisabledReason: '测试用',
    sort: false,
    sortDisabledReason: '测试用',
  },
  {
    key: 'content',
    label: '内容',
    column: { width: '480px', multiline: true },
    filter: false,
    filterDisabledReason: '测试用',
    sort: false,
    sortDisabledReason: '测试用',
  },
]

const rows = [
  { id: 1, name: '记录 A', content: '第一行内容\n第二行内容' },
  { id: 2, name: '记录 B', content: '普通内容' },
]

describe('DataTable Template 3 contracts', () => {
  it('applies compact density class only when density="compact" is passed', () => {
    const standard = mount(DataTable, {
      props: { fields, data: rows, rowKey: 'id', total: 2, page: 1, pageSize: 10 },
    })
    expect(standard.get('.data-table-card').classes()).not.toContain('data-table-card--compact')
    standard.unmount()

    const compact = mount(DataTable, {
      props: { fields, data: rows, rowKey: 'id', total: 2, page: 1, pageSize: 10, density: 'compact' },
    })
    expect(compact.get('.data-table-card').classes()).toContain('data-table-card--compact')
    compact.unmount()
  })

  it('marks rows and cells for multiline columns while leaving single-line columns unmarked', () => {
    const wrapper = mount(DataTable, {
      props: { fields, data: rows, rowKey: 'id', total: 2, page: 1, pageSize: 10 },
    })

    const bodyRows = wrapper.findAll('tbody tr.data-table-row')
    expect(bodyRows).toHaveLength(2)
    expect(bodyRows[0]?.classes()).toContain('has-multiline')

    const cells = bodyRows[0]?.findAll('td.data-table-cell') ?? []
    expect(cells[0]?.classes()).not.toContain('data-table-cell--multiline')
    expect(cells[1]?.classes()).toContain('data-table-cell--multiline')
    wrapper.unmount()
  })

  it('toggles is-selected class on desktop card rows according to selectedRowKeys', async () => {
    const wrapper = mount(DataTable, {
      props: {
        fields,
        data: rows,
        rowKey: 'id',
        total: 2,
        page: 1,
        pageSize: 10,
        selectable: true,
        selectedRowKeys: [1],
      },
    })

    const bodyRows = wrapper.findAll('tbody tr.data-table-row')
    expect(bodyRows[0]?.classes()).toContain('is-selected')
    expect(bodyRows[1]?.classes()).not.toContain('is-selected')

    await wrapper.setProps({ selectedRowKeys: [2] })
    const updatedRows = wrapper.findAll('tbody tr.data-table-row')
    expect(updatedRows[0]?.classes()).not.toContain('is-selected')
    expect(updatedRows[1]?.classes()).toContain('is-selected')
    wrapper.unmount()
  })
})
