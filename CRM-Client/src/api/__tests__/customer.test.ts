import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { CommandExecutionResponse } from '@/api/command'
import { CustomerDetailResponseSchema, CustomerResponseSchema } from '@/schemas/customer'

const post = vi.fn()
/** 新建走命令契约：接口返回命令结果，建成的记录在 data 里。 */
const commandResult = (data: unknown): CommandExecutionResponse => ({
  operation_id: 'op_1',
  status: 'SUCCEEDED',
  command_type: 'CUSTOMER_CREATE',
  resource: null,
  data,
  effects: [],
  next_actions: [],
  retryable: false,
  queryable: true,
  error: null,
  correlation_id: null,
  created_time: '2026-01-01T00:00:00Z',
  updated_time: '2026-01-01T00:00:00Z',
  completed_time: null,
})

const put = vi.fn()
const patch = vi.fn()
const get = vi.fn()

vi.mock('@/utils/request', () => ({
  default: {
    post,
    put,
    patch,
    get,
  },
}))

const customerResponse = {
  id: 'customer-1',
  public_id: 'CUS-001',
  account_name: 'Acme Corp',
  industry: null,
  city: 'Shanghai',
  address: null,
  company_scale: null,
  source: null,
  source_info: null,
  status: 0,
  owner_id: null,
  source_lead_id: null,
  default_procurement_method_id: null,
  return_reason: null,
  returned_time: null,
  creator_id: 'user-1',
  created_time: '2026-01-01T00:00:00',
  last_modified_time: '2026-01-01T00:00:00',
  version: 3,
  license_expiry_date: null,
  license_is_permanent: false,
  license_type: null,
  license_authorized_users: null
}

describe('customerApi lifecycle, license snapshot, and industry hierarchy', () => {
  beforeEach(() => {
    post.mockReset()
    put.mockReset()
    patch.mockReset()
    get.mockReset()
  })

  it('updates ordinary customer fields with PUT and parses the customer response', async () => {
    put.mockResolvedValue(customerResponse)
    const { default: customerApi } = await import('../customer')

    const payload = {
      expected_version: 3,
      city: '深圳',
      status: 1 as const,
      license_type: 'OFFICIAL' as const,
      license_expiry_date: '2027-01-01',
    }

    const result = await customerApi.updateCustomer('customer-1', payload)

    expect(put).toHaveBeenCalledWith('/v1/customers/customer-1', payload, undefined)
    expect(result).toEqual({ ...customerResponse, products: [] })
  })

  it('rejects malformed ordinary PUT responses through the customer response schema', async () => {
    put.mockResolvedValue({ ...customerResponse, version: '3' })
    const { default: customerApi } = await import('../customer')

    await expect(customerApi.updateCustomer('customer-1', {
      expected_version: 3,
      city: '深圳',
    })).rejects.toThrow()
  })

  it('updates lifecycle status with the expected version and parses the customer response', async () => {
    patch.mockResolvedValue(customerResponse)
    const { default: customerApi } = await import('../customer')

    const result = await customerApi.updateCustomerLifecycleStatus('customer-1', {
      status: 1,
      expected_version: 3,
    })

    expect(patch).toHaveBeenCalledWith('/v1/customers/customer-1/lifecycle-status', {
      status: 1,
      expected_version: 3,
    }, undefined)
    expect(result).toEqual({ ...customerResponse, products: [] })
  })

  it('updates only the defined license snapshot fields and parses the customer response', async () => {
    patch.mockResolvedValue(customerResponse)
    const { default: customerApi } = await import('../customer')

    const result = await customerApi.updateCustomerLicenseSnapshot('customer-1', {
      expected_version: 3,
      license_type: 'OFFICIAL',
      license_expiry_date: '2027-01-01',
    })

    expect(patch).toHaveBeenCalledWith('/v1/customers/customer-1/license-snapshot', {
      expected_version: 3,
      license_type: 'OFFICIAL',
      license_expiry_date: '2027-01-01',
    }, undefined)
    expect(result).toEqual({ ...customerResponse, products: [] })
  })

  it('keeps authorized users out of all customer write payloads', async () => {
    post.mockResolvedValue(commandResult(customerResponse))
    put.mockResolvedValue(customerResponse)
    patch.mockResolvedValue(customerResponse)
    const { default: customerApi } = await import('../customer')

    const created = await customerApi.createCustomer(
      {
        account_name: 'Acme Corp',
        city: '上海',
        product_public_id: 'prd_crm',
      },
      { operationId: 'op_1', idempotencyKey: 'key_1', correlationId: 'corr_1' }
    )
    await customerApi.updateCustomer('customer-1', { city: '深圳' })
    await customerApi.updateCustomerLicenseSnapshot('customer-1', {
      expected_version: 3,
      license_type: 'OFFICIAL',
      license_expiry_date: '2027-01-01',
    })

    // The create carries the operation the page will query after a lost response.
    expect(post.mock.calls[0]?.[2]).toMatchObject({ operationId: 'op_1', idempotencyKey: 'key_1' })
    expect(created.status).toBe('SUCCEEDED')
    expect(post.mock.calls[0]?.[1]).not.toHaveProperty('license_authorized_users')
    expect(put.mock.calls[0]?.[1]).not.toHaveProperty('license_authorized_users')
    expect(patch.mock.calls[0]?.[1]).not.toHaveProperty('license_authorized_users')
  })

  it('rejects malformed license snapshot responses through the customer response schema', async () => {
    patch.mockResolvedValue({ ...customerResponse, version: '3' })
    const { default: customerApi } = await import('../customer')

    await expect(customerApi.updateCustomerLicenseSnapshot('customer-1', {
      expected_version: 3,
      license_type: 'OFFICIAL',
      license_expiry_date: '2027-01-01',
    })).rejects.toThrow()
  })

  it('parses industry hierarchy responses with empty child arrays', async () => {
    const hierarchy = {
      technology: {
        name: 'Technology',
        children: [],
      },
    }
    get.mockResolvedValue(hierarchy)
    const { default: customerApi } = await import('../customer')

    const result = await customerApi.getIndustryHierarchy()

    expect(get).toHaveBeenCalledWith('/v1/industries/hierarchy', undefined)
    expect(result).toEqual(hierarchy)
  })

  it('rejects malformed industry hierarchy responses through the hierarchy schema', async () => {
    get.mockResolvedValue({
      technology: {
        name: 'Technology',
        children: [{ name: 'Missing code' }],
      },
    })
    const { default: customerApi } = await import('../customer')

    await expect(customerApi.getIndustryHierarchy()).rejects.toThrow()
  })

  it('rejects customer responses that do not satisfy the response schema', async () => {
    patch.mockResolvedValue({ ...customerResponse, version: '3' })
    const { default: customerApi } = await import('../customer')

    await expect(customerApi.updateCustomerLifecycleStatus('customer-1', {
      status: 1,
      expected_version: 3,
    })).rejects.toThrow()
  })

  it('parses customer detail without product fields as null intent', async () => {
    get.mockResolvedValue({
      ...customerResponse,
      owner_info: null,
      creator_info: null,
      contacts: [],
      loss_reason: null,
    })
    const { default: customerApi } = await import('../customer')

    const result = await customerApi.getCustomerDetail('customer-1')

    expect(result.product_public_id ?? null).toBeNull()
    expect(result.product_name ?? null).toBeNull()
    expect(result.products).toEqual([])
  })

  it('parses customer detail with an associated product', async () => {
    get.mockResolvedValue({
      ...customerResponse,
      owner_info: null,
      creator_info: null,
      contacts: [],
      loss_reason: null,
      product_public_id: 'prd_crm',
      product_name: 'CRM',
      products: [{ public_id: 'prd_crm', name: 'CRM' }],
    })
    const { default: customerApi } = await import('../customer')

    const result = await customerApi.getCustomerDetail('customer-1')

    expect(result.product_public_id).toBe('prd_crm')
    expect(result.product_name).toBe('CRM')
    expect(result.products).toEqual([{ public_id: 'prd_crm', name: 'CRM' }])
  })
  it('accepts numeric, null, and omitted customer license authorized users', async () => {

    expect(CustomerResponseSchema.parse({ ...customerResponse, license_authorized_users: 32 }).license_authorized_users).toBe(32)
    expect(CustomerResponseSchema.parse({ ...customerResponse, license_authorized_users: null }).license_authorized_users).toBeNull()
    expect(CustomerResponseSchema.parse({ ...customerResponse, license_authorized_users: undefined }).license_authorized_users).toBeUndefined()
    expect(CustomerDetailResponseSchema.parse({
      ...customerResponse,
      owner_info: null,
      creator_info: null,
      contacts: [],
      loss_reason: null,
      license_authorized_users: 32,
    }).license_authorized_users).toBe(32)
  })
})
