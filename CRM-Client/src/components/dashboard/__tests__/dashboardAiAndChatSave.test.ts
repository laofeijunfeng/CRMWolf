import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type * as VueRouterModule from 'vue-router'

const {
  aiGenerateMock,
  listDashboardsMock,
  createDashboardMock,
  createWidgetMock,
  listTemplatesMock,
  routerPushMock,
  toastSuccessMock,
  toastErrorMock,
} = vi.hoisted(() => ({
  aiGenerateMock: vi.fn(),
  listDashboardsMock: vi.fn(),
  createDashboardMock: vi.fn(),
  createWidgetMock: vi.fn(),
  listTemplatesMock: vi.fn(),
  routerPushMock: vi.fn(),
  toastSuccessMock: vi.fn(),
  toastErrorMock: vi.fn(),
}))

vi.mock('@unovis/ts', () => ({
  CurveType: { MonotoneX: 'monotoneX' },
  Donut: { selectors: { segment: 'segment' } },
  GroupedBar: { selectors: { bar: 'bar' } },
  StackedBar: { selectors: { bar: 'stacked-bar' } },
  Scatter: { selectors: { point: 'point' } },
}))

vi.mock('@unovis/vue', () =>
  Object.fromEntries(
    [
      'VisArea',
      'VisAxis',
      'VisCrosshair',
      'VisDonut',
      'VisGroupedBar',
      'VisLine',
      'VisScatter',
      'VisSingleContainer',
      'VisStackedBar',
      'VisTooltip',
      'VisXYContainer',
    ].map((name) => [name, { template: `<div data-stub="${name}"><slot /></div>` }]),
  ),
)

vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof VueRouterModule>()
  return {
    ...actual,
    useRouter: (): { push: typeof routerPushMock } => ({ push: routerPushMock }),
  }
})

vi.mock('vue-sonner', () => ({
  toast: {
    success: toastSuccessMock,
    error: toastErrorMock,
    warning: vi.fn(),
    info: vi.fn(),
  },
}))

vi.mock('@/components/ui/dialog', () => ({
  Dialog: { props: ['open'], template: '<div v-if="open"><slot /></div>' },
  DialogContent: { template: '<div><slot /></div>' },
  DialogHeader: { template: '<div><slot /></div>' },
  DialogTitle: { template: '<h2><slot /></h2>' },
  DialogDescription: { template: '<p><slot /></p>' },
}))

vi.mock('@/api/dashboard', () => ({
  dashboardApi: {
    aiGenerate: aiGenerateMock,
    listDashboards: listDashboardsMock,
    createDashboard: createDashboardMock,
    createWidget: createWidgetMock,
    listTemplates: listTemplatesMock,
  },
}))

import AgentUIChartBlock from '@/components/agent-ui/AgentUIChartBlock.vue'
import DashboardFilterBuilder from '@/components/dashboard/DashboardFilterBuilder.vue'
import DashboardSaveFromChatPopover from '@/components/dashboard/DashboardSaveFromChatPopover.vue'
import DashboardTemplateGalleryModal from '@/components/dashboard/DashboardTemplateGalleryModal.vue'
import { DatePicker } from '@/components/ui/date-picker'
import { AgentUIBlockSchema } from '@/schemas/agent-contracts'
import { DashboardWidgetConfigSchema, type DashboardFieldMeta, type DashboardFilterGroup } from '@/schemas/dashboard'
import type { ChartBlock, ChartDashboardSaveSpec } from '@/types/agentUi'

const dialogStubs = {
  Dialog: { props: ['open'], template: '<div v-if="open"><slot /></div>' },
  DialogContent: { template: '<div><slot /></div>' },
  DialogHeader: { template: '<div><slot /></div>' },
  DialogTitle: { template: '<h2><slot /></h2>' },
  DialogDescription: { template: '<p><slot /></p>' },
}

const popoverStubs = {
  Popover: {
    props: ['open'],
    emits: ['update:open'],
    template:
      '<div><div data-stub-trigger @click="$emit(\'update:open\', !open)"><slot /></div></div>',
  },
  PopoverTrigger: { template: '<div data-stub-popover-trigger><slot /></div>' },
  PopoverContent: { template: '<div data-stub-popover-content><slot /></div>' },
}

const sampleConfig = DashboardWidgetConfigSchema.parse({
  object_key: 'contract',
  analysis_mode: 'current_distribution',
  metric_op: 'sum',
  metric_field: 'total_amount',
  primary_dimension: 'signing_date',
  time_grain: 'month',
  secondary_dimension: 'product_id',
  chart_type: 'bar',
  stacked: true,
  target_value: 4000000,
  target_label: '目标',
  filters: {
    logic: 'and',
    conditions: [
      { field: 'status', operator: 'in', value: ['SIGNED', 'EFFECTIVE'] },
      { field: 'signing_date', operator: 'between', value: ['2026-07-01', '2026-12-31'] },
    ],
  },
})

const makeBoardSummary = (overrides: Record<string, unknown> = {}): Record<string, unknown> => ({
  public_id: 'dsh_custom_1',
  name: '华东管理看板',
  description: null,
  is_system_preset: false,
  preset_key: null,
  team_access: 'none',
  effective_access: 'manage',
  owner_id: 1,
  owner_name: '林知微',
  is_pinned: true,
  pin_order: 1,
  widget_count: 6,
  share_summary: '仅自己可见',
  preview_chart_types: ['bar'],
  default_filters: { date_preset: null, start_date: null, end_date: null, owner_ids: [], product_ids: [] },
  version: 1,
  created_time: '2026-12-01T00:00:00',
  updated_time: '2026-12-28T00:00:00',
  ...overrides,
})

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  listTemplatesMock.mockResolvedValue({
    categories: [{ key: 'recommended', label: '推荐模板', count: 0 }],
    items: [],
    can_share_team_template: true,
  })
})

describe('Channel 1: DashboardTemplateGalleryModal AI chart generation', () => {
  it('triggers AI generate on button click and Ctrl+Enter, ignores plain Enter, and emits ai-generated', async () => {
    aiGenerateMock.mockResolvedValue({
      status: 'ok',
      title: '月度签约金额',
      config: sampleConfig,
      preview: null,
      reason: null,
      suggestions: [],
    })

    const wrapper = mount(DashboardTemplateGalleryModal, {
      props: { open: true, dashboardId: 'dsh_1' },
      global: { stubs: dialogStubs },
    })
    await flushPromises()

    const input = wrapper.get('[data-testid="template-gallery-search-input"]')
    expect(input.attributes('placeholder')).toBe(
      '搜索图表模板，或直接输入想看的图（如：按月看各产品签约额）',
    )

    await input.setValue('按月看今年各产品已签署合同额')
    // Plain Enter must NOT trigger AI generation (Q2=A)
    await input.trigger('keydown', { key: 'Enter' })
    expect(aiGenerateMock).not.toHaveBeenCalled()

    // Empty state shortcut button should appear when 0 templates match
    expect(wrapper.find('[data-testid="template-gallery-empty-ai-btn"]').exists()).toBe(true)

    // Ctrl+Enter triggers AI generation
    await input.trigger('keydown', { key: 'Enter', ctrlKey: true })
    await flushPromises()

    expect(aiGenerateMock).toHaveBeenCalledTimes(1)
    expect(aiGenerateMock).toHaveBeenCalledWith(
      { prompt: '按月看今年各产品已签署合同额', dashboard_id: 'dsh_1' },
      expect.any(Object),
    )
    const emitted = wrapper.emitted('ai-generated')
    expect(emitted).toHaveLength(1)
    expect(emitted?.[0]?.[0]).toMatchObject({
      title: '月度签约金额',
      prompt: '按月看今年各产品已签署合同额',
    })
    wrapper.unmount()
  })

  it('preserves user prompt on ambiguity and lets clicking suggestion pill re-generate (Q5=A)', async () => {
    aiGenerateMock
      .mockResolvedValueOnce({
        status: 'ambiguous',
        title: null,
        config: null,
        preview: null,
        reason: '「业绩」存在多种统计口径，请明确指标。',
        suggestions: ['按月看今年已签署合同额', '按月看今年实收回款额'],
      })
      .mockResolvedValueOnce({
        status: 'ok',
        title: '今年已签署合同额趋势',
        config: sampleConfig,
        preview: null,
        reason: null,
        suggestions: [],
      })

    const wrapper = mount(DashboardTemplateGalleryModal, {
      props: { open: true },
      global: { stubs: dialogStubs },
    })
    await flushPromises()

    const input = wrapper.get('[data-testid="template-gallery-search-input"]')
    await input.setValue('看今年业绩')
    await wrapper.get('[data-testid="template-gallery-ai-generate-btn"]').trigger('click')
    await flushPromises()

    // Original prompt MUST NOT be cleared
    expect((input.element as HTMLInputElement).value).toBe('看今年业绩')
    expect(wrapper.get('[data-testid="template-gallery-ai-feedback"]').text()).toContain('请先明确统计口径')
    const pills = wrapper.findAll('[data-testid="template-gallery-ai-suggestion"]')
    expect(pills).toHaveLength(2)

    await pills[0]?.trigger('click')
    await flushPromises()

    expect(aiGenerateMock).toHaveBeenCalledTimes(2)
    expect(aiGenerateMock).toHaveBeenLastCalledWith(
      { prompt: '按月看今年已签署合同额', dashboard_id: null },
      expect.any(Object),
    )
    expect(wrapper.emitted('ai-generated')).toHaveLength(1)
    wrapper.unmount()
  })
})

describe('DashboardFilterBuilder fixes for AI-generated filters (T4)', () => {
  const fields: DashboardFieldMeta[] = [
    {
      key: 'signing_date',
      label: '签署日期',
      kind: 'date',
      aggregable: false,
      groupable: true,
      temporal: true,
      filterable: true,
      supports_current_user: false,
      filter_ops: ['relative_period', 'between', 'gte', 'lte'],
      options: [],
    },
    {
      key: 'status',
      label: '合同状态',
      kind: 'status',
      aggregable: false,
      groupable: true,
      temporal: false,
      filterable: true,
      supports_current_user: false,
      filter_ops: ['eq', 'in', 'not_in'],
      options: [
        { value: 'SIGNED', label: '已签署' },
        { value: 'EFFECTIVE', label: '已生效' },
        { value: 'DRAFT', label: '草稿' },
      ],
    },
    {
      key: 'total_amount',
      label: '合同金额',
      kind: 'amount',
      aggregable: true,
      groupable: false,
      temporal: false,
      filterable: true,
      supports_current_user: false,
      filter_ops: ['gte', 'lte', 'between'],
      options: [],
    },
  ]

  it('renders dual date inputs for between, single date input for gte, multi-select chips for in, and number input for amount', async () => {
    const model: DashboardFilterGroup = {
      logic: 'and',
      conditions: [
        { field: 'signing_date', operator: 'between', value: ['2026-07-01', '2026-12-31'] },
        { field: 'signing_date', operator: 'gte', value: '2026-07-01' },
        { field: 'status', operator: 'in', value: ['SIGNED', 'EFFECTIVE'] },
        { field: 'total_amount', operator: 'gte', value: 100000 },
      ],
    }

    const wrapper = mount(DashboardFilterBuilder, {
      props: {
        modelValue: model,
        fields,
        members: [],
        products: [],
        datePresets: [{ value: 'this_year', label: '今年' }],
      },
    })

    // Dual DatePickers for between (no native <input type="date">)
    expect(wrapper.findAll('input[type="date"]')).toHaveLength(0)
    const startPicker = wrapper.get('[data-testid="filter-between-start"]')
    const endPicker = wrapper.get('[data-testid="filter-between-end"]')
    expect(startPicker.text()).toContain('2026/7/1')
    expect(endPicker.text()).toContain('2026/12/31')

    // Single DatePicker for gte (NOT datePresets dropdown)
    const singleDate = wrapper.get('[data-testid="filter-date-input"]')
    expect(singleDate.text()).toContain('2026/7/1')

    const datePickers = wrapper.findAllComponents(DatePicker)
    expect(datePickers).toHaveLength(3)
    const firstPicker = datePickers[0]
    if (!firstPicker) throw new Error('expected first date picker')
    const emitUpdate = (firstPicker.vm as { $emit?: (event: string, value: Date) => void }).$emit
    expect(typeof emitUpdate).toBe('function')
    emitUpdate?.call(firstPicker.vm, 'update:modelValue', new Date(2026, 7, 15))
    await flushPromises()
    const afterStartDate = wrapper.emitted('update:modelValue')?.slice(-1)[0]?.[0] as DashboardFilterGroup
    expect(afterStartDate.conditions[0]?.value).toEqual(['2026-08-15', '2026-12-31'])
    // Multi-select chips for in
    const chips = wrapper.findAll('[data-testid="filter-multi-option"]')
    expect(chips).toHaveLength(3)
    await chips[2]?.trigger('click')
    const emitted = wrapper.emitted('update:modelValue')
    const lastUpdated = emitted?.[emitted.length - 1]?.[0] as DashboardFilterGroup
    expect(lastUpdated.conditions[2]?.value).toEqual(['SIGNED', 'EFFECTIVE', 'DRAFT'])

    // Numeric input for amount kind
    const numInputs = wrapper.findAll('input[type="number"]')
    expect(numInputs).toHaveLength(1)
    await numInputs[0]?.setValue('250000')
    const afterNum = wrapper.emitted('update:modelValue')?.slice(-1)[0]?.[0] as DashboardFilterGroup
    expect(afterNum.conditions[3]?.value).toBe(250000)
  })
})

describe('Channel 2: Enhanced ChartBlock schema, rendering & DashboardSaveFromChatPopover', () => {
  const makeEnhancedChartBlock = (overrides: Partial<ChartBlock> = {}): ChartBlock => ({
    id: 'b_chart_stacked',
    type: 'chart',
    chart_type: 'bar',
    title: '月度签约金额（2026 下半年）',
    stacked: true,
    target_value: 4000000,
    target_display: '¥400万',
    target_label: '目标',
    categories: [
      { key: '2026-07', label: '7月' },
      { key: '2026-08', label: '8月' },
    ],
    series: [
      {
        key: 'prd_ent',
        label: '企业版',
        role: 'primary',
        values: [
          { kind: 'money', value: 2500000, display: '¥250万' },
          { kind: 'money', value: 2800000, display: '¥280万' },
        ],
      },
      {
        key: 'prd_cloud',
        label: '智算云',
        role: 'comparison',
        comparison_kind: 'segment',
        values: [
          { kind: 'money', value: 1200000, display: '¥120万' },
          { kind: 'money', value: 1500000, display: '¥150万' },
        ],
      },
    ],
    dashboard_save: {
      saveable: true,
      default_title: '月度签约金额',
      config: sampleConfig,
    },
    provenance: {
      metric_definition: '按合同签署日期统计签约金额',
      time_window: { start: '2026-07-01', end: '2026-12-31', grain: 'month', label: '2026 下半年' },
      scope_label: '华东大区',
      scope_clipped: false,
      verify_route: { name: 'Contracts', query: {} },
    },
    ...overrides,
  })

  it('validates enhanced ChartBlock extensions and rejects malformed combinations', () => {
    const valid = AgentUIBlockSchema.safeParse(makeEnhancedChartBlock())
    expect(valid.success).toBe(true)

    const invalidTarget = AgentUIBlockSchema.safeParse(
      makeEnhancedChartBlock({ target_display: undefined }),
    )
    expect(invalidTarget.success).toBe(false)

    const invalidSave = AgentUIBlockSchema.safeParse(
      makeEnhancedChartBlock({
        dashboard_save: { saveable: true, default_title: '无配置', config: null },
      }),
    )
    expect(invalidSave.success).toBe(false)
  })

  it('renders stacked bar, target line, and save trigger with zero network calls on mount (AD-5)', () => {
    const wrapper = mount(AgentUIChartBlock, {
      props: { block: makeEnhancedChartBlock() },
      global: { stubs: popoverStubs },
    })

    expect(wrapper.find('[data-stub="VisStackedBar"]').exists()).toBe(true)
    expect(wrapper.find('[data-chart-target-line]').exists()).toBe(true)
    expect(wrapper.get('[data-chart-target-legend]').text()).toContain('目标 ¥400万')
    expect(wrapper.find('[data-testid="chart-save-to-board-trigger"]').exists()).toBe(true)
    // Lazy-loading invariant: zero listDashboards calls on render/history replay
    expect(listDashboardsMock).not.toHaveBeenCalled()
  })

  it('filters out system preset & view-only boards and auto-expands personal board creation when none are editable (Q1=A, Q4=A)', async () => {
    listDashboardsMock.mockResolvedValue({
      pinned: [],
      items: [
        makeBoardSummary({
          public_id: 'dsh_preset_exec',
          name: '管理层总览',
          is_system_preset: true,
          effective_access: 'view',
        }),
      ],
      can_manage_team_dashboards: false,
    })
    createDashboardMock.mockResolvedValue(
      makeBoardSummary({ public_id: 'dsh_new_personal', name: '我的月度看板', widget_count: 0 }),
    )
    createWidgetMock.mockResolvedValue({
      public_id: 'wdg_1',
      title: '月度签约金额（自定义）',
      widget_kind: 'chart',
      chart_type: 'bar',
      config: sampleConfig,
    })

    const spec: ChartDashboardSaveSpec = {
      saveable: true,
      default_title: '月度签约金额',
      config: sampleConfig,
    }
    const wrapper = mount(DashboardSaveFromChatPopover, {
      props: { spec },
      global: { stubs: popoverStubs },
    })

    // Open popover -> triggers lazy load
    await wrapper.get('[data-stub-trigger]').trigger('click')
    await flushPromises()

    expect(listDashboardsMock).toHaveBeenCalledTimes(1)
    // Preset board MUST NOT appear in selectable list
    expect(wrapper.findAll('[data-testid="save-popover-board-item"]')).toHaveLength(0)
    // Inline personal board input MUST auto-expand (Q1=A)
    const newBoardInput = wrapper.get('[data-testid="save-popover-new-board-input"]')
    await wrapper.get('[data-testid="save-popover-title-input"]').setValue('月度签约金额（自定义）')
    await newBoardInput.setValue('我的月度看板')

    await wrapper.get('[data-testid="save-popover-confirm-btn"]').trigger('click')
    await flushPromises()

    expect(createDashboardMock).toHaveBeenCalledWith({ name: '我的月度看板', pin: true })
    expect(createWidgetMock).toHaveBeenCalledWith('dsh_new_personal', {
      title: '月度签约金额（自定义）',
      widget_kind: 'chart',
      chart_type: 'bar',
      config: sampleConfig,
    })
    expect(toastSuccessMock).toHaveBeenCalledTimes(1)
    const firstToastCall = toastSuccessMock.mock.calls[0] as
      | [string, { action?: { label?: string; onClick?: () => void } }]
      | undefined
    expect(firstToastCall?.[0]).toBe('已保存到「我的月度看板」')
    expect(firstToastCall?.[1]?.action?.label).toBe('查看看板')
    firstToastCall?.[1]?.action?.onClick?.()
    expect(routerPushMock).toHaveBeenCalledWith('/dashboards/dsh_new_personal')
  })

  it('shows unsaveable reason without making network calls when saveable=false', async () => {
    const spec: ChartDashboardSaveSpec = {
      saveable: false,
      default_title: '跨表筛选图表',
      disabled_reason: '包含跨表或特殊筛选条件的图表暂不支持保存到数据看板',
    }
    const wrapper = mount(DashboardSaveFromChatPopover, {
      props: { spec },
      global: { stubs: popoverStubs },
    })

    expect(wrapper.find('[data-testid="chart-save-disabled-trigger"]').exists()).toBe(true)
    await wrapper.get('[data-stub-trigger]').trigger('click')
    await flushPromises()

    expect(listDashboardsMock).not.toHaveBeenCalled()
    expect(wrapper.get('[data-testid="chart-save-disabled-reason"]').text()).toContain('跨表')
  })
})
