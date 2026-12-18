import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { z } from 'zod'

import { ConversationListSchema, PendingSummarySchema } from '@/schemas/assistantConversations'
import {
  ConversationReplySchema,
  ConversationRequestStatusSchema,
  ConversationViewSchema
} from '../assistant-contracts'

// Backend-owned: tests/unit/test_assistant_conversation_contract_fixture.py fails until every serialized
// backend field appears here, so a new backend field turns this suite red until the schemas sync.
const fixturePath = resolve(
  process.cwd(),
  '../CRM-Server/tests/fixtures/assistant_contracts/conversation_examples.json'
)
const examples = z.object({
  conversation_view: z.unknown(),
  conversation_reply: z.unknown(),
  conversation_request_status: z.unknown(),
  conversation_text_request: z.unknown(),
  conversation_list: z.unknown(),
  pending_summary: z.unknown()
}).strict().parse(JSON.parse(readFileSync(fixturePath, 'utf-8')))

describe('assistant conversation contracts', () => {
  it('parses the backend conversation view, including brief_summary on focused and message task drafts', () => {
    const view = ConversationViewSchema.parse(examples.conversation_view)

    expect(view.focused_task?.draft.brief_summary).toBe('电话沟通续约，下周报价')
    expect(view.messages.flatMap(message => message.task ? [message.task.draft.brief_summary] : []))
      .toEqual(['电话沟通续约，下周报价', '新建联系人王经理'])
  })

  it('reads the conversation title, waiting hint and per-message records the backend now serializes', () => {
    const view = ConversationViewSchema.parse(examples.conversation_view)
    const source = examples.conversation_view as Record<string, unknown>

    expect(view.title).toBe('续约跟进')
    expect(view.waiting_hint).toEqual(source['waiting_hint'])
    expect(view.messages[0]?.records).toEqual([{ kind: 'customer', id: 'cus-1', name: '杭州云栖科技' }])
    expect(view.messages[1]?.records).toEqual([])
    // `mentioned_customer` was replaced by `records`; a message carrying it no longer parses.
    expect(ConversationViewSchema.safeParse({
      ...source, messages: [{ ...(view.messages[0] as Record<string, unknown>), mentioned_customer: { public_id: 'cus-1', name: '杭州云栖科技' } }]
    }).success).toBe(false)
  })

  it('parses the backend conversation list and pending summary', () => {
    const list = ConversationListSchema.parse(examples.conversation_list)
    expect(list.items.map(item => item.public_id)).toEqual(['conv-1', 'conv-2'])
    expect(list.items[0]?.pending).toEqual({ confirm: 1, supplement: 0, reconcile: 0 })

    const pending = PendingSummarySchema.parse(examples.pending_summary)
    expect(pending.total).toBe(3)
    expect(pending.items.map(item => item.kind)).toEqual(['reconcile', 'confirm', 'supplement'])
  })

  it('parses the backend conversation reply', () => {
    expect(ConversationReplySchema.safeParse(examples.conversation_reply).success).toBe(true)
  })

  it('parses the backend lost-response request status', () => {
    expect(ConversationRequestStatusSchema.safeParse(examples.conversation_request_status).success).toBe(true)
  })
})
