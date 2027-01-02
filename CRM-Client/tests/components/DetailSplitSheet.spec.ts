import { describe, expect, it } from 'vitest'
import { h } from 'vue'
import { mount } from '@vue/test-utils'
import DetailSplitSheet from '@/components/ui/detail-sheet/DetailSplitSheet.vue'

const directory = () => h('div', { 'data-testid': 'directory-body' }, '客户页')
const focus = () => h('div', { 'data-testid': 'focus-body' }, '右栏内容')
const extra = () => h('button', { type: 'button', 'aria-label': '添加联系人' }, '＋')

const path = [
  { label: '星衡智能', clickable: true },
  { label: '星衡云平台年度授权采购', clickable: true },
  { label: '合同' },
]

const mountSheet = (mode: 'single' | 'split' | 'replace', props: Record<string, unknown> = {}) =>
  mount(DetailSplitSheet, {
    props: { mode, path, closeLabel: '关闭客户详情', ...props },
    slots: { directory, focus, 'focus-extra': extra },
  })

describe('DetailSplitSheet modes', () => {
  it('single renders the directory under the close row and no path header', () => {
    const wrapper = mountSheet('single')

    expect(wrapper.get('[data-testid="directory-body"]').text()).toBe('客户页')
    expect(wrapper.find('[data-testid="focus-body"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(wrapper.find('.split-head__cur').exists()).toBe(false)
    expect(wrapper.get('[data-testid="split-directory"]').classes()).toContain('split__pane--dir')
    expect(wrapper.get('.split').classes()).toContain('split--single')
    // 关闭行是抽屉的第一行（抬头 + 行首「×」）：整张抽屉的「×」在左上角
    expect(wrapper.get('[data-testid="split-directory"] > :first-child').classes()).toContain('split-head')
    const close = wrapper.get('[data-testid="split-directory"] > .split-head [data-testid="split-sheet-close"]')
    expect(close.element.tagName).toBe('BUTTON')
    expect(close.attributes('aria-label')).toBe('关闭客户详情')
  })

  it('split shows directory and focus side by side, each under its own head', () => {
    const wrapper = mountSheet('split')

    expect(wrapper.get('[data-testid="split-directory"]').text()).toContain('客户页')
    expect(wrapper.get('[data-testid="split-focus"]').text()).toContain('右栏内容')
    // 两栏各一条抬头（同高同线）：目录是关闭行，焦点是路径
    expect(wrapper.findAll('.split-head')).toHaveLength(2)
    expect(wrapper.get('[data-testid="split-directory"] .split-head [data-testid="split-sheet-close"]').exists()).toBe(true)
    expect(wrapper.findAll('.split-head__seg').map((segment) => segment.text())).toEqual(['星衡智能', '星衡云平台年度授权采购'])
    expect(wrapper.get('.split-head__cur').attributes('aria-current')).toBe('page')
    expect(wrapper.get('.split-head__cur').text()).toBe('合同')
    expect(wrapper.get('.split-head__extra button').attributes('aria-label')).toBe('添加联系人')
  })

  it('replace gives the screen to the focus but keeps the close row on top', () => {
    const wrapper = mountSheet('replace')

    // 目录保持挂载（换模式不重建客户页），只是整屏让给焦点
    expect(wrapper.find('[data-testid="directory-body"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="directory-body"]').isVisible()).toBe(false)
    expect(wrapper.get('[data-testid="split-directory"]').isVisible()).toBe(true)
    expect(wrapper.get('[data-testid="detail-split-replace"]').text()).toContain('右栏内容')
    expect(wrapper.get('.split-head__cur').text()).toBe('合同')
    // 整张抽屉的「×」仍在左上角第一行，和并排、单抽屉同一位置
    expect(wrapper.get('[data-testid="split-directory"] > .split-head [data-testid="split-sheet-close"]').exists()).toBe(true)
  })
})

describe('DetailSplitSheet close row', () => {
  const mountWithBarExtra = (mode: 'single' | 'split' | 'replace', props: Record<string, unknown> = {}) =>
    mount(DetailSplitSheet, {
      props: { mode, path, ...props },
      slots: { directory, focus, 'bar-extra': () => h('button', { type: 'button' }, '问助手') },
    })

  it('embedded in another right pane (hideBar) it draws no second ×', async () => {
    const wrapper = mountWithBarExtra('single', { hideBar: true })

    expect(wrapper.find('[data-testid="split-sheet-close"]').exists()).toBe(false)
    expect(wrapper.find('.split-head').exists()).toBe(false)
    expect(wrapper.get('[data-testid="directory-body"]').text()).toBe('客户页')

    await wrapper.setProps({ hideBar: false })
    expect(wrapper.get('[data-testid="split-sheet-close"]').exists()).toBe(true)
  })

  it('replace: the actions of the hidden directory leave the row, they come back with the directory', async () => {
    const wrapper = mountWithBarExtra('split')
    expect(wrapper.get('[data-testid="split-directory"]').text()).toContain('问助手')

    await wrapper.setProps({ mode: 'replace' })
    expect(wrapper.text()).not.toContain('问助手')
    expect(wrapper.get('[data-testid="split-sheet-close"]').exists()).toBe(true)

    await wrapper.setProps({ mode: 'single' })
    expect(wrapper.get('[data-testid="split-directory"]').text()).toContain('问助手')
  })
})

describe('DetailSplitSheet level rule', () => {
  it('split: level 2 draws no path (level 1 is the left pane); the path only appears once drilled', async () => {
    const wrapper = mountSheet('split', { drilled: false })

    expect(wrapper.get('[data-testid="split-pane-back"]').attributes('aria-label')).toBe('关闭右栏')
    expect(wrapper.find('[data-testid="split-focus"] .split-head__cur').exists()).toBe(false)
    expect(wrapper.find('[data-testid="split-focus"] .split-head__title').exists()).toBe(false)

    await wrapper.setProps({ drilled: true })
    expect(wrapper.get('[data-testid="split-pane-back"]').attributes('aria-label')).toBe('返回上一级')
    expect(wrapper.get('[data-testid="split-focus"] .split-head__cur').text()).toBe('合同')
  })

  it('replace: the close row and the pane head share one row; level 2 leads with a bare ‹ (no path), drilled shows the path', async () => {
    const wrapper = mountSheet('replace', { drilled: false, path: [{ label: '星衡智能' }] })

    // 二级：没有路径也没有标题，只有「‹」退回看不见的一级
    expect(wrapper.get('[data-testid="split-pane-back"]').attributes('aria-label')).toBe('返回上一级')
    expect(wrapper.find('[data-testid="split-focus"] .split-head__title').exists()).toBe(false)
    expect(wrapper.find('[data-testid="split-focus"] .split-head__path').exists()).toBe(false)
    expect(wrapper.get('[data-testid="split-directory"] .split-head').exists()).toBe(true)

    await wrapper.setProps({ drilled: true, path })
    expect(wrapper.get('[data-testid="split-focus"] .split-head__cur').text()).toBe('合同')

    await wrapper.get('[data-testid="split-pane-back"]').trigger('click')
    await wrapper.get('[data-testid="split-sheet-close"]').trigger('click')
    expect(wrapper.emitted('back')).toHaveLength(1)
    expect(wrapper.emitted('close')).toHaveLength(1)
  })
})

describe('DetailSplitSheet navigation events', () => {
  it('emits navigate(index) only for clickable ancestors, never for the current segment', async () => {
    const wrapper = mountSheet('split')

    const ancestors = wrapper.findAll('.split-head__seg')
    await ancestors[0]!.trigger('click')
    await ancestors[1]!.trigger('click')
    await wrapper.get('.split-head__cur').trigger('click')

    expect(wrapper.emitted('navigate')).toEqual([[0], [1]])
  })

  it('emits back from the ‹ button and close only from the close row ×', async () => {
    const wrapper = mountSheet('split')

    expect(wrapper.get('[data-testid="split-pane-back"]').attributes('aria-label')).toBe('返回上一级')
    expect(wrapper.get('[data-testid="split-pane-back"]').find('svg').classes()).toContain('lucide-chevron-left')
    await wrapper.get('[data-testid="split-pane-back"]').trigger('click')
    await wrapper.get('[data-testid="split-sheet-close"]').trigger('click')

    expect(wrapper.emitted('back')).toHaveLength(1)
    expect(wrapper.emitted('close')).toHaveLength(1)
    expect(wrapper.get('[data-testid="split-sheet-close"]').attributes('aria-label')).toBe('关闭客户详情')
    expect(wrapper.get('[data-testid="split-sheet-close"]').find('svg').classes()).toContain('lucide-x')
  })

  it('without a drill-down the focus leads with × (closes the pane), still emitted as back', async () => {
    const wrapper = mountSheet('split', { drilled: false, path: [{ label: '联系人' }] })

    const lead = wrapper.get('[data-testid="split-pane-back"]')
    expect(lead.attributes('aria-label')).toBe('关闭右栏')
    expect(lead.classes()).toContain('split-head__back--close')
    expect(lead.find('svg').classes()).toContain('lucide-x')
    // 关闭行里关整个抽屉的「×」是另一个按钮、另一个名字
    expect(wrapper.get('[data-testid="split-sheet-close"]').attributes('aria-label')).toBe('关闭客户详情')

    await lead.trigger('click')
    expect(wrapper.emitted('back')).toHaveLength(1)
    expect(wrapper.emitted('close')).toBeUndefined()
  })

  it('in single mode the close row × closes and nothing leads with ‹', async () => {
    const wrapper = mountSheet('single')

    expect(wrapper.find('[data-testid="split-pane-back"]').exists()).toBe(false)
    await wrapper.get('[data-testid="split-sheet-close"]').trigger('click')

    expect(wrapper.emitted('close')).toHaveLength(1)
    expect(wrapper.emitted('back')).toBeUndefined()
  })
})
