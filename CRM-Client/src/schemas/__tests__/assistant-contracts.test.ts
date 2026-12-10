import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { z } from 'zod'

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
  conversation_request_status: z.unknown()
}).strict().parse(JSON.parse(readFileSync(fixturePath, 'utf-8')))

describe('assistant conversation contracts', () => {
  it('parses the backend conversation view, including brief_summary on focused and message task drafts', () => {
    const view = ConversationViewSchema.parse(examples.conversation_view)

    expect(view.focused_task?.draft.brief_summary).toBe('电话沟通续约，下周报价')
    expect(view.messages.flatMap(message => message.task ? [message.task.draft.brief_summary] : []))
      .toEqual(['电话沟通续约，下周报价', '新建联系人王经理'])
  })

  it('parses the backend conversation reply', () => {
    expect(ConversationReplySchema.safeParse(examples.conversation_reply).success).toBe(true)
  })

  it('parses the backend lost-response request status', () => {
    expect(ConversationRequestStatusSchema.safeParse(examples.conversation_request_status).success).toBe(true)
  })
})
