export type B2BNoteTemplateId =
  | 'customer-overview'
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
    id: 'customer-overview',
    label: '客户长期笔记框架',
    defaultTitle: '客户长期笔记',
    markdown: [
      '## 一、客户画像与决策链',
      '- **技术拍板人**：关注架构可靠性、国产化适配与安全合规',
      '- **采购 / 商务审批**：明确招采流程、合规底线与关键审批节点',
      '- **业务使用方**：梳理核心上线目标与阶段性验收标准',
      '',
      '## 二、核心需求与技术 / 合规关注点',
      '- **关键业务诉求**：沉淀客户长期关注的核心场景与刚性约束',
      '- **部署与合规边界**：明确内网隔离、信创环境与安全审计要求',
      '',
      '## 三、推进脉络与关键共识',
      '- **历史合作与当前重心**：记录已达成的阶段共识与正在推进的关键事项',
      '',
      '## 四、竞争态势与风险雷区',
      '- **竞品与合作雷区**：标注主要竞争对手、沟通忌讳与过往踩坑点',
      '',
      '## 五、合作偏好与待跟进事项',
      '- [ ] 对齐客户下一阶段技术验证与业务上线节奏',
      '- [ ] 持续补充关键联系人偏好与长期推进要点',
    ].join('\n'),
  },
  {
    id: 'competitive-defense',
    label: '竞争分析与攻防',
    defaultTitle: '竞争攻防与合作底线',
    markdown: [
      '## 一、竞品攻防要点',
      '- **主要竞品与短板**：记录竞品策略、功能缺口与案例短板',
      '- **我方差异化优势**：明确不可替代的产品能力与标杆背书',
      '',
      '## 二、商务与合作底线',
      '- **合作原则与让步边界**：优先以服务与护航保障价值，守住核心条款底线',
      '- [ ] 同步主管确认特殊商务条款与合规授权边界',
    ].join('\n'),
  },
  {
    id: 'contract-handover',
    label: '签约与交付交接',
    defaultTitle: '签约与交付交接清单',
    markdown: [
      '## 签约交付交接清单（售前 → 交付）',
      '- [ ] 确认客户部署环境、内网隔离要求与离线镜像包准备',
      '- [ ] 核对压测指标、SLA 保障要求及验收附件条款',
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
      '- **竞争与条款回溯**：沉淀关键决策差异与客户真实顾虑',
      '',
      '## 二、可复用打法与长期沉淀',
      '- [ ] 整理客户采购偏好、决策习惯与合作雷区，供后续合作复用',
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
