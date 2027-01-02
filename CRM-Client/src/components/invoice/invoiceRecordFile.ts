import type { DetailTone } from '@/components/ui/detail-sheet'
import type { FileAttachmentItem } from '@/types/fileAttachment'

/** 重开 / 冲红记录里的一份发票文件 */
export interface InvoiceRecordFile {
  id: string | number
  file: FileAttachmentItem
  tone: DetailTone
  /** 当前有效的那一份：带「当前有效」徽标，下载是主要动作 */
  current: boolean
}
