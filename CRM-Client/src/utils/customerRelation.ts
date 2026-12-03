import type {
  CustomerRelationDirection,
  CustomerRelationResponse,
  CustomerRelationType,
  RelatedCustomerSummary,
} from '@/api/customer'
import { formatLicenseExpiry, licenseDisplayStatus, licenseStatusLabel } from '@/utils/licenseStatus'

export type CustomerRelationBadgeTone = 'blue' | 'green' | 'amber' | 'neutral'

export interface CustomerRelationDirectionOption {
  direction: CustomerRelationDirection
  relationType: CustomerRelationType
  /** Tag displayed in the relation list & preview */
  label: string
  /** Dropdown label in the add-relation dialog */
  selectLabel: string
  /** Reverse direction shown on the other customer's detail drawer */
  reverseDirection: CustomerRelationDirection
  tone: CustomerRelationBadgeTone
}

export const CUSTOMER_RELATION_DIRECTION_OPTIONS: readonly CustomerRelationDirectionOption[] = [
  {
    direction: 'PARENT_GROUP',
    relationType: 'GROUP_SUBSIDIARY',
    label: '上级集团',
    selectLabel: '对方是上级集团（当前客户是子公司）',
    reverseDirection: 'SUBSIDIARY',
    tone: 'blue',
  },
  {
    direction: 'SUBSIDIARY',
    relationType: 'GROUP_SUBSIDIARY',
    label: '子公司',
    selectLabel: '对方是子公司（当前客户是上级集团）',
    reverseDirection: 'PARENT_GROUP',
    tone: 'blue',
  },
  {
    direction: 'SIBLING',
    relationType: 'SIBLING',
    label: '兄弟公司',
    selectLabel: '兄弟公司（同属一个集团）',
    reverseDirection: 'SIBLING',
    tone: 'blue',
  },
  {
    direction: 'REFERRER',
    relationType: 'REFERRAL',
    label: '推荐方',
    selectLabel: '对方是推荐方（推荐了当前客户）',
    reverseDirection: 'REFERRED',
    tone: 'green',
  },
  {
    direction: 'REFERRED',
    relationType: 'REFERRAL',
    label: '被推荐方',
    selectLabel: '对方是被推荐方（由当前客户推荐）',
    reverseDirection: 'REFERRER',
    tone: 'green',
  },
  {
    direction: 'NEW_ENTITY',
    relationType: 'ENTITY_CHANGE',
    label: '新签约主体',
    selectLabel: '对方是新签约主体（当前客户是原签约主体）',
    reverseDirection: 'OLD_ENTITY',
    tone: 'amber',
  },
  {
    direction: 'OLD_ENTITY',
    relationType: 'ENTITY_CHANGE',
    label: '原签约主体',
    selectLabel: '对方是原签约主体（当前客户是新签约主体）',
    reverseDirection: 'NEW_ENTITY',
    tone: 'amber',
  },
  {
    direction: 'OTHER',
    relationType: 'OTHER',
    label: '其他关联',
    selectLabel: '其他关联',
    reverseDirection: 'OTHER',
    tone: 'neutral',
  },
] as const

export const CUSTOMER_RELATION_DIRECTION_META: Record<
  CustomerRelationDirection,
  CustomerRelationDirectionOption
> = Object.fromEntries(
  CUSTOMER_RELATION_DIRECTION_OPTIONS.map(opt => [opt.direction, opt]),
) as Record<CustomerRelationDirection, CustomerRelationDirectionOption>

const RELATION_BADGE_CLASSES: Record<CustomerRelationBadgeTone, string> = {
  blue: 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950/40 dark:text-blue-300 dark:border-blue-800/60',
  green: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800/60',
  amber: 'bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800/60',
  neutral: 'bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800/70 dark:text-slate-300 dark:border-slate-700',
}

export function getCustomerRelationBadgeClass(direction: CustomerRelationDirection): string {
  return RELATION_BADGE_CLASSES[CUSTOMER_RELATION_DIRECTION_META[direction].tone]
}

export interface BidirectionalRelationPreview {
  currentCustomerLine: string
  otherCustomerLine: string
  currentDirectionLabel: string
  reverseDirectionLabel: string
}

export function buildBidirectionalRelationPreview(params: {
  currentCustomerName: string
  otherCustomerName: string
  direction: CustomerRelationDirection
}): BidirectionalRelationPreview {
  const meta = CUSTOMER_RELATION_DIRECTION_META[params.direction]
  const reverseMeta = CUSTOMER_RELATION_DIRECTION_META[meta.reverseDirection]
  const currentName = params.currentCustomerName.trim() || '当前客户'
  const otherName = params.otherCustomerName.trim() || '对方客户'
  return {
    currentCustomerLine: `当前客户（${currentName}）将显示：${meta.label} · ${otherName}`,
    otherCustomerLine: `对方客户（${otherName}）将自动显示：${reverseMeta.label} · ${currentName}`,
    currentDirectionLabel: meta.label,
    reverseDirectionLabel: reverseMeta.label,
  }
}

export function formatRelatedCustomerLicenseText(customer: Pick<
  RelatedCustomerSummary,
  'license_type' | 'license_expiry_date' | 'license_is_permanent'
>): string {
  const displayStatus = licenseDisplayStatus(customer)
  const label = licenseStatusLabel(customer)
  if (displayStatus === 'none') {
    return label
  }
  const expiry = formatLicenseExpiry(customer)
  if (expiry === '' || expiry === '永久') {
    return `${label} · 永久`
  }
  if (displayStatus === 'expired') {
    return `${label}（${expiry}）`
  }
  return `${label} · 至 ${expiry}`
}

export function getEntityChangeNewEntityRelations(
  relations: readonly CustomerRelationResponse[],
): CustomerRelationResponse[] {
  return relations.filter(rel => rel.direction === 'NEW_ENTITY')
}
