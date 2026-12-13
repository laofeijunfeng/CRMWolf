import { mkdir } from 'node:fs/promises'
import path from 'node:path'
import { expect, test, type Locator, type Page } from '@playwright/test'
import { ConversationReplySchema, ConversationViewSchema } from '../../src/schemas/assistant-contracts'

// Real /assistant BI surface acceptance across 4 breakpoints (S1-S5) with Zod-validated protocol fixtures.
const AT = '2026-10-29T09:00:00'

const BREAKPOINTS = [
  { name: 'mobile-375x812', width: 375, height: 812 },
  { name: 'tablet-768x1024', width: 768, height: 1024 },
  { name: 'laptop-1024x768', width: 1024, height: 768 },
  { name: 'desktop-1440x900', width: 1440, height: 900 },
] as const

function makeProvenance(overrides: {
  metric_definition?: string
  scope_label?: string
  scope_clipped?: boolean
  scope_clip_reason?: string | null
  verify_route?: { name: string; query: Record<string, string> }
} = {}) {
  return {
    metric_definition: overrides.metric_definition ?? '按合同签署日期统计签约总额',
    time_window: {
      start: '2026-07-01',
      end: '2026-09-30',
      label: '2026 Q3',
      grain: 'quarter' as const,
    },
    scope_label: overrides.scope_label ?? '华东大区',
    scope_clipped: overrides.scope_clipped ?? false,
    scope_clip_reason: overrides.scope_clip_reason ?? null,
    verify_route: overrides.verify_route ?? {
      name: 'Contracts',
      query: { signed_from: '2026-07-01', signed_to: '2026-09-30' },
    },
  }
}

function makeBiSuiteConversation(version = 5, refinedLabel?: string) {
  return ConversationViewSchema.parse({
    public_id: 'asc_bi_accept',
    version,
    focused_task: null,
    pending_choice: null,
    has_pending_request: false,
    older_cursor: null,
    messages: [
      {
        id: 'acm_s1:user',
        role: 'user',
        text: '看看本季度签约总额和回款率',
        at: AT,
        task: null,
        boundary: null,
        outcome: null,
        ui: null,
      },
      {
        id: 'acm_s1:reply',
        role: 'assistant',
        text: '2026 Q3 签约与回款核心指标如下。',
        at: AT,
        task: null,
        boundary: null,
        outcome: null,
        ui: {
          schema_version: 'crm.agent.ui.v1',
          message_id: 101,
          turn_id: 'acm_s1:reply',
          role: 'assistant',
          state: 'final',
          blocks: [
            {
              id: 'b_s1_metrics',
              type: 'metric_group',
              metrics: [
                {
                  key: 'signed_amount',
                  label: '签约总额',
                  value: { kind: 'money', value: 1280000, display: '¥1,280,000.00' },
                  change: { kind: 'number', value: 15.2, display: '+15.2%' },
                },
                {
                  key: 'collection_rate',
                  label: '回款率',
                  value: { kind: 'number', value: 78.5, display: '78.5%' },
                  change: { kind: 'number', value: -4.1, display: '-4.1%' },
                },
                {
                  key: 'contract_count',
                  label: '签约合同数',
                  value: { kind: 'number', value: 24, display: '24 份' },
                },
              ],
              provenance: makeProvenance(),
            },
          ],
          suggested_actions: [],
          metadata: { display: 'MESSAGE', route: 'WORKFLOW', accessibility_label: 'S1 签约与回款 KPI' },
        },
      },
      {
        id: 'acm_s2:reply',
        role: 'assistant',
        text: '近三月签约趋势与各负责人拆分如下。',
        at: AT,
        task: null,
        boundary: null,
        outcome: null,
        ui: {
          schema_version: 'crm.agent.ui.v1',
          message_id: 102,
          turn_id: 'acm_s2:reply',
          role: 'assistant',
          state: 'final',
          blocks: [
            {
              id: 'b_s2_ctx',
              type: 'analysis_context',
              context_id: 'ctx_bi_s3',
              subject: refinedLabel ?? '合同签约',
              items: [
                { target: 'time_window', key: 'period', label: '时间', display: '2026 Q3', origin: 'inherited' },
                { target: 'filter', key: 'region', label: '区域', display: '华东', origin: 'current' },
              ],
            },
            {
              id: 'b_s2_line',
              type: 'chart',
              chart_type: 'line',
              title: '月度签约趋势',
              unit: '元',
              points: [
                { key: '2026-07-01', label: '2026-07' },
                { key: '2026-08-01', label: '2026-08' },
                { key: '2026-09-01', label: '2026-09' },
              ],
              series: [
                {
                  key: 'signed_amount',
                  label: '签约额',
                  role: 'primary',
                  values: [
                    { kind: 'money', value: 360000, display: '¥360,000' },
                    { kind: 'money', value: 420000, display: '¥420,000' },
                    { kind: 'money', value: 500000, display: '¥500,000' },
                  ],
                },
              ],
              provenance: makeProvenance({ metric_definition: '按月统计合同签约额趋势' }),
            },
            {
              id: 'b_s3_bar',
              type: 'chart',
              chart_type: 'bar',
              title: refinedLabel ? `各负责人签约额（${refinedLabel}）` : '各负责人签约额对比',
              unit: '元',
              categories: [
                { key: 'u_1', label: '张明', drilldown_action_id: 'refine_owner_u1' },
                { key: 'u_2', label: '李华', drilldown_action_id: 'refine_owner_u2' },
              ],
              series: [
                {
                  key: 'current',
                  label: '本季度',
                  role: 'primary',
                  values: [
                    { kind: 'money', value: 720000, display: '¥720,000' },
                    { kind: 'money', value: 560000, display: '¥560,000' },
                  ],
                },
                {
                  key: 'previous',
                  label: '上季度',
                  role: 'comparison',
                  comparison_kind: 'previous_period',
                  values: [
                    { kind: 'money', value: 640000, display: '¥640,000' },
                    { kind: 'money', value: 470000, display: '¥470,000' },
                  ],
                },
              ],
              provenance: makeProvenance({
                scope_label: '已按权限收敛至个人数据',
                scope_clipped: true,
                scope_clip_reason: '当前角色仅可查看本人负责的合同',
              }),
              drilldown_action_template: { label: '按负责人下钻', dimension: 'owner' },
            },
            {
              id: 'b_s4_table',
              type: 'table',
              caption: '重点客户回款排行',
              columns: [
                { key: 'customer', label: '客户', align: 'left' },
                { key: 'paid_amount', label: '回款金额', align: 'right' },
              ],
              rows: [
                {
                  id: 'row_1',
                  cells: [
                    {
                      column_key: 'customer',
                      value: { kind: 'text', value: '星辰科技', display: '星辰科技' },
                      entity_ref: {
                        ref_id: 'ref_cus_1',
                        resource: 'customer',
                        public_id: `cus_${'a'.repeat(32)}`,
                        display_name: '星辰科技',
                        result_set_id: null,
                      },
                    },
                    {
                      column_key: 'paid_amount',
                      value: { kind: 'money', value: 480000, display: '¥480,000.00' },
                    },
                  ],
                },
              ],
              provenance: makeProvenance({
                metric_definition: '按回款日期统计已确认回款排行',
                verify_route: { name: 'Contracts', query: { signed_from: '2026-07-01', signed_to: '2026-09-30' } },
              }),
            },
          ],
          suggested_actions: [
            {
              type: 'query_refinement',
              action_id: 'refine_compare_q2',
              label: '环比上季度',
            },
          ],
          metadata: { display: 'MESSAGE', route: 'WORKFLOW', accessibility_label: 'S2-S4 BI 分析结果' },
        },
      },
    ],
  })
}

function makeClarifyConversation(resolved: boolean) {
  const clarifyBlock = {
    id: 'b_s5_clarify',
    type: 'interaction' as const,
    interaction_id: 'clarify_metric_01',
    interaction_type: 'choice' as const,
    business_action: 'bi_clarify' as const,
    state: resolved ? ('READ_ONLY' as const) : ('ACTIVE' as const),
    prompt: '您想按哪个金额口径统计？',
    hint: '请选择统计口径',
    selection_mode: 'single' as const,
    min_selections: 1,
    max_selections: 1,
    submit_on_select: !resolved,
    submit_action_id: resolved ? null : 'clarify_metric_01',
    fields: [],
    disposition_items: [],
    facts: [],
    allow_cancel: false,
    submit_label: '确认',
    options: [
      { value: 'signed_amount', label: '合同签约额', disabled: false },
      { value: 'paid_amount', label: '实际回款额', disabled: false },
    ],
  }

  const messages = [
    {
      id: 'acm_s5:user',
      role: 'user' as const,
      text: '看看本季度金额',
      at: AT,
      task: null,
      boundary: null,
      outcome: null,
      ui: null,
    },
    {
      id: 'acm_s5:clarify',
      role: 'assistant' as const,
      text: '请先确认金额口径。',
      at: AT,
      task: null,
      boundary: null,
      outcome: null,
      ui: {
        schema_version: 'crm.agent.ui.v1' as const,
        message_id: 201,
        turn_id: 'acm_s5:clarify',
        role: 'assistant' as const,
        state: 'final' as const,
        blocks: [clarifyBlock],
        suggested_actions: [],
        metadata: { display: 'MESSAGE' as const, route: 'WORKFLOW' as const, accessibility_label: '请选择统计口径' },
      },
    },
  ]

  if (resolved) {
    messages.push({
      id: 'acm_s5:resolved',
      role: 'assistant' as const,
      text: '已按实际回款额口径统计 2026 Q3 回款结果。',
      at: AT,
      task: null,
      boundary: null,
      outcome: null,
      ui: {
        schema_version: 'crm.agent.ui.v1' as const,
        message_id: 202,
        turn_id: 'acm_s5:resolved',
        role: 'assistant' as const,
        state: 'final' as const,
        blocks: [
          {
            id: 'b_s5_result',
            type: 'metric_group' as const,
            metrics: [
              {
                key: 'paid_amount',
                label: '实际回款额',
                value: { kind: 'money' as const, value: 960000, display: '¥960,000.00' },
              },
            ],
            provenance: makeProvenance({ metric_definition: '按回款日期统计已确认回款总额' }),
          },
        ],
        suggested_actions: [],
        metadata: { display: 'MESSAGE' as const, route: 'WORKFLOW' as const, accessibility_label: '实际回款额结果' },
      },
    })
  }

  return ConversationViewSchema.parse({
    public_id: 'asc_bi_s5',
    version: resolved ? 8 : 7,
    focused_task: null,
    pending_choice: null,
    has_pending_request: false,
    older_cursor: null,
    messages,
  })
}

async function assertControlNotOccluded(locator: Locator): Promise<void> {
  await locator.scrollIntoViewIfNeeded()
  await expect(locator).toBeVisible()
  const ok = await locator.evaluate((el) => {
    const rect = el.getBoundingClientRect()
    if (rect.width <= 0 || rect.height <= 0) return false
    if (rect.left < -1 || rect.right > window.innerWidth + 1) return false
    const cx = rect.left + rect.width / 2
    const cy = rect.top + rect.height / 2
    const hit = document.elementFromPoint(cx, cy)
    return hit !== null && (hit === el || el.contains(hit) || hit.contains(el))
  })
  expect(ok).toBe(true)
}

async function installBootstrapRoutes(
  page: Page,
  handlers: {
    getConversation: () => unknown
    onRefinement?: (body: Record<string, unknown>) => unknown
    onClarification?: (body: Record<string, unknown>) => unknown
  },
) {
  await page.addInitScript(() => {
    localStorage.setItem('token', 'ui.fixture.not-a-credential')
    document.documentElement.classList.remove('dark')
  })
  await page.emulateMedia({ colorScheme: 'light', reducedMotion: 'reduce' })
  await page.route('**/api/v1/**', async (route) => {
    const req = route.request()
    const pathname = new URL(req.url()).pathname
    let body: unknown = null

    if (pathname.endsWith('/teams/user-teams')) {
      body = {
        teams: [{ id: 1, name: '华东销售团队', code: 'EAST', owner_id: 'u_1', created_at: AT }],
        current_team_id: 1,
      }
    } else if (pathname.endsWith('/auth/me')) {
      body = { id: 2, name: '张明', email: 'zhangming@example.invalid', status: 'ACTIVE', created_at: AT, updated_at: AT }
    } else if (pathname.endsWith('/pending-count')) {
      body = { count: 0 }
    } else if (pathname.endsWith('/auth/me/roles')) {
      body = []
    } else if (pathname.endsWith('/auth/me/permissions')) {
      const perms = [
        { id: 1, code: 'contract:view:all', name: '查看全部合同', resource: 'contract', action: 'view', scope: 'all', description: null },
        { id: 2, code: 'customer:view:all', name: '查看全部客户', resource: 'customer', action: 'view', scope: 'all', description: null },
        { id: 3, code: 'opportunity:view:all', name: '查看全部商机', resource: 'opportunity', action: 'view', scope: 'all', description: null },
        { id: 4, code: 'payment:view:all', name: '查看全部回款', resource: 'payment', action: 'view', scope: 'all', description: null },
      ]
      body = { permissions: perms, total: perms.length, cached: false }
    } else if (pathname.endsWith('/assistant/conversation/open') || pathname.endsWith('/assistant/conversation')) {
      body = handlers.getConversation()
    } else if (pathname.endsWith('/assistant/conversation/refinement') && handlers.onRefinement) {
      const payload = (req.postDataJSON() ?? {}) as Record<string, unknown>
      body = handlers.onRefinement(payload)
    } else if (pathname.endsWith('/assistant/conversation/clarification') && handlers.onClarification) {
      const payload = (req.postDataJSON() ?? {}) as Record<string, unknown>
      body = handlers.onClarification(payload)
    } else if (pathname.includes('/contracts')) {
      body = { items: [], total: 0, page: 1, page_size: 20 }
    }

    return route.fulfill({
      status: body === null ? 404 : 200,
      contentType: 'application/json',
      body: JSON.stringify(body),
    })
  })
}

for (const bp of BREAKPOINTS) {
  test(`BI acceptance layout, tabular-nums, clipped scope, and controls at ${bp.name}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width: bp.width, height: bp.height })
    const initial = makeBiSuiteConversation(5)
    await installBootstrapRoutes(page, { getConversation: () => initial })

    await page.goto('/assistant')
    await expect(page.locator('[data-agent-ui-metric-group]')).toBeVisible()
    await expect(page.locator('[data-agent-ui-analysis-context]')).toBeVisible()
    await expect(page.locator('[data-agent-ui-chart="line"]')).toBeVisible()
    await expect(page.locator('[data-agent-ui-chart="bar"]')).toBeVisible()
    await expect(page.locator('[data-agent-ui-table]')).toBeVisible()

    // Zero horizontal overflow at viewport width.
    const overflow = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
    }))
    expect(overflow.scrollWidth).toBeLessThanOrEqual(overflow.clientWidth)

    // AnalysisContextBar distinguishes inherited vs current chips.
    await expect(page.locator('[data-analysis-context-chip][data-origin="inherited"]')).toHaveCount(1)
    await expect(page.locator('[data-analysis-context-chip][data-origin="current"]')).toHaveCount(1)

    // Metric values & provenance time window use tabular-nums.
    const metricVariant = await page
      .locator('[data-agent-ui-metric-group] dd')
      .first()
      .evaluate((el) => getComputedStyle(el).fontVariantNumeric)
    expect(metricVariant).toContain('tabular-nums')

    const windowVariant = await page
      .locator('[data-provenance-window]')
      .first()
      .evaluate((el) => getComputedStyle(el).fontVariantNumeric)
    expect(windowVariant).toContain('tabular-nums')

    // Amber/warning scope_clipped badge with reason tooltip.
    const clippedScope = page.locator('[data-provenance-scope][data-scope-clipped="true"]').first()
    await expect(clippedScope).toBeVisible()
    await expect(clippedScope).toHaveClass(/text-warning/)
    await expect(clippedScope).toHaveAttribute('title', /当前角色仅可查看本人负责的合同/)

    // Key interactive controls are visible, within viewport, and non-occluded.
    await assertControlNotOccluded(page.getByRole('button', { name: '环比上季度' }))
    await assertControlNotOccluded(page.locator('[data-chart-drilldown-key="u_1"]'))
    await assertControlNotOccluded(page.locator('[data-provenance-verify]').first())

    // Scroll to S3 bar chart + AnalysisContextBar and capture screenshot evidence.
    await page.locator('[data-agent-ui-chart="bar"]').scrollIntoViewIfNeeded()
    const evidenceDir = process.env.CRM_280_EVIDENCE_DIR
    if (evidenceDir) {
      await mkdir(evidenceDir, { recursive: true })
      await page.screenshot({
        path: path.join(evidenceDir, `bi-acceptance-${bp.width}x${bp.height}.png`),
        fullPage: false,
      })
    } else {
      await page.screenshot({ path: testInfo.outputPath(`bi-acceptance-${bp.width}x${bp.height}.png`), fullPage: false })
    }
  })
}

test('BI refinement action, chart drilldown, and verify-route navigation', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  let current = makeBiSuiteConversation(5)
  const refinementCalls: Record<string, unknown>[] = []

  await installBootstrapRoutes(page, {
    getConversation: () => current,
    onRefinement: (body) => {
      refinementCalls.push(body)
      const actionId = String(body.action_id ?? '')
      const nextVersion = current.version + 1
      current = makeBiSuiteConversation(nextVersion, actionId === 'refine_compare_q2' ? '已环比上季度' : '已下钻张明')
      return ConversationReplySchema.parse({ conversation: current, submission: null })
    },
  })

  await page.goto('/assistant')
  await expect(page.locator('[data-agent-ui-chart="bar"]')).toBeVisible()

  // 1. QueryRefinementAction
  await page.getByRole('button', { name: '环比上季度' }).click()
  await expect.poll(() => refinementCalls.length).toBe(1)
  expect(refinementCalls[0]).toMatchObject({ action_id: 'refine_compare_q2', expected_version: 5 })
  await expect(page.locator('[data-chart-title]').filter({ hasText: '已环比上季度' })).toBeVisible()

  // 2. Chart drilldown
  await page.locator('[data-chart-drilldown-key="u_1"]').click()
  await expect.poll(() => refinementCalls.length).toBe(2)
  expect(refinementCalls[1]).toMatchObject({ action_id: 'refine_owner_u1', expected_version: 6 })
  await expect(page.locator('[data-chart-title]').filter({ hasText: '已下钻张明' })).toBeVisible()

  // 3. Verify-route navigation to /contracts
  await page.locator('[data-provenance-verify]').first().click()
  await expect(page).toHaveURL(/\/contracts\?signed_from=2026-07-01&signed_to=2026-09-30/)
})

test('S5 bi_clarify submission and reload READ_ONLY freeze', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  let resolved = false
  const clarifyCalls: Record<string, unknown>[] = []

  await installBootstrapRoutes(page, {
    getConversation: () => makeClarifyConversation(resolved),
    onClarification: (body) => {
      clarifyCalls.push(body)
      resolved = true
      return ConversationReplySchema.parse({
        conversation: makeClarifyConversation(true),
        submission: null,
      })
    },
  })

  await page.goto('/assistant')
  await expect(page.getByText('您想按哪个金额口径统计？')).toBeVisible()

  const paidOption = page.locator('.agent-ui-interaction [role="radio"]', { hasText: '实际回款额' })
  await expect(paidOption).toBeEnabled()
  await paidOption.click()

  await expect.poll(() => clarifyCalls.length).toBe(1)
  expect(clarifyCalls[0]).toMatchObject({
    submit_action_id: 'clarify_metric_01',
    value: 'paid_amount',
    expected_version: 7,
  })
  await expect(page.locator('[data-agent-ui-metric-group]')).toContainText('¥960,000.00')

  // Reload page: persisted historical bi_clarify must be frozen in READ_ONLY state.
  await page.reload()
  await expect(page.locator('[data-agent-ui-metric-group]')).toContainText('¥960,000.00')

  await expect(page.getByText('您想按哪个金额口径统计？')).toBeVisible()
  await expect(page.getByRole('status', { name: '历史' })).toBeVisible()
  await expect(page.locator('.agent-ui-interaction [role="radio"]')).toHaveCount(0)
  expect(clarifyCalls).toHaveLength(1)
})
