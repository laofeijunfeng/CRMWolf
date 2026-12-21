export const LICENSE_STATUS_NONE = 'none'
export const LICENSE_STATUS_EXPIRED = 'expired'
export const LICENSE_STATUS_TRIAL = 'trial'
export const LICENSE_STATUS_OFFICIAL = 'official'

export type LicenseStatusValue =
  | typeof LICENSE_STATUS_NONE
  | typeof LICENSE_STATUS_EXPIRED
  | typeof LICENSE_STATUS_TRIAL
  | typeof LICENSE_STATUS_OFFICIAL

export const LICENSE_STATUS_LABELS: Record<LicenseStatusValue, string> = {
  none: '未授权',
  expired: '已过期',
  trial: '试用',
  official: '正式'
}

/** 展示态：永久正式授权在列表/详情徽标上单独呈现，但不是筛选/后端状态值。 */
export const LICENSE_DISPLAY_STATUS_PERMANENT = 'permanent'
export type LicenseDisplayStatusValue = LicenseStatusValue | typeof LICENSE_DISPLAY_STATUS_PERMANENT

export const LICENSE_PERMANENT_TEXT = '永久'

/** 客户/合同授权汇总字段（与 API 字段同名，可直接传入响应行）。 */
export interface LicenseSnapshot {
  license_expiry_date?: string | Date | null | undefined
  license_type?: string | null | undefined
  license_is_permanent?: boolean | null | undefined
}

/** 永久仅对正式授权成立（permanent ⇒ OFFICIAL 且无到期日）。 */
export function isPermanentLicense(license: LicenseSnapshot): boolean {
  return license.license_is_permanent === true && license.license_type === 'OFFICIAL'
}

function toDateOnly(value: string | Date): Date | null {
  if (value instanceof Date) {
    if (Number.isNaN(value.getTime())) return null
    return new Date(value.getFullYear(), value.getMonth(), value.getDate())
  }
  const text = value.trim()
  if (text === '') return null
  const date = new Date(`${text.slice(0, 10)}T00:00:00`)
  if (Number.isNaN(date.getTime())) return null
  return date
}

export function classifyLicenseStatus(
  license: LicenseSnapshot,
  today: Date = new Date()
): LicenseStatusValue {
  if (isPermanentLicense(license)) return LICENSE_STATUS_OFFICIAL
  const expiryDate = license.license_expiry_date
  if (expiryDate === null || expiryDate === undefined || expiryDate === '') {
    return LICENSE_STATUS_NONE
  }
  const expiry = toDateOnly(expiryDate)
  if (expiry === null) return LICENSE_STATUS_NONE
  const todayDate = new Date(today.getFullYear(), today.getMonth(), today.getDate())
  if (expiry < todayDate) return LICENSE_STATUS_EXPIRED
  if (license.license_type === 'TRIAL') return LICENSE_STATUS_TRIAL
  return LICENSE_STATUS_OFFICIAL
}

export function licenseDisplayStatus(
  license: LicenseSnapshot,
  today?: Date
): LicenseDisplayStatusValue {
  return isPermanentLicense(license) ? LICENSE_DISPLAY_STATUS_PERMANENT : classifyLicenseStatus(license, today)
}

export function licenseStatusLabel(
  license: LicenseSnapshot,
  today?: Date
): string {
  return LICENSE_STATUS_LABELS[classifyLicenseStatus(license, today)]
}

/** 授权到期展示文本：永久 → 「永久」，否则日期（YYYY-MM-DD）；无授权为空。 */
export function formatLicenseExpiry(license: LicenseSnapshot): string {
  if (isPermanentLicense(license)) return LICENSE_PERMANENT_TEXT
  const expiryDate = license.license_expiry_date
  if (expiryDate === null || expiryDate === undefined || expiryDate === '') return ''
  const expiry = toDateOnly(expiryDate)
  return expiry === null ? '' : formatDateOnly(expiry)
}

function formatDateOnly(value: Date): string {
  const year = value.getFullYear()
  const month = String(value.getMonth() + 1).padStart(2, '0')
  const day = String(value.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

// ==================== 按产品的当前授权（CRM-298）====================
// 列表和详情都直接读后端排好序的 licenses；这里只负责单条授权的文案、配色和有效期条。

export interface CustomerRenewalOpportunity {
  id: string
  name: string
  stage_name: string | null
}

/** 后端授权行：is_permanent / expiry_date；客户汇总列用 license_is_permanent / license_expiry_date，两种都认。 */
export interface CustomerLicenseItem extends LicenseSnapshot {
  is_permanent?: boolean
  expiry_date?: string | null
  product_public_id?: string | null
  product_name?: string | null
  authorized_users?: number | null
  issued_on?: string | null
  source?: string | null
  application_count?: number
}

export interface CustomerDetailLicenseItem extends CustomerLicenseItem {
  deployment_name?: string | null
  product_is_active?: boolean
  renewal_opportunity?: CustomerRenewalOpportunity | null
}

/** 颜色只表达「需关注」：已过期或 7 天内到期用红，30 天内到期用琥珀，其余中性。 */
export type LicenseAttention = 'danger' | 'warning' | 'neutral'

type LicenseLike = LicenseSnapshot & { is_permanent?: boolean; expiry_date?: string | null }

export const LICENSE_UNSPECIFIED_PRODUCT = '未指定产品'

export function licenseProductName(license: CustomerLicenseItem): string {
  const name = license.product_name?.trim() ?? ''
  return name !== '' ? name : LICENSE_UNSPECIFIED_PRODUCT
}

export function licenseProductCount(licenses: readonly CustomerLicenseItem[] | undefined): number {
  return (licenses ?? []).filter((license) => (license.product_public_id ?? '') !== '' || (license.product_name ?? '') !== '').length
}

function isPermanentLike(license: LicenseLike): boolean {
  return license.is_permanent === true || isPermanentLicense(license)
}

function expiryLike(license: LicenseLike): string | Date | null | undefined {
  return license.expiry_date ?? license.license_expiry_date
}

/** 剩余天数：没有授权、永久或日期无法解析时为空；已过期为负数。 */
export function licenseDaysLeft(license: LicenseLike, today: Date = new Date()): number | null {
  if (isPermanentLike(license)) return null
  const expiry = toDateOnly((expiryLike(license) ?? '') as string | Date)
  if (expiry === null) return null
  const todayDate = new Date(today.getFullYear(), today.getMonth(), today.getDate())
  return Math.round((expiry.getTime() - todayDate.getTime()) / 86_400_000)
}

export function licenseAttention(license: LicenseLike, today: Date = new Date()): LicenseAttention {
  const days = licenseDaysLeft(license, today)
  if (days === null) return 'neutral'
  if (days < 0 || days <= 7) return 'danger'
  if (days <= 30) return 'warning'
  return 'neutral'
}

/** 卡片正面的徽标状态：已过期单独一档，永久走展示态，其余沿用授权类型。 */
export function licenseCardStatus(license: LicenseLike, today: Date = new Date()): LicenseDisplayStatusValue {
  if (isPermanentLike(license)) return LICENSE_DISPLAY_STATUS_PERMANENT
  const days = licenseDaysLeft(license, today)
  if (days === null) return LICENSE_STATUS_NONE
  if (days < 0) return LICENSE_STATUS_EXPIRED
  return license.license_type === 'TRIAL' ? LICENSE_STATUS_TRIAL : LICENSE_STATUS_OFFICIAL
}

export type LicenseCountdownStyle = 'compact' | 'card'

/**
 * 倒计时：compact（列表、悬停卡）30 天内写「剩 N 天」、更远写到期日；
 * card（授权卡）一律写「N 天后到期」。
 */
export function licenseCountdownText(license: LicenseLike, style: LicenseCountdownStyle, today: Date = new Date()): string {
  if (isPermanentLike(license)) return style === 'compact' ? LICENSE_PERMANENT_TEXT : '永久有效'
  const days = licenseDaysLeft(license, today)
  if (days === null) return style === 'compact' ? LICENSE_STATUS_LABELS.none : '还没有授权'
  if (days < 0) return `已过期 ${-days} 天`
  if (days === 0) return '今天到期'
  if (style === 'card') return `${days} 天后到期`
  if (days <= 30) return `剩 ${days} 天`
  const expiry = toDateOnly((expiryLike(license) ?? '') as string | Date)
  return expiry === null ? '' : formatDateOnly(expiry)
}

/** 到期日注：卡片倒计时右侧的「YYYY-MM-DD 到期」。 */
export function licenseExpiryNote(license: LicenseLike): string {
  if (isPermanentLike(license)) return '不会到期'
  const expiry = toDateOnly((expiryLike(license) ?? '') as string | Date)
  return expiry === null ? '' : `${formatDateOnly(expiry)} 到期`
}

const DAYS_PER_YEAR = 365

/** 有效期文案：恰好整年写「订阅 N 年」，否则「有效期 N 天」；没有签发日、永久或未授权为空。 */
export function licenseValidityText(license: CustomerLicenseItem): string {
  const issuedOn = toDateOnly(license.issued_on ?? '')
  const expiry = toDateOnly((expiryLike(license) ?? '') as string | Date)
  if (issuedOn === null || expiry === null) return ''
  const days = Math.round((expiry.getTime() - issuedOn.getTime()) / 86_400_000)
  if (days <= 0) return ''
  if (days % DAYS_PER_YEAR === 0) return `订阅 ${days / DAYS_PER_YEAR} 年`
  return `有效期 ${days} 天`
}

/** 有效期条：深色段占整条（签发到到期）的比例，0-100；没有签发日、永久或未授权为空。 */
export function licenseTermPercent(license: CustomerLicenseItem, today: Date = new Date()): number | null {
  const issuedOn = toDateOnly(license.issued_on ?? '')
  const expiry = toDateOnly((expiryLike(license) ?? '') as string | Date)
  if (issuedOn === null || expiry === null || isPermanentLike(license)) return null
  const total = Math.round((expiry.getTime() - issuedOn.getTime()) / 86_400_000)
  if (total <= 0) return null
  const left = licenseDaysLeft(license, today) ?? 0
  return Math.max(0, Math.min(100, Math.round((left / total) * 100)))
}

/** 签发行：「YYYY-MM-DD 签发 · 订阅 1 年 · 50 人」，没有签发日只写人数。 */
export function licenseMetaText(license: CustomerLicenseItem): string {
  const parts: string[] = []
  const issuedOn = toDateOnly(license.issued_on ?? '')
  if (issuedOn !== null) parts.push(`${formatDateOnly(issuedOn)} 签发`)
  const validity = licenseValidityText(license)
  if (validity !== '') parts.push(validity)
  if (license.authorized_users != null) parts.push(`${license.authorized_users} 人`)
  return parts.join(' · ')
}

/** 列表第二行（三个及以上产品）：「其余 N 个，最早 …」。 */
export function licenseRestSummary(rest: readonly CustomerLicenseItem[], today: Date = new Date()): string {
  const next = rest[0]
  if (next === undefined || next.license_type == null) return `其余 ${rest.length} 个`
  return `其余 ${rest.length} 个，最早 ${licenseCountdownText(next, 'compact', today)}`
}

export function formatProductNames(names: readonly string[] | undefined, fallback = '-'): string {
  const list = (names ?? []).map((name) => name.trim()).filter((name) => name !== '')
  return list.length > 0 ? list.join('、') : fallback
}

/** 关联客户 / 交易主体带的授权摘要字段 */
export interface RelatedCustomerLicenseSummary extends LicenseSnapshot {
  license_product_count?: number | undefined
  city?: string | null | undefined
}

const RELATED_LICENSE_META_LABELS: Record<LicenseDisplayStatusValue, string> = {
  permanent: '永久授权',
  official: '正式授权',
  trial: '试用授权',
  expired: '授权已过期',
  none: '未授权',
}

/** 关联客户 / 交易主体的授权信息：显示最紧急的一条，并写明共几个产品、到期日和城市。 */
export function relatedCustomerLicenseMeta(customer: RelatedCustomerLicenseSummary): string {
  const status = licenseDisplayStatus(customer)
  const parts: string[] = [RELATED_LICENSE_META_LABELS[status]]
  if ((customer.license_product_count ?? 0) > 0) parts.push(`共 ${customer.license_product_count} 个产品`)
  const rawExpiry = customer.license_expiry_date
  const expiry = typeof rawExpiry === 'string' ? rawExpiry.trim() : rawExpiry == null ? '' : String(rawExpiry)
  if (status !== 'permanent' && status !== 'none' && expiry !== '') {
    parts.push(`到期 ${expiry}`)
  }
  const city = customer.city?.trim() ?? ''
  if (city !== '') {
    parts.push(city)
  }
  return parts.join(' · ')
}
