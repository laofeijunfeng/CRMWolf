import { describe, expect, it } from 'vitest'
import {
  buildBidirectionalRelationPreview,
  CUSTOMER_RELATION_DIRECTION_META,
  formatRelatedCustomerLicenseText,
  getEntityChangeNewEntityRelations,
} from '@/utils/customerRelation'
import type { CustomerRelationResponse } from '@/api/customer'

function makeRelation(
  overrides: Partial<CustomerRelationResponse>,
): CustomerRelationResponse {
  return {
    id: 1,
    relation_type: 'ENTITY_CHANGE',
    direction: 'NEW_ENTITY',
    remark: null,
    created_time: '2026-12-01T00:00:00',
    updated_time: '2026-12-01T00:00:00',
    related_customer: {
      id: 'cust-new',
      public_id: 'cust-new',
      account_name: '华科智云（上海）有限公司',
      city: '上海',
      derived_status: 'ACTIVE',
      derived_status_label: '活跃',
      license_type: 'OFFICIAL',
      license_expiry_date: '2027-06-30',
      license_is_permanent: false,
      license_status: 'official',
      license_product_count: 0,
    },
    ...overrides,
  }
}

describe('customerRelation helpers', () => {
  it('builds symmetric and asymmetric bidirectional previews accurately', () => {
    const parentPreview = buildBidirectionalRelationPreview({
      currentCustomerName: '华科集团',
      otherCustomerName: '华科上海子公司',
      direction: 'SUBSIDIARY',
    })
    expect(parentPreview.currentDirectionLabel).toBe('子公司')
    expect(parentPreview.reverseDirectionLabel).toBe('上级集团')
    expect(parentPreview.currentCustomerLine).toContain('子公司 · 华科上海子公司')
    expect(parentPreview.otherCustomerLine).toContain('上级集团 · 华科集团')

    const entityChangePreview = buildBidirectionalRelationPreview({
      currentCustomerName: '原主公司',
      otherCustomerName: '新主公司',
      direction: 'NEW_ENTITY',
    })
    expect(entityChangePreview.currentDirectionLabel).toBe('新签约主体')
    expect(entityChangePreview.reverseDirectionLabel).toBe('原签约主体')

    const siblingPreview = buildBidirectionalRelationPreview({
      currentCustomerName: 'A公司',
      otherCustomerName: 'B公司',
      direction: 'SIBLING',
    })
    expect(siblingPreview.currentDirectionLabel).toBe('兄弟公司')
    expect(siblingPreview.reverseDirectionLabel).toBe('兄弟公司')
    expect(CUSTOMER_RELATION_DIRECTION_META.OTHER.reverseDirection).toBe('OTHER')
  })

  it('formats license summary text for permanent, expiring, and missing licenses', () => {
    expect(
      formatRelatedCustomerLicenseText({
        license_type: 'OFFICIAL',
        license_expiry_date: null,
        license_is_permanent: true,
      }),
    ).toBe('正式 · 永久')

    expect(
      formatRelatedCustomerLicenseText({
        license_type: 'OFFICIAL',
        license_expiry_date: '2099-12-31',
        license_is_permanent: false,
      }),
    ).toBe('正式 · 至 2099-12-31')

    expect(
      formatRelatedCustomerLicenseText({
        license_type: null,
        license_expiry_date: null,
        license_is_permanent: false,
      }),
    ).toBe('未授权')
  })

  it('filters entity-change new-entity relations strictly for top banner', () => {
    const relations: CustomerRelationResponse[] = [
      makeRelation({ id: 1, relation_type: 'ENTITY_CHANGE', direction: 'NEW_ENTITY' }),
      makeRelation({ id: 2, relation_type: 'ENTITY_CHANGE', direction: 'OLD_ENTITY' }),
      makeRelation({ id: 3, relation_type: 'GROUP_SUBSIDIARY', direction: 'SUBSIDIARY' }),
    ]
    const result = getEntityChangeNewEntityRelations(relations)
    expect(result.map(item => item.id)).toEqual([1])
  })
})
