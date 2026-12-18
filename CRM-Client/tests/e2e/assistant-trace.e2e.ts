import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test, type Page, type Route } from '@playwright/test'

/**
 * Real /assistant page, with CRM calls intercepted.
 * Proves a stored read-only answer shows what its turn queried step by step, and that 「这一轮的记录」 opens the trace drawer.
 */
const evidence = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../.xwing-task/crmwolf/evidence')
const at = '2026-12-18T10:00:00'
const userText = '本月回款率为什么降了，哪些客户拖了后腿'
const answerText = '回款率降了，主要是因为三家客户这个月还没有回款。'
const traceTimeout = '这一步查询超时'

const viewports = [
  { name: 'desktop', width: 1440, height: 900 },
  { name: 'narrow', width: 375, height: 812 }
] as const

const reanswers = [
  { type: 'reanswer', action_id: 'reanswer:again', label: '再答一次', mode: 'again' },
  { type: 'reanswer', action_id: 'reanswer:detailed', label: '更详细', mode: 'detailed' },
  { type: 'reanswer', action_id: 'reanswer:brief', label: '更简短', mode: 'brief' }
]

const processBlock = {
  id: 'b_process',
  type: 'process',
  title: '查了什么',
  summary: '共 3 步',
  elapsed_ms: 35100,
  items: [
    {
      key: 'query',
      title: '并行查询 2 项数据',
      status: 'COMPLETED',
      elapsed_ms: 3000,
      calls: [
        {
          tool: 'query_records', source: '回款记录', conditions: ['时间：2026-12-01 ~ 12-18', '范围：仅本人'],
          status: 'COMPLETED', elapsed_ms: 1200, hits: 12, scope_clipped: true, scope_clip_reason: '只统计你负责的记录'
        },
        {
          tool: 'aggregate', source: '回款记录', conditions: ['时间：2026-12-01 ~ 12-18'],
          status: 'COMPLETED', elapsed_ms: 1500, hits: 1
        }
      ]
    },
    {
      key: 'knowledge',
      title: '查团队知识',
      status: 'FAILED',
      elapsed_ms: 30000,
      calls: [
        {
          tool: 'lookup_knowledge', source: '团队知识', conditions: ['关键词：回款率下降'], status: 'FAILED',
          elapsed_ms: 30000, hits: null, error_code: 'UPSTREAM_TIMEOUT', error_message: traceTimeout, retried: true
        }
      ]
    },
    {
      key: 'answer',
      title: '整理回答',
      status: 'COMPLETED',
      elapsed_ms: 2100,
      description: '按客户列出拖了后腿的回款。'
    }
  ]
}

const knowledgeCall = (attempt: number, elapsedMs: number) => ({
  tool: 'lookup_knowledge', call_index: 0, attempt, arguments_summary: '{"query":"回款率 下降 原因"}',
  source: '团队知识', conditions: ['关键词：回款率下降'], verify_route: null, status: 'FAILED', elapsed_ms: elapsedMs,
  hits: null, empty: false, clipped: false, scope_clipped: false, scope_clip_reason: null,
  error_code: 'UPSTREAM_TIMEOUT', error_message: traceTimeout
})

const entryTrace = {
  entry_id: 'acm_trace',
  outcome: 'answer',
  outcome_reason: null,
  created_time: at,
  elapsed_ms: 35100,
  attempts: 1,
  invalid_steps: 0,
  steps: [
    {
      step: 1, title: '并行查询 2 项数据', status: 'COMPLETED', description: null, elapsed_ms: 3000, model_ms: 300, tool_ms: 2700, rejected: false,
      calls: [
        {
          tool: 'query_records', call_index: 0, attempt: 1, arguments_summary: '{"resource":"payment_record","filters":["paid_time","owner"]}',
          source: '回款记录', conditions: ['时间：2026-12-01 ~ 12-18', '范围：仅本人'], verify_route: 'PaymentRecords', status: 'COMPLETED',
          elapsed_ms: 1200, hits: 12, empty: false, clipped: false, scope_clipped: true, scope_clip_reason: '只统计你负责的记录',
          error_code: null, error_message: null
        },
        {
          tool: 'aggregate', call_index: 1, attempt: 1, arguments_summary: '{"metric":"payment_rate"}',
          source: '回款记录', conditions: ['时间：2026-12-01 ~ 12-18'], verify_route: null, status: 'COMPLETED',
          elapsed_ms: 1500, hits: 1, empty: false, clipped: false, scope_clipped: false, scope_clip_reason: null,
          error_code: null, error_message: null
        }
      ],
      model_calls: [{ stage: 'nominate', model: 'glm-4.6', duration_ms: 300, result: 'success', code: null }]
    },
    {
      step: 2, title: '查团队知识', status: 'FAILED', description: null, elapsed_ms: 30000, model_ms: 200, tool_ms: 29800, rejected: false,
      calls: [knowledgeCall(1, 29800), knowledgeCall(2, 100)],
      model_calls: [{ stage: 'nominate', model: 'glm-4.6', duration_ms: 200, result: 'success', code: null }]
    },
    {
      step: 3, title: '整理回答', status: 'COMPLETED', description: '按客户列出拖了后腿的回款。', elapsed_ms: 2100, model_ms: 2100, tool_ms: 0,
      rejected: false, calls: [],
      model_calls: [
        { stage: 'answer', model: 'glm-4.6', duration_ms: 2100, result: 'error', code: 'MODEL_OUTPUT_INVALID' },
        { stage: 'answer', model: 'glm-4.6', duration_ms: 0, result: 'success', code: null }
      ]
    }
  ],
  // Flattened by the server for 「模型调用」; each record names its step.
  model_calls: [
    { step: 1, stage: 'nominate', model: 'glm-4.6', duration_ms: 300, result: 'success', code: null },
    { step: 2, stage: 'nominate', model: 'glm-4.6', duration_ms: 200, result: 'success', code: null },
    { step: 3, stage: 'answer', model: 'glm-4.6', duration_ms: 2100, result: 'error', code: 'MODEL_OUTPUT_INVALID' },
    { step: 3, stage: 'answer', model: 'glm-4.6', duration_ms: 0, result: 'success', code: null }
  ],
  previous: []
}

function envelope(blocks: ReadonlyArray<Record<string, unknown>>) {
  return {
    schema_version: 'crm.agent.ui.v1',
    message_id: 40,
    turn_id: 'acm_trace',
    role: 'assistant',
    state: 'final',
    blocks,
    suggested_actions: reanswers,
    metadata: { display: 'MESSAGE', route: 'QUERY', accessibility_label: '销售助手回答' }
  }
}

function conversation(messages: ReadonlyArray<Record<string, unknown>>) {
  return {
    public_id: 'asc_trace',
    version: 3,
    focused_task: null,
    pending_choice: null,
    has_pending_request: false,
    older_cursor: null,
    messages
  }
}

const userMessage = { id: 'acm_trace', role: 'user', text: userText, at, task: null, boundary: null, outcome: null, ui: null }
const answerMessage = {
  id: 'acm_trace:reply', role: 'assistant', text: answerText, at, task: null, boundary: null, outcome: null,
  ui: envelope([
    processBlock,
    { id: 'b_text', type: 'text', format: 'plain', text: answerText }
  ])
}

async function fulfill(route: Route, status: number, body: unknown): Promise<void> {
  await route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
}

/** `traceRequests` collects the entry id and conversation id the page asked for. */
async function install(page: Page, trace: (route: Route) => Promise<void>, traceRequests: string[] = []): Promise<void> {
  await page.addInitScript(() => {
    localStorage.setItem('token', 'ui.fixture.not-a-credential')
  })
  await page.route('**/api/v1/**', async (route) => {
    const url = new URL(route.request().url())
    const pathname = url.pathname
    if (pathname.endsWith('/teams/user-teams')) {
      return fulfill(route, 200, { teams: [{ id: 1, name: '界面验证团队', code: 'UI', owner_id: 'fixture', created_at: at }], current_team_id: 1 })
    }
    if (pathname.endsWith('/auth/me')) {
      return fulfill(route, 200, { id: 2, name: '界面验证', email: 'fixture@example.invalid', status: 'ACTIVE', created_at: at, updated_at: at })
    }
    if (pathname.endsWith('/follow-up-tasks/confirmation-cases/pending-count')) return fulfill(route, 200, { count: 0 })
    if (pathname.endsWith('/auth/me/roles')) return fulfill(route, 200, [])
    if (pathname.endsWith('/auth/me/permissions')) return fulfill(route, 200, { permissions: [], total: 0, cached: false })
    if (pathname.endsWith('/logs/batch') || pathname.endsWith('/logs/beacon')) return fulfill(route, 200, { ok: true })
    if (/\/assistant\/conversation\/entries\/[^/]+\/trace$/.test(pathname)) {
      traceRequests.push(`${pathname}|${url.searchParams.get('conversation_id')}`)
      return trace(route)
    }
    if (pathname.endsWith('/assistant/conversation/open') || (pathname.endsWith('/assistant/conversation') && route.request().method() === 'GET')) {
      return fulfill(route, 200, conversation([userMessage, answerMessage]))
    }
    return fulfill(route, 404, { detail: pathname })
  })
}

async function openAssistant(page: Page, width: number, height: number): Promise<void> {
  await page.setViewportSize({ width, height })
  await page.goto('/assistant')
  await expect(page.getByText(answerText).first()).toBeVisible()
}

async function shoot(page: Page, state: string, viewport: { readonly name: 'desktop' | 'narrow' }): Promise<void> {
  await page.screenshot({ path: path.join(evidence, `trace-${state}-${viewport.name}.png`), animations: 'disabled' })
}

for (const viewport of viewports) {
  test(`stored answer shows each step and opens its trace on ${viewport.name}`, async ({ page }) => {
    const traceRequests: string[] = []
    await install(page, (route) => fulfill(route, 200, entryTrace), traceRequests)
    await openAssistant(page, viewport.width, viewport.height)

    // The stored process block starts collapsed; its failed step already shows 失败 and the elapsed time.
    await page.getByRole('button', { name: /查了什么/ }).click()
    await expect(page.getByText('并行查询 2 项数据').first()).toBeVisible()
    await expect(page.getByText('失败 · 30.0s')).toBeVisible()

    // Step 1: the permission-clipped call carries its source, conditions and hit count.
    await page.getByRole('button', { name: '并行查询 2 项数据', exact: true }).click()
    await expect(page.getByText('已裁剪', { exact: true }).first()).toBeVisible()
    await expect(page.getByText('回款记录').first()).toBeVisible()
    await expect(page.getByText('范围：仅本人').first()).toBeVisible()
    await expect(page.getByText('12 条')).toBeVisible()

    // Step 2: the failed call explains itself and says it was retried.
    await page.getByRole('button', { name: '查团队知识', exact: true }).click()
    await expect(page.getByText(`失败：${traceTimeout}（UPSTREAM_TIMEOUT）`)).toBeVisible()
    await expect(page.getByText('已重试', { exact: true })).toBeVisible()

    for (const label of ['有用', '没用', '复制', '重新回答', '编辑重问', '这一轮的记录']) {
      await expect(page.getByRole('button', { name: label, exact: true })).toBeVisible()
    }
    await shoot(page, 'process', viewport)

    await page.getByRole('button', { name: '这一轮的记录', exact: true }).click()
    const sheet = page.locator('[data-assistant-trace-sheet]')
    await expect(sheet).toBeVisible()
    await expect(sheet).toContainText('这一轮的记录')
    // Exactly one of the two summary lines is on screen: the paper head's on wide viewports, the body's on narrow ones.
    await expect(sheet.getByText('3 步 · 35.1s').filter({ visible: true })).toHaveCount(1)
    await expect(sheet).toContainText('模型调用 4 次')
    await expect(sheet).toContainText('glm-4.6')
    await expect(sheet).toContainText(`第一次失败：${traceTimeout}（UPSTREAM_TIMEOUT）`)
    expect(traceRequests).toEqual(['/api/v1/assistant/conversation/entries/acm_trace/trace|asc_trace'])
    await shoot(page, 'sheet', viewport)
  })

  test(`trace drawer loads, then shows the turn on ${viewport.name}`, async ({ page }) => {
    // Playwright runs on Node 20, which has no Promise.withResolvers; the executor form holds the response back.
    let releaseTrace = (): void => undefined
    const held = new Promise<void>((resolve) => { releaseTrace = resolve })
    await install(page, async (route) => {
      await held
      return fulfill(route, 200, entryTrace)
    })
    await openAssistant(page, viewport.width, viewport.height)

    await page.getByRole('button', { name: '这一轮的记录', exact: true }).click()
    const sheet = page.locator('[data-assistant-trace-sheet]')
    await expect(sheet).toContainText('加载中…')
    await shoot(page, 'sheet-loading', viewport)

    releaseTrace()
    await expect(sheet).toContainText('模型调用 4 次')
  })

  test(`trace drawer explains a failed read and retries on ${viewport.name}`, async ({ page }) => {
    let failed = true
    await install(page, (route) => {
      if (failed) return fulfill(route, 500, { detail: '服务暂时不可用' })
      return fulfill(route, 200, entryTrace)
    })
    await openAssistant(page, viewport.width, viewport.height)

    await page.getByRole('button', { name: '这一轮的记录', exact: true }).click()
    const sheet = page.locator('[data-assistant-trace-sheet]')
    await expect(sheet).toContainText('记录没有取到，请稍后再试。')
    await expect(sheet).toContainText('服务暂时不可用')
    await shoot(page, 'sheet-error', viewport)

    failed = false
    await sheet.getByRole('button', { name: '重试', exact: true }).click()
    await expect(sheet).toContainText('模型调用 4 次')
    await expect(sheet).not.toContainText('记录没有取到')
  })

  test(`trace drawer says when a turn has nothing to look back at on ${viewport.name}`, async ({ page }) => {
    await install(page, (route) => fulfill(route, 200, { ...entryTrace, outcome: null, elapsed_ms: 0, steps: [], attempts: 1 }))
    await openAssistant(page, viewport.width, viewport.height)

    await page.getByRole('button', { name: '这一轮的记录', exact: true }).click()
    const sheet = page.locator('[data-assistant-trace-sheet]')
    await expect(sheet).toContainText('这一轮没有可回看的记录。')
    await shoot(page, 'sheet-empty', viewport)
  })
}
