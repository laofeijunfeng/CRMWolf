import { describe, expect, it } from 'vitest'
import { splitApprovalEntityName } from '../approvalEntityName'

describe('splitApprovalEntityName', () => {
  it('splits a License label into version and customer on the first separator only', () => {
    expect(splitApprovalEntityName('LICENSE', '正式版 · 杭州 · 小招网络')).toEqual({
      head: '正式版',
      tail: '杭州 · 小招网络',
    })
  })

  it('keeps a License label without customer as version only', () => {
    expect(splitApprovalEntityName('LICENSE', '试用版')).toEqual({ head: '试用版', tail: null })
  })

  it('never splits other business types even if the name contains the separator', () => {
    expect(splitApprovalEntityName('CONTRACT', '甲方 · 年度合同')).toEqual({ head: '甲方 · 年度合同', tail: null })
  })

  it('returns null for an empty entity name', () => {
    expect(splitApprovalEntityName('LICENSE', null)).toBeNull()
    expect(splitApprovalEntityName('LICENSE', '')).toBeNull()
  })
})
