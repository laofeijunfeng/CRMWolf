import type { CustomerUpdate } from '@/api/customer'

export interface CustomerEditableSnapshot {
  account_name: string | null
  city: string | null
  address: string | null
  company_scale: string | null
  source_public_id: string | null
  product_public_id: string | null
  default_procurement_method_id: number | null
  industry: string | null
  license_type: 'TRIAL' | 'OFFICIAL' | null
  license_expiry_date: string | null
  license_is_permanent: boolean
  license_authorized_users: number | null
  /** 手填授权的产品；为空表示还没有选产品 */
  license_product_public_id: string | null
}

type CustomerDiffField =
  | 'account_name'
  | 'city'
  | 'address'
  | 'company_scale'
  | 'source_public_id'
  | 'product_public_id'
  | 'default_procurement_method_id'
  | 'industry'
  | 'license'
  | 'license_authorized_users'
  | 'license_product_public_id'

const customerDiffFields: readonly CustomerDiffField[] = [
  'account_name',
  'city',
  'address',
  'company_scale',
  'source_public_id',
  'product_public_id',
  'default_procurement_method_id',
  'industry',
  'license',
  'license_authorized_users',
  'license_product_public_id',
]

function normalizeText(value: string | null): string | null {
  const normalized = value?.trim() ?? ''
  return normalized === '' ? null : normalized
}

function normalizeDate(value: string | null): string | null {
  return normalizeText(value)
}

function normalizeProcurementId(value: number | null): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

// 永久授权只对正式类型成立且没有到期日；其余情况无到期日即无授权类型。
function normalizeLicense(snapshot: CustomerEditableSnapshot): {
  license_type: 'TRIAL' | 'OFFICIAL' | null
  license_expiry_date: string | null
  license_is_permanent: boolean
} {
  if (snapshot.license_is_permanent && snapshot.license_type === 'OFFICIAL') {
    return { license_type: 'OFFICIAL', license_expiry_date: null, license_is_permanent: true }
  }
  const normalizedExpiry = normalizeDate(snapshot.license_expiry_date)
  return {
    license_type: normalizedExpiry === null ? null : snapshot.license_type,
    license_expiry_date: normalizedExpiry,
    license_is_permanent: false,
  }
}

export function buildCustomerUpdatePayload(
  current: CustomerEditableSnapshot,
  baseline: CustomerEditableSnapshot,
  expectedVersion: number,
): (CustomerUpdate & { expected_version: number }) | null {
  const payload: CustomerUpdate & { expected_version: number } = {
    expected_version: expectedVersion,
  }
  let hasChanges = false

  for (const key of customerDiffFields) {
    switch (key) {
      case 'account_name': {
        const currentValue = normalizeText(current.account_name)
        const baselineValue = normalizeText(baseline.account_name)
        if (currentValue !== baselineValue) {
          payload.account_name = currentValue
          hasChanges = true
        }
        break
      }
      case 'city': {
        const currentValue = normalizeText(current.city)
        const baselineValue = normalizeText(baseline.city)
        if (currentValue !== baselineValue) {
          payload.city = currentValue
          hasChanges = true
        }
        break
      }
      case 'address': {
        const currentValue = normalizeText(current.address)
        const baselineValue = normalizeText(baseline.address)
        if (currentValue !== baselineValue) {
          payload.address = currentValue
          hasChanges = true
        }
        break
      }
      case 'company_scale': {
        const currentValue = normalizeText(current.company_scale)
        const baselineValue = normalizeText(baseline.company_scale)
        if (currentValue !== baselineValue) {
          payload.company_scale = currentValue
          hasChanges = true
        }
        break
      }
      case 'source_public_id': {
        const currentValue = normalizeText(current.source_public_id)
        const baselineValue = normalizeText(baseline.source_public_id)
        if (currentValue !== baselineValue) {
          payload.source_public_id = currentValue
          hasChanges = true
        }
        break
      }
      case 'product_public_id': {
        const currentValue = normalizeText(current.product_public_id)
        const baselineValue = normalizeText(baseline.product_public_id)
        if (currentValue !== baselineValue) {
          payload.product_public_id = currentValue
          hasChanges = true
        }
        break
      }
      case 'default_procurement_method_id': {
        const currentValue = normalizeProcurementId(current.default_procurement_method_id)
        const baselineValue = normalizeProcurementId(baseline.default_procurement_method_id)
        if (currentValue !== baselineValue) {
          payload.default_procurement_method_id = currentValue
          hasChanges = true
        }
        break
      }
      case 'industry': {
        const currentValue = normalizeText(current.industry)
        const baselineValue = normalizeText(baseline.industry)
        if (currentValue !== baselineValue) {
          payload.industry = currentValue
          hasChanges = true
        }
        break
      }
      case 'license': {
        const currentLicense = normalizeLicense(current)
        const baselineLicense = normalizeLicense(baseline)
        if (
          currentLicense.license_type !== baselineLicense.license_type
          || currentLicense.license_expiry_date !== baselineLicense.license_expiry_date
          || currentLicense.license_is_permanent !== baselineLicense.license_is_permanent
        ) {
          payload.license_type = currentLicense.license_type
          payload.license_expiry_date = currentLicense.license_expiry_date
          payload.license_is_permanent = currentLicense.license_is_permanent
          hasChanges = true
        }
        break
      }
      case 'license_authorized_users': {
        if (current.license_authorized_users !== baseline.license_authorized_users) {
          payload.license_authorized_users = current.license_authorized_users
          hasChanges = true
        }
        break
      }
      case 'license_product_public_id': {
        const currentValue = normalizeText(current.license_product_public_id)
        const baselineValue = normalizeText(baseline.license_product_public_id ?? null)
        if (currentValue !== baselineValue) {
          payload.license_product_public_id = currentValue
          hasChanges = true
        }
        break
      }
    }
  }

  return hasChanges ? payload : null
}
