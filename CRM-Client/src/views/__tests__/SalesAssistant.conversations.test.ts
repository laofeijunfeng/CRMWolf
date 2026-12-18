// @vitest-environment happy-dom
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, onMounted, type VNode } from 'vue'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'
import SalesAssistant from '@/views/SalesAssistant.vue'

const apiMocks = vi.hoisted(() => ({ createConversation: vi.fn() }))
vi.mock('@/api/assistantConversations', () => ({ assistantConversationsApi: apiMocks }))
const toast = vi.hoisted(() => ({ error: vi.fn() }))
vi.mock('vue-sonner', () => ({ toast }))

/** Every chat instance the page mounts, in order, with the conversation the address bar named for it. */
const chatMounts: { instance: number; conversationId: string | null | undefined }[] = []
let instanceSeq = 0
const ChatStub = defineComponent({
  name: 'SalesAssistantChat',
  props: { conversationId: { type: String, default: null } },
  setup(props): () => VNode {
    const instance = ++instanceSeq
    onMounted(() => { chatMounts.push({ instance, conversationId: props.conversationId }) })
    return () => h('div', { 'data-chat': instance })
  },
})

const httpError = (status: number, detail?: string): Error => Object.assign(new Error(`Request failed with status code ${status}`), {
  isAxiosError: true,
  response: { status, data: detail === undefined ? {} : { detail } }
})

let wrapper: VueWrapper | undefined

const openPage = async (path: string): Promise<{ page: VueWrapper; router: Router }> => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/assistant', name: 'SalesAssistant', component: SalesAssistant }],
  })
  await router.push(path)
  await router.isReady()
  const pinia = createPinia()
  setActivePinia(pinia)
  wrapper = mount(SalesAssistant, {
    attachTo: document.body,
    global: { plugins: [pinia, router], stubs: { SalesAssistantChat: ChatStub } },
  })
  await flushPromises()
  return { page: wrapper, router }
}

/** The rep picks a conversation action from inside the chat (top bar menu, history, pending chips). */
const request = async (page: VueWrapper, target: Record<string, unknown>): Promise<void> => {
  page.getComponent(ChatStub).vm.$emit('switch-conversation', target)
  await flushPromises()
}
/** A double click: two requests before the first one settles. */
const requestTwiceAtOnce = async (page: VueWrapper, target: Record<string, unknown>): Promise<void> => {
  const chat = page.getComponent(ChatStub)
  chat.vm.$emit('switch-conversation', target)
  chat.vm.$emit('switch-conversation', target)
  await flushPromises()
}

beforeEach(() => {
  chatMounts.length = 0
  instanceSeq = 0
  sessionStorage.clear()
})
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
})

describe('SalesAssistant page conversation switching', () => {
  it('leaves no deleted conversation on screen when the address bar names none', async () => {
    const { page, router } = await openPage('/assistant')
    const before = page.get('[data-chat]').attributes('data-chat')

    await request(page, { kind: 'latest' })

    // Nothing to navigate: the chat is replaced in place and opens the owner's latest conversation.
    expect(router.currentRoute.value.fullPath).toBe('/assistant')
    expect(chatMounts).toHaveLength(2)
    expect(chatMounts[1]?.conversationId).toBeNull()
    expect(page.get('[data-chat]').attributes('data-chat')).not.toBe(before)
  })

  it('drops the deleted conversation from the address bar and reopens the latest one', async () => {
    const { page, router } = await openPage('/assistant?c=asc_1')
    expect(chatMounts.map((mounted) => mounted.conversationId)).toEqual(['asc_1'])

    await request(page, { kind: 'latest' })

    expect(router.currentRoute.value.query['c']).toBeUndefined()
    expect(chatMounts).toHaveLength(2)
    expect(chatMounts[1]?.conversationId).toBeNull()
  })

  it('explains a failed new-conversation request and creates only once per click', async () => {
    apiMocks.createConversation.mockRejectedValue(httpError(500, '服务暂时不可用，请稍后再试'))
    const { page, router } = await openPage('/assistant')

    await requestTwiceAtOnce(page, { kind: 'new' })

    expect(apiMocks.createConversation).toHaveBeenCalledTimes(1)
    expect(toast.error).toHaveBeenCalledWith('服务暂时不可用，请稍后再试')
    expect(router.currentRoute.value.fullPath).toBe('/assistant')
    expect(chatMounts).toHaveLength(1)

    // The guard releases after a failure, so the rep can try again; offline keeps the page's own wording.
    apiMocks.createConversation.mockRejectedValue(new Error('Network Error'))
    await request(page, { kind: 'new' })
    expect(apiMocks.createConversation).toHaveBeenCalledTimes(2)
    expect(toast.error).toHaveBeenLastCalledWith('新建会话失败，请重试。')
    expect(chatMounts).toHaveLength(1)
  })

  it('opens the conversation a new-conversation request created', async () => {
    apiMocks.createConversation.mockResolvedValue({
      public_id: 'asc_new', title: null, preview: '', last_active_time: '2026-12-18T09:30:00',
      version: 1, pending: { confirm: 0, supplement: 0, reconcile: 0 }
    })
    const { page, router } = await openPage('/assistant')

    await request(page, { kind: 'new' })

    expect(router.currentRoute.value.query['c']).toBe('asc_new')
    expect(chatMounts.map((mounted) => mounted.conversationId)).toEqual([null, 'asc_new'])
  })
})
