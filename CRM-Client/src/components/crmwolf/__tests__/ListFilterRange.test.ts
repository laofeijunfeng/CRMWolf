import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { Slider } from '@/components/ui/slider'
import ListFilterPopover from '../ListFilterPopover.vue'
import type { ListFilterCondition, ListFilterField } from '../listFilterTypes'

const attached: VueWrapper[] = []

const progressField: ListFilterField = {
  key: 'cumulative_progress_percent',
  label: '累计进度',
  type: 'number',
  operators: ['between'],
  range: {
    min: 0,
    max: 100,
    step: 1,
    unit: '%',
    ticks: [0, 25, 50, 75, 100],
  },
}

const amountField: ListFilterField = {
  key: 'amount',
  label: '金额',
  type: 'number',
}

function mountAttached(props: {
  fields: ListFilterField[]
  modelValue?: ListFilterCondition[]
}): VueWrapper {
  const wrapper = mount(ListFilterPopover, {
    props,
    attachTo: document.body,
  })
  attached.push(wrapper)
  return wrapper
}

async function openField(wrapper: VueWrapper, key: string): Promise<void> {
  const trigger = wrapper.findAll('button').find((button) => (
    button.text().includes('筛选') || (button.attributes('aria-label')?.includes('筛选') ?? false)
  ))
  if (trigger === undefined) throw new Error('筛选按钮不存在')
  await trigger.trigger('click')
  await flushPromises()
  const fieldButton = document.querySelector<HTMLButtonElement>(
    `[data-field-key="${key}"] .filter-field-button`
  )
  if (fieldButton === null) throw new Error(`字段按钮不存在: ${key}`)
  fieldButton.dispatchEvent(new MouseEvent('mouseenter', { bubbles: true }))
  await vi.advanceTimersByTimeAsync(80)
  await nextTick()
}

function lastApply(wrapper: VueWrapper): ListFilterCondition[] | undefined {
  const events = wrapper.emitted('apply')
  const event = events?.[events.length - 1]
  return event?.[0] as ListFilterCondition[] | undefined
}
describe('numeric range filter in ListFilterPopover', () => {

  afterEach(() => {
    vi.useRealTimers()
    while (attached.length > 0) attached.pop()?.unmount()
    document.body.innerHTML = ''
  })

  it('renders range slider, ticks, and inputs without operator buttons and avoids emitting on bare hover-away', async () => {
    vi.useFakeTimers()
    const wrapper = mountAttached({ fields: [progressField, amountField] })

    await openField(wrapper, 'cumulative_progress_percent')

    expect(document.querySelector('.filter-operator-list')).toBeNull()
    expect(document.querySelector('.filter-range-header-label')?.textContent?.trim()).toBe('当前区间')
    expect(document.querySelector('.filter-range-header-value')?.textContent?.trim()).toBe('0% – 100%')
    const ticks = Array.from(document.querySelectorAll('.filter-range-tick')).map((el) => el.textContent?.trim())
    expect(ticks).toEqual(['0%', '25%', '50%', '75%', '100%'])

    const amountButton = document.querySelector<HTMLButtonElement>('[data-field-key="amount"] .filter-field-button')
    if (amountButton === null) throw new Error('金额字段按钮不存在')
    amountButton.dispatchEvent(new MouseEvent('mouseenter', { bubbles: true }))
    await vi.advanceTimersByTimeAsync(80)
    await nextTick()

    expect(wrapper.emitted('apply')).toBeUndefined()
    expect(document.querySelector('.filter-operator-list')).not.toBeNull()
  })

  it('syncs slider updates with inputs and commits on slider valueCommit', async () => {
    vi.useFakeTimers()
    const wrapper = mountAttached({ fields: [progressField] })

    await openField(wrapper, 'cumulative_progress_percent')
    const slider = wrapper.findComponent(Slider)
    const sliderVm = slider.vm as unknown as { $emit: (event: string, ...args: unknown[]) => void }
    sliderVm.$emit('update:modelValue', [50, 80])
    await nextTick()

    expect(document.querySelector('.filter-range-header-value')?.textContent?.trim()).toBe('50% – 80%')
    const minInput = document.querySelector<HTMLInputElement>('input[aria-label="累计进度最小值"]')
    const maxInput = document.querySelector<HTMLInputElement>('input[aria-label="累计进度最大值"]')
    expect(minInput?.value).toBe('50')
    expect(maxInput?.value).toBe('80')
    expect(wrapper.emitted('apply')).toBeUndefined()

    sliderVm.$emit('valueCommit', [50, 80])
    await nextTick()
    expect(lastApply(wrapper)).toEqual([
      { field: 'cumulative_progress_percent', op: 'between', value: [50, 80] },
    ])
  })

  it('clamps min/max inputs to [0, 100] and enforces min <= max on commit', async () => {
    vi.useFakeTimers()
    const wrapper = mountAttached({ fields: [progressField] })

    await openField(wrapper, 'cumulative_progress_percent')
    const minInput = document.querySelector<HTMLInputElement>('input[aria-label="累计进度最小值"]')
    const maxInput = document.querySelector<HTMLInputElement>('input[aria-label="累计进度最大值"]')
    if (minInput === null || maxInput === null) throw new Error('区间输入框不存在')
    const minWrapper = new DOMWrapper(minInput)
    const maxWrapper = new DOMWrapper(maxInput)

    await maxWrapper.setValue('120')
    await maxWrapper.trigger('blur')
    await flushPromises()
    expect(lastApply(wrapper)).toEqual([
      { field: 'cumulative_progress_percent', op: 'between', value: [0, 100] },
    ])

    await maxWrapper.setValue('60')
    await maxWrapper.trigger('blur')
    await flushPromises()
    expect(lastApply(wrapper)).toEqual([
      { field: 'cumulative_progress_percent', op: 'between', value: [0, 60] },
    ])

    await minWrapper.setValue('90')
    await minWrapper.trigger('blur')
    await flushPromises()
    expect(minInput.value).toBe('60')
    expect(lastApply(wrapper)).toEqual([
      { field: 'cumulative_progress_percent', op: 'between', value: [60, 60] },
    ])
  })
})
