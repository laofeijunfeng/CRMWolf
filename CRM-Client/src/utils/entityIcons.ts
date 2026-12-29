import type { Component } from 'vue'
import {
  BarChart3,
  Building2,
  ClipboardCheck,
  FileText,
  Flag,
  GitBranch,
  ListChecks,
  ListFilter,
  Receipt,
  Sparkles,
  Stamp,
  TrendingUp,
  User,
  Wallet,
} from 'lucide-vue-next'
import {
  APPROVALS_PATH,
  BUSINESS_JOURNEYS_PATH,
  CAMPAIGNS_PATH,
  DATA_DASHBOARD_PATH,
  type BusinessNavPath,
} from '@/businessNavigation'

/**
 * 业务模块与实体图标唯一真源（桌面侧栏、移动端底栏、全站搜索三端对齐）。
 * 与 AppSidebar 权威定义完全一致，禁止各模块重新发明同义图标。
 */
export const BUSINESS_NAV_ICONS: Readonly<Record<BusinessNavPath, Component>> = {
  '/assistant': Sparkles,
  '/leads': Flag,
  '/customers': Building2,
  '/customer-tracking': ListChecks,
  [BUSINESS_JOURNEYS_PATH]: GitBranch,
  [APPROVALS_PATH]: ClipboardCheck,
  [CAMPAIGNS_PATH]: ListFilter,
  '/opportunities': TrendingUp,
  '/contracts': FileText,
  '/payments/plans': Wallet,
  '/payments/records': Receipt,
  '/invoices': Stamp,
  [DATA_DASHBOARD_PATH]: BarChart3,
}

export type GlobalSearchIconEntityType =
  | 'customer'
  | 'contact'
  | 'opportunity'
  | 'contract'
  | 'invoice'
  | 'lead'
  | 'approval'
  | 'tracking'
  | 'journey'
  | 'assistant'
  | 'dashboard'
  | 'payment_plan'
  | 'payment_record'

export const ENTITY_TYPE_ICONS: Readonly<Record<GlobalSearchIconEntityType, Component>> = {
  customer: Building2,
  contact: User,
  opportunity: TrendingUp,
  contract: FileText,
  invoice: Stamp,
  lead: Flag,
  approval: ClipboardCheck,
  tracking: ListChecks,
  journey: GitBranch,
  assistant: Sparkles,
  dashboard: BarChart3,
  payment_plan: Wallet,
  payment_record: Receipt,
}

export function getEntityIcon(type: string): Component {
  return ENTITY_TYPE_ICONS[type as GlobalSearchIconEntityType] ?? Building2
}
