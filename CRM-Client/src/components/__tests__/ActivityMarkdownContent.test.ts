import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import ActivityMarkdownContent from '../ActivityMarkdownContent.vue'

describe('ActivityMarkdownContent', () => {
  it('renders safe Markdown content and escapes raw HTML', () => {
    const wrapper = mount(ActivityMarkdownContent, {
      props: {
        content: '## 阶段结论\n- **客户确认预算**\n<script>alert(1)</script>',
      },
    })
    expect(wrapper.find('h2').text()).toBe('阶段结论')
    expect(wrapper.find('strong').text()).toBe('客户确认预算')
    expect(wrapper.html()).not.toContain('<script>')
    expect(wrapper.text()).toContain('<script>alert(1)</script>')
  })

  it('shows expand/collapse toggle when collapsible content overflows maxHeight', async () => {
    const wrapper = mount(ActivityMarkdownContent, {
      props: {
        content: '第一段\n\n第二段\n\n第三段\n\n第四段',
        collapsible: true,
        maxHeight: 80,
      },
    })

    const bodyEl = wrapper.find('.activity-markdown-body').element as HTMLElement
    Object.defineProperty(bodyEl, 'scrollHeight', { value: 240, configurable: true })

    await wrapper.setProps({ maxHeight: 79 })
    await nextTick()

    const toggle = wrapper.find('[data-activity-markdown-toggle]')
    expect(toggle.exists()).toBe(true)
    expect(toggle.text()).toContain('展开全文')

    await toggle.trigger('click')
    expect(toggle.text()).toContain('收起')
  })

  it('renders risk callouts and action tables as styled structures', () => {
    const wrapper = mount(ActivityMarkdownContent, {
      props: {
        content: [
          '### 行动计划',
          '| 负责人 | 事项 | 截止时间 |',
          '| --- | --- | --- |',
          '| 张三 | 发送报价单 | 2026-12-03 |',
          '',
          '> [!WARNING]',
          '> - 法务审批周期长',
        ].join('\n'),
      },
    })
    const callout = wrapper.find('blockquote.activity-callout[data-callout="warning"]')
    expect(callout.exists()).toBe(true)
    expect(callout.find('.activity-callout-title').text()).toBe('风险与关注点')
    expect(callout.text()).not.toContain('[!WARNING]')

    const table = wrapper.find('.activity-markdown-table table')
    expect(table.exists()).toBe(true)
    expect(table.findAll('th').map((th) => th.text())).toEqual(['负责人', '事项', '截止时间'])
    expect(table.findAll('td').map((td) => td.text())).toEqual(['张三', '发送报价单', '2026-12-03'])
  })
})

