import { describe, expect, it } from 'vitest'
import {
  appendColleagueAdditions,
  blocksToMarkdown,
  computeColleagueDiffLines,
  markdownToBlocks,
  renderNoteInlineHtml,
  renderReadonlyMarkdown,
} from '../noteFormat'
import { appendNoteTemplate, B2B_NOTE_TEMPLATES } from '../noteTemplates'

describe('B2B note templates & markdown/WYSIWYG format utilities', () => {
  it('provides exactly 4 Chinese B2B templates and appends without overwriting existing content', () => {
    expect(B2B_NOTE_TEMPLATES.map((t) => t.label)).toEqual([
      '大单立项与买方图谱',
      '竞争分析与攻防',
      '签约与交付交接',
      '赢单 / 输单复盘',
    ])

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
})
