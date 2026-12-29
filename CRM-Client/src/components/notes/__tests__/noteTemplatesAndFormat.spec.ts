import { describe, expect, it } from 'vitest'
import type { CollaborationNoteResponse } from '@/api/collaborationNote'
import {
  appendColleagueAdditions,
  blocksToMarkdown,
  computeColleagueDiffLines,
  formatNoteContextStrip,
  formatNoteFooterMetadata,
  formatNoteRefineFailedNotice,
  formatNoteRefiningNotice,
  formatNoteSourceVersionBadge,
  markdownToBlocks,
  renderNoteInlineHtml,
  renderReadonlyMarkdown,
} from '../noteFormat'
import { appendNoteTemplate, B2B_NOTE_TEMPLATES } from '../noteTemplates'

describe('B2B note templates & markdown/WYSIWYG format utilities', () => {
  it('provides 4 customer long-term note templates including the 5-section starter and appends without overwriting', () => {
    expect(B2B_NOTE_TEMPLATES.map((t) => t.label)).toEqual([
      '客户长期笔记框架',
      '竞争分析与攻防',
      '签约与交付交接',
      '赢单 / 输单复盘',
    ])

    const starter = B2B_NOTE_TEMPLATES[0]
    expect(starter?.markdown).toContain('## 一、客户画像与决策链')
    expect(starter?.markdown).toContain('## 五、合作偏好与待跟进事项')

    const existing = '## 买方决策链\n- **张明远（CTO）**：关注信创与高可用'
    const appended = appendNoteTemplate(existing, 'contract-handover')

    expect(appended.startsWith(existing)).toBe(true)
    expect(appended).toContain('## 签约交付交接清单（售前 → 交付）')
    expect(appended).toContain('- [ ] 确认客户部署环境、内网隔离要求与离线镜像包准备')
  })
  it('round-trips headings, bold bullets, and checked/unchecked checklists cleanly between Markdown and blocks', () => {
    const source = [
      '## 一、买方决策链与核心顾虑',
      '- **张明远（CTO）**：最在意主备切换 ≤30s',
      '',
      '## 二、签约交付交接清单',
      '- [x] 确认客户内网无公网出口（李航已确认）',
      '- [ ] 压测指标写入合同附件 2',
    ].join('\n')

    const blocks = markdownToBlocks(source)
    expect(blocks.map((b) => b.type)).toEqual([
      'heading',
      'bullet',
      'heading',
      'checklist',
      'checklist',
    ])
    expect(blocks[3]?.checked).toBe(true)
    expect(blocks[4]?.checked).toBe(false)

    // Toggle unchecked item and serialize back
    if (blocks[4]) blocks[4].checked = true
    const serialized = blocksToMarkdown(blocks)
    expect(serialized).toContain('## 一、买方决策链与核心顾虑')
    expect(serialized).toContain('- **张明远（CTO）**：最在意主备切换 ≤30s')
    expect(serialized).toContain('- [x] 压测指标写入合同附件 2')
  })

  it('escapes raw HTML / script payloads against XSS in inline and readonly rendering', () => {
    const malicious = '**安全**<img src=x onerror=alert(1)><script>evil()</script>'
    const inlineHtml = renderNoteInlineHtml(malicious)
    expect(inlineHtml).toContain('<strong>安全</strong>')
    expect(inlineHtml).not.toContain('<script>')
    expect(inlineHtml).not.toContain('<img')

    const readonlyHtml = renderReadonlyMarkdown('[click](javascript:alert(1)) <script>x()</script>')
    expect(readonlyHtml).not.toContain('<a ')
    expect(readonlyHtml).not.toContain('href=')
    expect(readonlyHtml).not.toContain('<script>')
  })

  it('highlights colleague additions and appends missing paragraphs during conflict merge', () => {
    const myDraft = [
      '## 一、竞品攻防',
      '- 守住 86 万年框',
    ].join('\n')
    const colleagueLatest = [
      '## 一、竞品攻防',
      '- 守住 86 万年框',
      '## 二、交付交接',
      '- [x] 准备离线镜像包（李航已确认）',
    ].join('\n')

    const diff = computeColleagueDiffLines(colleagueLatest, myDraft)
    const addedTexts = diff.filter((d) => d.kind === 'added').map((d) => d.plainText)
    expect(addedTexts).toEqual([
      '二、交付交接',
      '准备离线镜像包（李航已确认）',
    ])

    const merged = appendColleagueAdditions(myDraft, colleagueLatest)
    expect(merged).toContain('守住 86 万年框')
    expect(merged).toContain('## 二、交付交接')
    expect(merged).toContain('- [x] 准备离线镜像包（李航已确认）')
  })

  it('formats AI source badges, footer metadata, context strip, and refining/failure notices', () => {
    const baseNote: CollaborationNoteResponse = {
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
      customer_name: '华宇智算',
      deal_journey_public_id: null,
      deal_journey_name: null,
      primary_opportunity_number: null,
      title: '华宇智算长期笔记',
      content: '## 一、客户画像\n- 核心客户',
      excerpt: '核心客户',
      version: 4,
      can_edit: true,
      readonly_reason: null,
      created_by: null,
      updated_by: { id: 2, name: '周敏', avatar_url: null, role_label: '售前' },
      created_time: '2026-12-28T10:00:00',
      updated_time: new Date().toISOString(),
      recent_activities: [],
      last_source_type: 'AI_AUTO',
      last_trigger_summary: '新增客户跟进',
      context_summary: {
        activity_count: 8,
        journey_count: 2,
        discussion_count: 3,
        absorbed_legacy_deal_note_count: 1,
        absorbed_manual_version: 2,
      },
      version_count: 4,
      can_refine: true,
      can_restore: true,
      has_refine_context: true,
      refine_status: 'RUNNING',
      refine_trigger_reason: '新增客户跟进后自动提炼',
      refine_error: null,
      refine_updated_at: null,
    }

    expect(formatNoteSourceVersionBadge(baseNote)).toBe('AI 提炼 · v4')
    expect(formatNoteSourceVersionBadge({ exists: false, version: 0, last_source_type: null })).toBe('未创建')
    expect(formatNoteFooterMetadata(baseNote)).toContain('AI 提炼于')
    expect(formatNoteFooterMetadata(baseNote)).toContain('融合 8 条跟进与 2 条业务旅程')
    expect(formatNoteFooterMetadata({ ...baseNote, last_source_type: 'MANUAL' })).toContain('周敏微调于')
    expect(formatNoteContextStrip(baseNote.context_summary)).toBe(
      '综合客户档案、8 条跟进、2 条旅程与讨论提炼 · 已隐去合同与回款金额',
    )
    expect(formatNoteContextStrip(null)).toBe('全客户唯一长期笔记 · 已隐去合同与回款金额')
    expect(formatNoteRefiningNotice(baseNote)).toBe(
      '新跟进已保存，正在后台重新提炼客户长期笔记（当前先展示 v4）…',
    )
    expect(formatNoteRefiningNotice({ ...baseNote, exists: false, version: 0 })).toBe(
      '正在后台首次提炼客户长期笔记，请稍候…',
    )
    expect(formatNoteRefineFailedNotice(baseNote)).toBe(
      '上次自动提炼未完成，原笔记 v4 已完整保留，不影响已保存的跟进。',
    )
  })
})
