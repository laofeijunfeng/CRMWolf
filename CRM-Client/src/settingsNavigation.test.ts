import { describe, expect, it } from 'vitest'
import { getSettingsNavigationItem, SETTINGS_NAVIGATION } from './settingsNavigation'

describe('settings navigation registry', () => {
  it('keeps one canonical route per settings module', () => {
    const paths = SETTINGS_NAVIGATION.map(item => item.path)
    expect(new Set(paths).size).toBe(paths.length)
    expect(getSettingsNavigationItem('procurement')?.path).toBe('/settings/procurement-methods')
  })

  it('keeps account settings available without team permissions', () => {
    const account = getSettingsNavigationItem('account')
    expect(account?.scope).toBe('personal')
    expect(account?.requiredAnyPermissions).toEqual([])
  })

  it('places automation after approval flows and enforces explicit automation:read without owner bypass', () => {
    const item = getSettingsNavigationItem('automation')
    const ids = SETTINGS_NAVIGATION.map(entry => entry.id)
    expect(item).toMatchObject({
      label: '自动化',
      path: '/settings/automation',
      group: 'business',
      requiredAnyPermissions: ['automation:read'],
      allowOwnerBypass: false,
    })
    expect(getSettingsNavigationItem('reminder-rules')).toBeUndefined()
    expect(ids.indexOf('automation')).toBe(ids.indexOf('approval-flows') + 1)
  })

  it('removes the new approval workflow entry and preserves the original approval route', () => {
    expect(getSettingsNavigationItem('approval-flows-new')).toBeUndefined()
    expect(getSettingsNavigationItem('approval-flows')?.path).toBe('/settings/approval-flows')
  })
  it('registers canonical products entry with explicit permission and no owner bypass', () => {
    const item = getSettingsNavigationItem('products')
    expect(item).toMatchObject({
      path: '/settings/products',
      requiredAnyPermissions: ['product:view'],
      scope: 'team',
      requiresTeam: true,
      allowOwnerBypass: false,
    })
  })
  it('removes the retired run log and keeps the active integration navigation order with uncovered-questions', () => {
    expect(getSettingsNavigationItem('agent-run-log')).toBeUndefined()
    const ids = SETTINGS_NAVIGATION.filter(item => item.group === 'integration').map(item => item.id)
    expect(ids).toEqual(['ai', 'notifications', 'integrations', 'metric-requests', 'uncovered-questions'])
    expect(getSettingsNavigationItem('uncovered-questions')).toMatchObject({
      path: '/settings/uncovered-questions',
      requiredAnyPermissions: ['ai:manage', 'system:config'],
      scope: 'team',
      requiresTeam: true,
      allowOwnerBypass: false,
    })
  })


  it('keeps separate AI and products settings routes', () => {
    expect(getSettingsNavigationItem('ai')?.id).toBe('ai')
    expect(getSettingsNavigationItem('products')?.id).toBe('products')
    expect(getSettingsNavigationItem('ai')?.path).not.toBe(getSettingsNavigationItem('products')?.path)
  })
})
