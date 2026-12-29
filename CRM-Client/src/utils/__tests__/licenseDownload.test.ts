import { beforeEach, describe, expect, it, vi } from 'vitest'

const { exportDocument, downloadBlob } = vi.hoisted(() => ({
  exportDocument: vi.fn(),
  downloadBlob: vi.fn(),
}))

vi.mock('@/api/licenseApplication', () => ({
  default: { exportDocument },
}))
vi.mock('@/utils/downloadBlob', () => ({
  downloadBlob,
}))

import {
  buildLicenseDownloadFileName,
  downloadLicenseApplication,
  parseLicenseContentDispositionFileName,
  resolveLicenseDownloadFileName,
} from '../licenseDownload'

const FIXED_DATE = new Date(2026, 11, 29)

describe('buildLicenseDownloadFileName', () => {
  it('formats normal customer names with compact local date', () => {
    expect(buildLicenseDownloadFileName('星云制造科技有限公司', FIXED_DATE))
      .toBe('私有化部署License-星云制造科技有限公司_20261229.docx')
  })

  it('strips unsafe filesystem characters and newlines', () => {
    expect(buildLicenseDownloadFileName('星云/制造:科技*有限公司?"<>|\r\n', FIXED_DATE))
      .toBe('私有化部署License-星云制造科技有限公司_20261229.docx')
  })

  it('falls back to 客户 when customer name is missing, whitespace, or only illegal characters', () => {
    for (const candidate of [undefined, null, '', '   ', '\\/:*?"<>|\r\n']) {
      expect(buildLicenseDownloadFileName(candidate, FIXED_DATE))
        .toBe('私有化部署License-客户_20261229.docx')
    }
  })
})

describe('parseLicenseContentDispositionFileName', () => {
  it('prefers RFC 5987 UTF-8 filename* over ASCII fallback filename', () => {
    const encoded = encodeURIComponent('私有化部署License-星云制造科技有限公司_20261229.docx')
    const header = `attachment; filename="License-_20261229.docx"; filename*=UTF-8''${encoded}`
    expect(parseLicenseContentDispositionFileName(header))
      .toBe('私有化部署License-星云制造科技有限公司_20261229.docx')
  })

  it('preserves percent signs decoded from filename*', () => {
    const encoded = encodeURIComponent('私有化部署License-100%智算_20261229.docx')
    const header = `attachment; filename="License-100%_20261229.docx"; filename*=utf-8''${encoded}`
    expect(parseLicenseContentDispositionFileName(header))
      .toBe('私有化部署License-100%智算_20261229.docx')
  })

  it('rejects degraded ASCII-only fallback header and malformed percent-encoding', () => {
    expect(parseLicenseContentDispositionFileName('attachment; filename="License-_20261229.docx"'))
      .toBeNull()
    expect(parseLicenseContentDispositionFileName('attachment; filename="license_file.docx"'))
      .toBeNull()
    expect(parseLicenseContentDispositionFileName("attachment; filename*=UTF-8''%E0%A4%A"))
      .toBeNull()
    expect(parseLicenseContentDispositionFileName(null)).toBeNull()
  })
})

describe('resolveLicenseDownloadFileName', () => {
  it('uses server Content-Disposition when valid even if local customerName differs', () => {
    const encoded = encodeURIComponent('私有化部署License-最新客户名_20261230.docx')
    expect(resolveLicenseDownloadFileName({
      contentDisposition: `attachment; filename="License-_20261230.docx"; filename*=UTF-8''${encoded}`,
      customerName: '旧客户名',
      date: FIXED_DATE,
    })).toBe('私有化部署License-最新客户名_20261230.docx')
  })

  it('falls back to customerName, then fallbackCustomerName, then 客户 when header is missing or degraded', () => {
    expect(resolveLicenseDownloadFileName({
      contentDisposition: 'attachment; filename="License-_20261229.docx"',
      customerName: '星云/科技',
      fallbackCustomerName: '备用客户',
      date: FIXED_DATE,
    })).toBe('私有化部署License-星云科技_20261229.docx')

    expect(resolveLicenseDownloadFileName({
      contentDisposition: null,
      customerName: '///',
      fallbackCustomerName: '星云制造科技有限公司',
      date: FIXED_DATE,
    })).toBe('私有化部署License-星云制造科技有限公司_20261229.docx')

    expect(resolveLicenseDownloadFileName({
      contentDisposition: null,
      customerName: null,
      fallbackCustomerName: '   ',
      date: FIXED_DATE,
    })).toBe('私有化部署License-客户_20261229.docx')
  })
})

describe('downloadLicenseApplication', () => {
  beforeEach(() => {
    exportDocument.mockReset()
    downloadBlob.mockReset()
  })

  it('exports issued applications and triggers downloadBlob with the resolved filename', async () => {
    const blob = new Blob(['docx-bytes'])
    const encoded = encodeURIComponent('私有化部署License-星云制造科技有限公司_20261229.docx')
    exportDocument.mockResolvedValue({
      blob,
      contentDisposition: `attachment; filename="License-_20261229.docx"; filename*=UTF-8''${encoded}`,
    })

    const savedName = await downloadLicenseApplication(
      { id: 42, status: 'ISSUED', customer_name: '星云制造科技有限公司' },
      { date: FIXED_DATE },
    )

    expect(exportDocument).toHaveBeenCalledWith(42)
    expect(savedName).toBe('私有化部署License-星云制造科技有限公司_20261229.docx')
    expect(downloadBlob).toHaveBeenCalledWith(blob, '私有化部署License-星云制造科技有限公司_20261229.docx')
  })

  it('refuses non-ISSUED applications without calling the export API', async () => {
    await expect(
      downloadLicenseApplication({ id: 43, status: 'DRAFT', customer_name: '星云制造科技有限公司' }),
    ).rejects.toThrow('仅已签发状态的 License 申请可以下载')

    expect(exportDocument).not.toHaveBeenCalled()
    expect(downloadBlob).not.toHaveBeenCalled()
  })
})
