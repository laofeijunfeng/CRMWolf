import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type * as AssistantApi from '@/api/assistant'
import type { z } from 'zod'
import { InteractionBlockSchema } from '@/schemas/agent-contracts'
import type { AgentUIEnvelope } from '@/schemas/agent-contracts/ui-envelope'
import type { AssistantTaskView, ConversationView, TaskWaiting } from '@/schemas/assistant-contracts'

type InteractionBlock = z.infer<typeof InteractionBlockSchema>
type ConversationMessage = ConversationView['messages'][number]

const api = vi.hoisted(() => ({
  openConversation: vi.fn(),
  getConversation: vi.fn(),
  conversationCommand: vi.fn(),
  pendingDrafts: vi.fn(),
  focusConversation: vi.fn(),
  getTask: vi.fn(),
  getTurn: vi.fn(),
}))

const submitInputStream = vi.hoisted(() => vi.fn<typeof AssistantApi.submitInputStream>())

vi.mock('@/api/assistant', async (importOriginal) => ({
  ...await importOriginal<typeof AssistantApi>(),
  assistantApi: api,
  submitInputStream,
}))

import SalesAssistantChat from '../SalesAssistantChat.vue'

const activeWaiting: TaskWaiting = {
  type: 'FOLLOW_UP_DISPOSITION',
  question_id: 'q-disp',
  prompt: '是否标记以下待办完成？',
  action_id: 'act-disp',
  expected_version: 3,
  candidates: [
    { id: 'item_1', label: '发送报价单' },
    { id: 'item_2', label: '约技术评审' },
  ],
}

const makeTask = (overrides: Partial<AssistantTaskView> = {}): AssistantTaskView => ({
  public_id: 'task-disp',
  status: 'ACTIVE',
  goal: '记录客户跟进',
  task_kind: 'customer_activity',
  draft: {
    customer: { status: 'ACCEPTED', value: '睿狐科技' },
    content: { status: 'ACCEPTED', value: '同步报价方案' },
    next_action: { status: 'EXPLICITLY_NONE' },
    next_follow_time: { status: 'EXPLICITLY_NONE' },
  },
  committed: [],
  budget_steps: 2,
  budget_max_steps: 10,
  version: 3,
  processing_turn_id: null,
  processing_turn_status: null,
  reprocess_turn_id: null,
  waiting: activeWaiting,
  follow_up_disposition: {
    batch_id: 'batch-1',
    status: 'ACTIVE',
    customer_name: '睿狐科技',
    activity_kind_label: '电话跟进',
    total: 2,
    current_index: 1,
    items: [
      { item_id: 'item_1', task_public_id: 'ft-1', title: '发送报价单', related: true, state: 'current' },
      { item_id: 'item_2', task_public_id: 'ft-2', title: '约技术评审', related: false, state: 'waiting' },
    ],
  },
  ...overrides,
})

const makeDispositionBlock = (
  state: 'ACTIVE' | 'READ_ONLY',
  overrides: Record<string, unknown> = {},
): InteractionBlock => InteractionBlockSchema.parse({
  id: 'blk-disp',
  type: 'interaction',
  interaction_id: 'q-disp',
  interaction_type: 'choice',
  business_action: 'settle_follow_up_disposition',
  presentation: 'OPEN_FOLLOW_UP_DISPOSITION',
  state,
  prompt: '是否标记以下待办完成？',
  selection_mode: 'multiple',
  min_selections: 0,
  max_selections: 2,
  submit_on_select: false,
  submit_action_id: state === 'ACTIVE' ? 'act-disp' : null,
  secondary_action: state === 'ACTIVE' ? { value: 'suppress_week', label: '本周不再提示' } : null,
  disposition_visible_count: 2,
  options: [
    { value: 'item_1', label: '发送报价单', disabled: state !== 'ACTIVE' },
    { value: 'item_2', label: '约技术评审', disabled: state !== 'ACTIVE' },
  ],
  disposition_items: state === 'ACTIVE'
    ? [
      { item_id: 'item_1', title: '发送报价单', related: true, state: 'current' },
      { item_id: 'item_2', title: '约技术评审', related: false, state: 'waiting' },
    ]
    : [
      { item_id: 'item_1', title: '发送报价单', related: true, state: 'complete', result_message: '已标记完成' },
      { item_id: 'item_2', title: '约技术评审', related: false, state: 'hold' },
    ],
  ...overrides,
})

const makeMessage = (
  id: string,
  role: 'user' | 'assistant',
  text: string,
  at: string,
  extra: Partial<ConversationMessage> = {},
): ConversationMessage => ({
  id,
  role,
  text,
  at,
  task: null,
  boundary: null,
  outcome: null,
  ui: null,
  links: [],
  attachments: [],
  ...extra,
})

const makeUi = (turnId: string, block: InteractionBlock, messageId = 1): AgentUIEnvelope => ({
  schema_version: 'crm.agent.ui.v1' as const,
  message_id: messageId,
  turn_id: turnId,
  role: 'assistant' as const,
  state: 'final' as const,
  blocks: [block],
  suggested_actions: [],
  metadata: { display: 'MESSAGE' as const, route: 'WORKFLOW' as const },
})

const makeView = (
  version: number,
  focused: AssistantTaskView | null,
  messages: ConversationMessage[],
  olderCursor: number | null = null,
): ConversationView => ({
  public_id: 'conv-disp-1',
  version,
  focused_task: focused,
  pending_choice: null,
  has_pending_request: false,
  older_cursor: olderCursor,
  messages,
})

const orderedTexts = (wrapper: VueWrapper): string[] => {
  const nodes = wrapper.findAll('div.flex.justify-end, .agent-ui-message, [role="separator"]')
  return nodes.map((node) => node.text().replace(/\s+/g, ' ').trim())
}

const isBeforeInDom = (first: Element, second: Element): boolean =>
  (first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0

let wrapper: VueWrapper | undefined

beforeEach(() => {
  Object.values(api).forEach((mock) => mock.mockReset())
  submitInputStream.mockReset()
  api.pendingDrafts.mockResolvedValue([])
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
})

describe('SalesAssistantChat follow_up_disposition in-place anchoring', () => {
  it('updates the question card in place above the user reply during live submit and after refresh', async () => {
    const activeTask = makeTask()
    const doneTask = makeTask({
      version: 4,
      status: 'COMPLETED',
      waiting: null,
      follow_up_disposition: {
        batch_id: 'batch-1',
        status: 'DONE',
        customer_name: '睿狐科技',
        activity_kind_label: '电话跟进',
        total: 2,
        current_index: 2,
        items: [
          { item_id: 'item_1', task_public_id: 'ft-1', title: '发送报价单', related: true, state: 'complete', result_message: '已标记完成' },
          { item_id: 'item_2', task_public_id: 'ft-2', title: '约技术评审', related: false, state: 'hold' },
        ],
      },
    })

    const initialMessages: ConversationMessage[] = [
      makeMessage('entry-0:user', 'user', '不保存：已同步最新报价', '2026-12-01T10:00:00'),
      makeMessage('entry-1:reply', 'assistant', '是否标记以下待办完成？', '2026-12-01T10:00:01', {
        task: activeTask,
        ui: makeUi('entry-1:reply', makeDispositionBlock('ACTIVE'), 1),
        projection: {
          visibility: 'VISIBLE',
          covered_by: null,
          disposition: {
            task_public_id: 'task-disp',
            batch_id: 'batch-1',
            item_ids: ['item_1', 'item_2'],
            card_role: 'CURRENT',
            version: 3,
          },
        },
      }),
    ]

    const anchoredQuestionTask = makeTask({
      version: 3,
      status: 'COMPLETED',
      waiting: null,
      follow_up_disposition: doneTask.follow_up_disposition,
    })
    const refreshedMessages: ConversationMessage[] = [
      makeMessage('entry-0:user', 'user', '不保存：已同步最新报价', '2026-12-01T10:00:00'),
      makeMessage('entry-1:reply', 'assistant', '已处理历史跟进任务', '2026-12-01T10:00:01', {
        task: anchoredQuestionTask,
        outcome: 'follow_up_disposition',
        ui: makeUi('entry-1:reply', makeDispositionBlock('READ_ONLY'), 1),
        projection: {
          visibility: 'VISIBLE',
          covered_by: null,
          disposition: {
            task_public_id: 'task-disp',
            batch_id: 'batch-1',
            item_ids: ['item_1', 'item_2'],
            card_role: 'FINAL',
            version: 3,
          },
        },
      }),
      makeMessage('entry-2:user', 'user', '标记完成：发送报价单', '2026-12-01T10:00:05'),
      makeMessage('entry-2:reply', 'assistant', '已处理历史跟进任务', '2026-12-01T10:00:06', {
        task: doneTask,
        outcome: 'follow_up_disposition',
        ui: makeUi('entry-2:reply', makeDispositionBlock('READ_ONLY'), 2),
        projection: {
          visibility: 'COVERED',
          covered_by: 'entry-1:reply',
          disposition: {
            task_public_id: 'task-disp',
            batch_id: 'batch-1',
            item_ids: ['item_1', 'item_2'],
            card_role: 'FINAL',
            version: 4,
          },
        },
      }),
      makeMessage('current:completion:task-disp', 'assistant', '本次任务已完成', '2026-12-01T10:00:07', {
        task: doneTask,
        outcome: 'task_completed',
      }),
    ]

    api.openConversation.mockResolvedValue(makeView(5, activeTask, initialMessages))
    api.conversationCommand.mockResolvedValue({
      conversation: makeView(6, activeTask, initialMessages),
      submission: {
        task_public_id: 'task-disp',
        turn_id: 'turn-disp-1',
        input: {
          kind: 'submit_choice',
          client_request_id: 'req-1',
          action_id: 'act-disp',
          expected_version: 3,
          choices: ['item_1'],
        },
      },
    })
    submitInputStream.mockImplementation(async (_taskId, _request, handlers) => {
      handlers.onWaiting?.({ task: doneTask, message: '已处理历史跟进任务', seq: 1 })
    })
    api.getConversation.mockResolvedValue(makeView(7, doneTask, refreshedMessages))

    wrapper = mount(SalesAssistantChat)
    await flushPromises()

    expect(wrapper.findAll('.agent-ui-message')).toHaveLength(1)
    const initialCardEl = wrapper.get('.agent-ui-message').element

    const checkbox = wrapper.findAll('[role="checkbox"]')[0]
    if (!checkbox) throw new Error('checkbox not found')
    await checkbox.trigger('click')
    const submitBtn = wrapper.findAll('button').find((btn) => btn.text().trim() === '提交')
    if (!submitBtn) throw new Error('submit button not found')
    await submitBtn.trigger('click')
    await flushPromises()

    expect(wrapper.findAll('.agent-ui-message')).toHaveLength(1)
    expect(wrapper.get('.agent-ui-message').element).toBe(initialCardEl)
    expect(wrapper.find('[role="checkbox"]').exists()).toBe(false)

    const userBubbles = wrapper.findAll('div.flex.justify-end')
    const replyBubble = userBubbles.find((b) => b.text().includes('标记完成：发送报价单'))
    const separator = wrapper.get('[role="separator"]')
    if (!replyBubble) throw new Error('reply bubble not found')
    expect(isBeforeInDom(initialCardEl, replyBubble.element)).toBe(true)
    expect(isBeforeInDom(replyBubble.element, separator.element)).toBe(true)
    expect(orderedTexts(wrapper).filter((text) => text.includes('发送报价单')).length).toBe(2)
  })

  it('keeps a legacy single terminal card visible and anchors it upward when older history loads', async () => {
    const activeTask = makeTask()
    const doneTask = makeTask({
      version: 4,
      status: 'COMPLETED',
      waiting: null,
      follow_up_disposition: {
        batch_id: 'batch-1',
        status: 'DONE',
        customer_name: '睿狐科技',
        activity_kind_label: '电话跟进',
        total: 2,
        current_index: 2,
        items: [
          { item_id: 'item_1', task_public_id: 'ft-1', title: '发送报价单', related: true, state: 'complete', result_message: '已标记完成' },
          { item_id: 'item_2', task_public_id: 'ft-2', title: '约技术评审', related: false, state: 'hold' },
        ],
      },
    })

    const newerPage: ConversationMessage[] = [
      makeMessage('entry-2:user', 'user', '标记完成：发送报价单', '2026-12-01T10:00:05'),
      makeMessage('entry-2:reply', 'assistant', '已处理历史跟进任务', '2026-12-01T10:00:06', {
        task: doneTask,
        outcome: 'follow_up_disposition',
        ui: makeUi('entry-2:reply', makeDispositionBlock('READ_ONLY'), 2),
        projection: {
          visibility: 'VISIBLE',
          covered_by: null,
          disposition: {
            task_public_id: 'task-disp',
            batch_id: 'batch-1',
            item_ids: ['item_1', 'item_2'],
            card_role: 'FINAL',
            version: 4,
          },
        },
      }),
      makeMessage('current:completion:task-disp', 'assistant', '本次任务已完成', '2026-12-01T10:00:07', {
        task: doneTask,
        outcome: 'task_completed',
      }),
    ]

    const olderPage: ConversationMessage[] = [
      makeMessage('entry-0:user', 'user', '不保存：已同步最新报价', '2026-12-01T10:00:00'),
      makeMessage('entry-1:reply', 'assistant', '是否标记以下待办完成？', '2026-12-01T10:00:01', {
        task: activeTask,
        ui: makeUi('entry-1:reply', makeDispositionBlock('READ_ONLY', {
          disposition_items: [
            { item_id: 'item_1', title: '发送报价单', related: true, state: 'current' },
            { item_id: 'item_2', title: '约技术评审', related: false, state: 'waiting' },
          ],
        }), 1),
        projection: {
          visibility: 'VISIBLE',
          covered_by: null,
          disposition: {
            task_public_id: 'task-disp',
            batch_id: 'batch-1',
            item_ids: ['item_1', 'item_2'],
            card_role: 'CURRENT',
            version: 3,
          },
        },
      }),
    ]

    api.openConversation.mockResolvedValue(makeView(7, doneTask, newerPage, 10))
    api.getConversation.mockResolvedValue(makeView(7, doneTask, olderPage, null))

    wrapper = mount(SalesAssistantChat)
    await flushPromises()

    // Legacy single-card fallback: terminal card is visible when question card is absent.
    expect(wrapper.findAll('.agent-ui-message')).toHaveLength(1)
    expect(wrapper.get('.agent-ui-message').text()).toContain('发送报价单')

    // Load older history containing the original question card.
    const loadOlderBtn = wrapper.findAll('button').find((btn) => btn.text().trim() === '查看更早对话')
    if (!loadOlderBtn) throw new Error('load older button not found')
    await loadOlderBtn.trigger('click')
    await flushPromises()

    // Only one card remains, anchored above the user reply with terminal read-only state.
    expect(wrapper.findAll('.agent-ui-message')).toHaveLength(1)
    const anchoredCard = wrapper.get('.agent-ui-message')
    expect(anchoredCard.text()).toContain('已标记完成')
    const userBubbles = wrapper.findAll('div.flex.justify-end')
    const firstUser = userBubbles.find((b) => b.text().includes('不保存：已同步最新报价'))
    const replyUser = userBubbles.find((b) => b.text().includes('标记完成：发送报价单'))
    if (!firstUser) throw new Error('first user bubble not found')
    if (!replyUser) throw new Error('reply user bubble not found')
    expect(isBeforeInDom(firstUser.element, anchoredCard.element)).toBe(true)
    expect(isBeforeInDom(anchoredCard.element, replyUser.element)).toBe(true)
  })

  it('anchors suppress_week and unknown-result terminal states above the user reply', async () => {
    const suppressTask = makeTask({
      version: 4,
      status: 'COMPLETED',
      waiting: null,
      follow_up_disposition: {
        batch_id: 'batch-sup',
        status: 'DONE',
        customer_name: '睿狐科技',
        activity_kind_label: '电话跟进',
        total: 1,
        current_index: 1,
        suppression_status: 'applied',
        items: [
          { item_id: 'item_1', task_public_id: 'ft-1', title: '发送报价单', related: true, state: 'hold', result_message: '本周不再提示' },
        ],
      },
    })
    const block = makeDispositionBlock('READ_ONLY', {
      max_selections: 1,
      disposition_visible_count: 1,
      options: [{ value: 'item_1', label: '发送报价单', disabled: true }],
      disposition_items: [
        { item_id: 'item_1', title: '发送报价单', related: true, state: 'hold', result_message: '本周不再提示' },
      ],
    })
    const messages: ConversationMessage[] = [
      makeMessage('entry-1:reply', 'assistant', '本周不再提示', '2026-12-01T10:00:01', {
        task: { ...suppressTask, version: 3 },
        outcome: 'follow_up_disposition',
        ui: makeUi('entry-1:reply', block, 1),
        projection: {
          visibility: 'VISIBLE',
          covered_by: null,
          disposition: {
            task_public_id: 'task-disp',
            batch_id: 'batch-sup',
            item_ids: ['item_1'],
            card_role: 'FINAL',
            version: 3,
          },
        },
      }),
      makeMessage('entry-2:user', 'user', '本周不再提示', '2026-12-01T10:00:05'),
      makeMessage('entry-2:reply', 'assistant', '本周不再提示', '2026-12-01T10:00:06', {
        task: suppressTask,
        outcome: 'follow_up_disposition',
        ui: makeUi('entry-2:reply', block, 2),
        projection: {
          visibility: 'COVERED',
          covered_by: 'entry-1:reply',
          disposition: {
            task_public_id: 'task-disp',
            batch_id: 'batch-sup',
            item_ids: ['item_1'],
            card_role: 'FINAL',
            version: 4,
          },
        },
      }),
    ]

    api.openConversation.mockResolvedValue(makeView(8, suppressTask, messages))
    wrapper = mount(SalesAssistantChat)
    await flushPromises()

    expect(wrapper.findAll('.agent-ui-message')).toHaveLength(1)
    expect(wrapper.find('input[type="checkbox"]').exists()).toBe(false)
    const card = wrapper.get('.agent-ui-message')
    const replyUser = wrapper.get('div.flex.justify-end')
    expect(isBeforeInDom(card.element, replyUser.element)).toBe(true)
  })

  it('keeps split activity_written receipt intact and anchors disposition onto written:disposition', async () => {
    const activeTask = makeTask()
    const doneTask = makeTask({
      version: 4,
      status: 'COMPLETED',
      waiting: null,
      follow_up_disposition: {
        batch_id: 'batch-1',
        status: 'DONE',
        customer_name: '睿狐科技',
        activity_kind_label: '电话跟进',
        total: 2,
        current_index: 2,
        items: [
          { item_id: 'item_1', task_public_id: 'ft-1', title: '发送报价单', related: true, state: 'complete', result_message: '已标记完成' },
          { item_id: 'item_2', task_public_id: 'ft-2', title: '约技术评审', related: false, state: 'hold' },
        ],
      },
    })
    const receiptUi: AgentUIEnvelope = {
      schema_version: 'crm.agent.ui.v1',
      message_id: 10,
      turn_id: 'entry-1:reply',
      role: 'assistant',
      state: 'final',
      blocks: [
        { id: 'blk-receipt', type: 'text', format: 'plain', text: '已记录睿狐科技电话跟进回执' },
      ],
      suggested_actions: [],
      metadata: { display: 'MESSAGE', route: 'WORKFLOW' },
    }
    const messages: ConversationMessage[] = [
      makeMessage('entry-1:reply', 'assistant', '已记录睿狐科技电话跟进回执', '2026-12-01T10:00:01', {
        task: activeTask,
        outcome: 'activity_written',
        ui: receiptUi,
      }),
      makeMessage('entry-1:reply:disposition', 'assistant', '是否标记以下待办完成？', '2026-12-01T10:00:01', {
        task: activeTask,
        outcome: 'follow_up_disposition',
        ui: makeUi('entry-1:reply:disposition', makeDispositionBlock('ACTIVE'), 11),
      }),
      makeMessage('entry-2:user', 'user', '标记完成：发送报价单', '2026-12-01T10:00:05'),
      makeMessage('entry-2:reply', 'assistant', '已处理历史跟进任务', '2026-12-01T10:00:06', {
        task: doneTask,
        outcome: 'follow_up_disposition',
        ui: makeUi('entry-2:reply', makeDispositionBlock('READ_ONLY'), 12),
      }),
    ]

    api.openConversation.mockResolvedValue(makeView(9, doneTask, messages))
    wrapper = mount(SalesAssistantChat)
    await flushPromises()

    const cards = wrapper.findAll('.agent-ui-message')
    expect(cards).toHaveLength(2)
    const receiptCard = cards[0]
    const anchoredDispCard = cards[1]
    if (!receiptCard || !anchoredDispCard) throw new Error('expected receipt and disposition cards')
    expect(receiptCard.text()).toContain('已记录睿狐科技电话跟进回执')
    expect(anchoredDispCard.text()).toContain('已标记完成')
    const replyUser = wrapper.get('div.flex.justify-end')
    expect(isBeforeInDom(receiptCard.element, anchoredDispCard.element)).toBe(true)
    expect(isBeforeInDom(anchoredDispCard.element, replyUser.element)).toBe(true)
  })
})
