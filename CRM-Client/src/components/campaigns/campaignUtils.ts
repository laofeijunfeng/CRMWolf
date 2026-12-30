import type {
  CampaignBatchAddResponse,
  CampaignColumnType,
  CampaignEntityType,
  CampaignList,
  CampaignOptionTone,
} from '@/schemas/campaignList'

export const CAMPAIGN_ENTITY_LABELS: Record<CampaignEntityType, string> = {
  LEAD: '线索',
  CUSTOMER: '客户',
  DEAL_JOURNEY: '业务旅程',
}

export const CAMPAIGN_ENTITY_UNITS: Record<CampaignEntityType, string> = {
  LEAD: '条',
  CUSTOMER: '家',
  DEAL_JOURNEY: '个',
}

export const CAMPAIGN_ENTITY_DESCRIPTIONS: Record<CampaignEntityType, string> = {
  LEAD: '展会新线索回访，不强迫先转客户',
  CUSTOMER: '季度续费攻坚、高层拜访排期',
  DEAL_JOURNEY: '大单冲刺、签约推进、重点回款与交付盯盘',
}

export const CAMPAIGN_COLUMN_TYPE_LABELS: Record<CampaignColumnType, string> = {
  SINGLE_SELECT: '单选选项',
  SHORT_TEXT: '短文本',
  TEAM_MEMBER: '团队成员',
}

export const CAMPAIGN_TONE_OPTIONS: readonly { value: CampaignOptionTone; label: string }[] = [
  { value: 'neutral', label: '中性灰' },
  { value: 'info', label: '信息蓝' },
  { value: 'success', label: '成功绿' },
  { value: 'warning', label: '预警橙' },
  { value: 'danger', label: '高危红' },
]

export function normalizeCampaignTone(tone: string | null | undefined): CampaignOptionTone {
  switch ((tone ?? '').toLowerCase()) {
    case 'info':
    case 'brand':
      return 'info'
    case 'success':
      return 'success'
    case 'warning':
      return 'warning'
    case 'danger':
      return 'danger'
    default:
      return 'neutral'
  }
}

export function campaignTextToneClass(tone: string | null | undefined): string {
  switch (normalizeCampaignTone(tone)) {
    case 'info':
      return 'text-brand'
    case 'success':
      return 'text-tone-success'
    case 'warning':
      return 'text-tone-warning'
    case 'danger':
      return 'text-tone-danger'
    default:
      return 'text-muted-foreground'
  }
}

export function campaignIndicatorBgClass(tone: string | null | undefined): string {
  switch (normalizeCampaignTone(tone)) {
    case 'info':
      return 'bg-info-indicator'
    case 'success':
      return 'bg-success-indicator'
    case 'warning':
      return 'bg-warning-indicator'
    case 'danger':
      return 'bg-danger-indicator'
    default:
      return 'bg-muted-foreground'
  }
}

export function formatCampaignColumnsPreview(list: Pick<CampaignList, 'columns'>): string {
  if (list.columns.length === 0) return '暂无专属列'
  return list.columns
    .map((col) => {
      const shortType =
        col.field_type === 'SINGLE_SELECT'
          ? '单选'
          : col.field_type === 'SHORT_TEXT'
            ? '短文本'
            : '成员'
      return `${col.name}（${shortType}）`
    })
    .join('、')
}

export function formatCampaignBatchReceipt(res: CampaignBatchAddResponse): string {
  const unit = CAMPAIGN_ENTITY_UNITS[res.entity_type] ?? '条'
  const parts: string[] = []
  if (res.added_count > 0) {
    parts.push(`成功加入 ${res.added_count} ${unit}`)
  }
  if (res.skipped_count > 0) {
    parts.push(`跳过 ${res.skipped_count} ${unit}已在清单中`)
  }
  if (res.rejected_count > 0) {
    parts.push(`${res.rejected_count} ${unit}无权限或已失效`)
  }
  if (parts.length === 0) {
    return `未加入任何记录至「${res.campaign_list_name}」`
  }
  return `「${res.campaign_list_name}」：${parts.join('，')}`
}

export function formatCampaignCurrency(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '¥0.00'
  return `¥${value.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

export function buildCampaignFocusRoute(
  campaignListId: string,
  entityPublicId: string,
): { path: string; query: Record<string, string> } {
  return {
    path: '/campaigns',
    query: {
      list: campaignListId,
      focus: entityPublicId,
    },
  }
}
