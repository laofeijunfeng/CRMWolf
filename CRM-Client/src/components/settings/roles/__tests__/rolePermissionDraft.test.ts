import { describe, expect, it } from 'vitest'
import type { PermissionCatalogGroup, PermissionCatalogItem } from '@/schemas/role'
import {
  buildPermissionModules,
  buildPermissionPreview,
  countChanges,
  matchesPermissionQuery,
  missingRequirements,
  moduleSummary,
  readScope,
  toggleSwitch,
  writeScope,
  type PermissionModule,
  type ScopeControl,
} from '../rolePermissionDraft'

let nextId = 1
const item = (
  code: string,
  name: string,
  kind: PermissionCatalogItem['kind'],
  extra: Partial<PermissionCatalogItem> = {},
): PermissionCatalogItem => ({ id: nextId++, code, name, kind, description: null, requires: [], ...extra })

const CATALOG: PermissionCatalogGroup[] = [
  {
    key: 'customer',
    name: '客户',
    permissions: [
      item('customer:view:own', '查看自己的客户', 'scope'),
      item('customer:view:all', '查看所有客户', 'scope'),
      item('customer:follow_up:own', '写跟进', 'scope', { description: '为自己负责的客户记录跟进' }),
      item('customer:follow_up:all', '跟进所有客户', 'scope', { requires: ['customer:follow_up:own'] }),
      item('follow_up_task:view:all', '查看所有客户追踪', 'scope'),
      item('customer:export', '导出客户', 'feature', { description: '把客户列表导出为文件' }),
    ],
  },
  {
    key: 'opportunity',
    name: '商机',
    permissions: [
      item('opportunity:view:own', '查看自己的商机', 'scope'),
      item('opportunity:view:all', '查看所有商机', 'scope'),
      item('sales_dashboard:view:own', '查看自己的销售看板', 'scope'),
      item('sales_dashboard:view:team', '查看团队销售看板', 'scope'),
      item('sales_dashboard:view:all', '查看全部销售看板', 'scope'),
      item('opportunity:create', '创建商机', 'feature'),
    ],
  },
  {
    key: 'settings',
    name: '设置',
    permissions: [
      item('role:view', '查看角色', 'feature'),
      item('automation:read', '查看自动化', 'feature'),
    ],
  },
]

const modules = buildPermissionModules(CATALOG)
const moduleByKey = (key: string): PermissionModule => {
  const found = modules.find(module => module.key === key)
  if (found === undefined) throw new Error(`missing module ${key}`)
  return found
}
const scopeOf = (moduleKey: string, index = 0): ScopeControl => {
  const control = moduleByKey(moduleKey).scopes[index]
  if (control === undefined) throw new Error(`missing scope ${moduleKey}#${index}`)
  return control
}
const switchOf = (code: string): PermissionCatalogItem => {
  const found = modules.flatMap(module => module.switches).find(entry => entry.code === code)
  if (found === undefined) throw new Error(`missing switch ${code}`)
  return found
}

describe('buildPermissionModules', () => {
  it('只把成对的查看范围做成数据范围，其余条目（含不成对的范围码）都是开关', () => {
    expect(moduleByKey('customer').scopes.map(control => control.label)).toEqual(['数据范围'])
    expect(moduleByKey('customer').switches.map(entry => entry.code)).toEqual([
      'customer:follow_up:own',
      'customer:follow_up:all',
      'follow_up_task:view:all',
      'customer:export',
    ])
    expect(moduleByKey('settings').scopes).toEqual([])
  })

  it('销售看板是数据范围之后的独立四档控件', () => {
    expect(moduleByKey('opportunity').scopes.map(control => control.label)).toEqual(['数据范围', '销售看板范围'])
    expect(scopeOf('opportunity', 1).options.map(option => option.label)).toEqual(['无', '自己的', '团队', '全部'])
  })
})

describe('数据范围', () => {
  const control = scopeOf('customer')

  it('回显取最高一档：只有全部也是全部', () => {
    expect(readScope(control, new Set(['customer:view:all']))).toBe('all')
    expect(readScope(control, new Set(['customer:view:own', 'customer:view:all']))).toBe('all')
    expect(readScope(control, new Set(['customer:view:own']))).toBe('own')
    expect(readScope(control, new Set())).toBe('none')
  })

  it('写回只重写这一对范围码', () => {
    const base = new Set(['customer:view:all', 'customer:export'])
    expect([...writeScope(base, control, 'own', modules)].sort()).toEqual(['customer:export', 'customer:view:own'])
    expect([...writeScope(base, control, 'all', modules)].sort())
      .toEqual(['customer:export', 'customer:view:all', 'customer:view:own'])
    expect([...writeScope(base, control, 'none', modules)]).toEqual(['customer:export'])
  })

  it('销售看板各档互斥', () => {
    const dashboard = scopeOf('opportunity', 1)
    const next = writeScope(new Set(['sales_dashboard:view:own']), dashboard, 'team', modules)
    expect([...next]).toEqual(['sales_dashboard:view:team'])
    expect(readScope(dashboard, next)).toBe('team')
  })
})

describe('依赖', () => {
  const parent = switchOf('customer:follow_up:own')
  const child = switchOf('customer:follow_up:all')

  it('父项关闭时子项不可打开并提示前置条目', () => {
    const codes = new Set<string>()
    expect(missingRequirements(child, codes, modules)).toEqual(['写跟进'])
    expect(toggleSwitch(codes, child, true, modules).has(child.code)).toBe(false)
    expect(missingRequirements(child, new Set([parent.code]), modules)).toEqual([])
  })

  it('关闭父项级联关闭已开的子项，并计入已修改', () => {
    const saved = new Set([parent.code, child.code])
    const draft = toggleSwitch(saved, parent, false, modules)
    expect(draft.size).toBe(0)
    expect(countChanges(saved, draft)).toBe(2)
  })
})

describe('countChanges', () => {
  it('统计对称差，改回原值归零', () => {
    const saved = new Set(['a', 'b'])
    expect(countChanges(saved, new Set(['b', 'c']))).toBe(2)
    expect(countChanges(saved, new Set(['b', 'a']))).toBe(0)
  })
})

describe('moduleSummary', () => {
  it('数据范围 · 已开/总数；设置模块只有计数', () => {
    const codes = new Set(['customer:view:all', 'customer:export', 'role:view'])
    expect(moduleSummary(moduleByKey('customer'), codes)).toBe('全部 · 1/4')
    expect(moduleSummary(moduleByKey('settings'), codes)).toBe('1/2')
  })
})

describe('matchesPermissionQuery', () => {
  it('匹配名称与说明，不匹配权限码', () => {
    const exportItem = switchOf('customer:export')
    expect(matchesPermissionQuery(exportItem, '导出')).toBe(true)
    expect(matchesPermissionQuery(exportItem, '文件')).toBe(true)
    expect(matchesPermissionQuery(exportItem, 'customer:export')).toBe(false)
  })
})

describe('buildPermissionPreview', () => {
  const menuLabels = (codes: Set<string>): string[] => buildPermissionPreview(modules, codes)
    .businessMenus.flatMap(group => group.items.map(entry => entry.label))

  it('空白角色只剩无权限要求的入口，全部范围为无', () => {
    const preview = buildPermissionPreview(modules, new Set())
    expect(menuLabels(new Set())).toEqual(['销售助手', '待办中心', '数据看板'])
    expect(preview.settingsMenus.map(entry => entry.id)).toEqual(['account'])
    expect(preview.scopes.every(scope => scope.value === '无')).toBe(true)
    expect(preview.modules.every(module => module.can.length === 0)).toBe(true)
  })

  it('菜单与侧栏同源：待办中心与数据看板对全员可见，客户权限同时解锁业务旅程与专题清单', () => {
    expect(menuLabels(new Set(['follow_up_task:view:all']))).toEqual(['销售助手', '待办中心', '数据看板'])
    expect(menuLabels(new Set(['customer:view:own'])))
      .toEqual(['销售助手', '客户管理', '待办中心', '业务旅程', '专题清单', '数据看板'])
  })

  it('设置菜单按非所有者计算', () => {
    const preview = buildPermissionPreview(modules, new Set(['role:view', 'automation:read']))
    expect(preview.settingsMenus.map(entry => entry.id)).toEqual(['account', 'roles', 'automation'])
  })
})
