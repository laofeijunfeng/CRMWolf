// @vitest-environment happy-dom
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { confirmation, field, makeTask, message, mocks, reply, show, view } from './assistantChatHarness'
import SalesAssistantChat from '@/components/sales-assistant/SalesAssistantChat.vue'

async function send(wrapper: ReturnType<typeof mount>, text: string): Promise<void> {
  await wrapper.find('textarea').setValue(text)
  await wrapper.find('textarea').trigger('keydown.enter', { key: 'Enter' })
  await flushPromises()
}

describe('continuous conversation public interactions', () => {
  it('removes task management instead of replacing it with hidden task controls', async () => {
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    expect(wrapper.text()).not.toMatch(/最近任务|新任务|取消任务/)
    expect(wrapper.find('[class*="240px"]').exists()).toBe(false)
  })

  it('routes the next communication after a committed activity and keeps the result above it', async () => {
    const completed = makeTask({ status: 'COMPLETED', committed: [{ kind: 'customer_activity', public_id: 'act_one' }] })
    const old = { ...message('old', '已记录这条客户活动。', completed), outcome: 'activity_written' as const }
    show(view({ focused_task: completed, messages: [old] }))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    const current = makeTask({ public_id: 'ast_two', waiting: field() })
    mocks.text.mockResolvedValue(reply(view({ version: 1, focused_task: current, messages: [old, message('user2', '第二次电话', null, 'user'), message('new', '请补充客户名称', current)] })))
    await send(wrapper, '第二次电话')
    expect(mocks.text).toHaveBeenCalledWith(expect.objectContaining({ text: '第二次电话', conversation_id: 'asc_one', expected_version: 0 }))
    expect(wrapper.text()).toContain('已写入')
    expect(wrapper.text()).toContain('第二次电话')
    expect(wrapper.text()).toContain('请补充客户名称')
  })

  it('sends a FIELD answer to Root rather than unconditionally patching the focused task', async () => {
    const current = makeTask({ waiting: field() })
    show(view({ focused_task: current, messages: [message('one', current.waiting?.prompt ?? '', current)] }))
    mocks.text.mockResolvedValue(reply(view({ version: 1 })))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    await send(wrapper, '河南双汇')
    expect(mocks.text).toHaveBeenCalledWith(expect.objectContaining({ text: '河南双汇', conversation_id: 'asc_one' }))
    expect(mocks.command).not.toHaveBeenCalled()
  })

  it('keeps the composer available while a confirmation is on the table and sends beside it', async () => {
    const current = makeTask({ waiting: confirmation() })
    show(view({ version: 2, focused_task: current, messages: [message('one', '确认？', current)] }))
    mocks.text.mockResolvedValue(reply(view({ version: 3 })))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    expect(wrapper.find('textarea').attributes('disabled')).toBeUndefined()
    await send(wrapper, '这条确认前先问一下回款')
    expect(mocks.text).toHaveBeenCalledWith(expect.objectContaining({ text: '这条确认前先问一下回款', conversation_id: 'asc_one', expected_version: 2 }))
    expect(mocks.command).not.toHaveBeenCalled()
  })

  it('sends only server-issued activity choices with current waiting identity', async () => {
    const current = makeTask({ waiting: field({ type: 'ACTIVITY_KIND', field: 'activity_kind', prompt: '属于哪种活动？' }) })
    show(view({ focused_task: current, messages: [message('one', '选择类型', current)] }))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    await wrapper.findAll('button').find((b) => b.text().includes('线上会议'))?.trigger('click')
    await flushPromises()
    expect(mocks.command).toHaveBeenCalledWith(expect.objectContaining({ conversation_id: 'asc_one', input: expect.objectContaining({ kind: 'submit_field', choice: 'ONLINE_MEETING', action_id: 'action1', expected_version: 1 }) }))
  })

  it.each(['确认写入', '取消'])('preserves the frozen confirmation command for %s', async (label) => {
    const current = makeTask({ waiting: confirmation() })
    show(view({ focused_task: current, messages: [message('one', '确认？', current)] }))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    await wrapper.findAll('button').find((b) => b.text() === label)?.trigger('click')
    await flushPromises()
    expect(mocks.command).toHaveBeenCalledWith(expect.objectContaining({ conversation_id: 'asc_one', input: expect.objectContaining({ kind: 'confirm', choice: label === '确认写入' ? 'confirm' : 'reject', action_id: 'action1', expected_version: 1 }) }))
  })

  it('cancels only the current item and never clears existing history', async () => {
    const current = makeTask({ waiting: field() })
    const history = [message('old', '上一条结果'), message('one', '客户名称？', current)]
    show(view({ focused_task: current, messages: history }))
    mocks.command.mockResolvedValue(reply(view({ version: 1, focused_task: { ...current, status: 'CANCELLED', waiting: null }, messages: [...history, message('done', '当前这件已停下。')] })))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    await wrapper.findAll('button').find((b) => b.text().endsWith('算了'))?.trigger('click')
    await flushPromises()
    expect(mocks.command).toHaveBeenCalledWith(expect.objectContaining({ conversation_id: 'asc_one', input: expect.objectContaining({ kind: 'cancel' }) }))
    expect(wrapper.text()).toContain('上一条结果')
    expect(wrapper.text()).toContain('当前这件已停下')
  })

  it('issues one two-choice card and consumes the structured choice without resending the raw text', async () => {
    const boundary = { entry_id: 'acm_one', prompt: '这句是接着刚才的睿狐科技，还是另记一件？' }
    const messages = [{ ...message('ambiguous', boundary.prompt), boundary }]
    show(view({ version: 3, pending_choice: boundary, messages }))
    mocks.choice.mockResolvedValue(reply(view({ version: 4, messages: [...messages, message('new', '下面开始记这一件。')] })))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    expect(wrapper.text().match(/这句是接着刚才的睿狐科技/g)).toHaveLength(1)
    await wrapper.findAll('button').find((b) => b.text() === '另记一件')?.trigger('click')
    await flushPromises()
    expect(mocks.choice).toHaveBeenCalledWith(expect.objectContaining({ conversation_id: 'asc_one', entry_id: 'acm_one', choice: 'NEW', expected_version: 3 }))
    expect(mocks.text).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('下面开始记这一件')
    expect(wrapper.findAll('button').filter((b) => b.text() === '另记一件' && b.attributes('disabled') === undefined)).toHaveLength(0)
  })

  it('never makes two old/new versions of the same wait interactive', async () => {
    const old = makeTask({ waiting: confirmation() })
    const current = makeTask({ version: 2, waiting: confirmation({ action_id: 'action2', expected_version: 2 }) })
    show(view({ focused_task: current, messages: [message('old', '旧确认', old), message('new', '新确认', current)] }))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    const enabled = wrapper.findAll('button').filter((b) => b.text() === '确认写入' && b.attributes('disabled') === undefined)
    expect(enabled).toHaveLength(1)
    await enabled[0]?.trigger('click')
    expect(mocks.command).toHaveBeenCalledWith(expect.objectContaining({ conversation_id: 'asc_one', input: expect.objectContaining({ action_id: 'action2', expected_version: 2 }) }))
  })
})

describe('pending boundary cancellation', () => {
  it('cancels only the pending original input, never the previous activity', async () => {
    const boundary = { entry_id: 'acm_pending', prompt: '这句是接着刚才，还是另记一件？' }
    const previous = makeTask({ status: 'COMPLETED', committed: [{ kind: 'customer_activity', public_id: 'act_old' }] })
    const messages = [message('receipt', '已记录这条客户活动。'), { ...message('choice', boundary.prompt), boundary }]
    show(view({ version: 3, focused_task: previous, pending_choice: boundary, messages }))
    mocks.choice.mockResolvedValue(reply(view({ version: 4, focused_task: previous, messages: [...messages, message('cancel', '当前这件已停下，之前的对话仍保留。')] })))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    await wrapper.findAll('button').find((b) => b.text().endsWith('算了'))?.trigger('click')
    await flushPromises()
    expect(mocks.choice).toHaveBeenCalledWith(expect.objectContaining({ conversation_id: 'asc_one', entry_id: 'acm_pending', choice: 'CANCEL' }))
    expect(mocks.command).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('已记录这条客户活动。')
    expect(wrapper.find('textarea').attributes('disabled')).toBeUndefined()
  })
})


describe('conversation load failures', () => {
  async function loadError(error: unknown): Promise<string> {
    mocks.open.mockRejectedValue(error)
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    expect(mocks.text).not.toHaveBeenCalled()
    expect(mocks.command).not.toHaveBeenCalled()
    return wrapper.get('[role="alert"]').text()
  }

  it('classifies a schema mismatch without starting a new record', async () => {
    const text = await loadError({
      isAxiosError: true,
      response: { status: 500, data: { error_code: 'DATABASE_SCHEMA_MISMATCH' } }
    })
    expect(text).toContain('数据库结构与当前版本不一致，请联系管理员执行数据库迁移后重试；不会自动开始新的记录。')
  })

  it('asks the user to sign in again when the session is gone', async () => {
    const text = await loadError({ isAxiosError: true, response: { status: 401, data: {} } })
    expect(text).toContain('登录状态已失效，请重新登录后重试；不会自动开始新的记录。')
  })

  it('shows the converged offline banner with retry action when the server cannot be reached', async () => {
    const text = await loadError({ isAxiosError: true, response: undefined })
    expect(text).toContain('网络已断开，已有内容都还在。网络恢复后会自动同步。')
    expect(text).toContain('重试连接')
  })
})


function rejectedCommand(status: number, message = 'rejected', detail: unknown = undefined): Error {
  const data = detail === undefined ? {} : { detail }
  return Object.assign(new Error(message), { isAxiosError: true, response: { status, data } })
}

// 提交中由按钮的忙碌状态表达：文字与宽度不变，所以不再出现「提交处理中…」。
const submitBusy = (wrapper: ReturnType<typeof mount>): boolean => wrapper.findAll('button')
  .some((button) => button.text() === '提交' && button.attributes('aria-busy') === 'true')

async function submitCardText(wrapper: ReturnType<typeof mount>, value: string): Promise<void> {
  const input = wrapper.find('input[type="text"]')
  expect(input.exists()).toBe(true)
  await input.setValue(value)
  const button = wrapper.findAll('button').find((item) => item.text() === '提交')
  expect(button).toBeDefined()
  await button?.trigger('click')
  await flushPromises()
}

describe('customer name text input', () => {
  it('submits trimmed text_input values with the current waiting gate', async () => {
    const prompt = '未找到对应客户，请核对并提供客户准确名称。'
    const current = makeTask({ waiting: field({ field: 'customer', prompt }) })
    const next = makeTask({ waiting: field({ field: 'content', prompt: '请补充沟通内容', action_id: 'action2', expected_version: 2, question_id: 'q2' }) })
    show(view({ focused_task: current, messages: [message('one', prompt, current)] }))
    mocks.command.mockResolvedValue(reply(view({
      version: 1,
      focused_task: next,
      messages: [message('one', prompt, current), message('two', '请补充沟通内容', next)]
    })))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    await submitCardText(wrapper, '  星河  科技  ')
    expect(mocks.command).toHaveBeenCalledTimes(1)
    expect(mocks.command).toHaveBeenCalledWith(expect.objectContaining({
      conversation_id: 'asc_one', expected_version: 0,
      input: expect.objectContaining({
        kind: 'submit_field',
        text: '星河  科技',
        action_id: 'action1',
        expected_version: 1,
        client_request_id: expect.any(String)
      })
    }))
    const requestId = mocks.command.mock.calls[0]?.[0].input.client_request_id as string
    expect(requestId.length).toBeGreaterThanOrEqual(8)
    expect(wrapper.text()).toContain('请补充沟通内容')
    expect(submitBusy(wrapper)).toBe(false)
  })

  it('reads the text payload for a non-customer text input', async () => {
    const current = makeTask({ waiting: field({ field: 'next_action', prompt: '请补充下一步' }) })
    show(view({ focused_task: current, messages: [message('one', '请补充下一步', current)] }))
    mocks.command.mockResolvedValue(reply(view({ version: 1, focused_task: current, messages: [message('one', '请补充下一步', current)] })))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    await submitCardText(wrapper, '周三复盘')
    expect(mocks.command).toHaveBeenCalledWith(expect.objectContaining({
      conversation_id: 'asc_one',
      input: expect.objectContaining({ kind: 'submit_field', text: '周三复盘', action_id: 'action1', expected_version: 1 })
    }))
  })

  it('keeps a blank customer name on the card and does not send it', async () => {
    const prompt = '未找到对应客户，请核对并提供客户准确名称。'
    const current = makeTask({ waiting: field({ field: 'customer', prompt }) })
    show(view({ focused_task: current, messages: [message('one', prompt, current)] }))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    await submitCardText(wrapper, '   ')
    expect(mocks.command).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('请填写客户名称')
    expect(submitBusy(wrapper)).toBe(false)
    expect(wrapper.findAll('button').some((button) => button.text() === '提交' && button.attributes('disabled') === undefined)).toBe(true)
  })

  it('unlocks the card after an explicit validation failure and does not replay it', async () => {
    const prompt = '未找到对应客户，请核对并提供客户准确名称。'
    const current = makeTask({ waiting: field({ field: 'customer', prompt }) })
    show(view({ focused_task: current, messages: [message('one', prompt, current)] }))
    mocks.command.mockRejectedValueOnce(rejectedCommand(422))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    await submitCardText(wrapper, '星河科技')
    expect(mocks.command).toHaveBeenCalledTimes(1)
    expect(wrapper.get('[role="alert"]').text()).toContain('这次提交没有被接受，请按当前提示修改后再提交。')
    expect(submitBusy(wrapper)).toBe(false)
    await wrapper.get('[role="alert"]').get('button').trigger('click')
    await flushPromises()
    expect(mocks.command).toHaveBeenCalledTimes(1)
    mocks.command.mockResolvedValue(reply(view({ version: 1, focused_task: current, messages: [message('one', prompt, current)] })))
    await submitCardText(wrapper, '星河科技')
    expect(mocks.command).toHaveBeenCalledTimes(2)
  })

  it('uses the existing conflict and login sentences for explicit 409 and 401', async () => {
    const prompt = '未找到对应客户，请核对并提供客户准确名称。'
    const current = makeTask({ waiting: field({ field: 'customer', prompt }) })
    show(view({ focused_task: current, messages: [message('one', prompt, current)] }))
    mocks.command.mockRejectedValueOnce(rejectedCommand(409, 'conflict'))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    await submitCardText(wrapper, '星河科技')
    expect(wrapper.get('[role="alert"]').text()).toContain('会话已更新，请查看当前提示；未接受的内容可重新发送。')
    expect(submitBusy(wrapper)).toBe(false)
    expect(mocks.command).toHaveBeenCalledTimes(1)

    mocks.command.mockRejectedValueOnce(rejectedCommand(401, 'unauthorized'))
    await submitCardText(wrapper, '另一家公司')
    expect(wrapper.get('[role="alert"]').text()).toContain('登录状态已失效，请重新登录后重试；不会自动开始新的记录。')
    expect(mocks.command).toHaveBeenCalledTimes(2)
    await flushPromises()
    expect(mocks.command).toHaveBeenCalledTimes(2)
  })

  it('keeps an unknown network result locked while it asks the server and never sends it again', async () => {
    const prompt = '未找到对应客户，请核对并提供客户准确名称。'
    const current = makeTask({ waiting: field({ field: 'customer', prompt }) })
    show(view({ focused_task: current, messages: [message('one', prompt, current)] }))
    mocks.command.mockRejectedValue(Object.assign(new Error('Network Error'), { isAxiosError: true, response: undefined }))
    mocks.requestStatus.mockReturnValue(new Promise(() => undefined))
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      const wrapper = mount(SalesAssistantChat)
      await flushPromises()
      await submitCardText(wrapper, '星河科技')
      await vi.advanceTimersByTimeAsync(2000)
      expect(mocks.requestStatus).toHaveBeenCalledTimes(1)
      expect(mocks.command).toHaveBeenCalledTimes(1)
      expect(submitBusy(wrapper)).toBe(true)
      expect(wrapper.text()).toContain('保存中')
      expect(wrapper.text()).not.toMatch(/Network Error|重试同步/)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('activity kind card outcomes', () => {
  const prompt = '这次沟通属于哪种活动？'
  const kindWaiting = () => makeTask({ waiting: field({ type: 'ACTIVITY_KIND', field: 'activity_kind', prompt, hint: '原文提到：微信' }) })

  it('offers the kind card again with the same request id once the server says it was not saved', async () => {
    const current = kindWaiting()
    const state = view({ focused_task: current, messages: [message('one', prompt, current)] })
    show(state)
    mocks.command.mockRejectedValueOnce(Object.assign(new Error('Network Error'), { isAxiosError: true, response: undefined }))
    mocks.requestStatus.mockResolvedValue({ state: 'not_saved', conversation: state })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      const wrapper = mount(SalesAssistantChat)
      await flushPromises()
      await wrapper.findAll('button').find((button) => button.text().includes('微信跟进'))?.trigger('click')
      await vi.advanceTimersByTimeAsync(2000)

      expect(wrapper.get('[data-agent-ui-card-notice="failed"]').text()).toContain('刚才网络不稳定，这条还没有保存')
      const first = mocks.command.mock.calls[0]?.[0] as { input: { client_request_id: string } }

      mocks.command.mockResolvedValueOnce(reply(view({ version: 1, focused_task: { ...current, waiting: confirmation() }, messages: [message('one', prompt, current)] })))
      await wrapper.findAll('button').find((button) => button.text() === '重新提交')?.trigger('click')
      await flushPromises()

      const second = mocks.command.mock.calls[1]?.[0] as { input: { client_request_id: string, choice: string | null } }
      expect(second.input.client_request_id).toBe(first.input.client_request_id)
      expect(second.input.choice).toBe('WECHAT_FOLLOW_UP')
      expect(wrapper.find('[data-agent-ui-card-notice="failed"]').exists()).toBe(false)
    } finally {
      vi.useRealTimers()
    }
  })

  it('marks the kind card stale when the conversation moved on elsewhere', async () => {
    const current = kindWaiting()
    show(view({ focused_task: current, messages: [message('one', prompt, current)] }))
    mocks.command.mockRejectedValueOnce(rejectedCommand(409, 'conflict'))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    await wrapper.findAll('button').find((button) => button.text().includes('线上会议'))?.trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('已过期')
    expect(wrapper.find('[data-agent-ui-card-notice="expired"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('会话已更新')
    expect(wrapper.findAll('button').filter((button) => button.text().includes('线上会议'))).toHaveLength(0)
  })

  it('keeps the kind card waiting when the choice is outside the issued options', async () => {
    const current = kindWaiting()
    show(view({ focused_task: current, messages: [message('one', prompt, current)] }))
    mocks.command.mockRejectedValueOnce(rejectedCommand(409, 'out of range', '请从卡片给出的活动类型中选择。'))
    const wrapper = mount(SalesAssistantChat)
    await flushPromises()
    await wrapper.findAll('button').find((button) => button.text().includes('微信跟进'))?.trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('请从卡片给出的活动类型中选择。')
    expect(wrapper.text()).not.toContain('已过期')
    expect(wrapper.text()).not.toContain('会话已更新')
    expect(wrapper.findAll('button').some((button) => button.text().includes('微信跟进'))).toBe(true)
  })
})
