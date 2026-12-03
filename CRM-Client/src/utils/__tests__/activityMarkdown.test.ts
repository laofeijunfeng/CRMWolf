import { describe, expect, it } from 'vitest'
import {
  buildMeetingMarkdownFromContentJson,
  formatMeetingActionItem,
  isDuplicateTrackingDescription,
  isSafeActivityLink,
  renderActivityMarkdown,
  stripActivityMarkdownToPlainText,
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

    const built = buildMeetingMarkdownFromContentJson(contentJson)
    expect(built).toContain('**参会人员**：我方：张三；客户方：王总、赵工')
    expect(built).toContain('### 会议要点')
    expect(built).toContain('> [!WARNING]\n> - 法务审批周期较长')
    expect(built).not.toContain('### 风险与关注点')
    expect(built).toContain('### 行动计划')
    expect(built).not.toContain('act_')
  })

  describe('meeting markdown golden samples (byte-identical with Python builder)', () => {
    const sampleContentJson = {
      meeting_title: '天融信 POC 方案评审会',
      participants: { internal: ['张三', '李四'], customer: ['王总', '赵工'] },
      key_minutes: [
        '双方确认了二期私有化部署架构与接口边界',
        '客户要求本周五前提供压测报告与报价明细',
        '客户技术团队认可现有权限模型，无需二次开发',
      ],
      risks: ['法务合同条款审批周期较长，可能影响月底回款'],
      action_items: [
        {
          item_id: 'act_7920528c3ef90b77',
          action_id: 'act_a1b2c3d4e5f60001',
          owner: '张三',
          action: '周四前发送压测报告与正式报价单（act_7920528c3ef90b77）',
          due_date: '2026-12-03',
          internal_note: 'should_not_leak',
        },
        { item_id: 'act_889900aabbccddee', owner: '王总', action: '协调法务提前介入审阅合同模板', due_date: '2026-12-04' },
      ],
      next_step_summary: '周四前发送压测报告与报价单；act_7920528c3ef90b77',
    }

    const FULL_SAMPLE_MARKDOWN = [
      '> **参会人员**：我方：张三、李四；客户方：王总、赵工',
      '',
      '### 会议要点',
      '- 双方确认了二期私有化部署架构与接口边界',
      '- 客户要求本周五前提供压测报告与报价明细',
      '- 客户技术团队认可现有权限模型，无需二次开发',
      '',
      '### 行动计划',
      '| 负责人 | 事项 | 截止时间 |',
      '| --- | --- | --- |',
      '| 张三 | 周四前发送压测报告与正式报价单 | 2026-12-03 |',
      '| 王总 | 协调法务提前介入审阅合同模板 | 2026-12-04 |',
      '',
      '> [!WARNING]',
      '> - 法务合同条款审批周期较长，可能影响月底回款',
    ].join('\n')

    const richContentJson = {
      meeting_background: '客户二期立项评审',
      participants: { internal: ['张三'], customer: ['王总', ' 王总 '] },
      decisions_or_commitments: ['二期采用私有化部署', '二期采用私有化部署。'],
      key_minutes: ['客户确认预算已批复', '部署：需支持双机热备。', '同步了上线排期'],
      requirements: ['部署：需支持双机热备', '权限：按部门 | 角色隔离（act_7920528c3ef90b77）'],
      action_items: [{ item_id: 'act_889900aabbccddee', action: '输出部署方案' }, '安排 POC 环境'],
      qa_items: [
        { question: '是否支持国产数据库？', answer: '支持达梦与人大金仓' },
        { question: '能否按月付费？' },
        { answer: '数据可本地留存' },
        '接口文档后续补充',
      ],
      risks: ['预算审批可能延期'],
      concerns_or_objections: ['预算审批可能延期。', '客户担心迁移成本'],
    }

    const RICH_SAMPLE_MARKDOWN = [
      '> **会议背景**：客户二期立项评审',
      '> **参会人员**：我方：张三；客户方：王总',
      '',
      '### 核心结论',
      '- 二期采用私有化部署',
      '',
      '### 会议要点',
      '- 客户确认预算已批复',
      '- 同步了上线排期',
      '',
      '### 客户诉求',
      '| 诉求项 | 具体要求 |',
      '| --- | --- |',
      '| 部署 | 需支持双机热备 |',
      '| 权限 | 按部门 \\| 角色隔离 |',
      '',
      '### 行动计划',
      '- 输出部署方案',
      '- 安排 POC 环境',
      '',
      '### 关键问答',
      '- **Q：是否支持国产数据库？**',
      '  - **A**：支持达梦与人大金仓',
      '- **Q：能否按月付费？**',
      '- **A**：数据可本地留存',
      '- 接口文档后续补充',
      '',
      '> [!WARNING]',
      '> - 预算审批可能延期',
      '> - 客户担心迁移成本',
    ].join('\n')

    it('builds the full sample exactly', () => {
      const built = buildMeetingMarkdownFromContentJson(sampleContentJson)
      expect(built).toBe(FULL_SAMPLE_MARKDOWN)
    })

    it('builds the rich sample exactly (lead, dedupe, requirement table, nested Q/A, callout)', () => {
      expect(buildMeetingMarkdownFromContentJson(richContentJson)).toBe(RICH_SAMPLE_MARKDOWN)
    })

    it('handles edge shapes identically to Python', () => {
      expect(
        buildMeetingMarkdownFromContentJson({
          participants: { internal: ['张三'], customer: ['王总'] },
          key_minutes: ['确认周三上线时间'],
          next_step_summary: '周三上午 10 点同步发布窗口',
        })
      ).toBe('> **参会人员**：我方：张三；客户方：王总\n\n确认周三上线时间')
      expect(buildMeetingMarkdownFromContentJson({ participants: { internal: ['张三'] } })).toBe(
        '> **参会人员**：我方：张三'
      )
      expect(buildMeetingMarkdownFromContentJson({ risks: ['法务审批周期长'] })).toBe(
        '> [!WARNING]\n> - 法务审批周期长'
      )
      expect(
        buildMeetingMarkdownFromContentJson({
          key_minutes: ['预算审批可能延期'],
          risks: ['预算审批可能延期。'],
        })
      ).toBe('> [!WARNING]\n> - 预算审批可能延期。')
      expect(
        buildMeetingMarkdownFromContentJson({
          requirements: ['部署：需支持双机热备', '希望尽快给出报价'],
        })
      ).toBe('### 客户诉求\n- 部署：需支持双机热备\n- 希望尽快给出报价')
    })

    it('escapes action table cells and strips internal ids', () => {
      expect(
        buildMeetingMarkdownFromContentJson({
          action_items: [
            { owner: 'act_7920528c3ef90b77', action: '发合同|报价\n附件' },
            { owner: '李四', action: '复核（act_889900aabbccddee）', due_date: '本周五' },
          ],
        })
      ).toBe(
        [
          '### 行动计划',
          '| 负责人 | 事项 | 截止时间 |',
          '| --- | --- | --- |',
          '| — | 发合同\\|报价 附件 | — |',
          '| 李四 | 复核 | 本周五 |',
        ].join('\n')
      )
    })
  })

  describe('callouts and tables', () => {
    it('converts a leading [!WARNING] blockquote into a titled warning callout', () => {
      const html = renderActivityMarkdown('> [!WARNING]\n> - 法务审批周期长')
      expect(html).toContain('<blockquote class="activity-callout" data-callout="warning">')
      expect(html).toContain('<p class="activity-callout-title">风险与关注点</p>')
      expect(html).toContain('<li>法务审批周期长</li>')
      expect(html).not.toContain('[!WARNING]')
    })

    it('converts inline [!NOTE] / [!TIP] markers case-insensitively and keeps the body', () => {
      const note = renderActivityMarkdown('> [!note] 客户下周出差')
      expect(note).toContain('data-callout="info"')
      expect(note).toContain('<p class="activity-callout-title">补充说明</p>')
      expect(note).toContain('客户下周出差')
      expect(note).not.toMatch(/\[!note\]/i)

      const tip = renderActivityMarkdown('> [!TIP]\n> 先发报价')
      expect(tip).toContain('data-callout="info"')
      expect(tip).toContain('<p class="activity-callout-title">提示</p>')
      expect(tip).toContain('先发报价')
      expect(tip).not.toContain('[!TIP]')
    })

    it('only treats the first line of a blockquote as a callout marker', () => {
      const html = renderActivityMarkdown('> 普通引用\n> [!WARNING] 不是标记')
      expect(html).not.toContain('activity-callout')
      expect(html).toContain('[!WARNING]')
    })

    it('keeps unknown markers as plain blockquotes', () => {
      const html = renderActivityMarkdown('> [!FOO] 未知类型')
      expect(html).toContain('<blockquote>')
      expect(html).not.toContain('activity-callout')
      expect(html).toContain('[!FOO]')
    })

    it('escapes HTML inside callouts and tables', () => {
      const callout = renderActivityMarkdown('> [!WARNING]\n> - <script>alert(1)</script>')
      expect(callout).not.toContain('<script>')
      expect(callout).toContain('&lt;script&gt;')

      const table = renderActivityMarkdown('| 负责人 | 事项 |\n| --- | --- |\n| <img src=x> | 发合同 |')
      expect(table).not.toContain('<img')
      expect(table).toContain('&lt;img src=x&gt;')
    })

    it('wraps tables in a horizontally scrollable container', () => {
      const html = renderActivityMarkdown('| 负责人 | 事项 |\n| --- | --- |\n| 张三 | 发合同 |')
      expect(html).toMatch(/^<div class="activity-markdown-table"><table>/)
      expect(html).toContain('</table></div>')
      expect(html).toContain('<th>负责人</th>')
      expect(html).toContain('<td>张三</td>')
    })
  })

  describe('tracking deduplication and plain-text fallback stripping', () => {
    it('detects duplicate tracking description ignoring surrounding whitespace, line endings, and internal action IDs', () => {
      const source = '### 会议要点\n- **预算**：50万\n> [!WARNING]\n> - 法务审批周期长'
      const descWithCrlfAndSpaces = `  \r\n### 会议要点\r\n- **预算**：50万\r\n> [!WARNING]\r\n> - 法务审批周期长  \n`
      expect(isDuplicateTrackingDescription(descWithCrlfAndSpaces, source)).toBe(true)
      expect(
        isDuplicateTrackingDescription(
          '周四前发方案（act_7920528c3ef90b77）',
          '周四前发方案',
        ),
      ).toBe(true)
    })

    it('returns false when description differs from source body or either side is empty', () => {
      expect(isDuplicateTrackingDescription('补充说明：重点确认报价', '来源跟进完整摘要')).toBe(false)
      expect(isDuplicateTrackingDescription('', '来源跟进')).toBe(false)
      expect(isDuplicateTrackingDescription('   ', '   ')).toBe(false)
      expect(isDuplicateTrackingDescription('仅追踪说明', null)).toBe(false)
    })

    it('strips Markdown syntax and internal action IDs into readable plain text for list fallback', () => {
      const raw = [
        '### 沟通要点',
        '- **预算**：`50万`（act_7920528c3ef90b77）',
        '1. 下周安排 [演示文档](https://example.com/demo)',
        '> [!WARNING]',
        '> - 法务审批周期较长',
        '| 负责人 | 事项 |',
        '| --- | --- |',
        '| 张三 | 发送报价单 |',
      ].join('\n')
      const plain = stripActivityMarkdownToPlainText(raw)
      expect(plain).toBe('沟通要点 预算：50万 下周安排 演示文档 法务审批周期较长 负责人 事项 张三 发送报价单')
      expect(plain).not.toContain('**')
      expect(plain).not.toContain('###')
      expect(plain).not.toContain('[!WARNING]')
      expect(plain).not.toContain('act_7920528c3ef90b77')
      expect(plain).not.toContain('---')
    })

    it('unescapes escaped pipes inside table cells without leaving stray backslashes', () => {
      const plain = stripActivityMarkdownToPlainText('| 权限 | 按部门 \\| 角色隔离 |')
      expect(plain).toBe('权限 按部门 | 角色隔离')
    })

    it('preserves plain text and returns empty string for blank or syntax-only input', () => {
      expect(stripActivityMarkdownToPlainText('普通纯文本说明')).toBe('普通纯文本说明')
      expect(stripActivityMarkdownToPlainText('   \n> [!WARNING]\n---')).toBe('')
      expect(stripActivityMarkdownToPlainText(null)).toBe('')
    })
  })
})
