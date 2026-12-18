import { beforeEach, describe, expect, it, vi } from 'vitest'

const request = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  delete: vi.fn(),
}))

vi.mock('@/utils/request', () => ({ default: request }))

import { assistantConversationsApi } from '@/api/assistantConversations'
import { assistantSettingsApi } from '@/api/assistantSettings'

const conversationSummary = {
  public_id: 'asc_1',
  title: '云杉科技跟进',
  preview: '刚打了电话，客户同意下周演示',
  last_active_time: '2026-12-18T09:30:00',
  version: 3,
  pending: { confirm: 1, supplement: 0, reconcile: 0 }
}

const convention = {
  public_id: 'atc_1',
  kind: 'guidance',
  title: '回答先给结论',
  body: '先给结论，再给依据。',
  draft_body: null,
  status: 'published',
  enabled: true,
  version: 2,
  published_at: '2026-12-01T08:00:00',
  last_modified_time: '2026-12-01T08:00:00'
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('assistantConversationsApi', () => {
  it('creates, lists, renames and deletes conversations against the contract', async () => {
    request.post.mockResolvedValue(conversationSummary)
    request.get.mockResolvedValue({ items: [conversationSummary], next_cursor: 'cursor-2' })
    request.patch.mockResolvedValue(conversationSummary)
    request.delete.mockResolvedValue('')

    await expect(assistantConversationsApi.createConversation('req-1')).resolves.toEqual(conversationSummary)
    expect(request.post).toHaveBeenLastCalledWith('/v1/assistant/conversations', { client_request_id: 'req-1' })

    await expect(assistantConversationsApi.listConversations({ q: ' 云杉 ', cursor: 'cursor-1' })).resolves.toEqual({
      items: [conversationSummary], next_cursor: 'cursor-2'
    })
    expect(request.get).toHaveBeenLastCalledWith('/v1/assistant/conversations', { params: { q: '云杉', cursor: 'cursor-1' } })
    await assistantConversationsApi.listConversations()
    expect(request.get).toHaveBeenLastCalledWith('/v1/assistant/conversations', { params: {} })

    await expect(assistantConversationsApi.renameConversation('asc_1', { title: '新名字', expected_version: 3 })).resolves.toEqual(conversationSummary)
    expect(request.patch).toHaveBeenLastCalledWith('/v1/assistant/conversations/asc_1', { title: '新名字', expected_version: 3 })

    await expect(assistantConversationsApi.deleteConversation('asc_1')).resolves.toBeUndefined()
    expect(request.delete).toHaveBeenLastCalledWith('/v1/assistant/conversations/asc_1')
  })

  it('rejects a delete that unexpectedly returns a body', async () => {
    request.delete.mockResolvedValue({ message: 'deleted' })

    await expect(assistantConversationsApi.deleteConversation('asc_1')).rejects.toThrow()
  })

  it('loads the pending summary and records answer feedback', async () => {
    const pendingSummary = {
      total: 1, confirm: 1, supplement: 0, reconcile: 0,
      items: [{ kind: 'confirm', label: '待确认', conversation_public_id: 'asc_1', task_public_id: 'ast_1' }]
    }
    request.get.mockResolvedValue(pendingSummary)
    request.post.mockResolvedValue({ rating: 'useful', shared: true })

    await expect(assistantConversationsApi.pendingSummary()).resolves.toEqual(pendingSummary)
    expect(request.get).toHaveBeenLastCalledWith('/v1/assistant/pending-summary')

    await expect(assistantConversationsApi.recordFeedback('entry/1', {
      conversation_id: 'asc_1', rating: 'useful', share_consent: true
    })).resolves.toEqual({ rating: 'useful', shared: true })
    expect(request.post).toHaveBeenLastCalledWith(
      '/v1/assistant/conversation/entries/entry%2F1/feedback',
      { conversation_id: 'asc_1', rating: 'useful', share_consent: true }
    )
  })

  it('fails closed when a conversation payload drifts from the contract', async () => {
    request.get.mockResolvedValue({ items: [{ ...conversationSummary, unexpected: true }], next_cursor: null })

    await expect(assistantConversationsApi.listConversations()).rejects.toThrow()
  })
})

describe('assistantSettingsApi', () => {
  it('reads and replaces the user preferences', async () => {
    const view = {
      role_text: '华东区销售', answer_style_text: '先给结论', default_meanings: [],
      feedback_sharing: 'ask', updated_at: '2026-12-18T09:30:00'
    }
    request.get.mockResolvedValue(view)
    request.put.mockResolvedValue(view)

    await expect(assistantSettingsApi.getPreferences()).resolves.toEqual(view)
    expect(request.get).toHaveBeenLastCalledWith('/v1/assistant/preferences')

    const update = { role_text: ' 华东区销售 ', answer_style_text: '', default_meanings: [], feedback_sharing: 'never' as const }
    await expect(assistantSettingsApi.savePreferences(update)).resolves.toEqual(view)
    expect(request.put).toHaveBeenLastCalledWith('/v1/assistant/preferences', update)
  })

  it('refuses to send a preference update that breaks the contract', async () => {
    await expect(assistantSettingsApi.savePreferences({
      role_text: '', answer_style_text: '', default_meanings: [{ ambiguity_key: 'performance', value: '' }], feedback_sharing: 'ask'
    })).rejects.toThrow()
    expect(request.put).not.toHaveBeenCalled()
  })

  it('lists ambiguity terms and conventions', async () => {
    const terms = [{ key: 'performance', term: '业绩', candidates: [{ value: 'signed', label: '有效合同签约额', definition: '…' }] }]
    request.get.mockResolvedValueOnce(terms).mockResolvedValueOnce([convention])

    await expect(assistantSettingsApi.listAmbiguityTerms()).resolves.toEqual(terms)
    expect(request.get).toHaveBeenNthCalledWith(1, '/v1/assistant/ambiguity-terms')
    await expect(assistantSettingsApi.listConventions()).resolves.toEqual([convention])
    expect(request.get).toHaveBeenNthCalledWith(2, '/v1/assistant/conventions')
  })

  it('writes conventions with the version fence on every call', async () => {
    request.post.mockResolvedValue(convention)
    request.patch.mockResolvedValue(convention)
    request.delete.mockResolvedValue('')

    const create = { kind: 'knowledge' as const, title: '报价口径', body: '按标准报价' }
    await expect(assistantSettingsApi.createConvention(create)).resolves.toEqual(convention)
    expect(request.post).toHaveBeenNthCalledWith(1, '/v1/assistant/conventions', create)

    const update = { title: '报价口径 v2', expected_version: 2 }
    await expect(assistantSettingsApi.updateConvention('atc_1', update)).resolves.toEqual(convention)
    expect(request.patch).toHaveBeenLastCalledWith('/v1/assistant/conventions/atc_1', update)

    await assistantSettingsApi.publishConvention('atc_1', 2)
    expect(request.post).toHaveBeenNthCalledWith(2, '/v1/assistant/conventions/atc_1/publish', { expected_version: 2 })

    await assistantSettingsApi.setConventionEnabled('atc_1', { enabled: false, expected_version: 2 })
    expect(request.post).toHaveBeenNthCalledWith(3, '/v1/assistant/conventions/atc_1/enabled', { enabled: false, expected_version: 2 })

    await assistantSettingsApi.deleteConvention('atc_1', 2)
    expect(request.delete).toHaveBeenLastCalledWith('/v1/assistant/conventions/atc_1', { data: { expected_version: 2 } })
  })

  it('rejects a convention update that changes nothing', async () => {
    await expect(assistantSettingsApi.updateConvention('atc_1', { expected_version: 2 })).rejects.toThrow()
    expect(request.patch).not.toHaveBeenCalled()
  })

  it('manages saved questions', async () => {
    const question = {
      public_id: 'asq_1', title: '本月回款', content: '本月回款率是多少', last_modified_time: '2026-12-18T09:30:00'
    }
    request.get.mockResolvedValue([question])
    request.post.mockResolvedValue(question)
    request.delete.mockResolvedValue('')

    await expect(assistantSettingsApi.listSavedQuestions()).resolves.toEqual([question])
    expect(request.get).toHaveBeenLastCalledWith('/v1/assistant/saved-questions')

    const create = { title: '本月回款', content: '本月回款率是多少', client_request_id: 'req-1' }
    await expect(assistantSettingsApi.createSavedQuestion(create)).resolves.toEqual(question)
    expect(request.post).toHaveBeenLastCalledWith('/v1/assistant/saved-questions', create)

    await assistantSettingsApi.deleteSavedQuestion('asq_1')
    expect(request.delete).toHaveBeenLastCalledWith('/v1/assistant/saved-questions/asq_1')
  })
})
