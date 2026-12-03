import type { CustomerMemberAccessLevel } from '@/api/customer'

export type CustomerRight = 'profile' | 'contact' | 'billing' | 'member' | 'followUp'

interface CustomerRightRule {
  own: string
  all: string
  memberLevels: readonly CustomerMemberAccessLevel[]
}

// 与后端 app/core/deps.py CUSTOMER_RIGHT_PERMISSIONS 及跟进策略保持一致。
const CUSTOMER_RIGHT_RULES: Record<CustomerRight, CustomerRightRule> = {
  profile: { own: 'customer:profile_edit:own', all: 'customer:profile_edit:all', memberLevels: ['EDIT'] },
  contact: { own: 'customer:contact_manage:own', all: 'customer:contact_manage:all', memberLevels: ['EDIT'] },
  billing: { own: 'customer:billing_edit:own', all: 'customer:billing_edit:all', memberLevels: ['EDIT'] },
  member: { own: 'customer:member_manage:own', all: 'customer:member_manage:all', memberLevels: [] },
  followUp: { own: 'customer:follow_up:own', all: 'customer:follow_up:all', memberLevels: ['FOLLOW_UP', 'EDIT'] }
}

export interface CustomerRightContext {
  hasPermission: (code: string) => boolean
  isOwner: boolean
  memberLevel?: CustomerMemberAccessLevel | undefined
}

export const hasCustomerRight = (right: CustomerRight, context: CustomerRightContext): boolean => {
  const rule = CUSTOMER_RIGHT_RULES[right]
  if (context.hasPermission(rule.all)) return true
  if (context.memberLevel !== undefined && rule.memberLevels.includes(context.memberLevel)) return true
  return context.isOwner && context.hasPermission(rule.own)
}
