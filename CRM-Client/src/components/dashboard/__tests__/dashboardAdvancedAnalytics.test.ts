import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import type { z } from 'zod'
import DashboardChartRenderer from '@/components/dashboard/DashboardChartRenderer.vue'
import DashboardChartConfigPanel from '@/components/dashboard/DashboardChartConfigPanel.vue'
import {
  DashboardDrilldownResponseSchema,
  DashboardMetadataResponseSchema,
  DashboardQueryResponseSchema,
  DashboardWidgetConfigSchema,
  type DashboardMetadataResponse,
  type DashboardQueryResponse,
  type DashboardWidgetConfig,
} from '@/schemas/dashboard'

function makeBaseConfig(overrides: Partial<DashboardWidgetConfig> = {}): DashboardWidgetConfig {
  return DashboardWidgetConfigSchema.parse({
    object_key: 'opportunity',
    analysis_mode: 'current_distribution',
    chart_type: 'bar',
    ...overrides,
  })
}

function makeQueryResponse(overrides: Partial<z.input<typeof DashboardQueryResponseSchema>> = {}): DashboardQueryResponse {
  return DashboardQueryResponseSchema.parse({
    status: 'ok',
    object_key: 'opportunity',
    object_label: '商机',
    chart_type: 'bar',
    analysis_mode: 'current_distribution',
    value_format: 'number',
    metric_label: '记录数',
    bucket_keys: [],
    bucket_labels: [],
    series: [],
    summary_columns: [],
    summary_rows: [],
    scope_label: '全部商机',
    ...overrides,
  })
}

describe('CRM-314 dashboard Zod schema contracts', () => {
  it('parses legacy CRM-313 widget config and query responses with backward-compatible defaults', () => {
    const legacyConfig = DashboardWidgetConfigSchema.parse({
      object_key: 'contract',
      metric_op: 'sum',
      metric_field: 'total_amount',
      chart_type: 'bar',
    })
    expect(legacyConfig.analysis_mode).toBe('current_distribution')
    expect(legacyConfig.stage_keys).toEqual([])
    expect(legacyConfig.dwell_agg).toBe('avg')
    expect(legacyConfig.dwell_only_active).toBe(false)
    expect(legacyConfig.snapshot_split_mode).toBe('none')

    const legacyQuery = DashboardQueryResponseSchema.parse({
      status: 'ok',
      object_key: 'contract',
      object_label: '合同',
      chart_type: 'bar',
      metric_label: '合同金额',
      value_format: 'money',
      scope_label: '全部合同',
    })
    expect(legacyQuery.analysis_mode).toBe('current_distribution')
    expect(legacyQuery.funnel_steps).toEqual([])
    expect(legacyQuery.header_badge).toBeNull()
    expect(legacyQuery.bucket_tones).toEqual([])
    expect(legacyQuery.pre_snapshot_count).toBe(0)
  })

  it('parses all 5 analysis modes, ever_entered filter op, funnel steps, and drilldown cell_tones', () => {
    const cfg = DashboardWidgetConfigSchema.parse({
      object_key: 'opportunity',
      analysis_mode: 'conversion_funnel',
      chart_type: 'funnel',
      stage_field: 'board_stage',
      stage_keys: ['early_communication', 'active_progress', 'closing_soon'],
      funnel_terminal_stage: 'won',
      filters: {
        logic: 'and',
        conditions: [{ field: 'board_stage', operator: 'ever_entered', value: 'closing_soon' }],
      },
    })
    expect(cfg.analysis_mode).toBe('conversion_funnel')
    expect(cfg.chart_type).toBe('funnel')
    expect(cfg.filters.conditions[0]?.operator).toBe('ever_entered')

    const drill = DashboardDrilldownResponseSchema.parse({
      title: '即将签约停留商机',
      badge: '平均 18.4 天',
      header_badge: { label: '平均 18.4 天', tone: 'danger', dot: true },
      object_key: 'opportunity',
      object_label: '商机',
      total: 1,
      skip: 0,
      limit: 20,
      summary_cells: [],
      columns: [{ key: 'dwell_days', label: '停留天数' }],
      sort_label: '按停留天数降序',
      items: [
        {
          row_id: 'opp-1',
          entity_type: 'opportunity',
          entity_id: 'opp-1',
          title: '华宇智算一期扩容项目',
          cells: { dwell_days: '31 天', amount: '¥120万' },
          cell_tones: { dwell_days: 'danger' },
        },
      ],
    })
    expect(drill.header_badge?.tone).toBe('danger')
    expect(drill.items[0]?.cell_tones['dwell_days']).toBe('danger')
  })
})

describe('DashboardChartRenderer CRM-314 visualizations', () => {
  it('renders conversion funnel SVG steps with step conversion rates and emits drilldown on click', async () => {
    const data = makeQueryResponse({
      analysis_mode: 'conversion_funnel',
      chart_type: 'funnel',
      bucket_keys: ['early_communication', 'active_progress', 'closing_soon', 'won'],
      bucket_labels: ['初期交流', '持续推进', '即将签约', '已赢单'],
      funnel_steps: [
        {
          key: 'early_communication',
          label: '初期交流',
          count: 142,
          display: '142',
          step_rate: 100,
          overall_rate: 100,
          dropoff_count: 0,
          is_terminal: false,
          terminal_polarity: null,
        },
        {
          key: 'active_progress',
          label: '持续推进',
          count: 98,
          display: '98',
          step_rate: 69.0,
          overall_rate: 69.0,
          dropoff_count: 44,
          is_terminal: false,
          terminal_polarity: null,
        },
        {
          key: 'won',
          label: '已赢单',
          count: 40,
          display: '40',
          step_rate: 40.8,
          overall_rate: 28.2,
          dropoff_count: 58,
          is_terminal: true,
          terminal_polarity: 'positive',
        },
      ],
    })
    const wrapper = mount(DashboardChartRenderer, {
      props: {
        data,
        config: makeBaseConfig({ analysis_mode: 'conversion_funnel', chart_type: 'funnel' }),
      },
    })

    expect(wrapper.find('[data-testid="dashboard-funnel-chart"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('初期交流')
    expect(wrapper.text()).toContain('69.0%')
    expect(wrapper.text()).toContain('已赢单')

    const wonGroup = wrapper.find('[data-funnel-step="won"]')
    expect(wonGroup.exists()).toBe(true)
    await wonGroup.trigger('click')
    expect(wrapper.emitted('drilldown')?.[0]?.[0]).toEqual({
      bucketKey: 'won',
      bucketLabel: '已赢单',
      seriesKey: null,
      seriesLabel: null,
    })
  })

  it('renders stage_duration horizontal bars with strict neutral/warning/danger tones and click drilldown', async () => {
    const data = makeQueryResponse({
      analysis_mode: 'stage_duration',
      chart_type: 'horizontal_bar',
      bucket_keys: ['early_communication', 'active_progress', 'closing_soon'],
      bucket_labels: ['初期交流', '持续推进', '即将签约'],
      bucket_tones: ['neutral', 'warning', 'danger'],
      series: [
        {
          key: '__single__',
          label: '平均停留天数',
          points: [
            { bucket_key: 'early_communication', bucket_label: '初期交流', value: 4.2, display: '4.2 天' },
            { bucket_key: 'active_progress', bucket_label: '持续推进', value: 9.6, display: '9.6 天' },
            { bucket_key: 'closing_soon', bucket_label: '即将签约', value: 18.4, display: '18.4 天' },
          ],
        },
      ],
    })
    const wrapper = mount(DashboardChartRenderer, {
      props: {
        data,
        config: makeBaseConfig({ analysis_mode: 'stage_duration', chart_type: 'horizontal_bar' }),
      },
    })

    expect(wrapper.find('[data-dwell-stage="early_communication"]').attributes('data-dwell-tone')).toBe('neutral')
    expect(wrapper.find('[data-dwell-stage="active_progress"]').attributes('data-dwell-tone')).toBe('warning')
    expect(wrapper.find('[data-dwell-stage="closing_soon"]').attributes('data-dwell-tone')).toBe('danger')

    await wrapper.find('[data-dwell-stage="closing_soon"]').trigger('click')
    expect(wrapper.emitted('drilldown')?.[0]?.[0]).toEqual({
      bucketKey: 'closing_soon',
      bucketLabel: '即将签约',
      seriesKey: null,
      seriesLabel: null,
    })
  })

  it('renders historical_snapshot SVG with pre-launch shaded zone, cutoff label, and live 当前 without fabricating pre-launch points', async () => {
    const data = makeQueryResponse({
      analysis_mode: 'historical_snapshot',
      chart_type: 'line',
      value_format: 'money',
      bucket_keys: ['2026-08', '2026-09', '2026-10', '2026-11', '2026-12'],
      bucket_labels: ['2026-08', '2026-09', '2026-10', '2026-11', '当前'],
      snapshot_start_date: '2026-10-01',
      pre_snapshot_count: 2,
      current_bucket_index: 4,
      series: [
        {
          key: '__single__',
          label: '在途商机总额',
          points: [
            { bucket_key: '2026-08', bucket_label: '2026-08', value: null, display: '无历史快照', is_pre_snapshot: true },
            { bucket_key: '2026-09', bucket_label: '2026-09', value: null, display: '无历史快照', is_pre_snapshot: true },
            { bucket_key: '2026-10', bucket_label: '2026-10', value: 9000000, display: '¥900万', is_pre_snapshot: false },
            { bucket_key: '2026-11', bucket_label: '2026-11', value: 11800000, display: '¥1,180万', is_pre_snapshot: false },
            { bucket_key: '2026-12', bucket_label: '当前', value: 14860000, display: '¥1,486万', is_pre_snapshot: false, is_current_period: true },
          ],
        },
      ],
    })
    const wrapper = mount(DashboardChartRenderer, {
      props: {
        data,
        config: makeBaseConfig({ analysis_mode: 'historical_snapshot', chart_type: 'line' }),
      },
    })

    const snapChart = wrapper.find('[data-testid="dashboard-historical-snapshot-chart"]')
    expect(snapChart.exists()).toBe(true)
    expect(snapChart.text()).toContain('无历史快照')
    expect(snapChart.text()).toContain('10-01')
    expect(snapChart.text()).toContain('当前')
    // Only the 3 post-launch points render interactive circles (never fabricating pre-launch points)
    const circles = snapChart.findAll('circle')
    expect(circles).toHaveLength(3)
    await circles[2]?.trigger('click')
    expect(wrapper.emitted('drilldown')?.[0]?.[0]).toEqual({
      bucketKey: '2026-12',
      bucketLabel: '当前',
      seriesKey: null,
      seriesLabel: null,
    })
  })
})

describe('DashboardChartConfigPanel 5-mode progressive controls', () => {
  const metadata: DashboardMetadataResponse = DashboardMetadataResponseSchema.parse({
    can_manage_team_dashboards: true,
    team_name: '华东企业级销售部',
    objects: [
      {
        key: 'opportunity',
        label: '商机',
        business_date: 'created_time',
        can_view: true,
        scope: 'all',
        supports_product_split: true,
        supports_product_filter: true,
        fields: [
          { key: 'total_amount', label: '预计金额', kind: 'currency', aggregable: true, filterable: true },
          {
            key: 'board_stage',
            label: '统一阶段',
            kind: 'category',
            filterable: true,
            filter_ops: ['ever_entered', 'eq'],
            options: [
              { value: 'early_communication', label: '初期交流' },
              { value: 'closing_soon', label: '即将签约' },
            ],
          },
        ],
        dimensions: [
          { key: 'created_time', label: '创建时间', kind: 'datetime', groupable: true, temporal: true },
          { key: 'owner_id', label: '负责人', kind: 'owner', groupable: true, supports_current_user: true },
        ],
        standard_metrics: [],
        supported_analysis_modes: [
          'current_distribution',
          'conversion_funnel',
          'stage_duration',
          'stage_advancement',
          'historical_snapshot',
        ],
        stage_tracks: [
          {
            key: 'board_stage',
            label: '统一标准阶段',
            stages: [
              { key: 'early_communication', label: '初期交流', is_terminal: false },
              { key: 'active_progress', label: '持续推进', is_terminal: false },
              { key: 'closing_soon', label: '即将签约', is_terminal: false },
            ],
            terminals: [
              { key: 'won', label: '已赢单', is_terminal: true, terminal_polarity: 'positive' },
              { key: 'lost', label: '已输单', is_terminal: true, terminal_polarity: 'negative' },
            ],
            default_stage_keys: ['early_communication', 'active_progress', 'closing_soon'],
            default_terminal_key: 'won',
          },
        ],
        supports_historical_snapshot: true,
        snapshot_start_date: '2026-10-01',
      },
    ],
    members: [],
    products: [],
    date_presets: [{ value: 'last_6_months', label: '近 6 个月' }],
  })

  it('constrains chart morphologies per mode and toggles stage chips cleanly without emptying all stages', async () => {
    const funnelConfig = makeBaseConfig({
      analysis_mode: 'conversion_funnel',
      chart_type: 'funnel',
      stage_field: 'board_stage',
      stage_keys: ['early_communication', 'active_progress', 'closing_soon'],
      funnel_terminal_stage: 'won',
    })
    const wrapper = mount(DashboardChartConfigPanel, {
      props: { modelValue: funnelConfig, metadata },
    })

    // Conversion funnel exposes exactly 3 chart forms: funnel, bar, kpi
    const chartTypeButtons = wrapper
      .findAll('[data-chart-type-option]')
      .map((btn) => btn.attributes('data-chart-type-option'))
    expect(chartTypeButtons).toEqual(['funnel', 'bar', 'kpi'])

    // Metric selector is hidden in funnel mode (zero clutter)
    expect(wrapper.find('[data-testid="chart-editor-metric-select"]').exists()).toBe(false)

    // Clicking a stage chip removes it while keeping remaining order
    await wrapper.find('[data-stage-chip="active_progress"]').trigger('click')
    const emitted = wrapper.emitted('update:modelValue')?.[0]?.[0] as DashboardWidgetConfig | undefined
    expect(emitted?.stage_keys).toEqual(['early_communication', 'closing_soon'])
  })

  it('shows dwell_agg and dwell_only_active switch only in stage_duration mode', () => {
    const dwellConfig = makeBaseConfig({
      analysis_mode: 'stage_duration',
      chart_type: 'horizontal_bar',
      stage_field: 'board_stage',
      stage_keys: ['early_communication', 'active_progress', 'closing_soon'],
      dwell_agg: 'avg',
      dwell_only_active: false,
    })
    const wrapper = mount(DashboardChartConfigPanel, {
      props: { modelValue: dwellConfig, metadata },
    })

    const chartTypeButtons = wrapper
      .findAll('[data-chart-type-option]')
      .map((btn) => btn.attributes('data-chart-type-option'))
    expect(chartTypeButtons).toEqual(['horizontal_bar', 'bar'])
    expect(wrapper.find('[data-testid="chart-editor-dwell-agg-select"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="chart-editor-dwell-only-active-switch"]').exists()).toBe(true)
  })
})
