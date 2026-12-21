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
  it('single renders only the directory and no path header', () => {
    const wrapper = mountSheet('single')

    expect(wrapper.get('[data-testid="directory-body"]').text()).toBe('客户页')
    expect(wrapper.find('[data-testid="focus-body"]').exists()).toBe(false)
    expect(wrapper.find('.split-head').exists()).toBe(false)
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="split-directory"]').classes()).toContain('split__pane--dir')
    expect(wrapper.get('.split').classes()).toContain('split--single')
  })

  it('split shows directory and focus side by side with a path header and the extra slot', () => {
    const wrapper = mountSheet('split')

    expect(wrapper.get('[data-testid="split-directory"]').text()).toContain('客户页')
    expect(wrapper.get('[data-testid="split-focus"]').text()).toContain('右栏内容')
    expect(wrapper.findAll('.split-head__seg').map((segment) => segment.text())).toEqual(['星衡智能', '星衡云平台年度授权采购'])
    expect(wrapper.get('.split-head__cur').attributes('aria-current')).toBe('page')
    expect(wrapper.get('.split-head__cur').text()).toBe('合同')
    expect(wrapper.get('.split-head__extra button').attributes('aria-label')).toBe('添加联系人')
  })

  it('replace shows the focus with its path header but hides the directory', () => {
    const wrapper = mountSheet('replace')

    // 目录保持挂载（换模式不重建客户页），只是整屏让给焦点
    expect(wrapper.find('[data-testid="directory-body"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="split-directory"]').isVisible()).toBe(false)
    expect(wrapper.get('[data-testid="detail-split-replace"]').text()).toContain('右栏内容')
    expect(wrapper.get('.split-head__cur').text()).toBe('合同')
    expect(wrapper.find('.split__close').exists()).toBe(false)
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

  it('emits back from the ‹ button and close only from the directory ×', async () => {
    const wrapper = mountSheet('split')

    expect(wrapper.get('.split-head__back').attributes('aria-label')).toBe('返回上一级')
    expect(wrapper.get('.split-head__back').find('svg').classes()).toContain('lucide-chevron-left')
    await wrapper.get('.split-head__back').trigger('click')
    await wrapper.get('.split__close').trigger('click')

    expect(wrapper.emitted('back')).toHaveLength(1)
    expect(wrapper.emitted('close')).toHaveLength(1)
    expect(wrapper.get('.split__close').attributes('aria-label')).toBe('关闭客户详情')
  })

  it('without a drill-down the leading button is × (closes the pane), still emitted as back', async () => {
    const wrapper = mountSheet('split', { drilled: false, path: [{ label: '联系人' }] })

    const lead = wrapper.get('.split-head__back')
    expect(lead.attributes('aria-label')).toBe('关闭右栏')
    expect(lead.classes()).toContain('split-head__back--close')
    expect(lead.find('svg').classes()).toContain('lucide-x')
    // 目录右上角关整个抽屉的「×」是另一个按钮、另一个名字
    expect(wrapper.get('.split__close').attributes('aria-label')).toBe('关闭客户详情')

    await lead.trigger('click')
    expect(wrapper.emitted('back')).toHaveLength(1)
    expect(wrapper.emitted('close')).toBeUndefined()
  })

  it('replace mode has no ×: back is the only way out', () => {
    const wrapper = mountSheet('replace')

    expect(wrapper.find('.split__close').exists()).toBe(false)
    expect(wrapper.find('.split-head__back').exists()).toBe(true)
  })
})
