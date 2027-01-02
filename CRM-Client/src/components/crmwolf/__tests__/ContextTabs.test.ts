import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import ContextTabs from '../ContextTabs.vue'

describe('ContextTabs controlled activation', () => {
  it('notifies the model before change without activating a disabled tab', async () => {
    const events: string[] = []
    const wrapper = mount(ContextTabs, {
      props: {
        tabs: [
          { key: 'first', label: 'First' },
          { key: 'second', label: 'Second', badge: 3 },
          { key: 'disabled', label: 'Disabled', disabled: true },
        ],
        activeTab: 'first',
        'onUpdate:activeTab': (value: string) => events.push(`model:${value}`),
        onChange: (value: string) => events.push(`change:${value}`),
      },
    })
    const tabs = wrapper.findAll('[role="tab"]')
    await tabs[1]?.trigger('mousedown', { button: 0 })
    expect(events).toEqual(['model:second', 'change:second'])
    expect(tabs[0]?.attributes('aria-selected')).toBe('true')
    await wrapper.setProps({ activeTab: 'second' })
    expect(tabs[1]?.attributes('aria-selected')).toBe('true')
    expect(tabs[1]?.text()).toContain('3')
    await tabs[2]?.trigger('mousedown', { button: 0 })
    expect(events).toEqual(['model:second', 'change:second'])
    wrapper.unmount()
  })

  it('hides zero count badge while preserving positive counts and trailing actions slot (CRM-338)', () => {
    const wrapper = mount(ContextTabs, {
      props: {
        tabs: [
          { key: 'timeline', label: '客户动态', count: 0 },
          { key: 'journeys', label: '业务旅程', count: 2 },
        ],
        activeTab: 'timeline',
      },
      slots: { actions: '<button type="button">添加</button>' },
    })
    const tabButtons = wrapper.findAll('[role="tab"]')
    expect(tabButtons[0]?.find('.context-tab-count').exists()).toBe(false)
    expect(tabButtons[1]?.get('.context-tab-count').text()).toBe('2')
    expect(wrapper.get('.context-tabs-actions').text()).toBe('添加')
    wrapper.unmount()
  })
})
