import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import ListAdvancedTools from '../ListAdvancedTools.vue'

const wrappers: VueWrapper[] = []
const props = {
  sorts: [],
  sortFields: [{ key: 'name', label: '名称', type: 'text' as const }],
  columns: [{ key: 'name', title: '名称', visible: true, configurable: true, hideable: true }],
  columnConfigEnabled: true,
  columnConfigActive: false,
  columnConfigActiveCount: 0,
  columnConfigScope: 'personal' as const,
  columnPreferenceMode: 'default' as const,
  columnConfigLoading: false,
  columnConfigSaving: false,
}

describe('ListAdvancedTools', () => {
  afterEach(() => {
    while (wrappers.length > 0) wrappers.pop()?.unmount()
  })

  const buttonLabel = (button: Element): string => {
    const text = (button.textContent ?? '').replace(/\s+/g, '')
    if (text.length > 0) return text
    return button.getAttribute('aria-label') ?? ''
  }

  it('shows sort and column configuration as first-level desktop icon actions', async () => {
    const wrapper = mount(ListAdvancedTools, { props, attachTo: document.body })
    wrappers.push(wrapper)
    await flushPromises()

    const buttonLabels = Array.from(document.body.querySelectorAll('button')).map(buttonLabel)
    expect(buttonLabels).toContain('排序')
    expect(buttonLabels).toContain('字段配置')
    expect(buttonLabels).not.toContain('更多设置')

    const sortButton = Array.from(document.body.querySelectorAll('button')).find((button) => (
      buttonLabel(button).includes('排序')
    ))
    expect(sortButton).toBeDefined()
    sortButton?.click()
    await flushPromises()
    expect(document.body.textContent).toContain('名称')
  })

  it('keeps display modes out of the column config surface', async () => {
    const wrapper = mount(ListAdvancedTools, {
      props: {
        ...props,
        viewConfigTriggerLabel: '视图配置',
        viewConfigPanelTitle: '视图配置',
      },
      attachTo: document.body,
    })
    wrappers.push(wrapper)
    await flushPromises()

    const trigger = Array.from(document.body.querySelectorAll('button')).find((button) => (
      buttonLabel(button).includes('视图配置')
    ))
    expect(trigger).toBeDefined()
    trigger?.click()
    await flushPromises()
    const modeButtons = ['列表', '看板', '图表'].map((label) => (
      Array.from(document.body.querySelectorAll('button')).find((item) => item.textContent?.trim() === label)
    ))
    expect(modeButtons.every((item) => item === undefined)).toBe(true)
    expect(document.body.querySelector('.column-config-section-title')).toBeNull()
    expect(document.body.textContent).toContain('保存')
    expect(document.body.textContent).toContain('恢复默认')
    const saveAsView = Array.from(document.body.querySelectorAll('button')).find(button => button.textContent?.replace(/\s+/g, '') === '另存为视图')
    expect(saveAsView).toBeUndefined()
    expect(wrapper.emitted('update:view-display-mode')).toBeUndefined()
  })

  it('keeps existing pages free of the board switch and view label', async () => {
    const wrapper = mount(ListAdvancedTools, { props, attachTo: document.body })
    wrappers.push(wrapper)
    await flushPromises()
    const labels = Array.from(document.body.querySelectorAll('button')).map(buttonLabel)
    expect(document.body.textContent).not.toContain('看板')
    expect(document.body.textContent).not.toContain('列表')
    expect(labels.some((label) => label.includes('视图配置'))).toBe(false)
    expect(labels.some((label) => label.includes('字段配置'))).toBe(true)
  })
})
