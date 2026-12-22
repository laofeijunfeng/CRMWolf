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

/** 节点下面的小字：审批人 · 时间 · 理由 */
export const approvalRecordMeta = (record: ApprovalRecord): string => {
  const parts = [approvalRecordApprover(record), formatApprovalTime(record.created_time)]
  const comment = record.comment?.trim() ?? ''
  if (comment !== '') parts.push(comment)
  return parts.join(' · ')
}

/**
 * 流程轨的步骤：走过的记录 + 待处理的当前节点，抄送按时间插进来。
 * 提交申请 / 节点 · 通过 / 驳回的「谁 · 什么时候 · 理由」直接写在节点下面，不另列记录。
 */
export const approvalRecordSteps = (
  records: readonly ApprovalRecord[],
  currentNodeName: string,
  isPending: boolean,
  ccDeliveries: readonly ApprovalCcDelivery[] = []
): ProgressDotStep[] => {
  const events: { sortKey: string; step: ProgressDotStep }[] = [
    ...records.map(record => ({
      sortKey: record.created_time,
      step: {
        key: `record-${record.id}`,
        label: approvalRecordTitle(record),
        state: record.action === 'REJECT' ? 'rejected' : 'done',
        meta: approvalRecordMeta(record)
      } satisfies ProgressDotStep
    })),
    ...ccDeliveries.map(delivery => ({
      sortKey: delivery.created_time,
      step: {
        key: `cc-${delivery.id}`,
        label: (delivery.node_name ?? '').trim() === '' ? '已抄送你' : `${delivery.node_name?.trim()} · 已抄送你`,
        state: 'done',
        meta: formatApprovalTime(delivery.created_time)
      } satisfies ProgressDotStep
    }))
  ]
  const steps = events.sort((a, b) => a.sortKey.localeCompare(b.sortKey)).map(entry => entry.step)
  if (isPending && currentNodeName !== '') {
    steps.push({ key: 'current-node', label: currentNodeName, state: 'current', meta: '待处理 · 当前节点' })
  }
  return steps
}

/** 最近一次驳回的理由（回款计划这类只有记录、不画节点的场景单独露出） */
export const latestRejectComment = (records: readonly ApprovalRecord[]): string => {
  const rejected = [...records].reverse().find(record => record.action === 'REJECT' && (record.comment ?? '').trim() !== '')
  return rejected?.comment?.trim() ?? ''
}
