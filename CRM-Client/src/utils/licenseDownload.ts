import licenseApplicationApi, { type LicenseApplicationResponse } from '@/api/licenseApplication'
import { downloadBlob } from '@/utils/downloadBlob'

export const LICENSE_DOWNLOAD_PREFIX = '私有化部署License-'
export const LICENSE_DOWNLOAD_EXTENSION = '.docx'
export const LICENSE_FALLBACK_CUSTOMER_NAME = '客户'

const INVALID_FILENAME_CHARS = /[\\/:*?"<>|\r\n]/g
const FILENAME_STAR_PATTERN = /filename\*\s*=\s*(?:"([^"]+)"|([^;]+))/i
const FILENAME_BASIC_PATTERN = /(?:^|;)\s*filename\s*=\s*(?:"([^"]+)"|([^;]+))/i
const RFC5987_CHARSET_PREFIX = /^[^']*'(?:[^']*)'/
const LICENSE_HEADER_SHAPE = /^私有化部署License-(.+?)_\d{8}\.docx$/i

const formatCompactLocalDate = (date: Date = new Date()): string => {
  const target = Number.isNaN(date.getTime()) ? new Date() : date
  const month = String(target.getMonth() + 1).padStart(2, '0')
  const day = String(target.getDate()).padStart(2, '0')
  return `${target.getFullYear()}${month}${day}`
}
/**
 * 清洗文件名中的客户名称片段：移除系统不允许的字符与换行，并去首尾空白。
 */
export const sanitizeLicenseCustomerName = (value: string | null | undefined): string => {
  if (value === null || value === undefined) return ''
  return value.replace(INVALID_FILENAME_CHARS, '').trim()
}

/**
 * 构造标准 License 下载文件名：`私有化部署License-{客户名称}_{当天8位日期}.docx`。
 * 客户名称缺失或过滤后为空时退回「客户」。
 */
export const buildLicenseDownloadFileName = (
  customerName?: string | null,
  date: Date = new Date(),
): string => {
  const safeCustomerName = sanitizeLicenseCustomerName(customerName) || LICENSE_FALLBACK_CUSTOMER_NAME
  return `${LICENSE_DOWNLOAD_PREFIX}${safeCustomerName}_${formatCompactLocalDate(date)}${LICENSE_DOWNLOAD_EXTENSION}`
}

const normalizeHeaderFileName = (raw: string): string | null => {
  const baseName = raw.split(/[\\/]/).pop() ?? ''
  const cleaned = baseName.replace(INVALID_FILENAME_CHARS, '').trim()
  const match = LICENSE_HEADER_SHAPE.exec(cleaned)
  if (match === null) return null
  const customerPart = match[1]?.trim() ?? ''
  if (customerPart === '') return null
  return cleaned
}

/**
 * 从后端 Content-Disposition 响应头解析 License 下载文件名。
 * 优先解析 RFC 5987 `filename*`（UTF-8）；拒绝仅剩 ASCII 降级名（如 `License-_YYYYMMDD.docx`），
 * 无法解析或不符合标准格式时返回 null，交由同规则本地兜底。
 */
export const parseLicenseContentDispositionFileName = (
  contentDisposition: string | null | undefined,
): string | null => {
  if (contentDisposition === null || contentDisposition === undefined || contentDisposition.trim() === '') {
    return null
  }

  const starMatch = FILENAME_STAR_PATTERN.exec(contentDisposition)
  if (starMatch !== null) {
    const rawStar = (starMatch[1] ?? starMatch[2] ?? '').trim()
    const encoded = rawStar.replace(RFC5987_CHARSET_PREFIX, '')
    try {
      const decoded = decodeURIComponent(encoded)
      const normalized = normalizeHeaderFileName(decoded)
      if (normalized !== null) return normalized
    } catch {
      // 畸形百分号编码不阻断下载，继续尝试回退
    }
  }

  const basicMatch = FILENAME_BASIC_PATTERN.exec(contentDisposition)
  if (basicMatch !== null) {
    const rawBasic = (basicMatch[1] ?? basicMatch[2] ?? '').trim()
    return normalizeHeaderFileName(rawBasic)
  }

  return null
}

export interface ResolveLicenseDownloadFileNameOptions {
  contentDisposition?: string | null | undefined
  customerName?: string | null | undefined
  fallbackCustomerName?: string | null | undefined
  date?: Date | undefined
}

/**
 * 统一决定 License 下载文件名：服务端 Content-Disposition 优先，其次按同一规则本地兜底。
 */
export const resolveLicenseDownloadFileName = (
  options: ResolveLicenseDownloadFileNameOptions,
): string => {
  const fromHeader = parseLicenseContentDispositionFileName(options.contentDisposition)
  if (fromHeader !== null) return fromHeader

  const primaryName = sanitizeLicenseCustomerName(options.customerName)
  const fallbackName = primaryName !== ''
    ? primaryName
    : sanitizeLicenseCustomerName(options.fallbackCustomerName)

  return buildLicenseDownloadFileName(fallbackName, options.date)
}

export type DownloadableLicenseApplication = Pick<
  LicenseApplicationResponse,
  'id' | 'status' | 'customer_name'
>

export interface DownloadLicenseOptions {
  fallbackCustomerName?: string | null | undefined
  date?: Date | undefined
}

/**
 * 全站唯一的 License 文件下载入口：校验已签发状态、拉取文档与响应头、统一解析命名并触发浏览器下载。
 */
export const downloadLicenseApplication = async (
  application: DownloadableLicenseApplication,
  options?: DownloadLicenseOptions,
): Promise<string> => {
  if (application.status !== 'ISSUED') {
    throw new Error('仅已签发状态的 License 申请可以下载')
  }
  const { blob, contentDisposition } = await licenseApplicationApi.exportDocument(application.id)
  const fileName = resolveLicenseDownloadFileName({
    contentDisposition,
    customerName: application.customer_name,
    fallbackCustomerName: options?.fallbackCustomerName,
    date: options?.date,
  })
  downloadBlob(blob, fileName)
  return fileName
}
