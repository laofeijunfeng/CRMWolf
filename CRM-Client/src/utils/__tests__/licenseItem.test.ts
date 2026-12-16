import { describe, expect, it } from 'vitest'
import {
  formatProductNames,
  licenseAttention,
  licenseCardStatus,
  licenseCountdownText,
  licenseExpiryNote,
  licenseMetaText,
  licenseProductName,
  licenseProductCount,
  licenseRestSummary,
  licenseTermPercent,
  licenseValidityText,
  type CustomerLicenseItem
} from '../licenseStatus'

const today = new Date('2026-12-16T12:00:00')

const item = (overrides: Partial<CustomerLicenseItem> = {}): CustomerLicenseItem => ({
  license_type: 'OFFICIAL',
  is_permanent: false,
  expiry_date: '2027-06-30',
  product_public_id: 'prd',
  product_name: '数据平台',
  authorized_users: 50,
  issued_on: '2026-06-30',
  application_count: 0,
  ...overrides
})

describe('licenseCountdownText', () => {
  it('writes compact countdowns inside 30 days and the expiry date beyond', () => {
    expect(licenseCountdownText(item({ license_type: 'TRIAL', expiry_date: '2026-12-28' }), 'compact', today)).toBe('剩 12 天')
    expect(licenseCountdownText(item({ expiry_date: '2027-06-30' }), 'compact', today)).toBe('2027-06-30')
    expect(licenseCountdownText(item({ expiry_date: '2026-12-11' }), 'compact', today)).toBe('已过期 5 天')
    expect(licenseCountdownText(item({ expiry_date: '2026-12-16' }), 'compact', today)).toBe('今天到期')
  })

  it('writes card countdowns as days until expiry and keeps permanent wording per surface', () => {
    expect(licenseCountdownText(item({ license_type: 'TRIAL', expiry_date: '2026-12-28' }), 'card', today)).toBe('12 天后到期')
    expect(licenseCountdownText(item({ is_permanent: true, expiry_date: null }), 'compact', today)).toBe('永久')
    expect(licenseCountdownText(item({ is_permanent: true, expiry_date: null }), 'card', today)).toBe('永久有效')
    expect(licenseCountdownText(item({ license_type: null, expiry_date: null }), 'compact', today)).toBe('未授权')
    expect(licenseCountdownText(item({ license_type: null, expiry_date: null }), 'card', today)).toBe('还没有授权')
    expect(licenseExpiryNote(item({ is_permanent: true, expiry_date: null }))).toBe('不会到期')
    expect(licenseExpiryNote(item({ expiry_date: '2026-12-28' }))).toBe('2026-12-28 到期')
  })
})

describe('licenseAttention and licenseCardStatus', () => {
  it('uses red for expired or within 7 days, amber through 30 days, neutral beyond', () => {
    expect(licenseAttention(item({ expiry_date: '2026-12-11' }), today)).toBe('danger')
    expect(licenseAttention(item({ expiry_date: '2026-12-23' }), today)).toBe('danger')
    expect(licenseAttention(item({ expiry_date: '2026-12-24' }), today)).toBe('warning')
    expect(licenseAttention(item({ expiry_date: '2027-01-15' }), today)).toBe('warning')
    expect(licenseAttention(item({ expiry_date: '2027-01-16' }), today)).toBe('neutral')
    expect(licenseAttention(item({ is_permanent: true, expiry_date: null }), today)).toBe('neutral')
    expect(licenseAttention(item({ license_type: null, expiry_date: null }), today)).toBe('neutral')
  })

  it('shows expired as its own badge and otherwise the license type', () => {
    expect(licenseCardStatus(item({ expiry_date: '2026-12-11' }), today)).toBe('expired')
    expect(licenseCardStatus(item({ license_type: 'TRIAL', expiry_date: '2026-12-28' }), today)).toBe('trial')
    expect(licenseCardStatus(item({ expiry_date: '2027-06-30' }), today)).toBe('official')
    expect(licenseCardStatus(item({ is_permanent: true, expiry_date: null }), today)).toBe('permanent')
    expect(licenseCardStatus(item({ license_type: null, expiry_date: null }), today)).toBe('none')
  })
})

describe('validity bar and meta text', () => {
  it('does not draw a bar without an issued date and leaves permanent to the full-bar style', () => {
    expect(licenseTermPercent(item({ issued_on: null }), today)).toBeNull()
    expect(licenseTermPercent(item({ is_permanent: true, expiry_date: null }), today)).toBeNull()
    // 2026-06-30 → 2027-06-30 共 365 天，剩 196 天
    expect(licenseTermPercent(item(), today)).toBe(54)
    expect(licenseTermPercent(item({ expiry_date: '2026-12-11', issued_on: '2025-12-11' }), today)).toBe(0)
  })

  it('writes whole years as a subscription and other spans as validity days', () => {
    expect(licenseValidityText(item())).toBe('订阅 1 年')
    expect(licenseValidityText(item({ license_type: 'TRIAL', issued_on: '2026-11-28', expiry_date: '2026-12-28' }))).toBe('有效期 30 天')
    expect(licenseValidityText(item({ issued_on: null }))).toBe('')
    expect(licenseMetaText(item({ license_type: 'TRIAL', issued_on: '2026-11-28', expiry_date: '2026-12-28', authorized_users: 10 }))).toBe('2026-11-28 签发 · 有效期 30 天 · 10 人')
    expect(licenseMetaText(item({ is_permanent: true, expiry_date: null }))).toBe('2026-06-30 签发 · 50 人')
  })
})

describe('list helpers', () => {
  it('counts products, names the unspecified one and summarizes the rest by its most urgent license', () => {
    const rest = [
      item({ product_public_id: 'a', product_name: '云盘', expiry_date: '2027-01-05', authorized_users: 60 }),
      item({ product_public_id: 'b', product_name: '协同办公', expiry_date: '2027-06-30' })
    ]
    expect(licenseRestSummary(rest, today)).toBe('其余 2 个，最早 剩 20 天')
    expect(licenseRestSummary([item({ license_type: null, expiry_date: null, product_public_id: 'c' })], today)).toBe('其余 1 个')
    expect(licenseProductCount([item(), item({ product_public_id: null, product_name: null })])).toBe(1)
    expect(licenseProductName(item({ product_public_id: null, product_name: null }))).toBe('未指定产品')
    expect(formatProductNames(['数据平台', '协同办公'])).toBe('数据平台、协同办公')
    expect(formatProductNames([], '-')).toBe('-')
  })
})
