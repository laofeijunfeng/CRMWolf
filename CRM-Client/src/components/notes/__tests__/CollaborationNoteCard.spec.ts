import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import CollaborationNoteCard from '../CollaborationNoteCard.vue'
import {
  collaborationNoteApi,
  type CollaborationNoteResponse,
} from '@/api/collaborationNote'

function buildCardNote(overrides: Partial<CollaborationNoteResponse> = {}): CollaborationNoteResponse {
  return {
    available: true,
    unavailable_reason: null,
    exists: true,
    public_id: 'cnt_001',
    scope_type: 'CUSTOMER',
    scope_label: '客户长期笔记',
    scope_badge: 'AI 持续提炼',
    shared_scope_label: '全客户共用 · AI 提炼',
    entity_type: 'CUSTOMER',
    entity_id: 'cus_001',
    customer_public_id: 'cus_001',
    customer_name: '华宇智算科技有限公司',
    deal_journey_public_id: null,
    deal_journey_name: null,
    primary_opportunity_number: null,
    title: '华宇智算长期画像',
    content: '## 一、决策链\n- **张明远（CTO）**：关注信创部署与高可用',
    excerpt: '张明远（CTO）：关注信创部署与高可用',
    version: 3,
    can_edit: true,
    readonly_reason: null,
    created_by: null,
    updated_by: null,
    created_time: '2026-12-28T10:00:00',
    updated_time: new Date().toISOString(),
    recent_activities: [],
    last_source_type: 'AI_AUTO',
    last_trigger_summary: '新增客户跟进',
    context_summary: {
      activity_count: 8,
      journey_count: 2,
      discussion_count: 1,
      absorbed_legacy_deal_note_count: 0,
      absorbed_manual_version: null,
    },
    version_count: 3,
    can_refine: true,
    can_restore: true,
    has_refine_context: true,
    refine_status: 'IDLE',
    refine_trigger_reason: null,
    refine_error: null,
    refine_updated_at: null,
    ...overrides,
  }
}

describe('CollaborationNoteCard', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('shows AI 立即提炼 CTA on empty card only when has_refine_context and can_refine are true (Q4=4A)', async () => {
    const legacyEmpty = buildCardNote({
      exists: false,
      version: 0,
      title: '',
      content: '',
      excerpt: '',
      version_count: 0,
      has_refine_context: true,
      can_refine: true,
    })
    const runningAfterRefine = buildCardNote({
      ...legacyEmpty,
      refine_status: 'PENDING',
    })
    const refineSpy = vi.spyOn(collaborationNoteApi, 'refine').mockResolvedValue(runningAfterRefine)

    const wrapper = mount(CollaborationNoteCard, {
      props: { note: legacyEmpty },
    })

    const cta = wrapper.find('[data-testid="collab-note-empty-refine-btn"]')
    expect(cta.exists()).toBe(true)
    expect(cta.text()).toContain('AI 立即提炼')

    await cta.trigger('click')
    await flushPromises()
    expect(refineSpy).toHaveBeenCalledWith({
      entity_type: 'CUSTOMER',
      entity_id: 'cus_001',
    })
    expect(wrapper.emitted('updated')?.[0]?.[0]).toMatchObject({ refine_status: 'PENDING' })
    expect(wrapper.emitted('open')).toBeUndefined()

    // Pure new customer (has_refine_context: false) -> pure empty state with NO refine button
    await wrapper.setProps({
      note: buildCardNote({
        ...legacyEmpty,
        has_refine_context: false,
      }),
    })
    expect(wrapper.find('[data-testid="collab-note-empty-refine-btn"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('还没有客户长期笔记')
  })

  it('renders AI metadata, quick refine/history actions, and emits open-history without triggering card open', async () => {
    const note = buildCardNote()
    const wrapper = mount(CollaborationNoteCard, {
      props: { note },
    })

    expect(wrapper.get('[data-testid="collab-note-version-pill"]').text()).toBe('v3')
    expect(wrapper.get('[data-testid="collab-note-footer-meta"]').text()).toContain('融合 8 条跟进与 2 条业务旅程')
    expect(wrapper.find('[data-testid="collab-note-quick-refine-btn"]').exists()).toBe(true)

    await wrapper.get('[data-testid="collab-note-quick-history-btn"]').trigger('click')
    expect(wrapper.emitted('open-history')).toHaveLength(1)
    expect(wrapper.emitted('open')).toBeUndefined()
  })

  it('polls every 3s while refining and emits updated once background refinement settles', async () => {
    vi.useFakeTimers()
    try {
      const refiningNote = buildCardNote({
        version: 3,
        refine_status: 'RUNNING',
        refine_trigger_reason: '新增客户跟进后自动提炼',
      })
      const finishedNote = buildCardNote({
        version: 4,
        refine_status: 'IDLE',
      })
      const getSpy = vi.spyOn(collaborationNoteApi, 'get').mockResolvedValue(finishedNote)

      const wrapper = mount(CollaborationNoteCard, {
        props: { note: refiningNote },
      })

      expect(wrapper.get('[data-testid="collab-note-refining-strip"]').text()).toContain(
        '新跟进已保存，正在后台重新提炼客户长期笔记（当前先展示 v3）…',
      )

      await vi.advanceTimersByTimeAsync(3000)
      await flushPromises()
      expect(getSpy).toHaveBeenCalledWith({
        entityType: 'CUSTOMER',
        entityId: 'cus_001',
      })
      expect(wrapper.emitted('updated')?.[0]?.[0]).toMatchObject({ version: 4, refine_status: 'IDLE' })
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows non-blocking amber failure strip with 重试 only when can_refine is true', async () => {
    const failedEditable = buildCardNote({
      version: 3,
      refine_status: 'FAILED',
      can_edit: true,
      can_refine: true,
    })
    const wrapper = mount(CollaborationNoteCard, {
      props: { note: failedEditable },
    })
    expect(wrapper.get('[data-testid="collab-note-failed-strip"]').text()).toContain('原笔记 v3 已完整保留')
    expect(wrapper.find('[data-testid="collab-note-failed-retry-btn"]').exists()).toBe(true)

    // Read-only viewer sees failure strip without retry button
    await wrapper.setProps({
      note: buildCardNote({
        version: 3,
        refine_status: 'FAILED',
        can_edit: false,
        can_refine: false,
      }),
    })
    expect(wrapper.find('[data-testid="collab-note-failed-strip"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="collab-note-failed-retry-btn"]').exists()).toBe(false)
  })

  it('collapses to pure right-pane locator strip when activeInSplit is true (CRM-338)', () => {
    const note = buildCardNote({ refine_status: 'FAILED', can_refine: true })
    const wrapper = mount(CollaborationNoteCard, {
      props: { note, activeInSplit: true },
    })
    const strip = wrapper.get('[data-testid="collab-note-section-customer"]')
    expect(strip.text()).toContain('客户长期笔记')
    expect(wrapper.get('[data-testid="collab-note-editing-badge"]').text()).toContain('正在右栏查看')
    expect(wrapper.find('[data-testid="collab-note-version-pill"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="collab-note-footer-meta"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="collab-note-quick-refine-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="collab-note-quick-history-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="collab-note-failed-strip"]').exists()).toBe(false)
  })
})
