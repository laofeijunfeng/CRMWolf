import type { ProgressDotStep } from '@/components/ui/detail-sheet'
import type { ApprovalCcDelivery, ApprovalRecord } from '@/schemas/approvalGeneric'

/**
 * 审批记录的纸面文案：标题、署名、进度点、最近一次驳回理由。
 * 进度点（抽屉紧凑形态）、事件行（审批中心）和回款计划的审批进度共用这一套叫法。
 */

export const approvalRecordTitle = (record: ApprovalRecord): string => {
  const node = record.node_name?.trim() ?? ''
  switch (record.action) {
    case 'SUBMIT':
      return '提交申请'
    case 'APPROVE':
      return node === '' ? '审批通过' : `${node} · 通过`
    case 'REJECT':
      return node === '' ? '审批驳回' : `${node} · 驳回`
    default:
      return '撤回审批'
  }
}

/** 署名：审批人（系统动作为「系统」） */
export const approvalRecordApprover = (record: ApprovalRecord): string => {
  const name = record.approver_name?.trim() ?? ''
  return name === '' ? '系统' : name
}

export const formatApprovalTime = (iso: string): string => {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number): string => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** 抽屉紧凑形态的只读进度点：走过的记录 + 待处理的当前节点 */
export const approvalRecordSteps = (
  records: readonly ApprovalRecord[],
  currentNodeName: string,
  isPending: boolean
): ProgressDotStep[] => {
  const steps: ProgressDotStep[] = records.map(record => ({
    key: `record-${record.id}`,
    label: approvalRecordTitle(record),
    state: record.action === 'REJECT' ? 'rejected' : 'done'
  }))
  if (isPending && currentNodeName !== '') {
    steps.push({ key: 'current-node', label: currentNodeName, state: 'current' })
  }
  return steps
}

/** 最近一次驳回的理由必须单独露出（提交人要据此修改） */
export const latestRejectComment = (records: readonly ApprovalRecord[]): string => {
  const rejected = [...records].reverse().find(record => record.action === 'REJECT' && (record.comment ?? '').trim() !== '')
  return rejected?.comment?.trim() ?? ''
}

export interface ApprovalTimelineRow {
  key: string
  time: string
  title: string
  byline: string
  comment: string
}

/** 审批中心的事件行：记录与抄送按时间排成一列 */
export const approvalTimelineRows = (
  records: readonly ApprovalRecord[],
  ccDeliveries: readonly ApprovalCcDelivery[] = []
): ApprovalTimelineRow[] => {
  const rows = [
    ...records.map(record => ({
      sortKey: record.created_time,
      row: {
        key: `record-${record.id}`,
        time: formatApprovalTime(record.created_time),
        title: approvalRecordTitle(record),
        byline: approvalRecordApprover(record),
        comment: record.comment?.trim() ?? ''
      } satisfies ApprovalTimelineRow
    })),
    ...ccDeliveries.map(delivery => ({
      sortKey: delivery.created_time,
      row: {
        key: `cc-${delivery.id}`,
        time: formatApprovalTime(delivery.created_time),
        title: (delivery.node_name ?? '').trim() === '' ? '已抄送你' : `${delivery.node_name?.trim()} · 已抄送你`,
        byline: '',
        comment: ''
      } satisfies ApprovalTimelineRow
    }))
  ]
  return rows.sort((a, b) => a.sortKey.localeCompare(b.sortKey)).map(entry => entry.row)
}
