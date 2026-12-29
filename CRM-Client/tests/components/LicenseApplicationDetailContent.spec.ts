/**
 * LicenseApplicationDetailContent：旅程右栏里的「授权」详情。
 * 只守行为：按 id 取权威详情、字段铺在纸面骨架上、底栏按状态与权限显隐、删除走确认并发 deleted、加载失败可重试。
 */
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { h, nextTick } from 'vue'

const licenseApplicationApi = vi.hoisted(() => ({
  getApplication: vi.fn(),
  deleteApplication: vi.fn(),
  exportDocument: vi.fn(),
}))
const confirmDelete = vi.hoisted(() => vi.fn())
const downloadBlob = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
const handleApiError = vi.hoisted(() => vi.fn())

vi.mock('@/api/licenseApplication', () => ({ default: licenseApplicationApi }))
vi.mock('@/utils/confirmDialog', () => ({ confirmDelete }))
vi.mock('vue-sonner', () => ({ toast }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError }))
vi.mock('@/utils/downloadBlob', () => ({ downloadBlob }))
vi.mock('@/stores/user', () => ({ useUserStore: () => ({ userInfo: { id: 'u-1' } }) }))
vi.mock('@/composables/useMobileViewport', () => ({ useMobileViewport: () => false }))
vi.mock('@/components/ApprovalProcessGeneric.vue', () => ({
  default: {
    name: 'ApprovalProcessGeneric',
    props: ['entityType', 'entityId', 'isSubmitter', 'compact', 'canApprove'],
    setup: (props: { entityType: string, entityId: number, isSubmitter: boolean }) => () =>
      h('div', { 'data-testid': 'approval', 'data-entity': `${props.entityType}:${props.entityId}`, 'data-submitter': String(props.isSubmitter) }),
  },
}))
vi.mock('@/components/crmwolf/StatusBadge.vue', () => ({
  default: { name: 'StatusBadge', props: ['type', 'status', 'size', 'label'], template: '<span class="status-badge">{{ label || status }}</span>' },
}))

import LicenseApplicationDetailContent from '@/components/panels/LicenseApplicationDetailContent.vue'

const application = (overrides: Record<string, unknown> = {}) => ({
  id: 7,
  team_id: 1,
  application_number: 'LIC202610280001',
  customer_id: 'cus_1',
  deployment_info_id: 3,
  contract_id: 31,
  opportunity_id: 'opp_1',
  product_public_id: 'prod_1',
  product_name: 'Apifox 企业版',
  authorized_users: 300,
  expiry_date: null,
  is_permanent: true,
  license_type: 'OFFICIAL',
  enterprise_id: 'ENT-001',
  supported_modules: 'API 管理、测试',
  server_license_code: 'S-001',
  client_license_code: null,
  remark: '  ',
  license_code: 'L-001',
  status: 'ISSUED',
  applicant_id: 'u-1',
  approver_id: 'u-2',
  approved_time: '2026-10-28T10:00:00',
  created_time: '2026-10-27T09:00:00',
  last_modified_time: '2026-10-28T10:00:00',
  customer_name: '上海测试客户',
  deployment_name: '研发主集群',
  contract_name: '旅程合同',
  ...overrides,
})

const mountDetail = async (props: Record<string, unknown> = {}) => {
  // 服务端返回同一条：以 id 取回的权威详情与入口行给的一致（需要分叉的用例自己改 mock）
  if (props.application !== null && props.application !== undefined) licenseApplicationApi.getApplication.mockResolvedValue(props.application)
  const wrapper = mount(LicenseApplicationDetailContent, {
    props: { applicationId: 7, application: application(), ...props },
    global: {
      stubs: {
        ScrollArea: { template: '<div><slot /></div>' },
        Tooltip: { template: '<div><slot /></div>' },
        TooltipTrigger: { template: '<div><slot /></div>' },
        TooltipContent: { template: '<span><slot /></span>' },
      },
    },
  })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  vi.clearAllMocks()
  licenseApplicationApi.getApplication.mockResolvedValue(application())
  confirmDelete.mockResolvedValue(true)
  licenseApplicationApi.deleteApplication.mockResolvedValue({})
})

describe('LicenseApplicationDetailContent', () => {
  it('shows the record it was opened with and refreshes it by id', async () => {
    const wrapper = await mountDetail()

    expect(licenseApplicationApi.getApplication).toHaveBeenCalledWith(7)
    expect(wrapper.get('[data-testid="license-info-fields"]').text()).toContain('LIC202610280001')
    expect(wrapper.get('[data-testid="license-info-fields"]').text()).toContain('研发主集群')
    expect(wrapper.get('[data-testid="license-info-fields"]').text()).toContain('300 人')
    // 空值不铺假数据
    expect(wrapper.get('[data-testid="license-info-fields"]').text()).not.toContain('null')
    expect(wrapper.get('[data-testid="approval"]').attributes()).toMatchObject({ 'data-entity': 'LICENSE:7', 'data-submitter': 'true' })
  })

  it('follows the footer recipe: issued → 下载 only; draft with billing right → 删除 only; otherwise no footer', async () => {
    const footerButtons = (wrapper: ReturnType<typeof mount>) => wrapper.findAll('.license-sheet-footer button').map((b) => b.text())
    const issued = await mountDetail()
    expect(footerButtons(issued)).toEqual(['下载 License'])
    expect(issued.text()).toContain('永久')

    const draftMine = await mountDetail({ application: application({ status: 'DRAFT' }), canDelete: true })
    expect(footerButtons(draftMine)).toEqual(['删除'])

    const draftTheirs = await mountDetail({ application: application({ status: 'DRAFT', applicant_id: 'u-9' }), canDelete: false })
    expect(draftTheirs.find('.license-sheet-footer').exists()).toBe(false)
    expect(draftTheirs.get('[data-testid="approval"]').attributes('data-submitter')).toBe('false')
  })

  it('deletes a draft only after confirmation and tells the host', async () => {
    confirmDelete.mockResolvedValueOnce(false)
    const refused = await mountDetail({ application: application({ status: 'DRAFT' }), canDelete: true })
    await refused.get('.license-sheet-footer button').trigger('click')
    expect(confirmDelete).toHaveBeenCalledWith('授权"LIC202610280001"')
    expect(licenseApplicationApi.deleteApplication).not.toHaveBeenCalled()
    expect(refused.emitted('deleted')).toBeUndefined()

    const wrapper = await mountDetail({ application: application({ status: 'DRAFT' }), canDelete: true })
    await wrapper.get('.license-sheet-footer button').trigger('click')
    await flushPromises()
    expect(licenseApplicationApi.deleteApplication).toHaveBeenCalledWith(7)
    expect(wrapper.emitted('deleted')).toHaveLength(1)
    expect(toast.success).toHaveBeenCalledWith('授权已删除')
  })

  it('surfaces a load failure with a retry that fetches again', async () => {
    licenseApplicationApi.getApplication.mockRejectedValueOnce(new Error('boom'))
    const wrapper = await mountDetail({ application: null })
    expect(wrapper.find('[role="alert"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="license-info-fields"]').exists()).toBe(false)

    licenseApplicationApi.getApplication.mockResolvedValue(application())
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    await nextTick()
    expect(licenseApplicationApi.getApplication).toHaveBeenCalledTimes(2)
    expect(wrapper.get('[data-testid="license-info-fields"]').text()).toContain('LIC202610280001')
  })

  it('downloads an issued license using the server Content-Disposition filename instead of application number', async () => {
    const blob = new Blob(['docx'])
    const encoded = encodeURIComponent('私有化部署License-星云制造科技有限公司_20261229.docx')
    licenseApplicationApi.exportDocument.mockResolvedValue({
      blob,
      contentDisposition: `attachment; filename="License-_20261229.docx"; filename*=UTF-8''${encoded}`,
    })
    const wrapper = await mountDetail({ application: application({ customer_name: '星云制造科技有限公司' }) })

    await wrapper.get('.license-sheet-footer button').trigger('click')
    await flushPromises()

    expect(licenseApplicationApi.exportDocument).toHaveBeenCalledWith(7)
    expect(downloadBlob).toHaveBeenCalledWith(blob, '私有化部署License-星云制造科技有限公司_20261229.docx')
    expect(toast.success).toHaveBeenCalledWith('License 文件已开始下载')
  })

  it('falls back to sanitized customer name or 客户 when Content-Disposition is absent', async () => {
    const blob = new Blob(['docx'])
    licenseApplicationApi.exportDocument.mockResolvedValue({ blob, contentDisposition: null })
    const wrapper = await mountDetail({ application: application({ customer_name: '///' }) })

    await wrapper.get('.license-sheet-footer button').trigger('click')
    await flushPromises()

    expect(downloadBlob).toHaveBeenCalledWith(blob, expect.stringMatching(/^私有化部署License-客户_\d{8}\.docx$/))
  })
})
