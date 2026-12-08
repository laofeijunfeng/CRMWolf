import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import SettingsContent from '../SettingsContent.vue'

describe('SettingsContent', () => {
  it('renders a full-width section region without a page heading, description, or max-width shell', () => {
    const wrapper = mount(SettingsContent, {
      props: { ariaLabel: '账户设置' },
      slots: { default: '<div class="probe">body</div>' },
    })
    expect(wrapper.html().trim().startsWith('<section')).toBe(true)
    expect(wrapper.attributes('aria-label')).toBe('账户设置')
    expect(wrapper.classes()).toContain('settings-content')
    expect(wrapper.classes().join(' ')).not.toContain('max-w-6xl')
    expect(wrapper.find('h1').exists()).toBe(false)
    expect(wrapper.find('p.settings-content__description').exists()).toBe(false)
    expect(wrapper.get('.probe').text()).toBe('body')
    wrapper.unmount()
  })

  it('styles nested form grids with :deep so Card content receives the layout', () => {
    const source = readFileSync(resolve(process.cwd(), 'src/views/settings/SettingsContent.vue'), 'utf8')
    expect(source).toContain(':deep(.settings-form-grid)')
    expect(source).toContain(':deep(.settings-form-grid-full)')
    expect(source).toContain(':deep(.settings-form-actions)')
    expect(source).toContain(':deep(.settings-dl)')
    expect(source).toContain(':deep(.settings-setting-row)')
    expect(source).not.toContain(':slotted(.settings-form-grid)')
  })

})
