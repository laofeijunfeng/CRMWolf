import { defineComponent, h, nextTick } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'vue-sonner'
import DataTable from '@/components/crmwolf/DataTable.vue'
import DataTableSummaryRow from '@/components/crmwolf/DataTableSummaryRow.vue'
import InlineEditCell from '@/components/crmwolf/InlineEditCell.vue'
import BatchActionBar from '@/components/crmwolf/BatchActionBar.vue'
import BatchActionResultView from '@/components/dialogs/BatchActionResultView.vue'
import type { DataTableColumn, ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import type { ListSummaryResponse } from '@/api/listSummary'
import type { BatchActionSummaryResponse } from '@/schemas/batchAction'
import type { CustomerIndustryHierarchy } from '@/schemas/customer'
import { parseCommandExecutionResponse } from '@/api/command'

vi.mock('vue-sonner', () => ({
  toast: {
    error: vi.fn(),
    success: vi.fn(),
    info: vi.fn(),
    warning: vi.fn(),
  },
}))

const sampleSummary: ListSummaryResponse = {
  total: 20,
  columns: {
    account_name: {
      kind: 'text',
      sum: null,
      avg: null,
      max: null,
      min: null,
      empty_count: 0,
      filled_count: 20,
    },
    total_contract_amount: {
      kind: 'currency',
      sum: 9820000,
      avg: 491000,
      max: 2200000,
      min: 80000,
      empty_count: 0,
      filled_count: 20,
    },
    secret_margin: {
      kind: 'currency',
      sum: 500000,
      avg: 25000,
      max: 50000,
      min: 5000,
      empty_count: 0,
      filled_count: 20,
    },
  },
  hidden_columns: ['secret_margin'],
}

const summaryCols: DataTableColumn[] = [
  {
    key: 'account_name',
    title: '客户名称',
    summary: { apiKey: 'account_name', kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'total_contract_amount',
    title: '累计签约额',
    align: 'right',
    summary: { apiKey: 'total_contract_amount', kind: 'currency', defaultMetric: 'sum' },
  },
  {
    key: 'secret_margin',
    title: '毛利额',
    align: 'right',
    summary: { apiKey: 'secret_margin', kind: 'currency', defaultMetric: 'sum' },
  },
]

const sampleIndustryHierarchy: CustomerIndustryHierarchy = {
  finance: {
    name: '金融',
    children: [
      { code: 'finance/securities', name: '证券' },
      { code: 'finance/banking', name: '银行' },
    ],
  },
  manufacturing: {
    name: '制造',
    children: [
      { code: 'manufacturing/precision', name: '精密制造' },
    ],
  },
}

describe('CRM-318 InlineEditCell', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('validates positive currency, saves on Enter, cancels on Esc, and handles 409 rollback', async () => {
    const onSave = vi.fn(async (_val: string | number) => {
      await Promise.resolve()
    })
    const wrapper = mount(InlineEditCell, {
      props: {
        type: 'currency',
        modelValue: 480000,
        editable: true,
        fieldLabel: '预计金额',
        invalidNumberMessage: '预计金额须大于 0',
        testId: 'opp-amount',
        onSave,
      },
      slots: {
        default: () => '¥480,000',
      },
    })

    // Enter edit mode
    await wrapper.get('[data-testid="opp-amount-trigger"]').trigger('click')
    const input = wrapper.get('[data-testid="opp-amount-input"]')
    expect(wrapper.text()).not.toContain('回车保存 · Esc 取消')

    // Invalid value <= 0 does not call onSave
    await input.setValue('0')
    await input.trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(onSave).not.toHaveBeenCalled()
    expect(toast.error).toHaveBeenCalledWith('预计金额须大于 0')

    // Esc exits edit mode cleanly without calling onSave
    await input.setValue('999999')
    await input.trigger('keydown', { key: 'Escape' })
    await flushPromises()
    expect(onSave).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="opp-amount-input"]').exists()).toBe(false)

    // Valid value commits on Enter and shows transient saved receipt
    await wrapper.get('[data-testid="opp-amount-trigger"]').trigger('click')
    const input2 = wrapper.get('[data-testid="opp-amount-input"]')
    await input2.setValue('620000')
    await input2.trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(onSave).toHaveBeenCalledWith(620000)
    expect(wrapper.find('.inline-edit-cell.is-saved').exists()).toBe(true)

    // 409 conflict rolls back and shows standard conflict toast
    onSave.mockRejectedValueOnce({ response: { status: 409, data: { detail: 'conflict' } } })
    await wrapper.get('[data-testid="opp-amount-trigger"]').trigger('click')
    const input3 = wrapper.get('[data-testid="opp-amount-input"]')
    await input3.setValue('700000')
    await input3.trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(toast.error).toHaveBeenCalledWith('该记录已被他人修改，请刷新后重试')
    expect(wrapper.find('[data-testid="opp-amount-input"]').exists()).toBe(false)
  })

  it('keeps locked cell read-only with accessible tooltip reason and never opens editor', async () => {
    const onSave = vi.fn(async () => {
      await Promise.resolve()
    })
    const wrapper = mount(InlineEditCell, {
      props: {
        type: 'currency',
        modelValue: 320000,
        editable: false,
        locked: true,
        disabledReason: '审批中的商机暂不支持行内修改',
        fieldLabel: '预计金额',
        testId: 'locked-amount',
        onSave,
      },
      slots: {
        default: () => '¥320,000',
      },
    })

    const readonlyEl = wrapper.get('[data-testid="locked-amount-readonly"]')
    expect(readonlyEl.classes()).toContain('inline-edit-readonly--locked')
    expect(readonlyEl.attributes('aria-label')).toContain('审批中的商机暂不支持行内修改')
    await readonlyEl.trigger('click')
    expect(wrapper.find('input').exists()).toBe(false)
    expect(onSave).not.toHaveBeenCalled()
  })

  it('enforces single active inline editor across sibling cells', async () => {
    const onSave = vi.fn(async () => {
      await Promise.resolve()
    })
    const Host = defineComponent({
      render() {
        return h('div', [
          h(InlineEditCell, {
            type: 'text',
            modelValue: '北京',
            editable: true,
            fieldLabel: '城市A',
            testId: 'cell-a',
            onSave,
          }, { default: () => '北京' }),
          h(InlineEditCell, {
            type: 'text',
            modelValue: '上海',
            editable: true,
            fieldLabel: '城市B',
            testId: 'cell-b',
            onSave,
          }, { default: () => '上海' }),
        ])
      },
    })

    const wrapper = mount(Host)
    await wrapper.get('[data-testid="cell-a-trigger"]').trigger('click')
    expect(wrapper.find('[data-testid="cell-a-input"]').exists()).toBe(true)

    await wrapper.get('[data-testid="cell-b-trigger"]').trigger('click')
    await nextTick()
    expect(wrapper.find('[data-testid="cell-a-input"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="cell-b-input"]').exists()).toBe(true)
  })

  it('supports two-level industry picker with search and disabled retained option', async () => {
    const onSave = vi.fn(async () => {
      await Promise.resolve()
    })
    const onPrepare = vi.fn(async () => {
      await Promise.resolve()
    })
    const wrapper = mount(InlineEditCell, {
      props: {
        type: 'industry',
        modelValue: 'legacy/old',
        editable: true,
        fieldLabel: '行业',
        industryHierarchy: sampleIndustryHierarchy,
        retainedIndustryLabel: '历史停用行业',
        onPrepare,
        testId: 'cust-industry',
        onSave,
      },
      slots: {
        default: () => '历史停用行业',
      },
      global: {
        stubs: {
          Popover: {
            template: '<div><slot /></div>',
          },
          PopoverTrigger: {
            template: '<div><slot /></div>',
          },
          PopoverContent: {
            template: '<div class="stub-popover-content"><slot /></div>',
          },
        },
      },
    })

    await wrapper.get('[data-testid="cust-industry-trigger"]').trigger('click')
    await flushPromises()
    expect(onPrepare).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).toContain('历史停用行业')
    expect(wrapper.text()).toContain('已停用')

    const search = wrapper.get('[data-testid="cust-industry-industry-search"]')
    await search.setValue('证券')
    await nextTick()
    expect(wrapper.text()).toContain('证券')
    expect(wrapper.text()).not.toContain('精密制造')

    await wrapper.get('[data-testid="cust-industry-option-finance/securities"]').trigger('click')
    await flushPromises()
    expect(onSave).toHaveBeenCalledWith('finance/securities')
  })

  it('ignores Enter and Escape while IME composition is active', async () => {
    const onSave = vi.fn(async () => {
      await Promise.resolve()
    })
    const wrapper = mount(InlineEditCell, {
      props: {
        type: 'text',
        modelValue: '北京',
        editable: true,
        fieldLabel: '城市',
        testId: 'ime-city',
        onSave,
      },
      slots: { default: () => '北京' },
    })

    await wrapper.get('[data-testid="ime-city-trigger"]').trigger('click')
    const input = wrapper.get('[data-testid="ime-city-input"]')
    await input.setValue('shanghai')
    await input.trigger('keydown', { key: 'Enter', isComposing: true })
    await input.trigger('keydown', { key: 'Escape', isComposing: true })
    await flushPromises()
    expect(onSave).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="ime-city-input"]').exists()).toBe(true)
  })

  it('normalizes HTTP 202 pending payloads into PENDING CommandExecutionResponse before Zod parse', () => {
    const normalized = parseCommandExecutionResponse({
      detail: { operation_id: 'op_pending_202', message: 'processing' },
    })
    expect(normalized.status).toBe('PENDING')
    expect(normalized.operation_id).toBe('op_pending_202')
  })

  it('avoids negative-margin clipping on inner button and preserves truncation-safe hierarchy across all 6 edit types', () => {
    const cases = [
      { type: 'text', align: 'left', value: '无锡' },
      { type: 'industry', align: 'left', value: '新能源' },
      { type: 'select', align: 'left', value: '51-200人' },
      { type: 'date', align: 'left', value: '2026-12-31' },
      { type: 'currency', align: 'right', value: '88000' },
      { type: 'number', align: 'right', value: '50' },
    ] as const

    for (const item of cases) {
      const wrapper = mount(InlineEditCell, {
        props: {
          type: item.type,
          align: item.align,
          modelValue: item.value,
          editable: true,
          fieldLabel: item.type,
          testId: `clip-${item.type}`,
          options: [{ value: item.value, label: item.value }],
          onSave: vi.fn(async () => {}),
        },
        slots: { default: () => item.value },
      })

      const root = wrapper.get('[data-inline-edit-cell="true"]')
      const trigger = wrapper.get(`[data-testid="clip-${item.type}-trigger"]`)
      // Outer wrapper owns the edge alignment offset and must not shrink-to-fit with inline-flex + max-w-full
      expect(root.classes()).toContain('flex')
      expect(root.classes()).not.toContain('inline-flex')
      expect(root.classes()).not.toContain('max-w-full')
      if (item.align === 'left') {
        expect(root.classes()).toContain('-ml-1.5')
      } else {
        expect(root.classes()).toContain('-mr-1.5')
      }
      // Inner button must NEVER carry negative margins or max-w-none bypass
      expect(trigger.classes()).not.toContain('-ml-1.5')
      expect(trigger.classes()).not.toContain('-mr-1.5')
      expect(trigger.classes()).not.toContain('max-w-none')
      expect(trigger.classes()).toContain('min-w-0')
      expect(trigger.classes()).toContain('max-w-full')
      wrapper.unmount()
    }
  })
})

describe('CRM-318 DataTableSelection, SummaryRow 4A, BatchActionBar & ResultView', () => {
  it('enforces 50-item cap, blocks disabled rows, hides mobile checkboxes, and ignores inline cell clicks for row-click', async () => {
    const fields: ListFieldDefinition[] = [
      { key: 'name', label: '名称', type: 'text', column: { width: '160px' } },
      { key: 'city', label: '城市', type: 'text', column: { width: '100px', inlineEditable: true } },
    ]
    const rows = Array.from({ length: 55 }, (_, i) => ({
      id: `row_${i + 1}`,
      name: `记录 ${i + 1}`,
      city: '北京',
      locked: i === 0,
    }))

    const wrapper = mount(DataTable, {
      props: {
        fields,
        data: rows,
        total: 55,
        page: 1,
        pageSize: 60,
        selectable: true,
        selectedRowKeys: [],
        maxSelectedCount: 50,
        getRowSelectable: (row: Record<string, unknown>) => row['locked'] !== true,
        getRowSelectDisabledReason: (row: Record<string, unknown>) =>
          row['locked'] === true ? '当前无该记录的批量操作权限' : undefined,
      },
      slots: {
        'cell-city': ({ row }: { row: Record<string, unknown> }) =>
          h('div', { 'data-inline-edit-cell': 'true', class: 'fake-inline-cell' }, String(row['city'])),
      },
    })

    // Redundant inline/batch hints are removed; editable column header indicator remains
    expect(wrapper.text()).not.toContain('点击可改格子直接编辑')
    expect(wrapper.text()).not.toContain('仅限当前页勾选，单次批量上限 50 条')
    expect(wrapper.find('.data-table-header-edit-icon').exists()).toBe(true)

    // Clicking inside [data-inline-edit-cell] does NOT emit row-click
    await wrapper.get('.fake-inline-cell').trigger('click')
    expect(wrapper.emitted('row-click')).toBeUndefined()

    // Select-all clamps to 50 and emits selection-limit-exceeded
    const selectAllCheckbox = wrapper.get('thead [role="checkbox"]')
    await selectAllCheckbox.trigger('click')
    const emittedKeys = wrapper.emitted('update:selectedRowKeys')
    expect(emittedKeys).toBeTruthy()
    const latestKeys = emittedKeys?.[0]?.[0] as (string | number)[]
    expect(latestKeys).toHaveLength(50)
    expect(latestKeys).not.toContain('row_1')
    expect(wrapper.emitted('selection-limit-exceeded')).toEqual([[50]])

    // Disabled row checkbox cannot be toggled even when under limit
    const disabledCheckbox = wrapper.get('tbody tr:first-child [role="checkbox"]')
    expect(disabledCheckbox.attributes('disabled')).toBeDefined()

    // Mobile cards hide checkboxes by default (mobileSelectable=false)
    expect(wrapper.findAll('.data-table-mobile-card [role="checkbox"]')).toHaveLength(0)
  })

  it('switches DataTableSummaryRow to brand-blue selected subtotal mode (4A) and respects hidden_columns', async () => {
    const selectedRows = [
      { id: 'c1', account_name: '云杉智算', total_contract_amount: 1200000, secret_margin: 90000 },
      { id: 'c2', account_name: '华宇工业', total_contract_amount: 800000, secret_margin: 60000 },
    ]
    const wrapper = mount(DataTableSummaryRow, {
      props: {
        columns: summaryCols,
        selectable: true,
        hasDesktopRowActions: true,
        showLeftShadow: false,
        showRightShadow: false,
        getFixedOffset: () => undefined,
        summaryData: sampleSummary,
        loading: false,
        error: null,
        summaryPreferences: {},
        total: 20,
        unit: '家',
        selectedRows,
      },
    })

    // Selection subtotal badge & full-dataset comparison appear (no duplicate selected count)
    expect(wrapper.get('[data-testid="data-table-selected-subtotal-badge"]').text()).toBe('已选小计')
    expect(wrapper.text()).toContain('全量 20 家')

    // Subtotal displays 2,000,000 for total_contract_amount, and hides secret_margin (hidden_columns)
    const amountCell = wrapper.get('[data-testid="summary-cell-total_contract_amount"]')
    expect(amountCell.text()).toContain('2,000,000')
    expect(wrapper.find('[data-testid="summary-cell-secret_margin"]').exists()).toBe(false)

    // Clearing selection immediately restores full dataset summary
    await wrapper.setProps({ selectedRows: [] })
    expect(wrapper.find('[data-testid="data-table-selected-subtotal-badge"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('全部 20 家汇总')
    expect(wrapper.get('[data-testid="summary-cell-total_contract_amount"]').text()).toContain('9,820,000')
  })

  it('renders BatchActionBar actions and BatchActionResultView locked-contract receipt accurately', async () => {
    const bar = mount(BatchActionBar, {
      props: {
        selectedCount: 4,
        entityLabel: '家客户',
        actions: [
          { key: 'transfer', label: '批量移交客户', variant: 'primary' },
          { key: 'return', label: '批量退回公海', variant: 'secondary' },
        ],
      },
    })
    expect(bar.get('[data-testid="batch-action-selected-count"]').text()).toBe('4 家客户')
    await bar.get('[data-testid="batch-action-btn-transfer"]').trigger('click')
    expect(bar.emitted('action')).toEqual([['transfer']])
    await bar.get('[data-testid="batch-action-clear"]').trigger('click')
    expect(bar.emitted('clear')).toHaveLength(1)

    const summary: BatchActionSummaryResponse = {
      action: 'customer_batch_assign',
      total_count: 4,
      succeeded_count: 2,
      partial_count: 1,
      failed_count: 1,
      items: [
        {
          id: 'cust_1',
          name: '云杉智算',
          status: 'succeeded',
          code: 'OK',
          message: '移交成功',
          version: 2,
          transferred_opportunities: 1,
          transferred_contracts: 1,
          skipped_objects: [],
        },
        {
          id: 'cust_2',
          name: '华宇工业',
          status: 'succeeded',
          code: 'OK',
          message: '移交成功',
          version: 2,
          transferred_opportunities: 0,
          transferred_contracts: 0,
          skipped_objects: [],
        },
        {
          id: 'cust_3',
          name: '鼎策精密制造',
          status: 'partial',
          code: 'LOCKED_CONTRACTS_SKIPPED',
          message: '客户主体及可转商机已移交，1 份审批中/已签锁定合同已跳过',
          version: 2,
          transferred_opportunities: 1,
          transferred_contracts: 0,
          skipped_objects: [
            {
              object_type: 'contract',
              public_id: 'HT-2026-089',
              label: '年度框架合同',
              reason_code: 'LOCKED_CONTRACT',
              reason: '审批中合同不可移交',
            },
          ],
        },
        {
          id: 'cust_4',
          name: '并发冲突客户',
          status: 'failed',
          code: 'VERSION_CONFLICT',
          message: '该记录已被他人修改，请刷新后重试',
          version: null,
          transferred_opportunities: 0,
          transferred_contracts: 0,
          skipped_objects: [],
        },
      ],
    }

    const resultView = mount(BatchActionResultView, {
      props: {
        summary,
        unit: '家',
        successSummaryText: '已移交给 李婷',
      },
    })
    expect(resultView.text()).toContain('成功 2 家 · 部分跳过 1 家 · 失败 1 家')
    expect(resultView.text()).not.toContain('不静默丢单')
    expect(resultView.text()).toContain('HT-2026-089')
    expect(resultView.text()).toContain('审批中合同不可移交')
    expect(resultView.text()).toContain('并发冲突客户')
    expect(resultView.text()).toContain('该记录已被他人修改，请刷新后重试')
  })
})
