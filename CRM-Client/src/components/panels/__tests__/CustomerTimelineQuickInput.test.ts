import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, type Component, type VNode } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type * as CrmwolfModule from '@/components/crmwolf'

const {
  createActivity,
  createDiscussion,
  listMentionCandidates,
  createCollaborationTodo,
  confirmDiscardChanges,
  toast,
} = vi.hoisted(() => ({
  createActivity: vi.fn(),
  createDiscussion: vi.fn(),
  listMentionCandidates: vi.fn(),
  createCollaborationTodo: vi.fn(),
  confirmDiscardChanges: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}))

vi.mock('@/api/customerActivity', () => ({ default: { createActivity } }))
vi.mock('@/api/internalDiscussion', () => ({
  internalDiscussionApi: {
    create: createDiscussion,
    listMentionCandidates,
  },
}))
vi.mock('@/api/followUpTask', () => ({
  followUpTaskApi: {
    createCollaborationTodo,
  },
}))
vi.mock('@/utils/confirmDialog', () => ({ confirmDiscardChanges }))
vi.mock('vue-sonner', () => ({ toast }))

vi.mock('@/components/ui/select', () => ({
  Select: defineComponent({
    name: 'SelectStub',
    props: { modelValue: { type: String, default: '' } },
    emits: ['update:modelValue'],
    setup: (props, { emit, slots }) => (): VNode => h('select', {
      'data-testid': 'journey-select',
      value: props.modelValue,
      onChange: (event: Event) => emit('update:modelValue', (event.target as HTMLSelectElement).value),
    }, slots['default']?.()),
  }),
  SelectTrigger: defineComponent({ name: 'SelectTrigger', setup: () => (): null => null }),
  SelectValue: defineComponent({ name: 'SelectValue', setup: () => (): null => null }),
  SelectContent: defineComponent({
    name: 'SelectContent',
    setup: (_, { slots }) => (): VNode[] | undefined => slots['default']?.(),
  }),
  SelectItem: defineComponent({
    name: 'SelectItem',
    props: { value: { type: String, required: true } },
    setup: (props, { slots }) => (): VNode => h('option', { value: props.value }, slots['default']?.()),
  }),
}))

vi.mock('@/components/ui/dropdown-menu', () => {
  const slotPassthrough = (name: string): Component => defineComponent({
    name,
    setup: (_, { slots }) => (): VNode[] | undefined => slots['default']?.(),
  })
  return {
    DropdownMenu: slotPassthrough('DropdownMenu'),
    DropdownMenuTrigger: slotPassthrough('DropdownMenuTrigger'),
    DropdownMenuContent: slotPassthrough('DropdownMenuContent'),
    DropdownMenuItem: defineComponent({
      name: 'DropdownMenuItem',
      emits: ['select'],
      setup: (_, { emit, slots }) => (): VNode =>
        h('button', { type: 'button', onClick: () => emit('select') }, slots['default']?.()),
    }),
  }
})

vi.mock('@/components/todo/AssigneePicker.vue', () => ({
  default: defineComponent({
    name: 'AssigneePicker',
    props: { modelValue: { type: [String, Number, null], default: null } },
    emits: ['update:modelValue'],
    setup: (_, { emit }) => (): VNode => h('button', {
      type: 'button',
      'data-testid': 'mock-assignee-picker',
      onClick: () => emit('update:modelValue', '42'),
    }, '选负责人'),
  }),
}))

vi.mock('@/components/crmwolf', async (importOriginal) => ({
  ...(await importOriginal<typeof CrmwolfModule>()),
  DateField: defineComponent({
    name: 'DateField',
    props: {
      id: { type: String, default: '' },
      label: { type: String, default: '' },
      placeholder: { type: String, default: '' },
    },
    emits: ['update:modelValue'],
    setup: (props, { emit }) => (): VNode => h('input', {
      id: props.id,
      type: 'date',
      'data-label': props.label,
      placeholder: props.placeholder,
      onChange: (event: Event) => emit('update:modelValue', new Date(`${(event.target as HTMLInputElement).value}T00:00:00`)),
    }),
  }),
}))

import CustomerTimelineQuickInput from '@/components/panels/CustomerTimelineQuickInput.vue'

const JOURNEY_ID = `djy_${'b'.repeat(32)}`

const mountQuickInput = (extraProps: Record<string, unknown> = {}): VueWrapper => {
  const pinia = createPinia()
  setActivePinia(pinia)
  return mount(CustomerTimelineQuickInput, {
    props: {
      customerId: 'cus_1',
      customerName: '测试客户',
      journeys: [{ public_id: JOURNEY_ID, name: '华东续约旅程' }],
      canCreateActivity: true,
      ...extraProps,
    },
    global: { plugins: [pinia] },
  })
}

enableAutoUnmount(afterEach)

describe('CustomerTimelineQuickInput (3-in-1)', () => {
  beforeEach(() => {
    createActivity.mockResolvedValue({})
    createDiscussion.mockResolvedValue({ public_id: 'dsc_new_1' })
    listMentionCandidates.mockResolvedValue({
      customer_name: '测试客户',
      can_grant_collaborator: false,
      customer_team: [],
      authorized_team: [],
      unauthorized_team: [],
    })
    createCollaborationTodo.mockResolvedValue({ public_id: 'tsk_new_1' })
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('submits formal follow-up on ⌘↵ with chip method, chosen journey and next step', async () => {
    const wrapper = mountQuickInput()
    await wrapper.find('[data-testid="timeline-quick-input-method-WECHAT_FOLLOW_UP"]').trigger('click')
    await wrapper.find('#timeline-quick-input-content').setValue('  客户确认下周走采购流程  ')
    await wrapper.find('[data-testid="journey-select"]').setValue(JOURNEY_ID)
    await wrapper.find('#timeline-quick-input-next-time').setValue('2026-12-20')
    await wrapper.find('#timeline-quick-input-next-action').setValue('  发送报价单  ')
    await wrapper.find('form').trigger('keydown', { key: 'Enter', metaKey: true })
    await vi.waitFor(() => expect(wrapper.emitted('success')).toHaveLength(1))

    expect(createActivity).toHaveBeenCalledWith('cus_1', {
      activity_kind: 'WECHAT_FOLLOW_UP',
      source_content: '  客户确认下周走采购流程  ',
      next_follow_time: '2026-12-20',
      next_follow_time_source: 'USER',
      next_action: '发送报价单',
      deal_journey_public_id: JOURNEY_ID,
    })
  })

  it('leaves journey to server inference under 自动关联 and supports methods behind 更多', async () => {
    const wrapper = mountQuickInput()
    await wrapper.find('[data-testid="timeline-quick-input-method-EMAIL_FOLLOW_UP"]').trigger('click')
    await wrapper.find('#timeline-quick-input-content').setValue('邮件发送方案')
    await wrapper.find('form').trigger('submit')

    await vi.waitFor(() => expect(createActivity).toHaveBeenCalledWith('cus_1', expect.objectContaining({
      activity_kind: 'EMAIL_FOLLOW_UP',
      next_follow_time: null,
      next_follow_time_source: null,
      deal_journey_public_id: null,
    })))
  })

  it('does not submit without a method and keeps the draft open', async () => {
    const wrapper = mountQuickInput()
    await wrapper.find('#timeline-quick-input-content').setValue('只写了内容')
    await wrapper.find('form').trigger('keydown', { key: 'Enter', ctrlKey: true })

    await vi.waitFor(() =>
      expect(wrapper.find('#timeline-quick-input-method-error').text()).toBe('请选择活动类型'),
    )
    expect(createActivity).not.toHaveBeenCalled()
  })

  it('confirms before reset/cancel discards typed content', async () => {
    const wrapper = mountQuickInput()
    await wrapper.find('#timeline-quick-input-content').setValue('还没写完')
    await vi.waitFor(() => expect(wrapper.emitted('dirty-change')?.slice(-1)[0]).toEqual([true]))

    const clearBtn = wrapper.findAll('button').find((button) => button.text() === '取消')
    confirmDiscardChanges.mockResolvedValueOnce(false)
    await clearBtn?.trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).toHaveBeenCalledWith('close')
    expect((wrapper.find('#timeline-quick-input-content').element as HTMLTextAreaElement).value).toBe('还没写完')

    confirmDiscardChanges.mockResolvedValueOnce(true)
    await clearBtn?.trigger('click')
    await flushPromises()
    expect((wrapper.find('#timeline-quick-input-content').element as HTMLTextAreaElement).value).toBe('')
    await vi.waitFor(() => expect(wrapper.emitted('dirty-change')?.slice(-1)[0]).toEqual([false]))
  })

  it('hides 记跟进 and defaults to 内部讨论 when canCreateActivity is false', async () => {
    const wrapper = mountQuickInput({ canCreateActivity: false })
    await flushPromises()
    expect(wrapper.find('[data-testid="timeline-quick-mode-activity"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="timeline-quick-discussion-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="timeline-quick-discussion-hint"]').text()).toContain('仅内部同事可见')
  })

  it('locks journey in journey mode and submits collaboration todo against DEAL_JOURNEY', async () => {
    const wrapper = mountQuickInput({ lockedJourneyId: JOURNEY_ID, lockedJourneyName: '华东续约旅程' })
    expect(wrapper.find('[data-testid="timeline-quick-locked-journey-badge"]').text()).toContain('自动关联：本业务旅程')

    await wrapper.find('[data-testid="timeline-quick-mode-todo"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="timeline-quick-todo-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="timeline-quick-todo-target"]').exists()).toBe(false)

    await wrapper.find('[data-testid="mock-assignee-picker"]').trigger('click')
    await wrapper.find('[data-testid="timeline-quick-todo-title"]').setValue('请法务复核补充协议')
    await wrapper.find('[data-testid="timeline-quick-todo-submit"]').trigger('click')
    await flushPromises()

    expect(createCollaborationTodo).toHaveBeenCalledWith(expect.objectContaining({
      title: '请法务复核补充协议',
      assignee_id: '42',
      linked_entity_type: 'DEAL_JOURNEY',
      linked_entity_id: JOURNEY_ID,
    }))
    expect(wrapper.emitted('todo-created')).toHaveLength(1)
  })

  it('displays optional next-step labels, placeholders, and long-term note footer hint', () => {
    const wrapper = mountQuickInput()
    expect(wrapper.get('#timeline-quick-input-next-time').attributes('data-label')).toBe('下次跟进时间（可选）')
    expect(wrapper.get('#timeline-quick-input-next-time').attributes('placeholder')).toBe('如有安排再选，可留空')
    expect(wrapper.text()).toContain('下一步动作（可选）')
    expect(wrapper.get('#timeline-quick-input-next-action').attributes('placeholder')).toBe('可留空；填写后自动生成待办')
    expect(wrapper.get('[data-testid="timeline-quick-input-hint"]').text()).toBe('提交后后台自动触发更新「客户长期笔记」')
  })
})
