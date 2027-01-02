import type { FileAttachmentItem } from '@/types/fileAttachment'

/** 回款凭证存的是一条外部链接：文件名取路径最后一段，取不到就叫「凭证附件」；没有凭证返回 null。 */
export const resolvePaymentProofFile = (attachment: string | null | undefined): FileAttachmentItem | null => {
  const url = attachment?.trim() ?? ''
  if (url === '') return null
  const segment = url.split(/[?#]/)[0]?.split('/').pop() ?? ''
  let name = segment
  try {
    name = decodeURIComponent(segment)
  } catch {
    // 不是合法的百分号编码：原样显示这一段
  }
  return { id: 'proof', name: name !== '' ? name : '凭证附件', url }
}
