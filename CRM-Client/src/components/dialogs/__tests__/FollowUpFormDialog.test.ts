import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h, type Component, type VNode } from 'vue'
import FollowUpFormDialog from '@/components/dialogs/FollowUpFormDialog.vue'

const { createActivity, createActivityAndCompleteTracking, toast } = vi.hoisted(() => ({
  createActivity: vi.fn(),
  createActivityAndCompleteTracking: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn() },
}))

vi.mock('@/api/customerActivity', () => ({
  default: {
    createActivity,
    createActivityAndCompleteTracking,
  },
}))
vi.mock('vue-sonner', () => ({ toast }))

function passthrough(name: string): Component {
  return defineComponent({
    name,
    setup(_, { slots }): () => VNode {
      return () => h('div', slots['default']?.())
    },
  })
}

vi.mock('@/components/ui/dialog', () => ({
  Dialog: defineComponent({
    name: 'UiDialog',
    props: { open: Boolean },
    emits: ['update:open'],
    setup(props, { slots }): () => VNode | null {
      return () => (props.open ? h('section', { role: 'dialog' }, slots['default']?.()) : null)
    },
  }),
  DialogContent: passthrough('UiDialogContent'),
  DialogHeader: passthrough('UiDialogHeader'),
  DialogTitle: passthrough('UiDialogTitle'),
  DialogDescription: passthrough('UiDialogDescription'),
  DialogFooter: passthrough('UiDialogFooter'),
}))

vi.mock('@/components/crmwolf', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>()
  return {
    ...actual,
    DateField: defineComponent({
      name: 'DateField',
      props: {
        id: { type: String, default: '' },
        label: { type: String, default: '' },
        placeholder: { type: String, default: '' },
      },
      emits: ['update:modelValue'],
      setup(props): () => VNode {
        return () => h('div', [
          h('label', { for: props.id }, props.label),
          h('input', { id: props.id, placeholder: props.placeholder }),
        ])
      },
    }),
  }
})

describe('FollowUpFormDialog', () => {
  beforeEach(() => {
    createActivity.mockResolvedValue({})
    createActivityAndCompleteTracking.mockResolvedValue({})
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('renders optional next-step copy and long-term note footer hint without scoring copy', async () => {
    const wrapper = mount(FollowUpFormDialog, {
      props: { customerId: 'cus_1', open: true },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="follow-up-principles-updated-badge"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="follow-up-principles-box"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('下次跟进时间（可选）')
    expect(wrapper.get('#follow-up-next-time').attributes('placeholder')).toBe('如有安排再选，可留空')
    expect(wrapper.text()).toContain('下一步动作（可选）')
    expect(wrapper.get('#follow-up-next-action').attributes('placeholder')).toBe('可留空；填写后自动生成待办')
    expect(wrapper.get('[data-testid="follow-up-footer-hint"]').text())
      .toBe('提交后后台自动触发更新「客户长期笔记」')
  })

  it('submits cleanly when next_follow_time and next_action are left blank', async () => {
    const wrapper = mount(FollowUpFormDialog, {
      props: { customerId: 'cus_1', open: true },
    })
    await flushPromises()

    await wrapper.get('#follow-up-method-PHONE_FOLLOW_UP').trigger('click')
    await wrapper.get('#follow-up-content').setValue('信息部确认压测指标全部通过，后续转入采购和法务审批。')
    await wrapper.get('#follow-up-form').trigger('submit')

    await vi.waitFor(() => expect(createActivity).toHaveBeenCalledWith('cus_1', {
      activity_kind: 'PHONE_FOLLOW_UP',
      source_content: '信息部确认压测指标全部通过，后续转入采购和法务审批。',
      next_follow_time: null,
      next_follow_time_source: null,
      next_action: null,
    }))
    expect(wrapper.emitted('success')).toEqual([[null]])
  })
})
