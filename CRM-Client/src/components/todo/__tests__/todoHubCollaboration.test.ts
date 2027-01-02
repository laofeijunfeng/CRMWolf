import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent } from 'vue'
import AssigneePicker from '@/components/todo/AssigneePicker.vue'
import {
  combineDueDateAndTime,
  defaultCollaborationDueParts,
  formatRelativeTodoDue,
} from '@/components/todo/todoUtils'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'

const followUpTaskApiMocks = vi.hoisted(() => ({
  getUrgentSummary: vi.fn(),
  listAssigneeCandidates: vi.fn(),
}))

const confirmationApiMocks = vi.hoisted(() => ({
  getPendingCount: vi.fn().mockResolvedValue(0),
  resolve: vi.fn(),
}))

vi.mock('@/api/followUpTask', () => ({
  followUpTaskApi: followUpTaskApiMocks,
  followUpConfirmationApi: confirmationApiMocks,
}))

vi.mock('@/utils/logger', () => ({
  logger: { warn: vi.fn() },
}))

const PassThroughStub = defineComponent({
  name: 'PassThroughStub',
  template: '<div><slot /></div>',
})

describe('todoUtils', () => {
  it('defaults collaboration due time to today 18:00 before 18:00 and tomorrow 18:00 at or after 18:00', () => {
    const morning = defaultCollaborationDueParts(new Date(2026, 11, 28, 10, 30, 0))
    expect(combineDueDateAndTime(morning.date, morning.timeSlot)).toBe('2026-12-28T18:00:00')

    const atCutoff = defaultCollaborationDueParts(new Date(2026, 11, 28, 18, 0, 0))
    expect(combineDueDateAndTime(atCutoff.date, atCutoff.timeSlot)).toBe('2026-12-29T18:00:00')

    const lateNight = defaultCollaborationDueParts(new Date(2026, 11, 28, 22, 15, 0))
    expect(combineDueDateAndTime(lateNight.date, lateNight.timeSlot)).toBe('2026-12-29T18:00:00')
  })

  it('formats overdue, today, and closed todo due labels consistently', () => {
    const now = new Date(2026, 11, 28, 14, 0, 0)
    expect(formatRelativeTodoDue({ due_at: '2026-12-27T10:00:00', status: 'OPEN' }, now)).toEqual({
      label: '逾期 2 天',
      tone: 'overdue',
    })
    expect(formatRelativeTodoDue({ due_at: '2026-12-28T18:00:00', status: 'OPEN' }, now)).toEqual({
      label: '今日 18:00',
      tone: 'today',
    })
    expect(formatRelativeTodoDue({ due_at: '2026-12-27T10:00:00', status: 'COMPLETED' }, now)).toEqual({
      label: '12-27 10:00',
      tone: 'closed',
    })
  })

  it('treats day-level deadlines as due all day and overdue only from the next day (CRM-338)', () => {
    const now = new Date(2026, 11, 28, 14, 0, 0)
    const dayLevel = (dueAt: string): ReturnType<typeof formatRelativeTodoDue> =>
      formatRelativeTodoDue({ due_at: dueAt, due_at_granularity: 'DATE', status: 'OPEN' }, now)

    expect(dayLevel('2026-12-28T00:00:00')).toEqual({ label: '今日 00:00', tone: 'today' })
    expect(dayLevel('2026-12-27T00:00:00')).toEqual({ label: '逾期 1 天', tone: 'overdue' })
    expect(
      formatRelativeTodoDue({ due_at: '2026-12-28T09:00:00', due_at_granularity: 'DATETIME', status: 'OPEN' }, now).tone,
    ).toBe('overdue')
  })
})

describe('useFollowUpConfirmationStore urgent summary deduplication', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('keeps urgentCount at 0 until fetchUrgentSummary loads and never falls back to pendingCount (CRM-338)', async () => {
    const store = useFollowUpConfirmationStore()
    store.pendingCount = 2
    expect(store.urgentCount).toBe(0)
    followUpTaskApiMocks.getUrgentSummary.mockResolvedValue({
      urgent_count: 4,
      pending_confirmation_count: 2,
      overdue_count: 3,
      due_today_count: 1,
      open_total: 6,
      open_follow_up_count: 2,
      open_collaboration_count: 4,
      assigned_by_me_open_count: 1,
    })

    await store.fetchUrgentSummary()
    expect(store.urgentSummaryLoaded).toBe(true)
    expect(store.urgentCount).toBe(4)
    expect(store.pendingCount).toBe(2)
    expect(store.urgentSummary.overdue_count).toBe(3)
  })
})

describe('AssigneePicker permission grouping', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders authorized and masked groups and emits selected assignee id', async () => {
    followUpTaskApiMocks.listAssigneeCandidates.mockResolvedValue({
      entity_type: 'CONTRACT',
      entity_id: '101',
      entity_type_label: '合同',
      entity_label: 'HT-2026-001',
      recommended: [
        {
          id: 'u_owner',
          name: '陈明',
          avatar_url: null,
          role_names: ['法务专员'],
          primary_role_name: '法务专员',
          is_owner: true,
          can_view_entity: true,
          is_recommended: true,
          access_tag: null,
        },
      ],
      others: [
        {
          id: 'u_masked',
          name: '王琳',
          avatar_url: null,
          role_names: ['商务运营'],
          primary_role_name: '商务运营',
          is_owner: false,
          can_view_entity: false,
          is_recommended: false,
          access_tag: '脱敏摘要 · 不露金额',
        },
      ],
      authorized: [
        {
          id: 'u_owner',
          name: '陈明',
          avatar_url: null,
          role_names: ['法务专员'],
          primary_role_name: '法务专员',
          is_owner: true,
          can_view_entity: true,
          is_recommended: true,
          access_tag: null,
        },
      ],
      masked: [
        {
          id: 'u_masked',
          name: '王琳',
          avatar_url: null,
          role_names: ['商务运营'],
          primary_role_name: '商务运营',
          is_owner: false,
          can_view_entity: false,
          is_recommended: false,
          access_tag: '脱敏摘要 · 不露金额',
        },
      ],
    })

    const wrapper = mount(AssigneePicker, {
      props: {
        modelValue: 'u_owner',
        entityType: 'CONTRACT',
        entityId: '101',
      },
      global: {
        stubs: {
          Popover: PassThroughStub,
          PopoverTrigger: PassThroughStub,
          PopoverContent: PassThroughStub,
          InputField: PassThroughStub,
        },
      },
    })

    await flushPromises()

    expect(followUpTaskApiMocks.listAssigneeCandidates).toHaveBeenCalledWith('CONTRACT', '101')
    expect(wrapper.get('[data-testid="assignee-group-recommended"]').text()).toContain('陈明')
    expect(wrapper.get('[data-testid="assignee-group-others"]').text()).toContain('王琳')
    expect(wrapper.get('[data-testid="assignee-group-others"]').text()).toContain('脱敏摘要')

    await wrapper.get('[data-testid="assignee-option-u_masked"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([['u_masked']])
  })
})
