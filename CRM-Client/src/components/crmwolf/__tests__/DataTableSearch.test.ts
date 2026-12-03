import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DataTableSearch from '../DataTableSearch.vue'

const originalMatchMedia = window.matchMedia

const mockMobileMatchMedia = (matches: boolean): void => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: query === '(max-width: 767px)' ? matches : false,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  })
}

afterEach(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: originalMatchMedia,
  })
})
describe('DataTableSearch', () => {
  it('renders a collapsed 32px icon trigger by default and expands inline on click', async () => {
    const wrapper = mount(DataTableSearch, {
      props: {
        modelValue: '',
        placeholder: '搜索编号、客户、合同',
      },
    })

    expect(wrapper.find('input').exists()).toBe(false)
    const trigger = wrapper.get('[data-testid="data-table-search-trigger"]')
    expect(trigger.attributes('aria-label')).toBe('搜索')

    await trigger.trigger('click')
    const input = wrapper.get('input')
    expect(input.attributes('placeholder')).toBe('搜索编号、客户、合同')

    await input.setValue('  Alpha  ')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    expect(wrapper.emitted('search')).toBeUndefined()

    await input.trigger('submit')
    expect(wrapper.emitted('update:modelValue')).toEqual([['Alpha']])
    expect(wrapper.emitted('search')).toEqual([['Alpha']])
  })

  it('draws the focus ring only on the group frame, without a white offset halo', async () => {
    const wrapper = mount(DataTableSearch, {
      props: { modelValue: '' },
    })

    await wrapper.get('[data-testid="data-table-search-trigger"]').trigger('click')
    const inputGroup = wrapper.get('[data-slot="input-group"]')
    const input = wrapper.get('input')
    const focusOffsetClass = 'has-[[data-slot=input-group-control]:focus-visible]:ring-offset-0'

    expect(inputGroup.classes()).toContain(focusOffsetClass)
    expect(inputGroup.classes()).not.toContain('has-[[data-slot=input-group-control]:focus-visible]:ring-offset-2')
    expect(inputGroup.classes()).toContain('has-[[data-slot=input-group-control]:focus-visible]:ring-brand/15')
    expect(input.classes()).toContain('focus-visible:outline-none')
    expect(input.classes()).toContain('focus-visible:ring-0')
    expect(input.classes()).not.toContain('focus-visible:ring-2')
  })

  it('uses the input group button loading state', () => {
    const wrapper = mount(DataTableSearch, {
      props: {
        modelValue: 'Alpha',
        loading: true,
      },
    })

    const submitButton = wrapper.findAll('button').find((button) => button.attributes('type') === 'submit')

    expect(submitButton).toBeDefined()
    expect(submitButton?.attributes('disabled')).toBeDefined()
    expect(submitButton?.attributes('aria-busy')).toBe('true')

    const clearButton = wrapper.find('[data-testid="data-table-search-clear"]')
    expect(clearButton.attributes('disabled')).toBeDefined()
  })

  it('clears the draft and emits a reset action', async () => {
    const wrapper = mount(DataTableSearch, {
      props: { modelValue: 'Alpha' },
    })

    await wrapper.get('[data-testid="data-table-search-clear"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([['']])
    expect(wrapper.emitted('clear')).toHaveLength(1)
    expect(wrapper.emitted('search')).toBeUndefined()
  })

  it('stays always expanded on mobile viewports even when empty and blurred', async () => {
    mockMobileMatchMedia(true)
    const wrapper = mount(DataTableSearch, {
      props: {
        modelValue: '',
        placeholder: '搜索客户名称',
      },
    })

    expect(wrapper.find('[data-testid="data-table-search-trigger"]').exists()).toBe(false)
    const input = wrapper.get('input')
    expect(input.attributes('placeholder')).toBe('搜索客户名称')

    await input.trigger('keydown', { key: 'Escape' })
    await wrapper.get('form').trigger('focusout')
    expect(wrapper.find('input').exists()).toBe(true)
    expect(wrapper.find('[data-testid="data-table-search-trigger"]').exists()).toBe(false)
  })
})
