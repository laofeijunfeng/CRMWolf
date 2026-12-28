import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import type { MentionCandidatesResponse } from '@/api/internalDiscussion'

const apiMocks = vi.hoisted(() => ({
  listMentionCandidates: vi.fn(),
}))

vi.mock('@/api/internalDiscussion', () => ({
  internalDiscussionApi: apiMocks,
}))

import DiscussionComposer from '../DiscussionComposer.vue'

const sampleCandidates: MentionCandidatesResponse = {
  entity_type: 'CONTRACT',
  entity_id: '401',
  customer_public_id: 'cus_11111111111111111111111111111111',
  customer_name: '华宇智算科技有限公司',
  can_grant_collaborator: true,
  customer_team: [
    {
      user_id: 2,
      name: '周敏',
      avatar_url: null,
      role_subtitle: '售前 · 协作成员',
      access_tag: 'authorized',
      access_label: '有权看本单',
      has_entity_access: true,
      is_customer_owner: false,
      is_customer_member: true,
      can_be_granted_collaborator: false,
    },
  ],
  authorized_team: [
    {
      user_id: 3,
      name: '林知微',
      avatar_url: null,
      role_subtitle: '销售总监',
      access_tag: 'team_wide',
      access_label: '全团队可见',
      has_entity_access: true,
      is_customer_owner: false,
      is_customer_member: false,
      can_be_granted_collaborator: false,
    },
  ],
  unauthorized_team: [
    {
      user_id: 4,
      name: '赵凯',
      avatar_url: null,
      role_subtitle: '法务',
      access_tag: 'unauthorized',
      access_label: '无单据查看权',
      has_entity_access: false,
      is_customer_owner: false,
      is_customer_member: false,
      can_be_granted_collaborator: true,
    },
    {
      user_id: 5,
      name: '王丽',
      avatar_url: null,
      role_subtitle: '售前专家',
      access_tag: 'unauthorized',
      access_label: '无单据查看权',
      has_entity_access: false,
      is_customer_owner: false,
      is_customer_member: false,
      can_be_granted_collaborator: true,
    },
  ],
}

describe('DiscussionComposer', () => {
  let wrapper: VueWrapper | null = null

  beforeEach(() => {
    vi.useFakeTimers()
    vi.clearAllMocks()
    apiMocks.listMentionCandidates.mockResolvedValue(sampleCandidates)
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
    vi.useRealTimers()
  })

  it('shows 3-tier candidates on @ and merges multiple unauthorized colleagues into one Q5=A grant checkbox', async () => {
    wrapper = mount(DiscussionComposer, {
      props: {
        entityType: 'CONTRACT',
        entityId: '401',
        customerName: '华宇智算科技有限公司',
      },
    })

    const textarea = wrapper.get('[data-testid="discussion-composer-textarea"]')
    await textarea.setValue('@')
    ;(textarea.element as HTMLTextAreaElement).setSelectionRange(1, 1)
    await textarea.trigger('input')
    vi.advanceTimersByTime(150)
    await flushPromises()

    const picker = wrapper.get('[data-testid="discussion-mention-picker"]')
    expect(picker.text()).toContain('本客户协作团队（优先推荐）')
    expect(picker.text()).toContain('同团队有权查看本单据')
    expect(picker.text()).toContain('无当前单据查看权')

    // Pick 赵凯 (unauthorized #1)
    await wrapper.get('[data-testid="mention-candidate-4"]').trigger('mousedown')
    // Type @ again and pick 王丽 (unauthorized #2)
    const nextVal = `${(textarea.element as HTMLTextAreaElement).value}@`
    await textarea.setValue(nextVal)
    ;(textarea.element as HTMLTextAreaElement).setSelectionRange(nextVal.length, nextVal.length)
    await textarea.trigger('input')
    vi.advanceTimersByTime(150)
    await flushPromises()
    await wrapper.get('[data-testid="mention-candidate-5"]').trigger('mousedown')

    // Combined Q5=A banner should list both names in one checkbox
    const banner = wrapper.get('[data-testid="discussion-grant-collaborator-banner"]')
    expect(banner.text()).toContain('同步将「赵凯、王丽」加为华宇智算科技有限公司客户协作成员（仅查看）')

    // Submit with checkbox checked -> includes both grantCollaboratorUserIds
    await textarea.setValue(`${(textarea.element as HTMLTextAreaElement).value}请核对第 4 条`)
    await wrapper.get('[data-testid="discussion-submit-btn"]').trigger('click')

    const emitted = wrapper.emitted('submit')
    expect(emitted).toBeTruthy()
    expect(emitted?.[0]?.[0]).toMatchObject({
      entityType: 'CONTRACT',
      entityId: '401',
      mentionedUserIds: [4, 5],
      grantCollaboratorUserIds: [4, 5],
    })
  })

  it('shows redaction notice instead of grant checkbox when operator cannot manage customer members', async () => {
    apiMocks.listMentionCandidates.mockResolvedValue({
      ...sampleCandidates,
      can_grant_collaborator: false,
    })

    wrapper = mount(DiscussionComposer, {
      props: {
        entityType: 'CONTRACT',
        entityId: '401',
      },
    })

    const textarea = wrapper.get('[data-testid="discussion-composer-textarea"]')
    await textarea.setValue('@')
    ;(textarea.element as HTMLTextAreaElement).setSelectionRange(1, 1)
    await textarea.trigger('input')
    vi.advanceTimersByTime(150)
    await flushPromises()
    await wrapper.get('[data-testid="mention-candidate-4"]').trigger('mousedown')

    expect(wrapper.find('[data-testid="discussion-grant-collaborator-banner"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="discussion-redacted-only-notice"]').text()).toContain('脱敏提醒')

    await wrapper.get('[data-testid="discussion-submit-btn"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toMatchObject({
      mentionedUserIds: [4],
      grantCollaboratorUserIds: [],
    })
  })

  it('assigns distinct checkbox id/for attributes when multiple composers mount simultaneously', async () => {
    const first = mount(DiscussionComposer, {
      props: { entityType: 'CONTRACT', entityId: '401', customerName: '华宇智算科技有限公司' },
    })
    const second = mount(DiscussionComposer, {
      props: { entityType: 'CONTRACT', entityId: '401', customerName: '华宇智算科技有限公司', compact: true },
    })
    try {
      for (const inst of [first, second]) {
        const ta = inst.get('[data-testid="discussion-composer-textarea"]')
        await ta.setValue('@')
        ;(ta.element as HTMLTextAreaElement).setSelectionRange(1, 1)
        await ta.trigger('input')
        vi.advanceTimersByTime(150)
        await flushPromises()
        await inst.get('[data-testid="mention-candidate-4"]').trigger('mousedown')
      }

      const id1 = first.get('[data-testid="discussion-grant-collaborator-checkbox"]').attributes('id')
      const id2 = second.get('[data-testid="discussion-grant-collaborator-checkbox"]').attributes('id')
      const for1 = first.get('[data-testid="discussion-grant-collaborator-banner"] label').attributes('for')
      const for2 = second.get('[data-testid="discussion-grant-collaborator-banner"] label').attributes('for')

      expect(id1).toBeTruthy()
      expect(id2).toBeTruthy()
      expect(id1).not.toBe(id2)
      expect(for1).toBe(id1)
      expect(for2).toBe(id2)
    } finally {
      first.unmount()
      second.unmount()
    }
  })
})
