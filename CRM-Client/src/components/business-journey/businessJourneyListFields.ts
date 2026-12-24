import { defineListFields } from '@/components/crmwolf/listFieldCatalog'
import type { ListFieldDefinition, ListFieldOption } from '@/components/crmwolf/listFieldCatalog'
import { DEAL_JOURNEY_BOARD_STAGE_LABELS, type DealJourneyBoardStage } from '@/utils/dealJourney'

const CANONICAL_BOARD_STAGES: readonly DealJourneyBoardStage[] = [
  'early_communication',
  'active_progress',
  'closing_soon',
  'contract_processing',
  'payment_processing',
  'invoice_processing',
  'completed',
  'lost',
  'approval_rejected'
]

export const businessJourneyStageOptions: ListFieldOption[] = CANONICAL_BOARD_STAGES.map((stage) => ({
  value: stage,
  label: DEAL_JOURNEY_BOARD_STAGE_LABELS[stage]
}))

export const businessJourneyPurchaseTypeOptions: ListFieldOption[] = [
  { value: 'NEW', label: '新购' },
  { value: 'RENEWAL', label: '续购' },
  { value: 'EXPANSION', label: '增购' }
]

export interface BusinessJourneyMetricPermissions {
  /** 查看合同（自己的或所有）：没有时「合同金额」不能筛选、排序——接口同样会拒绝并说明所需权限。 */
  contractView: boolean
  /** 查看回款（自己的或所有）：没有时「待回款金额」「回款进度」不能筛选、排序。 */
  paymentView: boolean
}

type MetricAccess = Pick<
  ListFieldDefinition,
  'filter' | 'sort' | 'filterDisabledReason' | 'sortDisabledReason'
>

const metricAccess = (allowed: boolean, reason: string): MetricAccess =>
  allowed
    ? { filter: true, sort: true }
    : { filter: false, sort: false, filterDisabledReason: reason, sortDisabledReason: reason }

export function createBusinessJourneyListFields(
  ownerOptions: ListFieldOption[],
  metricPermissions: BusinessJourneyMetricPermissions = { contractView: true, paymentView: true }
): ListFieldDefinition[] {
  const contract = metricAccess(metricPermissions.contractView, '需要合同查看权限')
  const payment = metricAccess(metricPermissions.paymentView, '需要回款查看权限')
  return defineListFields([
    { key: 'name', label: '旅程名称', type: 'text', column: { width: '220px' }, filter: { apiKey: 'journey_name' }, sort: { apiKey: 'journey_name' } },
    { key: 'customer_name', label: '客户', type: 'text', column: { width: '160px' }, filter: true, sort: true },
    { key: 'current_board_stage', label: '当前阶段', type: 'enum', options: businessJourneyStageOptions, column: { width: '112px' }, filter: { apiKey: 'stage' }, sort: false, sortDisabledReason: '阶段由跨对象状态动态推断，请使用看板查看阶段顺序' },
    {
      key: 'progress',
      label: '累计进度',
      type: 'number',
      column: { width: '96px' },
      filter: {
        apiKey: 'cumulative_progress_percent',
        operators: ['between'],
        range: {
          min: 0,
          max: 100,
          step: 1,
          unit: '%',
          ticks: [0, 25, 50, 75, 100]
        }
      },
      sort: false,
      sortDisabledReason: '累计进度由当前有效里程碑即时计算，不支持排序',
      export: false
    },
    { key: 'primary_opportunity_name', label: '主商机', type: 'text', column: false, filter: false, filterDisabledReason: '主商机仅作关联摘要', sort: false, sortDisabledReason: '主商机仅作关联摘要', export: true },
    { key: 'product_name', label: '产品', type: 'text', column: false, filter: true, sort: true, export: true },
    { key: 'amount', label: '商机金额', type: 'number', column: { width: '132px', align: 'right' }, filter: true, sort: true },
    {
      key: 'contract_amount',
      label: '合同金额',
      type: 'number',
      column: { width: '132px', align: 'right' },
      ...contract,
      export: false
    },
    {
      key: 'payment_remaining_amount',
      label: '待回款金额',
      type: 'number',
      column: { width: '132px', align: 'right' },
      ...payment,
      export: false
    },
    {
      key: 'payment_progress',
      label: '回款进度',
      type: 'number',
      column: { width: '96px' },
      ...payment,
      export: false
    },
    { key: 'purchase_type', label: '采购类型', type: 'enum', options: businessJourneyPurchaseTypeOptions, column: false, filter: true, sort: true, export: true },
    { key: 'owner_id', label: '负责人', type: 'enum', options: ownerOptions, column: { width: '96px' }, filter: true, sort: true },
    { key: 'last_event_at', label: '最近动态', type: 'date', column: { width: '132px' }, filter: true, sort: true },
    { key: 'expected_closing_date', label: '预计成交日期', type: 'date', column: false, filter: true, sort: true, export: true }
  ])
}
