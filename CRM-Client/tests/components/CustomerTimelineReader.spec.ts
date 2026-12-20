import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import type { CustomerTimelineActivityItem } from '@/api/customerTimeline'
import CustomerTimelineReader from '@/components/panels/CustomerTimelineReader.vue'

const item = (overrides: Record<string, unknown> = {}): CustomerTimelineActivityItem => ({
  kind: 'activity',
  id: 'activity:2',
  occurred_at: '2026-12-08T10:00:00',
  journey: null,
  activity: {
    id: 2,
    customer_id: 'cus_1',
    original_lead_id: null,
    deal_journey_id: null,
    activity_kind: 'PHONE_CALL',
    activity_category: 'FOLLOW_UP',
    activity_label: '电话沟通',
    method: '电话沟通',
    title: null,
    source_content: '确认续约预算原文',
    content_json: null,
    summary: '确认续约预算全文',
    brief_summary: '确认续约预算',
    display_summary: '确认续约预算',
    processing_status: 'COMPLETED',
    processing_error: null,
    processed_at: '2026-12-08T10:00:00',
    next_follow_time: null,
    next_action: null,
    occurred_at: '2026-12-08T10:00:00',
    creator_id: '1',
    created_time: '2026-12-08T10:00:00',
    creator_info: { id: '1', name: '张三', avatar_url: null },
    customer_info: { id: 'cus_1', public_id: 'cus_1', account_name: '测试客户' },
    effectiveness_score: null,
    effectiveness_is_valid: null,
    effectiveness_reason: null,
    effectiveness_detail_json: null,
    effectiveness_status: null,
    effectiveness_evaluated_time: null,
    effectiveness_error_message: null,
  },
  ...overrides,
}) as unknown as CustomerTimelineActivityItem

const mountReader = (props: Record<string, unknown> = {}) =>
  mount(CustomerTimelineReader, {
    props: {
      item: item(),
      position: 2,
      total: 7,
      hasPrev: true,
      hasNext: true,
      canDelete: true,
      canProcess: false,
      retrying: false,
      ...props,
    },
    global: {
      stubs: {
        ActivityMarkdownContent: { props: ['content'], template: '<div class="md">{{ content }}</div>' },
      },
    },
  })

describe('CustomerTimelineReader', () => {
  it('shows the summary, the author · method · time line and the body', () => {
    const wrapper = mountReader()

    expect(wrapper.get('.timeline-reader__title').text()).toBe('确认续约预算')
    expect(wrapper.get('.timeline-reader__meta').text()).toContain('张三 · 电话沟通 · ')
    expect(wrapper.get('.md').text()).toContain('确认续约预算')
    expect(wrapper.find('.timeline-reader__notice').exists()).toBe(false)
  })

  it('pages with 上一条 / 下一条 around the position and honours both edges and loading', async () => {
    const wrapper = mountReader()
    expect(wrapper.get('[data-testid="timeline-reading-position"]').text()).toBe('2 / 7')

    await wrapper.get('[data-testid="timeline-reading-prev"]').trigger('click')
    await wrapper.get('[data-testid="timeline-reading-next"]').trigger('click')
    expect(wrapper.emitted('prev')).toHaveLength(1)
    expect(wrapper.emitted('next')).toHaveLength(1)

    const first = mountReader({ position: 1, hasPrev: false, hasNext: true, loadingNext: true })
    expect(first.get('[data-testid="timeline-reading-prev"]').attributes('disabled')).toBeDefined()
    expect(first.get('[data-testid="timeline-reading-next"]').attributes('disabled')).toBeDefined()

    const last = mountReader({ position: 7, hasPrev: true, hasNext: false })
    expect(last.get('[data-testid="timeline-reading-next"]').attributes('disabled')).toBeDefined()
    expect(last.get('[data-testid="timeline-reading-prev"]').attributes('disabled')).toBeUndefined()
  })

  it('offers 删除 only to the author and 重新整理 only for a failed item', async () => {
    const owner = mountReader({ canProcess: true, retrying: true })
    expect(owner.find('[data-testid="timeline-reading-delete"]').exists()).toBe(true)
    expect(owner.get('[data-testid="timeline-reading-process"]').attributes('disabled')).toBeDefined()

    await owner.get('[data-testid="timeline-reading-delete"]').trigger('click')
    expect(owner.emitted('delete')).toHaveLength(1)

    const visitor = mountReader({ canDelete: false, canProcess: false })
    expect(visitor.find('[data-testid="timeline-reading-delete"]').exists()).toBe(false)
    expect(visitor.find('[data-testid="timeline-reading-process"]').exists()).toBe(false)
  })
})
