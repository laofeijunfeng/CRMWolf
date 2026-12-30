import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type * as AssistantApiModule from '@/api/assistant'

const openConversation = vi.hoisted(() => vi.fn())
const getConversation = vi.hoisted(() => vi.fn())
const routerPush = vi.hoisted(() => vi.fn())

vi.mock('vue-router', () => ({
  useRouter: (): { push: typeof routerPush; hasRoute: () => boolean } => ({ push: routerPush, hasRoute: (): boolean => true }),
  useRoute: (): { query: Record<string, string>; params: Record<string, string> } => ({ query: {}, params: {} }),
}))

vi.mock('@/api/assistant', async (importOriginal) => ({
  ...(await importOriginal<typeof AssistantApiModule>()),
  assistantApi: {
    openConversation,
    getConversation,
    retryConversationEntry: vi.fn(),
    resumeConversation: vi.fn(),
  },
  submitInputStream: vi.fn(),
}))

import SalesAssistantChat from '../SalesAssistantChat.vue'
import AssistantTraceStepList from '../AssistantTraceStepList.vue'
import type { ConversationView } from '@/schemas/assistant-contracts'
import type { AgentUIEnvelope } from '@/schemas/agent-contracts'
import type { LoopTraceStep } from '@/schemas/assistantTrace'

const configErrorEnvelope = (isAdmin: boolean): AgentUIEnvelope => ({
  schema_version: 'crm.agent.ui.v1',
  message_id: 1,
  turn_id: 'acm_cfg:reply',
  role: 'assistant',
  state: 'failed',
  blocks: [
    {
      id: 'b_process_1',
      type: 'process',
      title: '分析问题',
      items: [
        { key: 'step_1', title: '分析问题', status: 'FAILED', description: '分析失败：模型协议或参数不兼容', elapsed_ms: 28 },
      ],
    },
    {
      id: 'b_error_1',
      type: 'error',
      code: 'REQUEST_PROTOCOL_ERROR',
      title: '模型协议或参数不兼容',
      message: isAdmin
        ? '当前团队配置的模型接口不接受助手请求格式，请前往「设置 → AI 配置」重新验证或更换兼容模型。本次未写入 CRM。'
        : '当前团队配置的模型接口不接受助手请求格式，请联系团队管理员检查「设置 → AI 配置」。本次未写入 CRM。',
      retryable: false,
      actions: isAdmin
        ? [{ type: 'open_page', action_id: 'open_page:ai_config', label: '前往 AI 配置', page: 'ai_config' }]
        : [],
    },
  ],
  suggested_actions: [],
  metadata: { display: 'MESSAGE', route: 'QUERY', accessibility_label: '模型协议或参数不兼容' },
})

const timeoutNoticeEnvelope = (): AgentUIEnvelope => ({
  schema_version: 'crm.agent.ui.v1',
  message_id: 2,
  turn_id: 'acm_timeout:reply',
  role: 'assistant',
  state: 'final',
  blocks: [
    {
      id: 'b_notice_1',
      type: 'notice',
      tone: 'warning',
      title: '助手响应超时',
      text: '模型服务暂时响应超时，已查到的结果保留，可以重新试试。本次未写入 CRM。',
      actions: [],
    },
  ],
  suggested_actions: [
    { type: 'reanswer', action_id: 'reanswer:acm_timeout:again', label: '重新回答', mode: 'again' },
  ],
  metadata: { display: 'MESSAGE', route: 'QUERY', accessibility_label: '助手响应超时' },
})

const conversationView = (ui: AgentUIEnvelope, id: string): ConversationView => ({
  public_id: 'asc_cfg_1',
  version: 2,
  focused_task: null,
  pending_choice: null,
  has_pending_request: false,
  older_cursor: null,
  messages: [
    {
      id: `${id}:user`,
      role: 'user',
      text: '本月回款率比上月降了多少？',
      at: '2026-12-28T10:00:00',
      task: null,
      boundary: null,
      outcome: null,
      ui: null,
    },
    {
      id: `${id}:reply`,
      role: 'assistant',
      text: '失败',
      at: '2026-12-28T10:00:01',
      task: null,
      boundary: null,
      outcome: null,
      ui,
    },
  ],
})

describe('SalesAssistantChat config failure split and trace labels (CRM-323)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('shows red error card without jump button and only 复制 + 这一轮的记录 for regular sales', async () => {
    openConversation.mockResolvedValue(conversationView(configErrorEnvelope(false), 'acm_cfg'))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()

    expect(wrapper.text()).toContain('模型协议或参数不兼容')
    expect(wrapper.find('[data-agent-error-action="open_page"]').exists()).toBe(false)

    const actionBar = wrapper.get('[data-assistant-reanswer]')
    expect(actionBar.find('[data-assistant-copy]').exists()).toBe(true)
    expect(actionBar.find('[data-assistant-open-trace]').exists()).toBe(true)
    expect(actionBar.find('[data-assistant-feedback="useful"]').exists()).toBe(false)
    expect(actionBar.find('[data-assistant-feedback="not_useful"]').exists()).toBe(false)
    expect(actionBar.find('[data-assistant-edit-reask]').exists()).toBe(false)
    expect(actionBar.text()).not.toContain('重新回答')
    wrapper.unmount()
  })

  it('renders 前往 AI 配置 inside the red error card for admins and navigates to /settings/ai', async () => {
    openConversation.mockResolvedValue(conversationView(configErrorEnvelope(true), 'acm_cfg'))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()

    const jumpBtn = wrapper.get('[data-agent-error-action="open_page"]')
    expect(jumpBtn.text()).toContain('前往 AI 配置')
    await jumpBtn.trigger('click')
    expect(routerPush).toHaveBeenCalledWith('/settings/ai')
    wrapper.unmount()
  })

  it('does not show an empty trace action bar on non-loop WORKFLOW vision protocol errors', async () => {
    const visionError: AgentUIEnvelope = {
      schema_version: 'crm.agent.ui.v1',
      message_id: 3,
      turn_id: 'acm_vision:reply',
      role: 'assistant',
      state: 'failed',
      blocks: [
        {
          id: 'b_error_vision',
          type: 'error',
          code: 'REQUEST_PROTOCOL_ERROR',
          title: '当前模型不支持图片识别',
          message: '请更换支持图片识别的模型，或改用文字描述。本次未写入 CRM。',
          retryable: false,
          actions: [],
        },
      ],
      suggested_actions: [],
      metadata: { display: 'MESSAGE', route: 'WORKFLOW', accessibility_label: '当前模型不支持图片识别' },
    }
    openConversation.mockResolvedValue(conversationView(visionError, 'acm_vision'))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()

    expect(wrapper.text()).toContain('当前模型不支持图片识别')
    expect(wrapper.find('[data-assistant-reanswer]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps full 6-item action row on transient timeout amber notice', async () => {
    openConversation.mockResolvedValue(conversationView(timeoutNoticeEnvelope(), 'acm_timeout'))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()

    expect(wrapper.text()).toContain('助手响应超时')
    const actionBar = wrapper.get('[data-assistant-reanswer]')
    expect(actionBar.find('[data-assistant-feedback="useful"]').exists()).toBe(true)
    expect(actionBar.find('[data-assistant-feedback="not_useful"]').exists()).toBe(true)
    expect(actionBar.find('[data-assistant-copy]').exists()).toBe(true)
    expect(actionBar.find('[data-assistant-edit-reask]').exists()).toBe(true)
    expect(actionBar.find('[data-assistant-open-trace]').exists()).toBe(true)
    expect(actionBar.text()).toContain('重新回答')
    wrapper.unmount()
  })

  it('maps English model call failure codes to Chinese reasons in AssistantTraceStepList', () => {
    const steps: LoopTraceStep[] = [
      {
        step: 1,
        title: '分析问题',
        status: 'FAILED',
        elapsed_ms: 28,
        tool_ms: 0,
        model_ms: 28,
        description: '分析失败：模型协议或参数不兼容',
        rejected: false,
        rejection_code: null,
        calls: [],
        model_calls: [
          { stage: 'judge', model: 'gpt-4o-demo', duration_ms: 28, result: 'error', code: 'REQUEST_PROTOCOL_ERROR' },
          { stage: 'judge', model: 'deepseek-chat', duration_ms: 35, result: 'error', code: 'AUTHENTICATION_ERROR' },
        ],
      },
    ]
    const wrapper = mount(AssistantTraceStepList, { props: { steps } })
    const modelLines = wrapper.findAll('[data-assistant-trace-model-call]').map((el) => el.text())
    expect(modelLines[0]).toContain('gpt-4o-demo')
    expect(modelLines[0]).toContain('28ms')
    expect(modelLines[0]).toContain('失败：模型协议或参数不兼容')
    expect(modelLines[0]).not.toContain('REQUEST_PROTOCOL_ERROR')
    expect(modelLines[1]).toContain('失败：模型认证失败')
    expect(modelLines[1]).not.toContain('AUTHENTICATION_ERROR')
    wrapper.unmount()
  })

  it('renders inline 前往客户动态 on validation error and timeout warning notice, and navigates to customer followup tab or /customers', async () => {
    const customerId = 'cus_1234567890abcdef1234567890abcdef'
    const validationError: AgentUIEnvelope = {
      schema_version: 'crm.agent.ui.v1',
      message_id: 4,
      turn_id: 'acm_val:reply',
      role: 'assistant',
      state: 'failed',
      blocks: [
        {
          id: 'b_process_1',
          type: 'process',
          title: '查了什么',
          summary: '查了 2 步 · 耗时 9.4 秒',
          items: [
            { key: 'loop_1', title: '更新活动草稿', status: 'FAILED', elapsed_ms: 5100 },
            { key: 'loop_2', title: '整理回答', status: 'COMPLETED', elapsed_ms: 0 },
          ],
        },
        {
          id: 'b_error_1',
          type: 'error',
          code: 'MODEL_OUTPUT_INVALID',
          title: '跟进草稿未生成成功（未写入系统）',
          message: '整理这次沟通内容时，模型返回的内容未通过格式校验，本次没有写入系统。原始沟通内容已保留，你可以重新发送一次，或直接前往该客户的「客户动态」手动记录。',
          retryable: true,
          actions: [
            {
              type: 'open_page',
              action_id: `open_page:customer_activities:${customerId}`,
              label: '前往客户动态',
              page: 'customer_activities',
              customer_public_id: customerId,
            },
          ],
        },
      ],
      suggested_actions: [
        { type: 'reanswer', action_id: 'reanswer:acm_val:again', label: '再答一次', mode: 'again' },
      ],
      metadata: { display: 'MESSAGE', route: 'QUERY', accessibility_label: '跟进草稿未生成成功（未写入系统）' },
    }
    openConversation.mockResolvedValue(conversationView(validationError, 'acm_val'))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()

    expect(wrapper.find('[data-agent-ui-process-header-tone="warning"]').exists()).toBe(true)
    const errorJump = wrapper.get('[data-agent-error-action="open_page"]')
    expect(errorJump.text()).toContain('前往客户动态')
    await errorJump.trigger('click')
    expect(routerPush).toHaveBeenCalledWith({ path: '/customers', query: { customerId, tab: 'followup' } })
    wrapper.unmount()

    routerPush.mockClear()
    const unboundTimeoutNotice: AgentUIEnvelope = {
      schema_version: 'crm.agent.ui.v1',
      message_id: 5,
      turn_id: 'acm_to:reply',
      role: 'assistant',
      state: 'final',
      blocks: [
        {
          id: 'b_notice_1',
          type: 'notice',
          tone: 'warning',
          title: '跟进整理超时（未写入系统）',
          text: '整理跟进耗时过长已中止，本次没有写入系统，原始内容已保留。你可以稍后点「重新回答」再试一次，或前往「客户动态」手动记录。',
          actions: [
            {
              type: 'open_page',
              action_id: 'open_page:customer_activities',
              label: '前往客户动态',
              page: 'customer_activities',
              customer_public_id: null,
            },
          ],
        },
      ],
      suggested_actions: [
        { type: 'reanswer', action_id: 'reanswer:acm_to:again', label: '再答一次', mode: 'again' },
      ],
      metadata: { display: 'MESSAGE', route: 'QUERY', accessibility_label: '跟进整理超时（未写入系统）' },
    }
    openConversation.mockResolvedValue(conversationView(unboundTimeoutNotice, 'acm_to'))
    const noticeWrapper = mount(SalesAssistantChat)
    await flushPromises()

    const noticeJump = noticeWrapper.get('[data-agent-notice-action="open_page"]')
    expect(noticeJump.text()).toContain('前往客户动态')
    await noticeJump.trigger('click')
    expect(routerPush).toHaveBeenCalledWith('/customers')
    noticeWrapper.unmount()
  })

  it('shows trace button without reanswer on traced QUERY PERMISSION_DENIED draft error and renders Chinese draft tool labels', async () => {
    const permError: AgentUIEnvelope = {
      schema_version: 'crm.agent.ui.v1',
      message_id: 6,
      turn_id: 'acm_perm:reply',
      role: 'assistant',
      state: 'failed',
      blocks: [
        {
          id: 'b_process_1',
          type: 'process',
          title: '查了什么',
          items: [
            { key: 'loop_1', title: '更新活动草稿', status: 'FAILED', elapsed_ms: 120 },
            { key: 'loop_2', title: '整理回答', status: 'COMPLETED', elapsed_ms: 0 },
          ],
        },
        {
          id: 'b_error_1',
          type: 'error',
          code: 'PERMISSION_DENIED',
          title: '缺少客户活动记录权限（未写入系统）',
          message: '没有权限记录该客户活动，请联系团队管理员确认客户访问权限。',
          retryable: false,
          actions: [],
        },
      ],
      suggested_actions: [],
      metadata: { display: 'MESSAGE', route: 'QUERY', accessibility_label: '缺少客户活动记录权限（未写入系统）' },
    }
    openConversation.mockResolvedValue(conversationView(permError, 'acm_perm'))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()

    const actionBar = wrapper.get('[data-assistant-reanswer]')
    expect(actionBar.find('[data-assistant-open-trace]').exists()).toBe(true)
    expect(actionBar.text()).not.toContain('重新回答')
    wrapper.unmount()

    const traceSteps: LoopTraceStep[] = [
      {
        step: 1,
        title: '更新活动草稿',
        status: 'FAILED',
        description: '草稿整理未通过校验，已停止本次整理，未写入系统。',
        elapsed_ms: 5100,
        model_ms: 3200,
        tool_ms: 5100,
        rejected: false,
        rejection_code: null,
        calls: [
          {
            tool: 'upsert_activity_draft',
            call_index: 0,
            attempt: 1,
            arguments_summary: '',
            source: '整理跟进草稿',
            conditions: [],
            verify_route: null,
            status: 'FAILED',
            elapsed_ms: 5100,
            hits: null,
            empty: false,
            clipped: false,
            scope_clipped: false,
            scope_clip_reason: null,
            error_code: 'MODEL_OUTPUT_INVALID',
            error_message: '整理结果未通过校验，未写入 CRM。',
          },
        ],
        model_calls: [],
      },
    ]
    const traceWrapper = mount(AssistantTraceStepList, { props: { steps: traceSteps } })
    expect(traceWrapper.text()).toContain('更新跟进草稿')
    expect(traceWrapper.text()).toContain('整理跟进草稿')
    expect(traceWrapper.text()).toContain('失败：整理结果未通过校验，未写入 CRM。')
    expect(traceWrapper.text()).not.toContain('upsert_activity_draft')
    traceWrapper.unmount()
  })
})
