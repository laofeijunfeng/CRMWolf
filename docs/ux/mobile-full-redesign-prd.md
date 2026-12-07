# CRMWolf 移动端全站重构需求文档（`< 768px`）

- **文档状态**：定稿待实施
- **创建日期**：2026-12-05
- **适用范围**：CRMWolf Web 移动端（`CRM-Client`，视口 `< 768px`）；**桌面端与销售助手（`/assistant`）保持现状不变**
- **设计参考**：
  - `.xwing-task/crmwolf/mockups/mobile-system-v7-part1-shell-lists.html`（壳层、9 大列表与审批中心）
  - `.xwing-task/crmwolf/mockups/mobile-system-v7-part2-details-core.html`（商机 / 客户 / 业务旅程详情）
  - `.xwing-task/crmwolf/mockups/mobile-system-v7-part3-details-finance.html`（合同 / 回款计划 / 发票详情与工作台修复）
- **关联规范**：`CRM-Docs/design-system/README.md`

---

## 1. 背景与目标

### 1.1 背景
基于对 `CRM-Client/src/` 全站移动端的逐文件审计，当前移动端存在以下结构性问题与实现缺陷：
1. **壳层与导航缺陷**：
   - `MobileBottomNav.vue` 无条件渲染 5 个底栏 Tab，未校验 `canAccessBusinessPath` 与 `APPROVAL_ENTRY_PERMISSIONS`，无权限用户仍可看到空入口；
   - `MobileMoreHub.vue` 重复展示「个人账户」（顶部头像卡 + 列表行），`/business-journeys` 权限判定与 `businessNavigation.ts` 漂移，「回款记录 / 回款管理」文案不一致，且「系统与团队设置」被桌面端守卫拦截；
   - `SalesDashboard.vue` 在移动端仍被 `AppLayout.vue` 的 `isFixedWorkspaceRoute` 锁死在 `100svh`，且图表 `280px` Hover Tooltip 在触屏不可用。
2. **列表页交互与触控缺陷**：
   - `PaymentPlans.vue`、`PaymentRecords.vue`、`Invoices.vue` 的 `#tableTools` 创建按钮未加 `!isMobile` 门控，与顶栏创建入口重复；
   - `Customers.vue` 的 `#mobile-actions` 使用 `size="sm"`，低于移动端 `44px` 触控热区标准；
   - `ApprovalCenter.vue` 待我审批卡片底部堆叠 4 个按钮（`预览 / 驳回 / 同意 / 查看详情`），其中「查看详情」与点击卡片冗余。
3. **详情抽屉壳层不统一与按钮泛滥**：
   - `LeadDetailSheet.vue` 与 `PaymentPlanDetailSheet.vue` 未使用 `DetailSheetSurface`，顶栏/底栏表现与其余 6 个抽屉割裂；
   - 客户详情、业务旅程及 11 个子面板在每个卡片头部与空态框内散落大量 `+ 添加/新增/新建...` 按钮，视觉噪点高且存在大量冗余动词；
   - `InvoiceDetailSheet.vue` 底栏一次渲染 4–5 个按钮导致折行；`PaymentPlanDetailSheet.vue` 底栏渲染不可点击的置灰死按钮（`审批中... / 已通过`）。

### 1.2 目标
1. **100% 业务真实对齐**：所有页面、Tab、卡片、顶栏 `+` / `···` 与底栏 CTA 严格映射 `CRM-Client/src/` 真实业务能力与权限门控，绝不虚构不存在的功能（仅线索与客户有跟进；商机无跟进/无合同；合同无关联发票）。
2. **详情抽屉顶栏唯一 `+` 入口（v3 磨砂浮窗）**：清除全部子面板卡片头 `+` 与空态大框 `+`，统一收口至 `MobileDetailBar` 右上角唯一 `+` 按钮；全站去除冗余 `添加 / 新增 / 新建` 动词，使用直接对象/动作文案。
3. **卡片与子面板 v5 视觉统一**：`14px` 轻边框圆角卡片、去除沉重卡片头底线、`30–32px` 圆角方形单字头像 + 缩进分割线、行内多操作收口为单 `···`、空子面板折叠为 `40–44px` 分组行（`暂无 ›`）。
4. **审批高频直达**：审批中心待我审批卡片保留 **「预览 / 驳回 / 同意」** 直接外露按钮方便一键审批，仅移除冗余「查看详情」按钮（点击卡片主体进详情）。
5. **触控与断点规范**：全站 `< 768px` 交互触控热区严格 `≥ 44px`。

### 1.3 非目标（明确不做）
- **不改动销售助手（`/assistant` / `SalesAssistantChat.vue`）**：Slash 指令、快捷提示、输入区、消息流与恢复态交互全部保持现状不变；
- **不改动桌面端（`≥ 768px`）**：桌面端去 Header 工具栏、表格列结构与详情抽屉桌面布局保持不变；
- 不改变任何后端 API 契约、权限码定义或业务状态机逻辑。

---

## 2. 详细需求

### 2.1 全局移动壳层与导航

#### 2.1.1 底栏权限门控（`MobileBottomNav.vue`）
- 保持 5 个固定定位槽位定义：`助手 (/assistant)`、`跟进 (/customer-tracking)`、`客户 (/customers)`、`审批 (/approvals)`、`更多 (/more)`；
- 渲染前必须按 `canAccessBusinessPath` 与 `APPROVAL_ENTRY_PERMISSIONS` 过滤无权限入口，保留 `followUpConfirmationStore.pendingCount` 与 `approvalStore.pendingCount` 角标。

#### 2.1.2 更多中心修复（`MobileMoreHub.vue`）
- **去重个人账户**：保留顶部账户信息卡，删除下方重复的「个人账户」列表行；
- **权限对齐**：`/business-journeys` 入口权限与 `businessNavigation.ts` 保持一致（`customer / opportunity`），修复原 `opportunity / contract` 漂移；
- **文案对齐**：统一为「回款管理」（与主导航一致，消除「回款记录」文案漂移）；
- **放开移动端设置入口**：允许在移动端进入「系统与团队设置」，移除桌面端专属拦截守卫。

#### 2.1.3 销售看板移动端适配（`SalesDashboard.vue` + `AppLayout.vue`）
- `AppLayout.vue` 中 `isFixedWorkspaceRoute` 在 `< 768px` 不再锁死 `SalesDashboard` 为 `100svh`，允许自然纵向滚动；
- `AreaTrendChart` 在触屏端将 `280px` Hover Tooltip 改为点选数据点后在图表上方/下方展示固定摘要条，避免手指遮挡与越界。

---

### 2.2 9 大列表页与审批中心

#### 2.2.1 列表页实测缺陷修复
- `PaymentPlans.vue`、`PaymentRecords.vue`、`Invoices.vue`：为 `#tableTools` 中的创建按钮补齐 `!isMobile` 条件，避免与移动端顶栏操作按钮重复；
- `Customers.vue`：`#mobile-actions` 按钮尺寸由 `size="sm"` 升级为 `size="lg"`，满足 `≥ 44px` 触控标准；
- 全列表顶栏主创建按钮去除冗余动词（`创建线索`→`+ 线索`、`创建客户`→`+ 客户`、`新建商机`→`+ 商机`、`新建合同`→`+ 合同`、`新建回款计划`→`+ 回款计划`、`新建发票`→`+ 发票`，`登记回款` 保留动作语义）。

#### 2.2.2 9 大列表真实业务映射表
| 列表页 | 真实 Tab | 顶栏主操作 | 移动端卡片动作 |
| --- | --- | --- | --- |
| 线索 (`Leads.vue`) | 全部线索 / 公海线索 | `+ 线索` | `tel:` 致电 + `···`（领取 / 编辑 / 转化为客户 / 分配 / 退回公海 / 标记无效 / 删除） |
| 客户 (`Customers.vue`) | 所有客户 / 公海客户 | `+ 客户` | 领取或 `tel:` 致电 + `···`（商机 / 合同 / 发票 / 编辑 / 移交 / 退回公海 / 赢单 / 输单 / 失效 / 删除） |
| 客户追踪 (`CustomerTracking.vue`) | 所有追踪 / 待处理 / 已完成 / 已关闭 | 刷新 | 待确认提示条 + `···`（确认完成 / 完成 / 延期 / 保持待处理 / 关闭 / 记跟进） |
| 业务旅程 (`BusinessJourneys.vue`) | 全部旅程 / 进行中 / 已完成 / 已流失 / 已驳回 | 无 | 纯点击卡片进详情（移动端隐藏看板/图表） |
| 商机 (`Opportunities.vue`) | 所有商机 / 跟进中 / 已赢单 / 已输单 | `+ 商机` | `查看客户 ›` + `···`（推进阶段 / 赢单 / 输单 / 编辑 / 删除） |
| 合同 (`Contracts.vue`) | 全部合同 / 草稿 / 审批中 / 已签署 | `+ 合同` | `···`（编辑 / 提交审批 / 删除） |
| 回款计划 (`PaymentPlans.vue`) | 全部计划 / 待登记 / 部分回款 / 已登记 | `+ 回款计划` | `···`（确认回款 / 编辑 / 删除） |
| 回款记录 (`PaymentRecords.vue`) | 全部记录 / 待提交 / 审批中 / 已驳回 / 已确认 | `+ 登记回款` | `···`（编辑 / 删除） |
| 发票 (`Invoices.vue`) | 全部申请 / 待审批 / 已批准 / 已开票 | `+ 发票` | `···`（编辑 / 下载 / 提交 / 撤回 / 开票 / 删除） |

#### 2.2.3 审批中心（`ApprovalCenter.vue`）—— 特殊约定
- 保留 4 个真实 Tab：`待我审批` / `我已处理` / `我提交的` / `抄送我`；
- **待我审批卡片动作外露**：为保证移动端高频审批效率，**直接保留「预览」「驳回」「同意」三个外露按钮**（不收入 `···`），单行等宽或主次分明排布，按钮高度 `≥ 44px`；
- 仅移除冗余的「查看详情」按钮，改为点击卡片主体区域进入审批详情，彻底消除 4 按钮拥挤问题。

---

### 2.3 8 大详情抽屉统一壳层、顶栏 `+` 与状态驱动底栏

#### 2.3.1 底层壳层统一
- `LeadDetailSheet.vue` 与 `PaymentPlanDetailSheet.vue` 统一迁移至 `DetailSheetSurface`，复用 `MobileDetailBar` 与粘性底栏（`< 768px` 自动隐藏 Radix `X` 与冗余「关闭」按钮）。

#### 2.3.2 8 大详情抽屉真实业务能力矩阵
| 详情抽屉 | 跟进能力 | 真实内容区块 | 顶栏 `+` / `···` | 移动端粘性底栏 CTA |
| --- | :---: | --- | --- | --- |
| **线索** (`LeadDetailSheet`) | **有** | 基本信息、跟进记录 (`FollowUpList`) | `+`（跟进） | `编辑` + `转化为客户`（状态 0/1） |
| **客户** (`CustomerDetailSheet`) | **有** | 3 Tab：`客户信息`（基本信息 + 关联客户 / 联系人 / 发票抬头 / 部署信息 / 团队成员）、`客户活动` (`FollowUpPanel`)、`业务旅程` (`DealJourneysPanel` 内嵌下钻) | 唯一 `+`（v3 磨砂浮窗：高频 2 格 `跟进 / 商机` + 5 行权限门控 `联系人 / 关联客户 / 发票抬头 / 部署信息 / 团队成员`） | Tab1：`编辑` + `记跟进`；Tab2：`记跟进`；Tab3：`商机` |
| **业务旅程** (`DealJourneyDetailSheet`) | 无 | 基本信息、审批进度、商机进度、商机、阶段门控的合同 / 回款计划 / 发票申请 / 许可证申请 | 唯一 `+`（按阶段与权限门控：`合同 / 回款计划 / 发票申请 / 许可证申请`） | **无底栏**（`display: none`，释放阅读空间） |
| **商机** (`OpportunityDetailSheet`) | 无 | Hero（预计金额、采购用户数、`查看业务旅程 ›`）、基本信息、审批进度（折叠）、商机进度（展开步进器 `OpportunityStageStepper`，内置「推进阶段」点按入口）。**无合同 / 无跟进** | 无 | `输单`（危险描边，status 0/1 & 已审批 & `opportunity:lose`）+ `编辑`（非审批中/驳回）+ `赢单`（主按钮，status 0 & 已审批 & `opportunity:win`） |
| **合同** (`ContractDetailSheet`) | 无 | Hero（合同总金额、客户名称）、基本信息、合同附件、审批进度、变更/撤销审批与记录、回款计划 (`ContractPaymentPlans`)。**无关联发票** | `+`（回款计划，`SIGNED` 且未撤销时）；`···`（申请撤销） | `SIGNED` 态：`申请变更`；`DRAFT` 态：`编辑` |
| **回款计划** (`PaymentPlanDetailSheet`) | 无 | Hero（3 KPI：计划 / 已回款 / 待回款）、基本信息（可点击客户/合同）、回款记录 (`PaymentRecordList`)、审批进度 | 无 | 仅展示可操作按钮：`重新提交审批`（`REJECTED`）/ `提交审批`（`PENDING` 无审批）+ `登记回款`（`!== COMPLETED`）；**移除置灰死按钮**（`审批中... / 已通过`） |
| **回款记录** (`PaymentRecordDetailSheet`) | 无 | Hero（回款金额、回款阶段）、基本信息 + 凭证附件（预览凭证）、构成（续购/增购）、所属回款计划、备注、审批流程 | 无 | `编辑`（仅 `draft / rejected` 且未确认态） |
| **发票** (`InvoiceDetailSheet`) | 无 | Hero（开票金额、客户名称）、基础信息、重开记录（卡内 `完成重开`）、冲红记录、原发票（开票抬头 / 原蓝字发票 / 原发票审批进度） | `···`（收口破坏性操作：`冲红`、`删除`） | 状态驱动单主 CTA：`编辑`（`DRAFT / REJECTED`）、`开票`（`APPROVED`）、`申请重开`（`ISSUED`） |

---

### 2.4 11 个子面板统一收口规范（v5）
覆盖以下全部 11 个子面板组件：
`ContactsPanel`、`CustomerRelationsPanel`、`InvoicesPanel`（发票抬头 / 发票申请）、`LicensePanel`（部署信息 / 许可证申请）、`CustomerMembersPanel`、`FollowUpPanel`、`DealJourneysPanel`、`ContractsPanel`、`PaymentsPanel`、`ContractPaymentPlans`、`PaymentRecordList`。

1. **零卡片内 `+`**：移除所有子面板卡片头部的 `+ 添加/新增...` 按钮及空态大框 `+`，全部由所属详情抽屉顶栏唯一 `+` 触发创建；
2. **卡片轻量化**：统一 `14px` 圆角（`--mobile-card-radius`）、轻边框、去除沉重卡片头底线；
3. **行内结构统一**：使用 `30–32px` 圆角方形单字头像 + 缩进分割线（`left: 39px–56px`）；
4. **行内多动作收口为 `···`**：
   - `ContractPaymentPlans` 行内 `回款记录 / 登记回款 / 编辑 / 删除` 统一收口为单 `···`；
   - `DealJourneyDetailContent` 商机卡内联 `编辑 / 赢单 / 输单` 图标统一收口为单 `···`；
5. **空子面板折叠**：相邻空子面板合并为一个分组卡片，每项 `40–44px` 单行展示 `模块名 + 暂无 ›`（无 `+` 图标），大幅降低移动端首屏滚动深度。

---

## 3. 分阶段实施路线

- **Phase 0（壳层与实测缺陷修复）**：
  - `MobileBottomNav.vue` 权限门控；
  - `PaymentPlans` / `PaymentRecords` / `Invoices` `#tableTools` 补齐 `!isMobile`；
  - `Customers.vue` `#mobile-actions` 升至 `size="lg"`；
  - `ApprovalCenter.vue` 保留「预览 / 驳回 / 同意」外露按钮、移除冗余「查看详情」；
  - `MobileMoreHub.vue` 去重与权限/文案/设置入口修复；
  - `SalesDashboard.vue` 解除移动端 `100svh` 锁死 + 触屏点选摘要条。
- **Phase 1（8 大详情抽屉统一壳层、唯一 `+` 与状态驱动底栏）**：
  - `LeadDetailSheet` / `PaymentPlanDetailSheet` 接入 `DetailSheetSurface`；
  - 落地 v3 磨砂顶栏 `+` 浮窗组件；
  - 完成 8 大详情抽屉顶栏 `+`/`···` 与状态驱动底栏改造，清除冗余动词与无效置灰按钮。
- **Phase 2（11 个子面板 v5 统一收口）**：
  - 清除全部卡片内 `+` 与空态大框；
  - 统一 v5 卡片样式、头像缩进分割线、行内 `···` 菜单与空子面板分组行。
- **Phase 3（移动端视口验收与设计文档同步）**：
  - 使用 Playwright 移动端视口（`< 768px`）逐页验证 9 列表 + 审批中心 + 8 详情抽屉 + 看板 + 更多页；
  - 同步更新 `CRM-Docs/design-system/` 移动端设计规范文档。

---

## 4. 验收标准

- [ ] **范围红线**：销售助手（`/assistant` / `SalesAssistantChat.vue`）零改动；桌面端（`≥ 768px`）零回归。
- [ ] **审批中心直达**：待我审批卡片直接外露「预览 / 驳回 / 同意」按钮（热区 `≥ 44px`），点击卡片打开审批详情，无冗余「查看详情」按钮。
- [ ] **业务真实性**：商机详情无跟进/无合同；合同详情无关联发票；全站仅线索与客户具备跟进入口；所有权限门控与状态流转与后端契约一致。
- [ ] **唯一 `+` 与零冗余动词**：8 个详情抽屉内无任何卡片头 `+` 或空态大框 `+`；新建浮窗与操作菜单中无冗余「添加 / 新增 / 新建」前缀。
- [ ] **缺陷清零**：底栏按权限隐藏无权 Tab；回款计划/回款记录/发票无重复创建按钮；客户列表操作按钮 `≥ 44px`；更多页无重复个人账户且设置可访问；销售看板移动端可正常滚动且图表支持点选读数。
- [ ] **工程质量**：`CRM-Client` 类型检查（`typecheck`）、相关单测与生产构建全部通过，移动端真机视口截图验证无溢流、无遮挡。
