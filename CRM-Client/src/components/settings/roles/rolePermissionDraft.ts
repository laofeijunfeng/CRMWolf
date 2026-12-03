/**
 * 角色权限抽屉的纯逻辑：目录 → 模块模型、数据范围回显与写回、依赖级联、修改计数、搜索与预览。
 * 不依赖 Vue，权限一律以码集合表达；界面只展示业务名称与说明。
 */
import { visibleBusinessNavGroups, type BusinessNavGroup } from '@/businessNavigation'
import { SETTINGS_NAVIGATION, type SettingsNavigationItem } from '@/settingsNavigation'
import type { PermissionCatalogGroup, PermissionCatalogItem } from '@/schemas/role'

export type ScopeLevel = 'none' | 'own' | 'team' | 'all'

const SCOPE_LEVEL_LABELS: Readonly<Record<ScopeLevel, string>> = {
  none: '无',
  own: '自己的',
  team: '团队',
  all: '全部',
}

export interface ScopeOption {
  value: ScopeLevel
  label: string
  /** 选中该档时这一组范围码应为的集合。 */
  codes: readonly string[]
}

export interface ScopeControl {
  key: string
  label: string
  /** 由低到高排列，首项恒为「无」。 */
  options: readonly ScopeOption[]
  /** 该控件管理的全部范围码。 */
  codes: readonly string[]
}

export interface PermissionModule {
  key: string
  name: string
  scopes: readonly ScopeControl[]
  switches: readonly PermissionCatalogItem[]
}

const VIEW_SCOPE_PATTERN = /^(.+):view:(own|team|all)$/

const commonSuffix = (values: readonly string[]): string => {
  const [first = '', ...rest] = values
  let length = 0
  while (
    length < first.length
    && rest.every(value => value.length > length && value[value.length - 1 - length] === first[first.length - 1 - length])
  ) length += 1
  return first.slice(first.length - length)
}

/**
 * 每个模块里成对出现的 `<资源>:view:own` + `<资源>:view:all`（可含 `:team`）构成一个数据范围控件；
 * 模块主资源的控件叫「数据范围」并排在最前，其余目录条目（含不成对的范围码）都是开关。
 */
export const buildPermissionModules = (groups: readonly PermissionCatalogGroup[]): PermissionModule[] => groups.map((group) => {
  const byResource = new Map<string, Map<ScopeLevel, PermissionCatalogItem>>()
  for (const item of group.permissions) {
    const match = VIEW_SCOPE_PATTERN.exec(item.code)
    if (match === null) continue
    const [, resource = '', level] = match
    const levels = byResource.get(resource) ?? new Map<ScopeLevel, PermissionCatalogItem>()
    levels.set(level as ScopeLevel, item)
    byResource.set(resource, levels)
  }

  const scopes: ScopeControl[] = []
  const scopeCodes = new Set<string>()
  for (const [resource, levels] of byResource) {
    const own = levels.get('own')
    const all = levels.get('all')
    if (own === undefined || all === undefined) continue
    const team = levels.get('team')
    const ranked = team === undefined ? [own, all] : [own, team, all]
    // 只有成对的「自己的/全部」逐级包含；带「团队」档的看板范围三档互斥，各档只取自身。
    const options: ScopeOption[] = [
      { value: 'none', label: SCOPE_LEVEL_LABELS.none, codes: [] },
      ...ranked.map((item, index) => {
        const value = (VIEW_SCOPE_PATTERN.exec(item.code)?.[2] ?? 'own') as ScopeLevel
        return {
          value,
          label: SCOPE_LEVEL_LABELS[value],
          codes: team === undefined ? ranked.slice(0, index + 1).map(entry => entry.code) : [item.code],
        }
      }),
    ]
    const control: ScopeControl = {
      key: resource,
      label: resource === group.key ? '数据范围' : `${commonSuffix(ranked.map(item => item.name))}范围`,
      options,
      codes: ranked.map(item => item.code),
    }
    if (resource === group.key) scopes.unshift(control)
    else scopes.push(control)
    for (const code of control.codes) scopeCodes.add(code)
  }

  return {
    key: group.key,
    name: group.name,
    scopes,
    switches: group.permissions.filter(item => !scopeCodes.has(item.code)),
  }
})

/** 回显：取已开启的最高一档；管理层只读只有「全部」也回显为全部。 */
export const readScope = (control: ScopeControl, codes: ReadonlySet<string>): ScopeLevel => {
  for (let index = control.options.length - 1; index > 0; index -= 1) {
    const option = control.options[index]
    const marker = option?.codes[option.codes.length - 1]
    if (option !== undefined && marker !== undefined && codes.has(marker)) return option.value
  }
  return 'none'
}

const dependentsOf = (modules: readonly PermissionModule[]): Map<string, string[]> => {
  const dependents = new Map<string, string[]>()
  for (const item of modules.flatMap(module => module.switches)) {
    for (const required of item.requires) {
      dependents.set(required, [...(dependents.get(required) ?? []), item.code])
    }
  }
  return dependents
}

/** 移除若干码，并级联关闭所有依赖它们的条目。 */
const removeWithDependents = (codes: Set<string>, removed: readonly string[], modules: readonly PermissionModule[]): void => {
  const dependents = dependentsOf(modules)
  const queue = [...removed]
  for (let code = queue.pop(); code !== undefined; code = queue.pop()) {
    if (!codes.delete(code)) continue
    queue.push(...(dependents.get(code) ?? []))
  }
}

/** 写回：只重写这一个控件管理的码，其它模块原样保留。 */
export const writeScope = (
  codes: ReadonlySet<string>,
  control: ScopeControl,
  level: ScopeLevel,
  modules: readonly PermissionModule[],
): Set<string> => {
  const next = new Set(codes)
  const target = control.options.find(option => option.value === level)?.codes ?? []
  removeWithDependents(next, control.codes.filter(code => !target.includes(code)), modules)
  for (const code of target) next.add(code)
  return next
}

/** 依赖未满足的前置条目名称；为空表示可开启。 */
export const missingRequirements = (
  item: PermissionCatalogItem,
  codes: ReadonlySet<string>,
  modules: readonly PermissionModule[],
): string[] => item.requires
  .filter(code => !codes.has(code))
  .map(code => modules.flatMap(module => module.switches).find(entry => entry.code === code)?.name ?? '前置权限')

export const toggleSwitch = (
  codes: ReadonlySet<string>,
  item: PermissionCatalogItem,
  enabled: boolean,
  modules: readonly PermissionModule[],
): Set<string> => {
  const next = new Set(codes)
  if (!enabled) {
    removeWithDependents(next, [item.code], modules)
  } else if (item.requires.every(code => next.has(code))) {
    next.add(item.code)
  }
  return next
}

/** 已修改项数：草稿与已保存集合的对称差。 */
export const countChanges = (saved: ReadonlySet<string>, draft: ReadonlySet<string>): number => {
  let count = 0
  for (const code of saved) if (!draft.has(code)) count += 1
  for (const code of draft) if (!saved.has(code)) count += 1
  return count
}

/** 模块摘要：「全部 · 7/8」；无数据范围的模块只显示开关计数。 */
export const moduleSummary = (module: PermissionModule, codes: ReadonlySet<string>): string => {
  const enabled = module.switches.filter(item => codes.has(item.code)).length
  const count = `${enabled}/${module.switches.length}`
  const primary = module.scopes[0]
  return primary === undefined ? count : `${SCOPE_LEVEL_LABELS[readScope(primary, codes)]} · ${count}`
}

/** 搜索只匹配业务名称与说明，不匹配权限码。 */
export const matchesPermissionQuery = (item: PermissionCatalogItem, query: string): boolean => {
  const needle = query.trim().toLowerCase()
  return needle === ''
    || item.name.toLowerCase().includes(needle)
    || (item.description ?? '').toLowerCase().includes(needle)
}

export interface PermissionPreview {
  businessMenus: BusinessNavGroup[]
  settingsMenus: SettingsNavigationItem[]
  scopes: { module: string, label: string, value: string }[]
  modules: { key: string, name: string, can: string[], cannot: string[] }[]
}

/**
 * 预览按非所有者计算，菜单与侧栏、设置导航共用同一份注册表，
 * 因此保存后用该角色登录看到的菜单与预览一致。
 */
export const buildPermissionPreview = (
  modules: readonly PermissionModule[],
  codes: ReadonlySet<string>,
): PermissionPreview => {
  const hasAny = (required: readonly string[]): boolean => required.some(code => codes.has(code))
  return {
    businessMenus: visibleBusinessNavGroups(hasAny),
    settingsMenus: SETTINGS_NAVIGATION.filter(item => item.scope === 'personal' || hasAny(item.requiredAnyPermissions)),
    scopes: modules.flatMap(module => module.scopes.map(control => ({
      module: module.name,
      label: control.label,
      value: SCOPE_LEVEL_LABELS[readScope(control, codes)],
    }))),
    modules: modules.map(module => ({
      key: module.key,
      name: module.name,
      can: module.switches.filter(item => codes.has(item.code)).map(item => item.name),
      cannot: module.switches.filter(item => !codes.has(item.code)).map(item => item.name),
    })),
  }
}
