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
    DropdownMenuSeparator: slotPassthrough('DropdownMenuSeparator'),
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

  it('renders single-row collapsed bar by default and expands into activity composer on click', async () => {
    const wrapper = mountQuickInput()
    expect(wrapper.find('[data-testid="timeline-quick-collapsed-bar"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="timeline-quick-expanded"]').exists()).toBe(false)

    await wrapper.get('[data-testid="timeline-quick-collapsed-activity"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="timeline-quick-expanded"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="timeline-quick-activity-form"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('60分')
  })

  it('submits formal follow-up on ⌘↵ with chip method and smart journey binding', async () => {
    const wrapper = mountQuickInput({ defaultExpanded: true })
    await flushPromises()
    await wrapper.find('[data-testid="timeline-quick-input-method-WECHAT_FOLLOW_UP"]').trigger('click')
    await wrapper.find('[data-testid="timeline-quick-activity-textarea"]').setValue('  客户确认下周走采购流程  ')
    await wrapper.find('[data-testid="timeline-quick-activity-textarea"]').trigger('keydown', { key: 'Enter', metaKey: true })
    await vi.waitFor(() => expect(wrapper.emitted('success')).toHaveLength(1))

    expect(createActivity).toHaveBeenCalledWith('cus_1', expect.objectContaining({
      activity_kind: 'WECHAT_FOLLOW_UP',
      source_content: '客户确认下周走采购流程',
      deal_journey_binding_mode: 'auto',
    }))
  })

  it('confirms before collapsing discards typed content', async () => {
    const wrapper = mountQuickInput({ defaultExpanded: true })
    await flushPromises()
    await wrapper.find('[data-testid="timeline-quick-activity-textarea"]').setValue('还没写完')
    await vi.waitFor(() => expect(wrapper.emitted('dirty-change')?.slice(-1)[0]).toEqual([true]))

    const collapseBtn = wrapper.get('[data-testid="timeline-quick-collapse-btn"]')
    confirmDiscardChanges.mockResolvedValueOnce(false)
    await collapseBtn.trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).toHaveBeenCalledWith('close')
    expect((wrapper.find('[data-testid="timeline-quick-activity-textarea"]').element as HTMLTextAreaElement).value).toBe('还没写完')

    confirmDiscardChanges.mockResolvedValueOnce(true)
    await collapseBtn.trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="timeline-quick-collapsed-bar"]').exists()).toBe(true)
    await vi.waitFor(() => expect(wrapper.emitted('dirty-change')?.slice(-1)[0]).toEqual([false]))
  })

  it('hides 对外跟进 and defaults to 仅内部讨论 when canCreateActivity is false', async () => {
    const wrapper = mountQuickInput({ canCreateActivity: false, defaultExpanded: true })
    await flushPromises()
    expect(wrapper.find('[data-testid="timeline-quick-mode-activity"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="timeline-quick-discussion-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="timeline-quick-discussion-hint"]').text()).toContain('仅内部 · 不计触达')
  })

  it('locks journey in journey mode and submits collaboration todo against DEAL_JOURNEY', async () => {
    const wrapper = mountQuickInput({ lockedJourneyId: JOURNEY_ID, lockedJourneyName: '华东续约旅程', defaultExpanded: true })
    await flushPromises()
    expect(wrapper.find('[data-testid="timeline-quick-input-journey-static"]').text()).toContain('华东续约旅程')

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
})
