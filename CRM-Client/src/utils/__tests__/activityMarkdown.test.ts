import { describe, expect, it } from 'vitest'
import {
  buildMeetingMarkdownFromContentJson,
  formatMeetingActionItem,
  isDegradedMeetingSummary,
  isSafeActivityLink,
  renderActivityMarkdown,
  stripInternalActionIds,
} from '../activityMarkdown'

describe('activityMarkdown', () => {
  it('renders structured Markdown headings, bold, lists, and line breaks', () => {
    const html = renderActivityMarkdown('### 沟通要点\n- **预算**：50万\n- 下周安排演示')
    expect(html).toContain('<h3>沟通要点</h3>')
    expect(html).toContain('<strong>预算</strong>')
    expect(html).toContain('<ul>')
    expect(html).toContain('<li>')
  })

  it('escapes raw HTML and script tags instead of executing them', () => {
    const html = renderActivityMarkdown('<script>alert(1)</script><img src=x onerror=alert(2)>')
    expect(html).not.toContain('<script>')
    expect(html).not.toContain('<img')
    expect(html).toContain('&lt;script&gt;alert(1)&lt;/script&gt;')
  })

  it('allows only http, https, and mailto links and adds target/rel for external links', () => {
    expect(isSafeActivityLink('https://example.com/doc')).toBe(true)
    expect(isSafeActivityLink('http://example.com')).toBe(true)
    expect(isSafeActivityLink('mailto:sales@example.com')).toBe(true)
    expect(isSafeActivityLink('javascript:alert(1)')).toBe(false)
    expect(isSafeActivityLink('data:text/html,<script>alert(1)</script>')).toBe(false)
    expect(isSafeActivityLink('vbscript:msgbox(1)')).toBe(false)

    const safeHtml = renderActivityMarkdown('[文档](https://example.com/doc)')
    expect(safeHtml).toContain('href="https://example.com/doc"')
    expect(safeHtml).toContain('target="_blank"')
    expect(safeHtml).toContain('rel="noopener noreferrer"')

    const unsafeHtml = renderActivityMarkdown('[点我](javascript:alert(1))')
    expect(unsafeHtml).not.toContain('href="javascript:')
  })

  it('gracefully renders legacy plain text and malformed Markdown without throwing', () => {
    const plain = renderActivityMarkdown('第一行原文\n第二行原文')
    expect(plain).toContain('第一行原文')
    expect(plain).toContain('<br>')
    expect(plain).toContain('第二行原文')

    const malformed = renderActivityMarkdown('**未闭合粗体 [坏链接](   \n```ts\nconst a = 1')
    expect(malformed).toContain('未闭合粗体')
    expect(malformed).toContain('const a = 1')
  })

  it('strips internal act_* action tracking IDs while preserving normal text and Markdown', () => {
    const raw =
      '### 行动计划\n- **张三**：周四前发送方案（act_7920528c3ef90b77）\n- act_1234abcd：确认法务审批 | act_deadbeef01\n- 保留 act_short 与 active_user'
    const cleaned = stripInternalActionIds(raw)
    expect(cleaned).not.toContain('act_7920528c3ef90b77')
    expect(cleaned).not.toContain('act_1234abcd')
    expect(cleaned).not.toContain('act_deadbeef01')
    expect(cleaned).toContain('周四前发送方案')
    expect(cleaned).toContain('确认法务审批')
    expect(cleaned).toContain('act_short')
    expect(cleaned).toContain('active_user')

    const html = renderActivityMarkdown('跟进任务（act_7920528c3ef90b77）')
    expect(html).not.toContain('act_7920528c3ef90b77')
    expect(html).toContain('跟进任务')
  })

  it('formats meeting action items via explicit field whitelist and builds structured meeting Markdown', () => {
    expect(
      formatMeetingActionItem({
        item_id: 'act_7920528c3ef90b77',
        owner: '张三',
        action: '周四前发送报价单（act_7920528c3ef90b77）',
        due_date: '2026-12-03',
        internal_secret: 'must_not_leak',
      })
    ).toBe('**张三**（2026-12-03）：周四前发送报价单')

    const contentJson = {
      participants: { internal: ['张三'], customer: ['王总', '赵工'] },
      key_minutes: ['确认私有化部署方案', '评审安全合规边界'],
      risks: ['法务审批周期较长'],
      action_items: [
        {
          item_id: 'act_7920528c3ef90b77',
          owner: '张三',
          action: '周四前发送压测报告',
          due_date: '2026-12-03',
        },
      ],
    }

    expect(isDegradedMeetingSummary('讨论了方案', contentJson)).toBe(true)
    const built = buildMeetingMarkdownFromContentJson(contentJson)
    expect(built).toContain('**参会人员**：我方：张三；客户方：王总、赵工')
    expect(built).toContain('### 会议要点')
    expect(built).toContain('### 风险与关注点')
    expect(built).toContain('### 行动计划')
    expect(built).not.toContain('act_')
    expect(isDegradedMeetingSummary(built, contentJson)).toBe(false)
  })
})
