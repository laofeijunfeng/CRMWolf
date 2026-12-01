import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import FollowUpList from '../FollowUpList.vue'

const baseActivity = {
  id: 1,
  customer_id: 'cust-1',
  content: '### 核心进展\n- **已确认预算**',
  summary: '### 核心进展\n- **已确认预算**',
  source_content: '原始输入内容',
  method: '电话跟进',
  creator_id: '10',
  created_time: '2026-11-20T10:00:00',
  processing_status: 'COMPLETED',
  effectiveness_status: 'COMPLETED',
  effectiveness_score: 88,
  effectiveness_is_valid: true,
}

describe('FollowUpList Markdown & 3-state AI lifecycle', () => {
  it('keeps plain text rendering by default for LeadDetailSheet (Boundary 3B)', () => {
    const wrapper = mount(FollowUpList, {
      props: {
        followUps: [baseActivity],
        loading: false,
      },
    })
    expect(wrapper.find('[data-activity-markdown]').exists()).toBe(false)
    expect(wrapper.find('h3').exists()).toBe(false)
    expect(wrapper.text()).toContain('### 核心进展')
  })

  it('renders structured Markdown when renderMarkdown is true', () => {
    const wrapper = mount(FollowUpList, {
      props: {
        followUps: [baseActivity],
        loading: false,
        renderMarkdown: true,
      },
    })
    expect(wrapper.find('[data-activity-markdown]').exists()).toBe(true)
    expect(wrapper.find('h3').text()).toBe('核心进展')
    expect(wrapper.find('strong').text()).toBe('已确认预算')
  })

  it('renders structured Markdown summary for MEETING activities instead of shadowing it with meeting_subject', () => {
    const meetingActivity = {
      ...baseActivity,
      id: 4,
      activity_category: 'MEETING',
      activity_kind: 'ONLINE_MEETING',
      method: '线上会议',
      summary: '### 会议要点\n- **POC部署**：确认可行。\n\n### 核心结论\n- 下周三反馈批复。',
      content_json: {
        meeting_subject: 'POC部署评审会',
        key_minutes: ['确认POC可行'],
        markdown_format_version: 1,
      },
    }
    const wrapper = mount(FollowUpList, {
      props: {
        followUps: [meetingActivity],
        loading: false,
        renderMarkdown: true,
      },
    })
    expect(wrapper.find('[data-activity-markdown]').exists()).toBe(true)
    expect(wrapper.findAll('h3').map((el) => el.text())).toEqual(['会议要点', '核心结论'])
    expect(wrapper.find('strong').text()).toBe('POC部署')
  })

  it('rebuilds degraded historical MEETING summary into structured Markdown, removes .meeting-detail table, and strips act_* IDs', () => {
    const legacyMeeting = {
      ...baseActivity,
      id: 5,
      activity_category: 'MEETING',
      activity_kind: 'ONLINE_MEETING',
      method: '线上会议',
      summary: '双方讨论了二期 POC 方案（act_7920528c3ef90b77）',
      next_action: '周四前发送压测报告（act_7920528c3ef90b77）',
      content_json: {
        participants: { internal: ['张三'], customer: ['王总'] },
        key_minutes: ['确认私有化部署架构', '对齐接口边界'],
        risks: ['合同法务审批周期较长'],
        action_items: [
          {
            item_id: 'act_7920528c3ef90b77',
            owner: '张三',
            action: '周四前发送压测报告与报价单',
            due_date: '2026-12-03',
          },
        ],
      },
    }

    const wrapper = mount(FollowUpList, {
      props: {
        followUps: [legacyMeeting],
        loading: false,
        renderMarkdown: true,
      },
    })

    expect(wrapper.find('.meeting-detail').exists()).toBe(false)
    expect(wrapper.find('[data-activity-markdown]').exists()).toBe(true)
    expect(wrapper.findAll('h3').map((el) => el.text())).toEqual(['会议要点', '行动计划'])
    expect(wrapper.find('[data-callout="warning"]').text()).toContain('合同法务审批周期较长')
    expect(wrapper.text()).toContain('我方：张三；客户方：王总')
    expect(wrapper.text()).toContain('周四前发送压测报告与报价单')
    expect(wrapper.text()).not.toContain('act_7920528c3ef90b77')
  })

  it('shows pending loading state and failed retry action with double-click guard', async () => {
    const pendingItem = {
      ...baseActivity,
      id: 2,
      processing_status: 'PENDING',
      effectiveness_status: 'PENDING',
    }
    const failedItem = {
      ...baseActivity,
      id: 3,
      processing_status: 'FAILED',
      effectiveness_status: 'FAILED',
    }

    const wrapper = mount(FollowUpList, {
      props: {
        followUps: [pendingItem, failedItem],
        loading: false,
        renderMarkdown: true,
        allowProcess: true,
        retryingIds: [],
      },
    })

    expect(wrapper.find('[data-activity-processing-status="pending"]').text()).toContain('AI 正在整理与评分')
    const retryBtn = wrapper.find('[data-activity-retry-btn]')
    expect(retryBtn.exists()).toBe(true)
    expect(retryBtn.text()).toContain('重新整理')

    await retryBtn.trigger('click')
    const emitted = wrapper.emitted('process')
    expect(emitted).toHaveLength(1)
    expect(emitted?.[0]?.[0]).toMatchObject({ id: 3 })
    // When retryingIds contains 3, button is disabled and does not emit again
    await wrapper.setProps({ retryingIds: [3] })
    await retryBtn.trigger('click')
    expect(wrapper.emitted('process')).toHaveLength(1)
  })
})
