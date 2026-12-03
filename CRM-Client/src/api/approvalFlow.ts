import request from '@/utils/request'

export type ApprovalNodeType = 'APPROVAL' | 'CC'

export interface ApprovalUserSelection {
  role_id: number
  user_id: number
}

export interface ApprovalNodeAssignees {
  roles: number[]
  users: ApprovalUserSelection[]
}

export interface ApprovalNode {
  id?: number
  node_name: string
  node_code: string
  node_order: number
  description?: string
  node_type: ApprovalNodeType
  approver_roles: number[]
  approver_users: ApprovalUserSelection[]
}

export interface ApprovalFlow {
  id?: number
  flow_name: string
  flow_code: string
  description?: string
  min_amount?: number | null
  max_amount?: number | null
  license_type?: string | null
  business_type: 'CONTRACT' | 'PAYMENT' | 'INVOICE' | 'INVOICE_REISSUE' | 'LICENSE' | 'OPPORTUNITY' // 业务类型：合同/回款/发票/发票重开/许可证/商机
  is_active?: number
  created_time?: string
  last_modified_time?: string
  nodes?: ApprovalNode[]
}

export interface ApprovalFlowListItem extends ApprovalFlow {
  id: number
  is_active: number
  created_time: string
  last_modified_time: string
}

export interface ApprovalFlowDetail extends ApprovalFlowListItem {
  nodes: ApprovalNode[]
}


const approvalFlowApi = {
  getApprovalFlows: (params?: { skip?: number; limit?: number; is_active?: boolean | null }): Promise<ApprovalFlowListItem[]> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.get<ApprovalFlowListItem[]>('/v1/approvals/flows', { params })
  },

  getApprovalFlowDetail: (flowId: number): Promise<ApprovalFlowDetail> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.get<ApprovalFlowDetail>(`/v1/approvals/flows/${flowId}`)
  },

  createApprovalFlow: (data: ApprovalFlow): Promise<ApprovalFlowListItem> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.post<ApprovalFlowListItem>('/v1/approvals/flows', data)
  },

  updateApprovalFlow: (flowId: number, data: Partial<ApprovalFlow>): Promise<ApprovalFlowListItem> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.put<ApprovalFlowListItem>(`/v1/approvals/flows/${flowId}`, data)
  },

  deleteApprovalFlow: (flowId: number): Promise<{ success: boolean }> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.delete<{ success: boolean }>(`/v1/approvals/flows/${flowId}`)
  }
}

export default approvalFlowApi
