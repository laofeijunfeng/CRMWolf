/**
 * 业务页面唯一访问注册表。
 * 侧边栏、移动端入口与路由守卫共用这里的权限契约，避免入口隐藏而直链可达。
 */
export interface BusinessRouteAccess {
  path: string
  requiredAnyPermissions: readonly string[]
}

export const BUSINESS_ROUTE_ACCESS: readonly BusinessRouteAccess[] = [
  { path: '/leads', requiredAnyPermissions: ['lead:view:all', 'lead:view:own'] },
  { path: '/customers', requiredAnyPermissions: ['customer:view:all', 'customer:view:own'] },
  { path: '/opportunities', requiredAnyPermissions: ['opportunity:view:all', 'opportunity:view:own'] },
  { path: '/contracts', requiredAnyPermissions: ['contract:view:all', 'contract:view:own'] },
  { path: '/payments/plans', requiredAnyPermissions: ['payment:view:all', 'payment:view:own'] },
  { path: '/payments/records', requiredAnyPermissions: ['payment:view:all', 'payment:view:own'] },
  { path: '/invoices', requiredAnyPermissions: ['invoice:view:all', 'invoice:view:own'] },
  {
    path: '/campaigns',
    requiredAnyPermissions: [
      'lead:view:all',
      'lead:view:own',
      'customer:view:all',
      'customer:view:own',
      'opportunity:view:all',
      'opportunity:view:own',
    ],
  },
]

export const getBusinessRouteAccess = (path: string): BusinessRouteAccess | undefined => {
  return BUSINESS_ROUTE_ACCESS.find(entry => path === entry.path || path.startsWith(`${entry.path}/`))
}

export const canAccessBusinessPath = (
  path: string,
  hasAnyPermission: (codes: string[]) => boolean,
): boolean => {
  const access = getBusinessRouteAccess(path)
  return access === undefined || hasAnyPermission([...access.requiredAnyPermissions])
}

export const BUSINESS_JOURNEYS_PATH = '/business-journeys'
export const APPROVALS_PATH = '/approvals'
export const DATA_DASHBOARD_PATH = '/dashboards'
export const CAMPAIGNS_PATH = '/campaigns'

/**
 * 审批中心入口权限。
 * 审批中心同时承载“待我审批”和“我提交的”，所以普通销售只有提交/查看业务权限时也应看到入口。
 */
export const APPROVAL_ENTRY_PERMISSIONS: readonly string[] = [
  'contract:view:own',
  'contract:view:all',
  'contract:create',
  'contract:submit',
  'contract:cancel',
  'invoice:view:own',
  'invoice:view:all',
  'invoice:create',
  'invoice:submit',
  'invoice:withdraw',
  'invoice:mark_issued',
  'invoice_reissue:create',
  'payment:view:own',
  'payment:view:all',
  'payment:confirm',
  'payment:submit',
  'payment:withdraw',
  'license:issue',
]

/** 仅控制菜单入口、不进入路由守卫的权限要求。 */
const NAV_ONLY_ACCESS: Readonly<Record<string, readonly string[]>> = {
  [BUSINESS_JOURNEYS_PATH]: ['customer:view:all', 'customer:view:own', 'opportunity:view:all', 'opportunity:view:own'],
  [APPROVALS_PATH]: APPROVAL_ENTRY_PERMISSIONS,
}
export type BusinessNavPath =
  | '/assistant'
  | '/leads'
  | '/customers'
  | '/customer-tracking'
  | typeof BUSINESS_JOURNEYS_PATH
  | typeof APPROVALS_PATH
  | typeof CAMPAIGNS_PATH
  | '/opportunities'
  | '/contracts'
  | '/payments/plans'
  | '/payments/records'
  | '/invoices'
  | typeof DATA_DASHBOARD_PATH

export interface BusinessNavItem {
  label: string
  path: BusinessNavPath
}

export interface BusinessNavGroup {
  label: string
  items: readonly BusinessNavItem[]
}

/** 业务侧栏菜单唯一清单：侧栏渲染与角色权限预览共用。 */
export const BUSINESS_NAV_GROUPS: readonly BusinessNavGroup[] = [
  {
    label: '销售工作',
    items: [
      { label: '销售助手', path: '/assistant' },
      { label: '线索管理', path: '/leads' },
      { label: '客户管理', path: '/customers' },
      { label: '待办中心', path: '/customer-tracking' },
      { label: '业务旅程', path: BUSINESS_JOURNEYS_PATH },
      { label: '审批中心', path: APPROVALS_PATH },
      { label: '专题清单', path: CAMPAIGNS_PATH },
    ],
  },
  {
    label: '交易管理',
    items: [
      { label: '商机管理', path: '/opportunities' },
      { label: '合同管理', path: '/contracts' },
      { label: '回款计划', path: '/payments/plans' },
    ],
  },
  {
    label: '财务管理',
    items: [
      { label: '回款管理', path: '/payments/records' },
      { label: '发票管理', path: '/invoices' },
    ],
  },
  {
    label: '数据看板',
    items: [{ label: '数据看板', path: DATA_DASHBOARD_PATH }],
  },
]

export const canShowBusinessNavItem = (
  path: string,
  hasAnyPermission: (codes: string[]) => boolean,
): boolean => {
  const navOnly = NAV_ONLY_ACCESS[path]
  if (navOnly !== undefined && !hasAnyPermission([...navOnly])) return false
  return canAccessBusinessPath(path, hasAnyPermission)
}

/** 按权限过滤后的业务菜单；空分组被移除。 */
export const visibleBusinessNavGroups = (
  hasAnyPermission: (codes: string[]) => boolean,
  isPathForcedVisible: (path: BusinessNavPath) => boolean = () => false,
): BusinessNavGroup[] => BUSINESS_NAV_GROUPS
  .map(group => ({
    label: group.label,
    items: group.items.filter(item => isPathForcedVisible(item.path) || canShowBusinessNavItem(item.path, hasAnyPermission)),
  }))
  .filter(group => group.items.length > 0)
