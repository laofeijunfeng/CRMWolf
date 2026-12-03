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
  {
    path: '/customer-tracking',
    requiredAnyPermissions: ['customer:view:all', 'customer:view:own', 'follow_up_task:view:all'],
  },
  { path: '/opportunities', requiredAnyPermissions: ['opportunity:view:all', 'opportunity:view:own'] },
  { path: '/contracts', requiredAnyPermissions: ['contract:view:all', 'contract:view:own'] },
  { path: '/payments/plans', requiredAnyPermissions: ['payment:view:all', 'payment:view:own'] },
  { path: '/payments/records', requiredAnyPermissions: ['payment:view:all', 'payment:view:own'] },
  { path: '/invoices', requiredAnyPermissions: ['invoice:view:all', 'invoice:view:own'] },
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
