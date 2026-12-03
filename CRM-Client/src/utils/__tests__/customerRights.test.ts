import { describe, expect, it } from 'vitest'
import type { CustomerMemberAccessLevel } from '@/api/customer'
import { hasCustomerRight, type CustomerRight } from '../customerRights'

const RIGHTS: CustomerRight[] = ['profile', 'contact', 'billing', 'member', 'followUp']

const granted = (
  codes: string[],
  isOwner: boolean,
  memberLevel?: CustomerMemberAccessLevel
): CustomerRight[] => {
  const hasPermission = (code: string): boolean => codes.includes(code)
  return RIGHTS.filter((right) => hasCustomerRight(right, { hasPermission, isOwner, memberLevel }))
}

describe('hasCustomerRight', () => {
  it('view all + follow up all only follows up on customers the user does not own', () => {
    expect(granted(['customer:view:all', 'customer:follow_up:all'], false)).toEqual(['followUp'])
  })

  it('own codes apply only to owned customers', () => {
    const codes = ['customer:profile_edit:own', 'customer:member_manage:own', 'customer:follow_up:own']
    expect(granted(codes, true)).toEqual(['profile', 'member', 'followUp'])
    expect(granted(codes, false)).toEqual([])
  })

  it('member EDIT grants every right except member management; FOLLOW_UP grants follow-up only', () => {
    expect(granted([], false, 'EDIT')).toEqual(['profile', 'contact', 'billing', 'followUp'])
    expect(granted([], false, 'FOLLOW_UP')).toEqual(['followUp'])
    expect(granted([], false, 'VIEW')).toEqual([])
  })
})
