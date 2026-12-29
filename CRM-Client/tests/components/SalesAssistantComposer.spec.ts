// @vitest-environment happy-dom
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import type { ConversationReply } from '@/schemas/agent-contracts'
import { answer, confirmation, field, makeTask, message, mocks, reply, show, view } from './assistantChatHarness'
import SalesAssistantChat from '@/components/sales-assistant/SalesAssistantChat.vue'

let wrapper: VueWrapper | undefined

const mountChat = async (state = view(), props: Record<string, unknown> = {}): Promise<VueWrapper> => {
  show(state)
  wrapper = mount(SalesAssistantChat, { attachTo: document.body, props })
  await flushPromises()
  return wrapper
}
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
})

const composer = (mounted: VueWrapper): DOMWrapper<HTMLTextAreaElement> => mounted.get('textarea[aria-label="客户沟通内容"]')
const quickChips = (mounted: VueWrapper): DOMWrapper<Element>[] => mounted.findAll('[data-assistant-quick-questions] button')
const quickLabels = (mounted: VueWrapper): string[] => quickChips(mounted).map((chip) => chip.text())
/** A write-type chip is the one that says it will show a confirmation card first. */
const writeMarks = (mounted: VueWrapper): boolean[] => quickChips(mounted).map((chip) => chip.find('.bg-brand').exists())
const send = async (mounted: VueWrapper, text: string): Promise<void> => {
  await composer(mounted).setValue(text)
  await composer(mounted).trigger('keydown', { key: 'Enter' })
  await flushPromises()
}
const ask = (actionId: string, label: string, write = false) => ({ type: 'ask_question' as const, action_id: actionId, label, write })

describe('SalesAssistantChat composer while a card is open (CRM-294)', () => {
  it('keeps the composer open under a pending two-choice card and sends the next question with the conversation id', async () => {
    const boundary = { entry_id: 'acm_one', prompt: '这句是接着刚才的睿狐科技，还是另记一件？' }
    const mounted = await mountChat(view({ version: 3, pending_choice: boundary, messages: [{ ...message('ambiguous', boundary.prompt), boundary }] }))
    expect(composer(mounted).attributes('disabled')).toBeUndefined()
    expect(mounted.text()).not.toContain('请先处理上方的待办卡片')
    expect(mounted.find('[data-assistant-reconcile-lock]').exists()).toBe(false)

    mocks.text.mockResolvedValue(reply(view({ version: 4, pending_choice: null })))
    await send(mounted, '本月回款率多少')

    expect(mocks.text).toHaveBeenCalledTimes(1)
    expect(mocks.text).toHaveBeenCalledWith({
      text: '本月回款率多少', conversation_id: 'asc_one', expected_version: 3, client_request_id: expect.any(String)
    })
    expect(mocks.choice).not.toHaveBeenCalled()
  })

  it.each([
    ['an untouched conversation', view(), '随时记跟进、发会议纪要或问客户数据（不填下一步也可直接记录）...'],
    ['after an answer', view({ messages: [message('u', '本月回款率多少', null, 'user'), answer('acm_a:reply', '本月回款率 62%。')] }), '继续追问，或换个问题…'],
    ['while a card waits', (() => {
      const task = makeTask({ waiting: field({ field: 'content', prompt: '请补充沟通内容' }) })
      return view({ focused_task: task, messages: [message('one', '请补充沟通内容', task)] })
    })(), '补充说明，或直接问别的问题…'],
  ])('uses the %s placeholder', async (_name, state, placeholder) => {
    const mounted = await mountChat(state)
    expect(composer(mounted).attributes('placeholder')).toBe(placeholder)
  })
})

describe('SalesAssistantChat quick questions', () => {
  /** The first message is in and nothing has answered yet: the fixed starters apply. */
  const unanswered = view({ version: 1, messages: [message('u', '刚和睿狐科技通了电话', null, 'user')] })

  it('offers three idle starters once the conversation has content, marks the recording one, and only fills the composer from it', async () => {
    const mounted = await mountChat(unanswered)
    expect(quickLabels(mounted)).toEqual(['云杉科技最近三次跟进聊了什么', '本月回款率比上月降了多少', '记一条今天的沟通'])
    expect(writeMarks(mounted)).toEqual([false, false, true])

    await quickChips(mounted)[2]?.trigger('click')
    await flushPromises()

    expect((composer(mounted).element as HTMLTextAreaElement).value).toBe('今天和客户沟通了，')
    expect(document.activeElement).toBe(composer(mounted).element)
    expect(mocks.text).not.toHaveBeenCalled()
  })

  it('names the page customer in the first starter and the recording fill', async () => {
    const mounted = await mountChat(unanswered, { contextRecord: { kind: 'customer', id: 'cus_1', name: '睿狐科技' } })
    expect(quickLabels(mounted)).toEqual(['睿狐科技最近三次跟进聊了什么', '本月回款率比上月降了多少', '记一条今天的沟通'])

    await quickChips(mounted)[2]?.trigger('click')
    await flushPromises()
    expect((composer(mounted).element as HTMLTextAreaElement).value).toBe('今天和睿狐科技沟通了，')
  })

  it('sends a starter as an ordinary question of this conversation', async () => {
    const mounted = await mountChat(unanswered)
    mocks.text.mockResolvedValue(reply(view({ version: 2 })))
    await quickChips(mounted)[0]?.trigger('click')
    await flushPromises()
    expect(mocks.text).toHaveBeenCalledWith(expect.objectContaining({ text: '云杉科技最近三次跟进聊了什么', conversation_id: 'asc_one' }))
  })

  it('moves the latest answer\'s suggested questions above the composer, with a dot on the write flag', async () => {
    const mounted = await mountChat(view({ version: 2, messages: [message('u', '本月回款率多少', null, 'user'), answer('acm_a:reply', '本月回款率 62%。', [
      ask('ask_1', '哪些客户逾期了'),
      { type: 'query_refinement', action_id: 'ref_region', label: '只看华东区' },
      ask('ask_2', '把这条结论记成跟进', true),
      ask('ask_3', '下个月呢'),
      ask('ask_4', '第四个问题')
    ])] }))

    // At most three, in server order; the refinement action stays with the answer it refines.
    expect(quickLabels(mounted)).toEqual(['哪些客户逾期了', '把这条结论记成跟进', '下个月呢'])
    expect(writeMarks(mounted)).toEqual([false, true, false])
    const labels = mounted.findAll('button').map((button) => button.text())
    expect(labels).toContain('只看华东区')
    expect(labels.filter((label) => label === '哪些客户逾期了')).toHaveLength(1)
    expect(labels.filter((label) => label === '下个月呢')).toHaveLength(1)

    // Once the rep sends the next message, the suggested questions are gone.
    mocks.text.mockResolvedValue(reply(view({ version: 3, messages: [message('u', '本月回款率多少', null, 'user'), answer('acm_a:reply', '本月回款率 62%。', [ask('ask_1', '哪些客户逾期了')]), message('u2', '那上个月呢', null, 'user')] })))
    await send(mounted, '那上个月呢')
    expect(mounted.find('[data-assistant-quick-questions]').exists()).toBe(false)
  })

  describe('while a card waits', () => {
    const mountWaiting = async (waiting = confirmation()): Promise<VueWrapper> => {
      const task = makeTask({ waiting })
      const mounted = await mountChat(view({ version: 2, focused_task: task, messages: [message('one', waiting.prompt, task)] }))
      mocks.text.mockResolvedValue(reply(view({ version: 3 })))
      return mounted
    }
    const chip = (mounted: VueWrapper, label: string): DOMWrapper<Element> => {
      const found = quickChips(mounted).find((candidate) => candidate.text() === label)
      if (found === undefined) throw new Error(`missing quick question ${label}`)
      return found
    }

    it('offers a time edit, a cancel and another question under a confirmation', async () => {
      const mounted = await mountWaiting()
      expect(quickLabels(mounted)).toEqual(['把时间改成', '取消这条', '另外，这个月回款率多少'])
      expect(writeMarks(mounted)).toEqual([false, false, false])
    })

    it('fills the time edit without sending or touching the card', async () => {
      const mounted = await mountWaiting()
      await chip(mounted, '把时间改成').trigger('click')
      await flushPromises()
      expect((composer(mounted).element as HTMLTextAreaElement).value).toBe('把这条的时间改成')
      expect(document.activeElement).toBe(composer(mounted).element)
      expect(mocks.text).not.toHaveBeenCalled()
      expect(mocks.command).not.toHaveBeenCalled()
    })

    it('cancels the waiting card through the card cancel path', async () => {
      const mounted = await mountWaiting()
      await chip(mounted, '取消这条').trigger('click')
      await flushPromises()
      expect(mocks.command).toHaveBeenCalledTimes(1)
      expect(mocks.command).toHaveBeenCalledWith(expect.objectContaining({
        task_public_id: 'ast_one', conversation_id: 'asc_one', input: expect.objectContaining({ kind: 'cancel' })
      }))
      expect(mocks.text).not.toHaveBeenCalled()
    })

    it('sends the other question beside the waiting card', async () => {
      const mounted = await mountWaiting()
      await chip(mounted, '另外，这个月回款率多少').trigger('click')
      await flushPromises()
      expect(mocks.text).toHaveBeenCalledWith(expect.objectContaining({ text: '另外，这个月回款率多少', conversation_id: 'asc_one', expected_version: 2 }))
      expect(mocks.command).not.toHaveBeenCalled()
    })

    it('drops the time edit under a wait that is not a confirmation', async () => {
      const mounted = await mountWaiting(field({ field: 'content', prompt: '请补充沟通内容' }))
      expect(quickLabels(mounted)).toEqual(['取消这条', '另外，这个月回款率多少'])
    })
  })
})

describe('SalesAssistantChat empty conversation', () => {
  const suggestionLabels = (mounted: VueWrapper): string[] => mounted.findAll('[data-assistant-empty-suggestion-label]').map((label) => label.text())
  const cards = (mounted: VueWrapper): DOMWrapper<Element>[] => mounted.findAll('[data-assistant-empty-suggestions] button')

  it('says what can be asked and that a dictated communication is confirmed first, on desktop too', async () => {
    const mounted = await mountChat()
    const empty = mounted.get('[data-assistant-empty]')
    expect(empty.text()).toContain('问我客户、商机、合同、回款的任何事')
    expect(empty.text()).toContain('也可以直接说一次刚发生的沟通。我会先整理给你确认，确认后才会写进 CRM。')
  })

  it('offers only the three start cards: quick questions wait until there is content', async () => {
    const mounted = await mountChat()
    expect(cards(mounted)).toHaveLength(3)
    expect(mounted.find('[data-assistant-quick-questions]').exists()).toBe(false)
    expect(mounted.text()).not.toContain('试试')
  })

  it('shows three cards and marks only the recording one with a dot', async () => {
    const mounted = await mountChat()
    expect(suggestionLabels(mounted)).toEqual(['问问进展', '看看数字', '记一次沟通'])
    expect(cards(mounted).map((card) => card.find('[data-assistant-suggestion-dot]').exists())).toEqual([false, false, true])
    expect(cards(mounted).map((card) => card.get('[data-assistant-empty-suggestion-text]').text())).toEqual([
      '云杉科技最近三次跟进都聊了什么？',
      '本月回款率比上月降了多少？哪些客户逾期了？',
      '今天下午和云杉科技开了线上会，聊了 POC 部署，下周二上线'
    ])
  })

  it('fills and focuses the composer from a card without sending', async () => {
    const mounted = await mountChat()
    await cards(mounted)[2]?.trigger('click')
    await flushPromises()
    expect((composer(mounted).element as HTMLTextAreaElement).value).toBe('今天下午和云杉科技开了线上会，聊了 POC 部署，下周二上线')
    expect(document.activeElement).toBe(composer(mounted).element)
    expect(mocks.text).not.toHaveBeenCalled()
  })

  it('talks about the page customer instead of the sample one', async () => {
    const mounted = await mountChat(view(), { contextRecord: { kind: 'customer', id: 'cus_1', name: '睿狐科技' } })
    const texts = cards(mounted).map((card) => card.get('[data-assistant-empty-suggestion-text]').text())
    expect(texts[0]).toBe('睿狐科技最近三次跟进都聊了什么？')
    expect(texts[2]).toBe('今天下午和睿狐科技开了线上会，聊了 POC 部署，下周二上线')
    expect(mounted.get('[data-assistant-empty]').text()).not.toContain('云杉科技')
  })
})

describe('SalesAssistantChat composer focus', () => {
  /** A turn that stays in flight until the test releases it. */
  const holdNextTurn = (): { release: (value: ConversationReply) => void } => {
    const held: { release: (value: ConversationReply) => void } = { release: () => undefined }
    mocks.text.mockImplementation(() => new Promise<ConversationReply>((resolve) => { held.release = resolve }))
    return held
  }

  it('does not pull focus into the composer when a conversation opens', async () => {
    const mounted = await mountChat(view({ version: 2 }))
    expect(composer(mounted).attributes('disabled')).toBeUndefined()
    expect(document.activeElement).not.toBe(composer(mounted).element)
  })

  it('leaves the focus where the rep moved it while a turn was running', async () => {
    const held = holdNextTurn()
    const mounted = await mountChat(view({ version: 2 }))
    ;(composer(mounted).element as HTMLTextAreaElement).focus()
    await send(mounted, '本月回款率多少')
    const elsewhere = mounted.get('button[aria-label="新建会话"]')
    ;(elsewhere.element as HTMLButtonElement).focus()

    held.release(reply(view({ version: 3 })))
    await flushPromises()

    expect(composer(mounted).attributes('disabled')).toBeUndefined()
    expect(document.activeElement).toBe(elsewhere.element)
  })

  it('hands focus back to the composer once the turn that locked it is done', async () => {
    const held = holdNextTurn()
    const mounted = await mountChat(view({ version: 2 }))
    ;(composer(mounted).element as HTMLTextAreaElement).focus()
    await send(mounted, '本月回款率多少')
    expect(composer(mounted).attributes('disabled')).toBeDefined()

    held.release(reply(view({ version: 3 })))
    await flushPromises()

    expect(composer(mounted).attributes('disabled')).toBeUndefined()
    expect(document.activeElement).toBe(composer(mounted).element)
  })
})
