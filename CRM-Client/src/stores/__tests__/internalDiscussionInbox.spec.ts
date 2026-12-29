import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import type { DiscussionResolveResponse } from '@/api/internalDiscussion'

const apiMocks = vi.hoisted(() => ({
  getUnreadCount: vi.fn(),
  listInbox: vi.fn(),
  markRead: vi.fn(),
  markAllRead: vi.fn(),
  resolve: vi.fn(),
}))

vi.mock('@/api/internalDiscussion', () => ({
  internalDiscussionApi: apiMocks,
}))
vi.mock('@/utils/logger', () => ({ logger: { warn: vi.fn() } }))
vi.mock('vue-sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}))

import { useGlobalSearchStore } from '@/stores/globalSearch'
import { useInternalDiscussionInboxStore } from '@/stores/internalDiscussionInbox'
import { useTeamStore } from '@/stores/team'

describe('useInternalDiscussionInboxStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    apiMocks.getUnreadCount.mockResolvedValue({ unread_count: 0 })
  })

  it('routes historical contract discussion with journey_public_id directly to deal_journey timeline', async () => {
    const resolved: DiscussionResolveResponse = {
      access_mode: 'full',
      discussion_public_id: 'dsc_aaaa1111222233334444555566667777',
      root_discussion_public_id: 'dsc_aaaa1111222233334444555566667777',
      customer_name: '华宇智算科技有限公司',
      entity_type: 'CONTRACT',
      entity_type_label: '合同',
      open_target: {
        entity_type: 'DEAL_JOURNEY',
        customer_public_id: 'cus_1111',
        journey_public_id: 'djy_9999',
      },
      redacted_thread: null,
    }
    apiMocks.resolve.mockResolvedValue(resolved)

    const inboxStore = useInternalDiscussionInboxStore()
    const globalSearchStore = useGlobalSearchStore()

    const ok = await inboxStore.openDiscussionByPublicId(resolved.discussion_public_id)
    expect(ok).toBe(true)
    expect(inboxStore.redactedDialogOpen).toBe(false)
    expect(globalSearchStore.activeSheet).toEqual({
      type: 'customer',
      customerId: 'cus_1111',
      targetPanel: 'followup',
      targetJourneyId: 'djy_9999',
      targetActivityId: null,
      targetDiscussionId: resolved.discussion_public_id,
    })
  })

  it('falls back to customer followup timeline when resolve open_target has no journey_public_id', async () => {
    const resolved: DiscussionResolveResponse = {
      access_mode: 'full',
      discussion_public_id: 'dsc_cccc1111222233334444555566667777',
      root_discussion_public_id: 'dsc_cccc1111222233334444555566667777',
      customer_name: '华宇智算科技有限公司',
      entity_type: 'CONTRACT',
      entity_type_label: '合同',
      open_target: {
        entity_type: 'CUSTOMER',
        customer_public_id: 'cus_1111',
      },
      redacted_thread: null,
    }
    apiMocks.resolve.mockResolvedValue(resolved)

    const inboxStore = useInternalDiscussionInboxStore()
    const globalSearchStore = useGlobalSearchStore()

    const ok = await inboxStore.openDiscussionByPublicId(resolved.discussion_public_id)
    expect(ok).toBe(true)
    expect(inboxStore.redactedDialogOpen).toBe(false)
    expect(globalSearchStore.activeSheet).toEqual({
      type: 'customer',
      customerId: 'cus_1111',
      targetPanel: 'followup',
      targetActivityId: null,
      targetDiscussionId: resolved.discussion_public_id,
    })
  })
  it('opens standalone redacted reply dialog when resolve returns redacted access', async () => {
    const resolved: DiscussionResolveResponse = {
      access_mode: 'redacted',
      discussion_public_id: 'dsc_bbbb1111222233334444555566667777',
      root_discussion_public_id: 'dsc_bbbb1111222233334444555566667777',
      customer_name: '华宇智算科技有限公司',
      entity_type: 'CONTRACT',
      entity_type_label: '合同',
      open_target: null,
      redacted_thread: {
        root_discussion_public_id: 'dsc_bbbb1111222233334444555566667777',
        target_discussion_public_id: 'dsc_bbbb1111222233334444555566667777',
        customer_name: '华宇智算科技有限公司',
        entity_type: 'CONTRACT',
        entity_type_label: '合同',
        scope_notice: '仅展示讨论正文与所属客户，不显示合同金额与条款',
        root: {
          public_id: 'dsc_bbbb1111222233334444555566667777',
          parent_public_id: null,
          author: { id: 1, name: '陈思远', role_label: '销售经理' },
          content: '@赵凯 请核对违约金上限',
          mentions: [{ user_id: 4, name: '赵凯' }],
          is_deleted: false,
          is_edited: false,
          can_edit: false,
          can_delete: false,
          created_time: '2026-12-28T11:18:00',
          edited_at: null,
        },
        replies: [],
        mention_candidates: [],
      },
    }
    apiMocks.resolve.mockResolvedValue(resolved)

    const inboxStore = useInternalDiscussionInboxStore()
    const globalSearchStore = useGlobalSearchStore()

    const ok = await inboxStore.openDiscussionByPublicId(resolved.discussion_public_id)
    expect(ok).toBe(true)
    expect(globalSearchStore.activeSheet).toBeNull()
    expect(inboxStore.redactedDialogOpen).toBe(true)
    expect(inboxStore.redactedThread?.customer_name).toBe('华宇智算科技有限公司')
  })

  it('clears state when switching teams', async () => {
    const inboxStore = useInternalDiscussionInboxStore()
    const teamStore = useTeamStore()
    inboxStore.unreadCount = 5
    inboxStore.redactedDialogOpen = true

    teamStore.switchRevision += 1
    await nextTick()

    expect(inboxStore.unreadCount).toBe(0)
    expect(inboxStore.redactedDialogOpen).toBe(false)
  })
})
