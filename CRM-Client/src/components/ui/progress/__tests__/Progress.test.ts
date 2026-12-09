import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { Progress, type ProgressTone } from '../index'

describe('Progress indicator classes', () => {
  it('uses an 8px track and vibrant brand-to-info gradient indicator by default', () => {
    const wrapper = mount(Progress, { props: { modelValue: 42 } })

    const root = wrapper.get('[role="progressbar"]')
    expect(root.classes()).toContain('h-2')
    expect(root.classes()).toContain('rounded-full')

    const indicator = wrapper.get('[role="progressbar"] > div')
    expect(indicator.classes()).toContain('rounded-full')
    expect(indicator.classes()).toContain('bg-gradient-to-r')
    expect(indicator.classes()).toContain('from-brand-indicator')
    expect(indicator.classes()).toContain('to-info-indicator')
    expect(indicator.classes()).not.toContain('bg-primary')
  })

  it('uses a caller-provided bg indicator class without the default gradient', () => {
    const wrapper = mount(Progress, {
      props: {
        modelValue: 42,
        indicatorClass: 'bg-brand'
      }
    })

    const indicator = wrapper.get('[role="progressbar"] > div')
    expect(indicator.classes()).toContain('bg-brand')
    expect(indicator.classes()).not.toContain('bg-gradient-to-r')
    expect(indicator.classes()).not.toContain('from-brand-indicator')
    expect(indicator.classes()).not.toContain('to-info-indicator')
    expect(indicator.classes()).not.toContain('bg-primary')
  })

  it('keeps the default gradient when indicatorClass has no bg override', () => {
    const wrapper = mount(Progress, {
      props: {
        modelValue: 42,
        indicatorClass: 'rounded-pill'
      }
    })

    const indicator = wrapper.get('[role="progressbar"] > div')
    expect(indicator.classes()).toContain('rounded-pill')
    expect(indicator.classes()).toContain('bg-gradient-to-r')
    expect(indicator.classes()).toContain('from-brand-indicator')
    expect(indicator.classes()).toContain('to-info-indicator')
  })

  it('applies distinct gradient classes for semantic tones', () => {
    const expectations: [ProgressTone, string[]][] = [
      ['info', ['bg-gradient-to-r', 'from-info-indicator', 'to-brand-indicator']],
      ['success', ['bg-gradient-to-r', 'from-success', 'to-success-indicator']],
      ['warning', ['bg-gradient-to-r', 'from-warning', 'to-warning-indicator']],
      ['danger', ['bg-gradient-to-r', 'from-danger', 'to-danger-indicator']],
      ['neutral', ['bg-muted-foreground/70']],
    ]

    for (const [tone, expectedClasses] of expectations) {
      const wrapper = mount(Progress, { props: { modelValue: 60, tone } })
      const indicator = wrapper.get('[role="progressbar"] > div')
      for (const cls of expectedClasses) {
        expect(indicator.classes()).toContain(cls)
      }
    }
  })
})
