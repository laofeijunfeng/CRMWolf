import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { exportDocument, downloadBlob } = vi.hoisted(() => ({
  exportDocument: vi.fn(),
  downloadBlob: vi.fn(),
}))

vi.mock('@/api/licenseApplication', () => ({
  default: { exportDocument }
}))
vi.mock('@/utils/downloadBlob', () => ({
  downloadBlob
}))

import LicensePanel from '../LicensePanel.vue'
import type { DeploymentInfoResponse } from '@/api/deployment'
import type { LicenseApplicationResponse } from '@/api/licenseApplication'
const deployment: DeploymentInfoResponse = {
  id: 42,
  customer_id: 'cus_1',
  team_id: 1,
  deployment_name: '生产环境',
  server_address: 'https://crm.example.com',
  authorized_users: null,
  is_default: true,
  created_time: '2026-08-20T10:00:00Z',
  last_modified_time: '2026-08-20T10:00:00Z'
}


const licenseApplication = (status: LicenseApplicationResponse['status']): LicenseApplicationResponse => ({
  id: 7,
  team_id: 1,
  application_number: 'LIC-20260820-0001',
  customer_id: 'cus_1',
  deployment_info_id: null,
  contract_id: null,
  opportunity_id: 'opp_1',
  authorized_users: 10,
  expiry_date: '2026-12-31',
  is_permanent: false,
  license_type: 'TRIAL',
  enterprise_id: null,
  supported_modules: null,
  server_license_code: null,
  client_license_code: null,
  remark: null,
  license_code: null,
  status,
  applicant_id: 'user_1',
  approver_id: null,
  approved_time: null,
  created_time: '2026-08-20T10:00:00Z',
  last_modified_time: '2026-08-20T10:00:00Z',
  customer_name: '测试客户',
  deployment_name: null,
  contract_name: null
})

// 直接渲染真实的分组与行列表，断言只依赖 aria-label 与文案
const mountPanel = (options: {
  customerName?: string | null
  canDeleteDeployment?: boolean
  canDeleteApplication?: boolean
  licenseApplications?: LicenseApplicationResponse[]
} = {}): VueWrapper => mount(LicensePanel, {
  props: {
    customerId: 'cus_1',
    customerName: options.customerName ?? null,
    licenseApplications: options.licenseApplications ?? [],
    deployments: [deployment],
    showLicenseApplications: options.licenseApplications !== undefined,
    canDeleteDeployment: options.canDeleteDeployment ?? true,
    canDeleteApplication: options.canDeleteApplication ?? false
  }
})

describe('LicensePanel deployment actions', () => {
  it('emits the deployment id when the delete icon is clicked', async () => {
    const wrapper = mountPanel()

    const deleteButton = wrapper.get('[aria-label="删除部署信息 生产环境"]')
    await deleteButton.trigger('click')

    expect(wrapper.emitted('delete-deployment')).toEqual([[42]])
  })

  it('hides the delete icon when deletion is not allowed', () => {
    const wrapper = mountPanel({ canDeleteDeployment: false })

    expect(wrapper.find('[aria-label="删除部署信息 生产环境"]').exists()).toBe(false)
  })
})


describe('LicensePanel license application actions', () => {
  it('shows and emits deletion for draft applications when allowed', async () => {
    const wrapper = mountPanel({
      canDeleteApplication: true,
      licenseApplications: [licenseApplication('DRAFT')]
    })

    const deleteButton = wrapper.get('[aria-label="删除许可证申请 LIC-20260820-0001"]')
    await deleteButton.trigger('click')

    expect(wrapper.emitted('delete-application')).toEqual([[7]])
  })

  it('hides deletion for non-draft applications', () => {
    const wrapper = mountPanel({
      canDeleteApplication: true,
      licenseApplications: [licenseApplication('PENDING')]
    })

    expect(wrapper.find('[aria-label="删除许可证申请 LIC-20260820-0001"]').exists()).toBe(false)
  })

  it('hides deletion when application deletion is not allowed', () => {
    const wrapper = mountPanel({
      canDeleteApplication: false,
      licenseApplications: [licenseApplication('DRAFT')]
    })

    expect(wrapper.find('[aria-label="删除许可证申请 LIC-20260820-0001"]').exists()).toBe(false)
  })
})

describe('LicensePanel license download naming', () => {
  beforeEach(() => {
    exportDocument.mockReset()
    downloadBlob.mockReset()
  })

  it('uses server Content-Disposition filename and falls back cleanly on empty/illegal customer names', async () => {
    const blob = new Blob(['docx'])
    const encoded = encodeURIComponent('私有化部署License-星云制造科技有限公司_20261229.docx')
    exportDocument.mockResolvedValueOnce({
      blob,
      contentDisposition: `attachment; filename="License-_20261229.docx"; filename*=UTF-8''${encoded}`
    })
    const wrapper = mountPanel({
      customerName: '',
      licenseApplications: [licenseApplication('ISSUED')]
    })

    await wrapper.get('[aria-label="下载申请 LIC-20260820-0001 License 文件"]').trigger('click')
    await flushPromises()
    expect(downloadBlob).toHaveBeenCalledWith(blob, '私有化部署License-星云制造科技有限公司_20261229.docx')

    downloadBlob.mockReset()
    exportDocument.mockResolvedValueOnce({ blob, contentDisposition: null })
    const fallbackWrapper = mountPanel({
      customerName: '   ',
      licenseApplications: [{ ...licenseApplication('ISSUED'), customer_name: '/***' }]
    })

    await fallbackWrapper.get('[aria-label="下载申请 LIC-20260820-0001 License 文件"]').trigger('click')
    await flushPromises()
    expect(downloadBlob).toHaveBeenCalledWith(blob, expect.stringMatching(/^私有化部署License-客户_\d{8}\.docx$/))
  })
})

describe('LicensePanel expiry display', () => {
  it('shows 永久 without an expired badge for a permanent official application', () => {
    const wrapper = mountPanel({
      licenseApplications: [{ ...licenseApplication('ISSUED'), license_type: 'OFFICIAL', contract_id: 3, is_permanent: true, expiry_date: null }]
    })

    expect(wrapper.text()).toContain('永久')
    expect(wrapper.text()).not.toContain('已过期')
  })

  it('flags a past expiry date as expired', () => {
    const wrapper = mountPanel({
      licenseApplications: [{ ...licenseApplication('ISSUED'), expiry_date: '2020-01-01' }]
    })

    expect(wrapper.text()).toContain('已过期')
  })
})

describe('LicensePanel empty state', () => {
  it('shows the opportunity-scoped sentence when the opportunity has no application', () => {
    const wrapper = mountPanel({ licenseApplications: [] })

    expect(wrapper.get('[role="status"]').text()).toBe('还没有许可证申请')
    expect(wrapper.findAll('[role="status"]')).toHaveLength(1)
  })
})
