export type B2BNoteTemplateId =
  | 'deal-kickoff'
  | 'competitive-defense'
  | 'contract-handover'
  | 'win-loss-review'

export interface B2BNoteTemplate {
  id: B2BNoteTemplateId
  label: string
  defaultTitle: string
  markdown: string
}

export const B2B_NOTE_TEMPLATES: readonly B2BNoteTemplate[] = [
  {
    id: 'deal-kickoff',
    label: '大单立项与买方图谱',
    defaultTitle: '大单立项与买方图谱',
    markdown: [
      '## 一、买方决策链与关键角色',
      '- **技术拍板人**：关注架构可靠性、国产化适配与安全合规',
      '- **采购 / 商务审批**：明确预算上限、招采方式与审批节点',
      '- **业务使用方**：梳理核心上线目标与阶段性验收标准',
      '',
      '## 二、立项核心顾虑与待补动作',
      '- [ ] 确认客户本财年预算归属与预计签约窗口',
      '- [ ] 安排技术负责人对齐 POC / 压测验证范围',
    ].join('\n'),
  },
  {
    id: 'competitive-defense',
    label: '竞争分析与攻防',
    defaultTitle: '竞争攻防与底线清单',
    markdown: [
      '## 一、竞品攻防要点',
      '- **主要竞品与短板**：记录竞品报价策略、功能缺口与案例短板',
      '- **我方差异化优势**：明确不可替代的产品能力与标杆背书',
      '',
      '## 二、报价与商务底线',
      '- **目标成交价与让步底线**：守住年框单价，优先以服务/护航替代直接降价',
      '- [ ] 同步主管确认特殊条款与违约金封顶授权',
    ].join('\n'),
  },
  {
    id: 'contract-handover',
    label: '签约与交付交接',
    defaultTitle: '签约与交付交接清单',
    markdown: [
      '## 签约交付交接清单（售前 → 交付）',
      '- [ ] 确认客户部署环境、内网隔离要求与离线镜像包准备',
      '- [ ] 核对压测指标、SLA 违约金封顶及验收附件条款',
      '- [ ] 签约后 3 个工作日内拉起交付启动会并同步客户关键联系人',
    ].join('\n'),
  },
  {
    id: 'win-loss-review',
    label: '赢单 / 输单复盘',
    defaultTitle: '赢单 / 输单复盘',
    markdown: [
      '## 一、关键胜负手与客户反馈',
      '- **核心决定因素**：还原买方最终拍板或放弃的真实原因',
      '- **竞品与价格回溯**：沉淀最终成交价差与条款妥协点',
      '',
      '## 二、可复用打法与客户沉淀',
      '- [ ] 提炼可沉淀至「客户长期笔记」的采购偏好与合作雷区',
      '- [ ] 同步团队可复用的攻防话术与方案资产',
    ].join('\n'),
  },
] as const

/**
 * Append a template section to the end of existing markdown without overwriting prior text.
 */
export function appendNoteTemplate(currentContent: string, templateId: B2BNoteTemplateId): string {
  const template = B2B_NOTE_TEMPLATES.find((item) => item.id === templateId)
  if (!template) return currentContent
  const trimmed = currentContent.replace(/\r\n/g, '\n').trimEnd()
  if (trimmed === '') return template.markdown
  return `${trimmed}\n\n${template.markdown}`
}
