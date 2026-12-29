import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import CollaborationNoteSplitPane from '../CollaborationNoteSplitPane.vue'
import {
  collaborationNoteApi,
  type CollaborationNoteResponse,
} from '@/api/collaborationNote'
import { confirmDiscardChanges } from '@/utils/confirmDialog'

vi.mock('vue-sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
  },
}))

vi.mock('@/utils/confirmDialog', () => ({
  confirmDiscardChanges: vi.fn(),
}))

function buildNote(overrides: Partial<CollaborationNoteResponse> = {}): CollaborationNoteResponse {
  return {
    available: true,
    unavailable_reason: null,
    exists: true,
    public_id: 'cnt_11111111111111111111111111111111',
    scope_type: 'CUSTOMER',
    scope_label: '客户长期笔记',
    scope_badge: 'AI 持续提炼',
    shared_scope_label: '全客户共用 · AI 提炼',
    entity_type: 'DEAL_JOURNEY',
    entity_id: 'djy_11111111111111111111111111111111',
    customer_public_id: 'cus_huayu_001',
    customer_name: '华宇智算科技有限公司',
    deal_journey_public_id: 'djy_11111111111111111111111111111111',
    deal_journey_name: '私有化平台首购业务旅程',
    primary_opportunity_number: 'SJ-2026-108',
    title: '竞争攻防与信创交付底线',
    content: '## 一、买方决策链\n- **张明远（CTO）**：关注高可用切换',
    excerpt: '一、买方决策链 · 张明远（CTO）：关注高可用切换',
    version: 6,
    can_edit: true,
    readonly_reason: null,
    created_by: { id: 2, name: '周敏', avatar_url: null, role_label: '售前' },
    updated_by: { id: 2, name: '周敏', avatar_url: null, role_label: '售前' },
    created_time: '2026-12-28T10:00:00',
    updated_time: '2026-12-28T11:00:00',
    recent_activities: [],
    last_source_type: 'AI_AUTO',
    last_trigger_summary: '新增会议纪要后自动提炼',
    context_summary: {
      activity_count: 6,
      journey_count: 2,
      discussion_count: 4,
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

describe('CollaborationNoteSplitPane', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    vi.mocked(confirmDiscardChanges).mockResolvedValue(true)
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('appends B2B template without overwriting prior content and triggers unsaved confirmDiscardChanges on cancel', async () => {
    const noteV6 = buildNote()
    vi.spyOn(collaborationNoteApi, 'get').mockResolvedValue(noteV6)

    const wrapper = mount(CollaborationNoteSplitPane, {
      props: {
        entityType: 'DEAL_JOURNEY',
        entityId: noteV6.entity_id,
        showHeader: true,
      },
      global: {
        stubs: {
          NoteConflictMergeDialog: true,
        },
      },
    })
    await flushPromises()

    // Expand template bar and click "签约与交付交接" template pill -> appends to bottom without replacing existing text
    await wrapper.get('[data-testid="note-toolbar-templates"]').trigger('click')
    await wrapper.get('[data-testid="note-template-contract-handover"]').trigger('click')
    await flushPromises()

    const blocksText = wrapper.get('[data-testid="note-block-editor"]').text()
    expect(blocksText).toContain('一、买方决策链')
    expect(blocksText).toContain('签约交付交接清单（售前 → 交付）')
    // No raw markdown syntax tokens exposed to user (Q3=A)
    expect(blocksText).not.toContain('## ')
    expect(blocksText).not.toContain('- [ ]')
    vi.mocked(confirmDiscardChanges).mockResolvedValueOnce(false)
    await wrapper.get('[data-testid="note-cancel-btn"]').trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).toHaveBeenCalledWith('close')
    expect(wrapper.emitted('close')).toBeUndefined()

    // User confirms discard (true) -> emits close
    vi.mocked(confirmDiscardChanges).mockResolvedValueOnce(true)
    await wrapper.get('[data-testid="note-cancel-btn"]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('close')).toHaveLength(1)
  })

  it('blocks silent overwrite on 409 NOTE_VERSION_CONFLICT, shows amber warning banner, and saves merged v8', async () => {
    const noteV6 = buildNote({ version: 6 })
    const noteV7 = buildNote({
      version: 7,
      content: '## 一、买方决策链\n- **张明远（CTO）**：关注高可用切换\n\n## 二、交付交接\n- [x] 准备离线镜像包（李航已确认）',
      last_source_type: 'MANUAL',
      updated_by: { id: 4, name: '李航', avatar_url: null, role_label: '交付' },
    })
    const noteV8 = buildNote({
      version: 8,
      content: `${noteV7.content}\n- 守住 86 万年框`,
    })

    vi.spyOn(collaborationNoteApi, 'get').mockResolvedValue(noteV6)
    const saveSpy = vi
      .spyOn(collaborationNoteApi, 'save')
      .mockRejectedValueOnce({
        response: {
          status: 409,
          data: {
            detail: {
              code: 'NOTE_VERSION_CONFLICT',
              message: '检测到李航刚保存了 v7，直接保存可能覆盖他的修改；请先对比合并后再保存。',
              latest_note: noteV7,
            },
          },
        },
      })
      .mockResolvedValueOnce(noteV8)

    const wrapper = mount(CollaborationNoteSplitPane, {
      props: {
        entityType: 'DEAL_JOURNEY',
        entityId: noteV6.entity_id,
        showHeader: true,
      },
      global: {
        stubs: {
          NoteConflictMergeDialog: {
            name: 'NoteConflictMergeDialog',
            props: ['open', 'latestNote', 'myDraftTitle', 'myDraftContent'],
            emits: ['update:open', 'confirm-merge'],
            template: '<div data-testid="stub-merge-dialog" :data-open="String(open)"><button type="button" data-testid="stub-merge-confirm" @click="$emit(\'confirm-merge\', { title: \'竞争攻防与信创交付底线\', content: latestNote.content + \'\\n- 守住 86 万年框\', expectedVersion: latestNote.version })">confirm</button></div>',
          },
        },
      },
    })
    await flushPromises()

    await wrapper.get('[data-testid="note-title-input"]').setValue('竞争攻防与信创交付底线（售前修订）')
    await wrapper.get('[data-testid="note-save-btn"]').trigger('click')
    await flushPromises()

    // 409 banner shown with 李航 & v7, draft preserved
    const banner = wrapper.get('[data-testid="note-conflict-banner"]')
    expect(banner.text()).toContain('李航')
    expect(banner.text()).toContain('v7')
    expect(wrapper.get('[data-testid="note-conflict-compare-btn"]').text()).toContain('查看 v7 对比')

    // Open merge dialog and emit confirm-merge based on v7
    await wrapper.get('[data-testid="note-conflict-compare-btn"]').trigger('click')
    const dialogStub = wrapper.get('[data-testid="stub-merge-dialog"]')
    expect(dialogStub.attributes('data-open')).toBe('true')
    await wrapper.get('[data-testid="stub-merge-confirm"]').trigger('click')
    await flushPromises()

    expect(saveSpy).toHaveBeenLastCalledWith({
      entity_type: 'DEAL_JOURNEY',
      entity_id: noteV6.entity_id,
      title: '竞争攻防与信创交付底线',
      content: noteV8.content,
      expected_version: 7,
    })
    expect(wrapper.find('[data-testid="note-conflict-banner"]').exists()).toBe(false)
    expect(wrapper.emitted('saved')?.[0]?.[0]).toMatchObject({ version: 8 })
  })

  it('renders strict read-only mode for pure-opportunity owner without edit/refine/restore buttons while allowing history preview', async () => {
    const readonlyNote = buildNote({
      entity_type: 'DEAL_JOURNEY',
      entity_id: 'djy_readonly',
      can_edit: false,
      can_refine: false,
      can_restore: false,
      version_count: 2,
      readonly_reason: '仅客户维护成员可编辑客户长期笔记，当前为只读查看',
    })
    vi.spyOn(collaborationNoteApi, 'get').mockResolvedValue(readonlyNote)
    vi.spyOn(collaborationNoteApi, 'listVersions').mockResolvedValue({
      note_public_id: readonlyNote.public_id,
      current_version: 6,
      total: 2,
      can_restore: false,
      items: [
        {
          public_id: 'ver_6',
          version: 6,
          title: readonlyNote.title,
          source_type: 'AI_AUTO',
          source_label: 'AI 提炼',
          trigger_summary: '新增跟进',
          change_summary: '更新推进结论',
          restored_from_version: null,
          actor: null,
          created_time: '2026-12-28T11:00:00',
          is_current: true,
        },
        {
          public_id: 'ver_5',
          version: 5,
          title: '旧版标题 v5',
          source_type: 'MANUAL',
          source_label: '人工微调',
          trigger_summary: null,
          change_summary: '手工补充决策链',
          restored_from_version: null,
          actor: { id: 2, name: '周敏', avatar_url: null, role_label: '售前' },
          created_time: '2026-12-27T11:00:00',
          is_current: false,
        },
      ],
    })

    const wrapper = mount(CollaborationNoteSplitPane, {
      props: {
        entityType: 'DEAL_JOURNEY',
        entityId: 'djy_readonly',
        showHeader: true,
      },
      global: {
        stubs: {
          NoteConflictMergeDialog: true,
        },
      },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="note-save-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="note-cancel-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="note-refine-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="note-title-input"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="note-template-bar"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="note-readonly-banner"]').text()).toContain('只读')
    expect(wrapper.text()).toContain('竞争攻防与信创交付底线')

    // History toggle is available for read-only viewer, but restore button is hidden
    await wrapper.get('[data-testid="note-history-toggle-btn"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="note-history-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="note-version-preview-v5"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="note-version-restore-v5"]').exists()).toBe(false)
  })
  it('preserves in-progress user edits when background loadNote finishes and clears dirty on confirmed cancel (F-2 & F-3)', async () => {
    const initial = buildNote({ version: 5, title: '初始标题' })
    const deferred: { resolve: ((value: CollaborationNoteResponse) => void) | null } = { resolve: null }
    vi.spyOn(collaborationNoteApi, 'get').mockImplementation(
      () =>
        new Promise<CollaborationNoteResponse>((resolve) => {
          deferred.resolve = resolve
        }),
    )
    const wrapper = mount(CollaborationNoteSplitPane, {
      props: {
        entityType: 'DEAL_JOURNEY',
        entityId: 'djy_11111111111111111111111111111111',
        initialNote: initial,
        showHeader: true,
      },
      global: {
        stubs: {
          NoteConflictMergeDialog: true,
        },
      },
    })

    // User edits title BEFORE background loadNote() resolves
    await wrapper.get('[data-testid="note-title-input"]').setValue('用户正在编辑的新标题')

    // Background GET resolves with older/same version -> MUST NOT wipe user input
    deferred.resolve?.(buildNote({ version: 5, title: '初始标题' }))
    await flushPromises()
    expect((wrapper.get('[data-testid="note-title-input"]').element as HTMLInputElement).value).toBe(
      '用户正在编辑的新标题',
    )

    // Confirmed cancel resets dirty state before emitting close (so parent guard never double-prompts)
    vi.mocked(confirmDiscardChanges).mockResolvedValueOnce(true)
    await wrapper.get('[data-testid="note-cancel-btn"]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('close')).toHaveLength(1)
    expect((wrapper.vm as unknown as { isDirty: boolean }).isDirty).toBe(false)
  })

  it('ignores a stale in-flight background loadNote response after submitSave succeeds (F-9)', async () => {
    const initial = buildNote({ version: 5, title: '初始标题 v5' })
    const savedV6 = buildNote({ version: 6, title: '用户刚保存的 v6 标题' })
    const deferredGet: { resolve: ((value: CollaborationNoteResponse) => void) | null } = { resolve: null }
    vi.spyOn(collaborationNoteApi, 'get').mockImplementation(
      () =>
        new Promise<CollaborationNoteResponse>((resolve) => {
          deferredGet.resolve = resolve
        }),
    )
    vi.spyOn(collaborationNoteApi, 'save').mockResolvedValue(savedV6)

    const wrapper = mount(CollaborationNoteSplitPane, {
      props: {
        entityType: 'DEAL_JOURNEY',
        entityId: 'djy_11111111111111111111111111111111',
        initialNote: initial,
        showHeader: true,
      },
      global: {
        stubs: {
          NoteConflictMergeDialog: true,
        },
      },
    })

    // User edits and saves BEFORE the initial background GET resolves
    await wrapper.get('[data-testid="note-title-input"]').setValue('用户刚保存的 v6 标题')
    await wrapper.get('[data-testid="note-save-btn"]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('saved')?.[0]?.[0]).toMatchObject({ version: 6 })

    // Now the stale earlier GET resolves with v5 while isDirty is false -> MUST NOT revert v6 back to v5
    deferredGet.resolve?.(buildNote({ version: 5, title: '初始标题 v5' }))
    await flushPromises()
    expect((wrapper.get('[data-testid="note-title-input"]').element as HTMLTextAreaElement).value).toBe(
      '用户刚保存的 v6 标题',
    )
    expect(wrapper.text()).toContain('v6')

    // F-10: loading flag must have been cleared when submitSave aborted the earlier GET,
    // so transitioning to read-only immediately renders note-readonly-banner.
    await wrapper.setProps({ forceReadonly: true })
    await flushPromises()
    expect(wrapper.find('[data-testid="note-readonly-banner"]').exists()).toBe(true)
  })

  it('does not intercept Enter during IME composition on the title textarea (F-11)', async () => {
    const initial = buildNote({ version: 5, title: '标题' })
    vi.spyOn(collaborationNoteApi, 'get').mockResolvedValue(initial)

    const wrapper = mount(CollaborationNoteSplitPane, {
      props: {
        entityType: 'DEAL_JOURNEY',
        entityId: initial.entity_id,
        initialNote: initial,
        showHeader: true,
      },
      global: {
        stubs: {
          NoteConflictMergeDialog: true,
        },
      },
    })
    await flushPromises()

    const titleEl = wrapper.get('[data-testid="note-title-input"]').element as HTMLTextAreaElement
    const composingEnter = new KeyboardEvent('keydown', { key: 'Enter', cancelable: true, isComposing: true })
    titleEl.dispatchEvent(composingEnter)
    expect(composingEnter.defaultPrevented).toBe(false)

    const committedEnter = new KeyboardEvent('keydown', { key: 'Enter', cancelable: true, isComposing: false })
    titleEl.dispatchEvent(committedEnter)
    expect(committedEnter.defaultPrevented).toBe(true)
  })

  it('expands history drawer, previews a historical snapshot, returns to current, and restores a version', async () => {
    const noteV6 = buildNote({ version: 6, title: '当前标题 v6' })
    const restoredV7 = buildNote({
      version: 7,
      title: '历史标题 v5',
      content: '## 历史快照正文',
      last_source_type: 'RESTORE',
      version_count: 4,
    })

    vi.spyOn(collaborationNoteApi, 'get').mockResolvedValue(noteV6)
    const listSpy = vi.spyOn(collaborationNoteApi, 'listVersions').mockResolvedValue({
      note_public_id: noteV6.public_id,
      current_version: 6,
      total: 2,
      can_restore: true,
      items: [
        {
          public_id: 'ver_6',
          version: 6,
          title: '当前标题 v6',
          source_type: 'AI_AUTO',
          source_label: 'AI 提炼',
          trigger_summary: '新增跟进',
          change_summary: '融合最新会议纪要',
          restored_from_version: null,
          actor: null,
          created_time: '2026-12-28T11:00:00',
          is_current: true,
        },
        {
          public_id: 'ver_5',
          version: 5,
          title: '历史标题 v5',
          source_type: 'MANUAL',
          source_label: '人工微调',
          trigger_summary: null,
          change_summary: '手工补充决策链',
          restored_from_version: null,
          actor: { id: 2, name: '周敏', avatar_url: null, role_label: '售前' },
          created_time: '2026-12-27T11:00:00',
          is_current: false,
        },
      ],
    })
    const getVersionSpy = vi.spyOn(collaborationNoteApi, 'getVersion').mockResolvedValue({
      public_id: 'ver_5',
      version: 5,
      title: '历史标题 v5',
      content: '## 历史快照正文',
      source_type: 'MANUAL',
      source_label: '人工微调',
      trigger_summary: null,
      change_summary: '手工补充决策链',
      restored_from_version: null,
      actor: { id: 2, name: '周敏', avatar_url: null, role_label: '售前' },
      created_time: '2026-12-27T11:00:00',
      is_current: false,
      context_summary: null,
      can_restore: true,
    })
    const restoreSpy = vi.spyOn(collaborationNoteApi, 'restoreVersion').mockResolvedValue(restoredV7)

    const wrapper = mount(CollaborationNoteSplitPane, {
      props: {
        entityType: 'CUSTOMER',
        entityId: 'cus_huayu_001',
        initialShowHistory: true,
        showHeader: true,
      },
      global: {
        stubs: {
          NoteConflictMergeDialog: true,
        },
      },
    })
    await flushPromises()

    expect(listSpy).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[data-testid="note-history-panel"]').exists()).toBe(true)

    // Preview v5 snapshot
    await wrapper.get('[data-testid="note-version-preview-v5"]').trigger('click')
    await flushPromises()
    expect(getVersionSpy).toHaveBeenCalledWith({
      versionPublicId: 'ver_5',
      entityType: 'CUSTOMER',
      entityId: 'cus_huayu_001',
    })
    expect(wrapper.get('[data-testid="note-snapshot-preview-banner"]').text()).toContain('正在预览 v5 历史快照')
    expect(wrapper.get('[data-testid="note-snapshot-preview-body"]').text()).toContain('历史快照正文')

    // Return to current version
    await wrapper.get('[data-testid="note-snapshot-back-btn"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="note-snapshot-preview-banner"]').exists()).toBe(false)
    expect((wrapper.get('[data-testid="note-title-input"]').element as HTMLTextAreaElement).value).toBe('当前标题 v6')

    // Restore v5 from history strip -> increments to v7 and emits saved
    await wrapper.get('[data-testid="note-version-restore-v5"]').trigger('click')
    await flushPromises()
    expect(restoreSpy).toHaveBeenCalledWith({
      versionPublicId: 'ver_5',
      entity_type: 'CUSTOMER',
      entity_id: 'cus_huayu_001',
      expected_version: 6,
    })
    expect(wrapper.emitted('saved')?.[0]?.[0]).toMatchObject({ version: 7 })
    expect((wrapper.get('[data-testid="note-title-input"]').element as HTMLTextAreaElement).value).toBe('历史标题 v5')
  })

  it('triggers manual refine, shows failed retry banner, and preserves dirty draft if AI refinement lands mid-edit', async () => {
    vi.useFakeTimers()
    try {
      const failedNote = buildNote({
        entity_type: 'CUSTOMER',
        entity_id: 'cus_huayu_001',
        version: 6,
        title: '原版标题 v6',
        refine_status: 'FAILED',
        refine_error: '模型超时',
      })
      const runningNote = buildNote({
        entity_type: 'CUSTOMER',
        entity_id: 'cus_huayu_001',
        version: 6,
        title: '原版标题 v6',
        refine_status: 'RUNNING',
        refine_trigger_reason: '手动重新提炼',
      })
      const aiV7 = buildNote({
        entity_type: 'CUSTOMER',
        entity_id: 'cus_huayu_001',
        version: 7,
        title: 'AI 提炼新版 v7',
        last_source_type: 'AI_MANUAL',
        refine_status: 'IDLE',
      })

      const getSpy = vi
        .spyOn(collaborationNoteApi, 'get')
        .mockResolvedValueOnce(failedNote)
        .mockResolvedValueOnce(aiV7)
      const refineSpy = vi.spyOn(collaborationNoteApi, 'refine').mockResolvedValue(runningNote)

      const wrapper = mount(CollaborationNoteSplitPane, {
        props: {
          entityType: 'CUSTOMER',
          entityId: 'cus_huayu_001',
          showHeader: true,
        },
        global: {
          stubs: {
            NoteConflictMergeDialog: true,
          },
        },
      })
      await flushPromises()

      expect(wrapper.get('[data-testid="note-refine-failed-banner"]').text()).toContain('原笔记 v6 已完整保留')

      // Click retry -> starts running & shows refining banner
      await wrapper.get('[data-testid="note-refine-retry-btn"]').trigger('click')
      await flushPromises()
      expect(refineSpy).toHaveBeenCalledWith({
        entity_type: 'CUSTOMER',
        entity_id: 'cus_huayu_001',
      })
      expect(wrapper.get('[data-testid="note-refining-banner"]').text()).toContain('正在后台重新提炼客户长期笔记')

      // User starts typing while AI refine is running
      await wrapper.get('[data-testid="note-title-input"]').setValue('我的本地未保存标题')

      // 3s poll resolves with AI v7 -> MUST NOT clobber local draft; shows conflict banner instead
      await vi.advanceTimersByTimeAsync(3000)
      await flushPromises()
      expect(getSpy).toHaveBeenCalledTimes(2)
      expect((wrapper.get('[data-testid="note-title-input"]').element as HTMLTextAreaElement).value).toBe(
        '我的本地未保存标题',
      )
      expect(wrapper.get('[data-testid="note-conflict-banner"]').text()).toContain('AI 已在后台提炼出最新版 v7')
    } finally {
      vi.useRealTimers()
    }
  })
})
