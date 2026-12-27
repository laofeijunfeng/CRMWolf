import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { Briefcase } from 'lucide-vue-next'
import CustomerInfoEntryList from '@/components/panels/CustomerInfoEntryList.vue'
import type { CustomerInfoEntry, CustomerInfoEntryGroup, CustomerInfoEntryKey } from '@/components/panels/customerInfoEntry'
import type { DetailTone } from '@/components/ui/detail-sheet'

const entry = (key: CustomerInfoEntryKey, group: CustomerInfoEntryGroup, tone: DetailTone): CustomerInfoEntry => ({
  key,
  group,
  tone,
  label: key,
  icon: Briefcase,
  summary: '',
  addable: false,
  addLabel: '',
  interactive: true,
  highlighted: false,
})

const mountList = (rows: CustomerInfoEntry[]) =>
  mount(CustomerInfoEntryList, {
    props: { rows },
    global: {
      stubs: {
        Tooltip: { template: '<div><slot /></div>' },
        TooltipTrigger: { template: '<div><slot /></div>' },
        TooltipContent: { template: '<span><slot /></span>' },
      },
    },
  })

describe('CustomerInfoEntryList', () => {
  it('groups entries under captioned sections in a fixed order with counts, skipping groups that have no entry', () => {
    const wrapper = mountList([entry('archive', 'delivery', 'neutral'), entry('contacts', 'people', 'info'), entry('members', 'people', 'neutral')])

    const groups = wrapper.findAll('.customer-info-group')
    expect(groups.map((group) => group.get('.customer-info-group__title').text().replace(/\s+/g, ' '))).toEqual(['人与关系 · 2', '交付与档案 · 1'])
    expect(groups[0].findAll('.entry').map((row) => row.attributes('data-entry-key'))).toEqual(['contacts', 'members'])
    expect(groups[1].findAll('.entry').map((row) => row.attributes('data-entry-key'))).toEqual(['archive'])
  })

  it('hands each entry tone to its icon tile', () => {
    const wrapper = mountList([entry('contacts', 'people', 'info'), entry('members', 'people', 'neutral')])

    expect(wrapper.findAll('.entry__icon').map((tile) => tile.attributes('data-tone'))).toEqual(['info', 'neutral'])
  })
})
