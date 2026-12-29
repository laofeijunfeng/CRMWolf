import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import Checkbox from '../Checkbox.vue'

describe('ui/Checkbox visual and indeterminate states', () => {
  it('renders 16px rounded-[4px] box with brand fill and Minus icon in indeterminate state', () => {
    const wrapper = mount(Checkbox, {
      props: { indeterminate: true },
    })

    const root = wrapper.get('[role="checkbox"]')
    expect(root.attributes('data-state')).toBe('indeterminate')
    expect(root.classes()).toContain('h-space-4')
    expect(root.classes()).toContain('w-space-4')
    expect(root.classes()).toContain('min-h-0')
    expect(root.classes()).toContain('min-w-0')
    expect(root.classes()).toContain('rounded-[4px]')
    expect(root.classes()).toContain('data-[state=indeterminate]:bg-brand')
    expect(wrapper.find('svg.lucide-minus').exists()).toBe(true)
    expect(wrapper.find('svg.lucide-check').exists()).toBe(false)
  })

  it('renders Check icon when checked and neutral border when unchecked', async () => {
    const wrapper = mount(Checkbox, {
      props: { checked: false },
    })

    const root = wrapper.get('[role="checkbox"]')
    expect(root.attributes('data-state')).toBe('unchecked')
    expect(root.classes()).toContain('border-muted-foreground/45')

    await wrapper.setProps({ checked: true })
    expect(root.attributes('data-state')).toBe('checked')
    expect(wrapper.find('svg.lucide-check').exists()).toBe(true)
  })
})
