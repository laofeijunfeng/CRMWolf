import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'

 describe('StatusBadge', () => {
  const tooltipStubs = {
    TooltipContent: { template: '<span role="tooltip"><slot /></span>' },
  }

  it('does not disguise unknown backend values as a valid state and retains diagnostic context', () => {
    const badge = mount(StatusBadge, {
      props: { type: 'invoice', status: 'ARCHIVED' },
      global: { stubs: tooltipStubs },
    })
    const el = badge.get('[role="status"]')
    expect(el.text()).toBe('未知状态')
    expect(el.attributes('role')).toBe('status')
    expect(el.attributes('aria-label')).toBe(el.text())
    expect(el.attributes('data-status-value')).toBe('ARCHIVED')
    expect(el.attributes('data-status-domain')).toBe('invoice')
    expect(badge.get('[role="tooltip"]').text()).toContain('invoice: ARCHIVED')
    expect(el.attributes('tabindex')).toBeUndefined()
  })

  it('treats inherited object keys as unknown rather than a presentation entry', () => {
    const badge = mount(StatusBadge, {
      props: { type: 'invoice', status: 'constructor' },
      global: { stubs: tooltipStubs },
    })
    expect(badge.get('[role="status"]').text()).toBe('未知状态')
    expect(badge.get('[role="tooltip"]').text()).toContain('constructor')
  })

  it('preserves configurable source names instead of treating them as workflow states', () => {
    const badge = mount(StatusBadge, {
      props: { type: 'source', status: '合作伙伴推荐' },
      global: { stubs: tooltipStubs },
    })
    expect(badge.text()).toBe('合作伙伴推荐')
    expect(badge.attributes('aria-label')).toBe(badge.text())
    expect(badge.find('[role="tooltip"]').exists()).toBe(false)
  })

  it('shows a server-provided label while keeping the tone from the status map', () => {
    const badge = mount(StatusBadge, { props: { type: 'agentDisposition', status: 'complete', label: '已完成（服务端）' } })
    expect(badge.text()).toBe('已完成（服务端）')
    expect(badge.attributes('aria-label')).toBe('已完成（服务端）')
    expect(badge.attributes('data-tone')).toBe('success')
  })
})
