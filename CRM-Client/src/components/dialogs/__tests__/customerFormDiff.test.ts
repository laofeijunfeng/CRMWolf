import { describe, expect, it } from 'vitest'
import { buildCustomerUpdatePayload } from '../customerFormDiff'
import type { CustomerEditableSnapshot } from '../customerFormDiff'

const baselineSnapshot: CustomerEditableSnapshot = {
  account_name: '客户 A',
  city: '上海',
  address: '浦东',
  company_scale: '51-200人',
  source_public_id: 'acq_source',
  product_public_id: 'prd_crm',
  default_procurement_method_id: 8,
  industry: 'internet_saas',
  license_type: 'TRIAL',
  license_expiry_date: '2026-12-31',
  license_is_permanent: false,
  license_authorized_users: null,
  license_product_public_id: 'prd_crm',
}

describe('buildCustomerUpdatePayload', () => {
  it('sends one changed ordinary field and expected version', () => {
    const current: CustomerEditableSnapshot = {
      ...baselineSnapshot,
      city: '深圳',
    }
    expect(buildCustomerUpdatePayload(current, baselineSnapshot, 12)).toEqual({
      expected_version: 12,
      city: '深圳',
    })
  })

  it('sends the complete license pair when only the type changes', () => {
    const current: CustomerEditableSnapshot = {
      ...baselineSnapshot,
      license_type: 'OFFICIAL',
    }
    expect(buildCustomerUpdatePayload(current, baselineSnapshot, 12)).toEqual({
      expected_version: 12,
      license_type: 'OFFICIAL',
      license_expiry_date: '2026-12-31',
      license_is_permanent: false,
    })
  })

  it('normalizes an empty license date to an empty pair', () => {
    const current: CustomerEditableSnapshot = {
      ...baselineSnapshot,
      license_type: 'OFFICIAL',
      license_expiry_date: '',
    }
    expect(buildCustomerUpdatePayload(current, baselineSnapshot, 12)).toEqual({
      expected_version: 12,
      license_type: null,
      license_expiry_date: null,
      license_is_permanent: false,
    })
  })

  it('sends an official permanent license with a null expiry date', () => {
    const current: CustomerEditableSnapshot = {
      ...baselineSnapshot,
      license_type: 'OFFICIAL',
      license_expiry_date: '2026-12-31',
      license_is_permanent: true,
    }
    expect(buildCustomerUpdatePayload(current, baselineSnapshot, 12)).toEqual({
      expected_version: 12,
      license_type: 'OFFICIAL',
      license_expiry_date: null,
      license_is_permanent: true,
    })
  })

  it('clears permanent when switching back to a dated license', () => {
    const baseline: CustomerEditableSnapshot = {
      ...baselineSnapshot,
      license_type: 'OFFICIAL',
      license_expiry_date: null,
      license_is_permanent: true,
    }
    const current: CustomerEditableSnapshot = {
      ...baseline,
      license_type: 'TRIAL',
      license_expiry_date: '2027-01-31',
      license_is_permanent: false,
    }
    expect(buildCustomerUpdatePayload(current, baseline, 12)).toEqual({
      expected_version: 12,
      license_type: 'TRIAL',
      license_expiry_date: '2027-01-31',
      license_is_permanent: false,
    })
  })

  it('returns null when every business value is unchanged', () => {
    expect(buildCustomerUpdatePayload(baselineSnapshot, baselineSnapshot, 12)).toBeNull()
  })

  it('normalizes a cleared address to null only when the address changed', () => {
    const current: CustomerEditableSnapshot = {
      ...baselineSnapshot,
      address: '',
    }
    expect(buildCustomerUpdatePayload(current, baselineSnapshot, 12)).toEqual({
      expected_version: 12,
      address: null,
    })
  })

  it('sends only authorized users when the count changes', () => {
    const current: CustomerEditableSnapshot = {
      ...baselineSnapshot,
      license_authorized_users: 80,
    }
    expect(buildCustomerUpdatePayload(current, baselineSnapshot, 12)).toEqual({
      expected_version: 12,
      license_authorized_users: 80,
    })
  })

  it('sends null when an existing authorized user count is cleared', () => {
    const baseline: CustomerEditableSnapshot = {
      ...baselineSnapshot,
      license_authorized_users: 50,
    }
    expect(buildCustomerUpdatePayload(baselineSnapshot, baseline, 12)).toEqual({
      expected_version: 12,
      license_authorized_users: null,
    })
  })

  it('leaves authorized users out when only the license type changes', () => {
    const baseline: CustomerEditableSnapshot = {
      ...baselineSnapshot,
      license_authorized_users: 50,
    }
    const current: CustomerEditableSnapshot = {
      ...baseline,
      license_type: 'OFFICIAL',
    }
    expect(buildCustomerUpdatePayload(current, baseline, 12)).toEqual({
      expected_version: 12,
      license_type: 'OFFICIAL',
      license_expiry_date: '2026-12-31',
      license_is_permanent: false,
    })
  })
})
