import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { ListChecks } from 'lucide-vue-next'
import DetailGroup from '@/components/ui/detail-sheet/DetailGroup.vue'

describe('DetailGroup', () => {
  it('renders a tone chip before the title when icon and tone are given, and no chip without an icon', () => {
    const withChip = mount(DetailGroup, { props: { title: '审批进度', icon: ListChecks, tone: 'info' } })
    expect(withChip.get('.grp__icon').attributes('data-tone')).toBe('info')
    expect(withChip.get('.grp__icon svg').exists()).toBe(true)
    expect(withChip.get('.grp__title').text()).toBe('审批进度')

    expect(mount(DetailGroup, { props: { title: '档案', tone: 'neutral' } }).find('.grp__icon').exists()).toBe(false)
  })
})
