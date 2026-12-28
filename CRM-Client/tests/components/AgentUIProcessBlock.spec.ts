import { mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import AgentUIProcessBlock from '@/components/agent-ui/AgentUIProcessBlock.vue'
import type { ProcessBlock, ProcessItem, ProcessItemCall } from '@/components/agent-ui/agentUIProcess'

const makeBlock = (overrides: Partial<ProcessBlock> = {}): ProcessBlock => ({
  id: 'proc_1',
  type: 'process',
  title: '执行过程',
  items: [
    { key: 'classify', title: '判断活动类型', status: 'COMPLETED' },
    {
      key: 'organize',
      title: '整理活动内容',
      status: 'RUNNING',
      description: '正在抽取客户沟通要点与后续待办。',
    },
  ],
  ...overrides,
})

const makeCall = (overrides: Partial<ProcessItemCall> = {}): ProcessItemCall => ({
  tool: 'query_records',
  status: 'COMPLETED',
  source: '回款记录',
  conditions: ['时间：2026-12-01 ~ 12-16', '范围：仅本人'],
  elapsed_ms: 3200,
  hits: 12,
  ...overrides,
})

type StepRow = DOMWrapper<Element>
interface MountedRows {
  wrapper: VueWrapper
  rows: StepRow[]
}
interface StepMetaOverride {
  text: string
  tone?: 'danger' | 'brand' | 'warning'
}

const mountRows = (items: ProcessItem[], meta?: Record<string, StepMetaOverride>): MountedRows => {
  const wrapper = mount(AgentUIProcessBlock, {
    props: { block: makeBlock({ items }), meta },
    global: {
      stubs: {
        Tooltip: { template: '<span data-tooltip-stub><slot /></span>' },
        TooltipTrigger: { template: '<slot />' },
        TooltipContent: { template: '<span data-tooltip-content><slot /></span>' },
      },
    },
  })
  return { wrapper, rows: wrapper.findAll('ol > li') }
}
const metaOf = (index: number, rows: StepRow[]) => rows[index]?.get('[data-agent-ui-step-meta]')
const iconPathsOf = (index: number, rows: StepRow[]) => (
  rows[index]?.get('[data-agent-ui-step-icon] svg').findAll('path, circle').map((shape) => shape.attributes('d') ?? shape.attributes('cx'))
)
/** label → rendered value of one call's rows. */
const rowValues = (call: { findAll: (selector: string) => Array<{ text: () => string }> }): Record<string, string> => {
  const labels = call.findAll('dt').map((label) => label.text())
  const values = call.findAll('dd').map((value) => value.text())
  return Object.fromEntries(labels.map((label, index) => [label, values[index] ?? '']))
}

describe('AgentUIProcessBlock', () => {
  it('auto-opens while running and auto-collapses once finished when user has not toggled', async () => {
    const wrapper = mount(AgentUIProcessBlock, {
      props: { block: makeBlock(), running: true, episodeKey: 'ep-1' },
    })
    const headerTrigger = wrapper.get('button')
    expect(headerTrigger.attributes('aria-expanded')).toBe('true')

    await wrapper.setProps({
      running: false,
      block: makeBlock({
        items: [
          { key: 'classify', title: '判断活动类型', status: 'COMPLETED' },
          { key: 'organize', title: '整理活动内容', status: 'COMPLETED' },
        ],
      }),
    })

    expect(headerTrigger.attributes('aria-expanded')).toBe('false')
  })

  it('respects user manual override within an episode and resets when episodeKey changes', async () => {
    const wrapper = mount(AgentUIProcessBlock, {
      props: { block: makeBlock(), running: true, episodeKey: 'ep-1' },
    })
    const headerTrigger = wrapper.get('button')
    expect(headerTrigger.attributes('aria-expanded')).toBe('true')

    // User manually collapses while running; subsequent step updates must not re-open it.
    await headerTrigger.trigger('click')
    expect(headerTrigger.attributes('aria-expanded')).toBe('false')

    await wrapper.setProps({
      block: makeBlock({
        items: [
          { key: 'classify', title: '判断活动类型', status: 'COMPLETED' },
          { key: 'organize', title: '整理活动内容', status: 'COMPLETED' },
          { key: 'evaluate', title: '评估记录质量', status: 'RUNNING' },
        ],
      }),
    })
    expect(headerTrigger.attributes('aria-expanded')).toBe('false')

    // User manually expands while running; finishing must not force-collapse it.
    await headerTrigger.trigger('click')
    expect(headerTrigger.attributes('aria-expanded')).toBe('true')

    await wrapper.setProps({ running: false })
    expect(headerTrigger.attributes('aria-expanded')).toBe('true')

    // New episode resets user override back to automatic policy.
    await wrapper.setProps({ episodeKey: 'ep-2', running: false })
    expect(headerTrigger.attributes('aria-expanded')).toBe('false')

    await wrapper.setProps({ episodeKey: 'ep-3', running: true })
    expect(headerTrigger.attributes('aria-expanded')).toBe('true')
  })

  it('applies text-shimmer only to RUNNING step titles and toggles per-step description disclosure', async () => {
    const wrapper = mount(AgentUIProcessBlock, {
      props: { block: makeBlock(), running: true, episodeKey: 'ep-1' },
    })

    const rows = wrapper.findAll('ol > li')
    expect(rows).toHaveLength(2)

    // Step without description is static text (no nested button) and not shimmering.
    const staticRow = rows[0]!
    expect(staticRow.find('button').exists()).toBe(false)
    expect(staticRow.find('.text-shimmer').exists()).toBe(false)

    // Step with description has shimmering title when RUNNING and nested collapsible trigger.
    const detailRow = rows[1]!
    const shimmer = detailRow.find('.text-shimmer')
    expect(shimmer.exists()).toBe(true)
    expect(shimmer.text()).toBe('整理活动内容')

    const stepTrigger = detailRow.get('button')
    expect(stepTrigger.attributes('aria-expanded')).toBe('false')
    const detailPanel = detailRow.get('p').element.closest('[data-state]')
    expect(detailPanel?.getAttribute('data-state')).toBe('closed')

    await stepTrigger.trigger('click')
    expect(stepTrigger.attributes('aria-expanded')).toBe('true')
    expect(detailPanel?.getAttribute('data-state')).toBe('open')
    expect(detailRow.text()).toContain('正在抽取客户沟通要点与后续待办。')
  })

  it('shows 失败 · elapsed in danger with a red cross on a failed step and keeps the cancelled cross muted', () => {
    const { rows } = mountRows([
      { key: 'timeout', title: '查询回款记录', status: 'FAILED', description: '这一步没有查完。', elapsed_ms: 1200 },
      { key: 'no_elapsed', title: '查询合同', status: 'FAILED', description: '模型提名失败：没有回应。' },
      { key: 'cancelled', title: '未完成的查询', status: 'CANCELLED' },
      { key: 'done', title: '判断活动类型', status: 'COMPLETED', elapsed_ms: 3200 },
      { key: 'fast', title: '读取口径规则', status: 'COMPLETED', elapsed_ms: 320 },
      { key: 'boundary', title: '聚合', status: 'COMPLETED', elapsed_ms: 1000 },
    ])

    expect(metaOf(0, rows)?.text()).toBe('失败 · 1.2s')
    expect(metaOf(0, rows)?.classes()).toContain('text-tone-danger')
    // The failed and the cancelled step draw the same cross icon.
    expect(iconPathsOf(0, rows)).toEqual(iconPathsOf(2, rows))
    expect(iconPathsOf(0, rows)).not.toEqual(iconPathsOf(3, rows))
    expect(rows[0]?.get('[data-agent-ui-step-icon] svg').classes()).toContain('text-tone-danger')

    expect(metaOf(1, rows)?.text()).toBe('失败')
    expect(metaOf(2, rows)?.text()).toBe('已取消')
    expect(rows[2]?.get('[data-agent-ui-step-icon] svg').classes()).toContain('text-muted-foreground')
    expect(metaOf(3, rows)?.text()).toBe('3.2s')
    expect(metaOf(4, rows)?.text()).toBe('320ms')
    expect(metaOf(5, rows)?.text()).toBe('1.0s')
  })

  it('ranks 权限裁剪 over 结果截断 over elapsed in the step meta', () => {
    const { rows } = mountRows([
      { key: 'clipped', title: '查询回款记录', status: 'COMPLETED', elapsed_ms: 1200, calls: [makeCall({ scope_clipped: true, scope_clip_reason: '只统计你负责的记录' })] },
      { key: 'truncated', title: '查询活动', status: 'COMPLETED', elapsed_ms: 1200, calls: [makeCall({ truncated: true })] },
      { key: 'legacy', title: '查询合同', status: 'COMPLETED', elapsed_ms: 1200, clipped: true },
      { key: 'both', title: '并行查询', status: 'COMPLETED', elapsed_ms: 1200, calls: [makeCall({ truncated: true }), makeCall({ scope_clipped: true })] },
    ])

    expect(metaOf(0, rows)?.text()).toBe('已裁剪')
    expect(metaOf(0, rows)?.classes()).toContain('text-tone-warning')
    expect(metaOf(1, rows)?.text()).toBe('已截断')
    expect(metaOf(1, rows)?.classes()).toContain('text-muted-foreground')
    expect(metaOf(2, rows)?.text()).toBe('已截断')
    expect(metaOf(3, rows)?.text()).toBe('已裁剪')
  })

  it('keeps the meta the host gives for a step, as the live stage card does', () => {
    const { rows } = mountRows(
      [{ key: 'classify', title: '判断活动类型', status: 'FAILED', elapsed_ms: 1200 }],
      { classify: { text: '1.2s · 评分 92', tone: 'brand' } }
    )
    expect(metaOf(0, rows)?.text()).toBe('1.2s · 评分 92')
    expect(metaOf(0, rows)?.classes()).toContain('text-brand')
  })

  it('expands a step with calls into structured call detail and keeps the description panel without calls', async () => {
    const { wrapper } = mountRows([
      {
        key: 'query',
        title: '查询回款记录',
        status: 'COMPLETED',
        elapsed_ms: 6300,
        calls: [
          makeCall({ scope_clipped: true, scope_clip_reason: '只统计你负责的记录', truncated: true }),
          makeCall({ tool: 'unknown_tool', status: 'FAILED', error_message: '这一步查询超时', error_code: 'UPSTREAM_TIMEOUT', elapsed_ms: 3000, hits: null, retried: true, source: '', conditions: [] }),
          makeCall({ tool: 'lookup_knowledge', status: 'COMPLETED', hits: 0, empty: true, elapsed_ms: 42, source: '', conditions: undefined }),
        ],
      },
      { key: 'organize', title: '整理活动内容', status: 'RUNNING', description: '正在抽取客户沟通要点与后续待办。' },
    ])
    const rows = wrapper.findAll('ol > li')
    const queryRow = rows[0]!

    // No description, yet the step opens because it has calls.
    expect(queryRow.find('[data-agent-ui-call-detail]').exists()).toBe(true)
    await queryRow.get('button').trigger('click')
    expect(queryRow.get('button').attributes('aria-expanded')).toBe('true')

    const calls = queryRow.findAll('[data-agent-ui-call]')
    expect(calls).toHaveLength(3)

    // Permission clipping is the amber badge with its reason; truncation is the muted one.
    expect(calls[0]?.get('[data-tone="warning"]').text()).toBe('已裁剪')
    expect(calls[0]?.get('[data-tooltip-content]').text()).toBe('只统计你负责的记录')
    expect(calls[0]?.get('[data-tone="neutral"]').text()).toBe('已截断')
    expect(rowValues(calls[0]!)).toEqual({
      来源: '回款记录', 条件: '时间：2026-12-01 ~ 12-16范围：仅本人', 命中: '12 条', 耗时: '3.2s', 结果: '完成',
    })
    // Several conditions each get their own line.
    const conditionCell = calls[0]?.findAll('dd')[1]
    expect(conditionCell?.classes()).toContain('grid')
    expect(conditionCell?.findAll('span').map((line) => line.text())).toEqual(['时间：2026-12-01 ~ 12-16', '范围：仅本人'])

    // A failed call names its reason and code in danger tone; an unknown tool keeps its raw name.
    expect(calls[1]?.text()).toContain('unknown_tool')
    expect(rowValues(calls[1]!)).toEqual({ 耗时: '3.0s', 结果: '失败：这一步查询超时（UPSTREAM_TIMEOUT）' })
    expect(calls[1]?.findAll('dd')[1]?.classes()).toContain('text-tone-danger')
    expect(calls[1]?.get('[data-tone="neutral"]').text()).toBe('已重试')
    expect(calls[1]?.text()).not.toContain('来源')

    // An authoritative empty result reads 没有数据; sub-second timings stay in milliseconds.
    expect(rowValues(calls[2]!)).toEqual({ 命中: '没有数据', 耗时: '42ms', 结果: '完成' })

    // A step without calls still shows the server's description text.
    expect(rows[1]?.find('[data-agent-ui-call-detail]').exists()).toBe(false)
    expect(rows[1]?.get('p').text()).toBe('正在抽取客户沟通要点与后续待办。')
  })
})
