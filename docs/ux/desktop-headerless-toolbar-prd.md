# CRMWolf 桌面端去 Header 与单行 8px 图标工具栏改造需求文档

- **文档状态**：定稿待实施
- **创建日期**：2026-12-04
- **适用范围**：CRMWolf Web 桌面端（`CRM-Client`）；**移动端保持现状不变**
- **设计参考**：`.xwing-task/crmwolf/mockups/headerless-toolbar-v4-spec.html`（v4 主视图规范）
- **关联规范**：`CRM-Docs/design-system/README.md`

---

## 1. 背景与目标

### 1.1 背景
当前 CRMWolf 桌面端在主内容区上方固定占有一层全局 TopBar（承载侧栏折叠开关、页面标签/操作按钮以及右上角审批中心入口），导致：
1. 列表页顶部出现「全局 TopBar + DataTable 工具栏 + 状态摘要条」多层堆叠，压缩首屏数据可见行数；
2. 审批中心入口、页面刷新按钮、新建按钮分散在 TopBar 与内容区工具栏之间，位置与视觉规范不统一；
3. 设置页顶部存在大段灰色副标题（`description`），在去 Header 后形成冗余视觉噪音；
4. 销售看板工具栏左对齐，与其余页面右置工具栏习惯不一致；
5. 独立页面 `CustomerEdit.vue` 已被 `CustomerFormDialog.vue` 全面替代，仍残留在路由与源码中。

### 1.2 目标
1. **桌面端去除全局 TopBar**：将侧栏折叠开关与审批中心入口迁入左侧边栏，主画布首行直接承载视图标签与操作工具栏；
2. **统一单行 32px / 8px 圆角工具栏规范（v4）**：列表页、业务旅程、销售看板与设置页的工具按钮统一尺寸、圆角、表面色与分组语义；
3. **统一刷新控件**：全部页面刷新按钮收敛至 `TableToolbarButton`（`icon-only` + `tooltip` + `RefreshCw`）；
4. **清理视觉与代码冗余**：移除所有设置页灰色副标题，删除历史死代码 `CustomerEdit.vue` 及对应路由。

### 1.3 非目标
- **不改动移动端**：移动端 TopBar、`<ApprovalIcon />`、`MobileBottomNav`、移动端卡片及筛选弹窗交互均保持不变；
- 不改变表格业务列结构、详情 Sheet 内部交互、筛选/排序/自定义视图后端接口契约；
- 不在本需求中引入新的设计令牌体系，严格复用现有 `--background`、`--card`、`--border`、`--muted-fg`、`--brand`、`--radius-md`（`8px`）、`--shadow-1` 等令牌。

---

## 2. 详细需求

### 2.1 桌面端移除全局 TopBar，导航入口迁入左侧栏
- **移除桌面 TopBar**：`CRM-Client/src/AppLayout.vue` 在桌面端不再渲染顶部全局 Header 栏；移动端 TopBar 及右上角 `<ApprovalIcon />` 保持原样。
- **审批中心迁入左侧栏**：
  - 在 `CRM-Client/src/components/app-sidebar/AppSidebar.vue` 中新增「审批中心」导航项，携带实时待办数字角标（复用现有审批未读/待办计数数据源）；
  - 彻底移除桌面端右上角 `<ApprovalIcon />` 入口。
- **侧栏折叠开关迁移**：
  - 将原 TopBar 左侧的侧栏折叠按钮移至 `AppSidebar.vue` 与 `CRM-Client/src/components/app-sidebar/SettingsSidebar.vue` 顶部品牌 Logo 右侧；
  - 保留 `<SidebarRail />` 边缘拖拽/点击折叠能力。

### 2.2 列表页顶部单行合并工具栏（v4 规范）
- **单行结构**：主画布首行高度固定 `32px`（`display: flex; align-items: center; justify-content: space-between; gap: 16px`），合并左侧视图标签与右侧工具栏：
  - **左侧（View Tabs）**：
    - 视图标签高度 `32px`、`8px` 圆角（`--radius-md`），未激活态透明底、`--muted-fg` 文字；激活态白底（`--card`）、`--border` 描边、`--shadow-1` 阴影、`--foreground` 500 字重，自定义视图带 `6px` 品牌蓝点（`--brand`）；
    - 新增自定义视图按钮为无边框透明 ghost 图标按钮（`32×32px`，`8px` 圆角，`ListPlus` 图标）。
  - **右侧（Icon-Only 工具栏）**：
    - 所有图标按钮统一规格：`32×32px`、`8px` 圆角（`--radius-md`）、`#ffffff` 白底、`1px solid var(--border)`、`--muted-fg` 图标、`--shadow-1` 阴影；
    - 激活态或带计数时在按钮右上角显示 `6px` 品牌蓝点（带 `1.5px` 白色描边），悬浮展示 `Tooltip`；
    - 组内间距 `6px`，组间通过 `1px × 18px`（`#d8e0ea`）垂直分割线分隔，分组顺序按页面能力按需渲染：
      1. 查询与视图组：`搜索` / `筛选` / `排序` / `列配置`
      2. 数据与操作组：`导出` / `刷新` / `创建 (+)`
      3. 展示模式组：`列表 / 看板 / 图表`（`ListDisplayModeSwitcher`，激活项 `--muted` 背景 + `#cbd5e1` 描边 + `--foreground` 图标）
- **状态摘要条去外壳**：`ListViewStateSummary` 改为透明背景（去外层卡片框），筛选/排序 Chip 统一为 `28px` 高、白底、`--border` 描边、`8px` 圆角。
- **覆盖业务列表页**：
  - `Customers.vue`、`Leads.vue`、`Opportunities.vue`、`Contracts.vue`、`PaymentPlans.vue`、`PaymentRecords.vue`、`Invoices.vue`、`CustomerTracking.vue`、`BusinessJourneys.vue`、`ApprovalCenter.vue`。

### 2.3 刷新按钮统一组件
- **统一复用组件**：`CRM-Client/src/components/crmwolf/TableToolbarButton.vue`（`icon-only` + `tooltip` + `RefreshCw`，加载态保持 `animate-spin motion-reduce:animate-none`）。
- **视觉升级**：将 `TableToolbarButton.vue` 桌面端样式统一升级为 v4 规范（`32×32px`、`8px` 圆角、白底描边阴影）。
- **客户追踪页迁移**：`CRM-Client/src/views/CustomerTracking.vue` 当前在 `useTopBarRegistration` 中注册的「刷新」按钮，迁入 `DataTable` 的 `#tableTools` 插槽，直接复用 `TableToolbarButton`。

### 2.4 业务旅程（Business Journey）`#tableTools` 收敛
- `CRM-Client/src/components/business-journey/BusinessJourneyTableView.vue` 已通过 `DataTable` 的 `#tableTools` 插槽挂载了刷新按钮（`TableToolbarButton`）和 3 态展示模式切换器（`ListDisplayModeSwitcher`：`table` / `board` / `chart`）。
- 随 `DataTable` 工具栏上提与左侧视图标签合并为单行后，这两个控件自动落位于顶部单行最右侧：
  `[搜索 / 筛选 / 排序 / 列配置] | [刷新] | [列表 / 看板 / 图表]`。
- 业务旅程无 `+` 创建按钮，单行宽度充裕、无功能冲突；仅需将 `ListDisplayModeSwitcher` 与刷新按钮对齐 v4 的 `32px` 高度与 `8px` 圆角样式。

### 2.5 设置页去掉灰色副标题与顶部收口
- **移除灰色副标题**：
  - 删除 `CRM-Client/src/views/settings/SettingsContent.vue` 中的 `description` prop 及其 `.settings-content__description` 渲染与样式；
  - 清理全部 13 个设置页传入 `<SettingsContent>` 的 `description` 属性：
    `AccountSettings.vue`、`TeamSettings.vue`、`ProcurementStagesSettings.vue`、`SettingsAIPage.vue`、`SettingsAcquisitionSourcesPage.vue`、`SettingsApprovalFlowsPage.vue`、`SettingsIntegrationsPage.vue`、`SettingsMembersPage.vue`、`SettingsNotificationsPage.vue`、`SettingsProcurementMethodsPage.vue`、`SettingsProductsPage.vue`、`SettingsReminderRulesPage.vue`、`SettingsRolesPage.vue`。
- **各类型设置页顶部动作收口**：
  1. **5 个纯表单设置页**（`AccountSettings.vue`、`TeamSettings.vue`、`SettingsAIPage.vue`、`SettingsNotificationsPage.vue`、`SettingsIntegrationsPage.vue`）：去 TopBar + 去副标题，直接展示配置卡片。
  2. **6 个单创建按钮列表设置页**（`SettingsMembersPage.vue`、`SettingsRolesPage.vue`、`SettingsProductsPage.vue`、`SettingsProcurementMethodsPage.vue`、`SettingsAcquisitionSourcesPage.vue`、`ProcurementStagesSettings.vue`）：将原 TopBar 的创建操作改为 `+` 图标按钮（带 tooltip）并入 `DataTable` 右侧 v4 工具栏；其中 `ProcurementStagesSettings.vue` 在顶部左侧保留 `← 返回` 按钮。
  3. **双创建按钮列表页**（`SettingsApprovalFlowsPage.vue`）：右侧工具栏放置 `AI 创建`（`Sparkles` 图标按钮 + tooltip）与 `手动创建`（`Plus` 图标按钮 + tooltip）。
  4. **Tab + 创建按钮页**（`SettingsReminderRulesPage.vue`）：顶部单行左侧放 `规则 / 运行记录` Tabs（对齐 v4 `32px` / `8px` 样式），右侧放 `+` 新建规则图标按钮（带 tooltip）。

### 2.6 销售看板（Sales Dashboard）顶部工具栏右对齐
- `CRM-Client/src/views/SalesDashboard.vue` 顶部工具栏保留「筛选（`ListFilterPopover`）」与「刷新（`TableToolbarButton`）」两项能力。
- 布局由左对齐（`justify-start`）改为**右对齐（`justify-end`）**，与其余页面工具栏位置保持一致。
- 刷新按钮统一为 `icon-only` + `tooltip="刷新销售看板"`，与筛选按钮一并复用 v4 `32×32px` / `8px` 圆角图标样式。

### 2.7 清理历史遗留死代码 `CustomerEdit.vue`
- **核查事实**：全仓检索确认除路由注册外，无任何页面、组件或跳转逻辑使用 `CustomerCreate` / `CustomerEdit` 路由；客户新建与编辑已全部由 `CRM-Client/src/components/dialogs/CustomerFormDialog.vue` 承接。
- **清理动作**：
  - 删除 `CRM-Client/src/views/CustomerEdit.vue`；
  - 移除 `CRM-Client/src/router/index.ts` 中的 `customers/create`（`CustomerCreate`）和 `customers/:id/edit`（`CustomerEdit`）路由定义。

---

## 3. 技术影响范围

| 模块 | 关键文件 | 改动摘要 |
|---|---|---|
| 全局布局与侧栏 | `AppLayout.vue`, `AppSidebar.vue`, `SettingsSidebar.vue`, `ApprovalIcon.vue` | 桌面隐藏 TopBar；审批中心+角标迁入 `AppSidebar`；侧栏折叠按钮迁入 Logo 右侧；移动端保留 |
| 表格与工具栏组件 | `DataTable.vue`, `TableToolbarButton.vue`, `ListDisplayModeSwitcher.vue`, `ListViewStateSummary.vue`, `DataTableSearch.vue`, `ListFilterPopover.vue`, `ListSortPopover.vue`, `ColumnConfigPopover.vue`, `DataTableExportDialog.vue` | 合并左侧 View Tabs 与右侧图标工具栏为 32px 单行；统一 32×32px / 8px 圆角白底描边风格；状态摘要条去外壳 |
| 业务列表与看板 | `Customers.vue`, `Leads.vue`, `Opportunities.vue`, `Contracts.vue`, `PaymentPlans.vue`, `PaymentRecords.vue`, `Invoices.vue`, `CustomerTracking.vue`, `BusinessJourneys.vue`, `BusinessJourneyTableView.vue`, `ApprovalCenter.vue`, `SalesDashboard.vue` | 移除桌面 TopBar 注册或仅保留移动端所需状态；动作/刷新/创建迁入单行工具栏；销售看板工具栏右对齐 |
| 设置页 | `SettingsContent.vue` 及 13 个设置页视图 | 移除 `description` 渲染与传参；按四类模板收口顶部工具栏与返回/Tab/创建按钮 |
| 路由与死代码 | `router/index.ts`, `views/CustomerEdit.vue` | 删除 `CustomerEdit.vue` 及 2 条对应路由 |
| 单测更新 | `useTopBarRegistration.test.ts`, `SettingsReminderRulesPage.test.ts`, `SettingsRolesPage.test.ts`, `PaymentRecords.contractFields.test.ts`, `customerTrackingMarkdown.test.ts` 等 | 同步更新因 TopBar 动作迁入页面工具栏而变化的测试断言与 mock |

---

## 4. 实施阶段

1. **Phase 1 — 布局与基础组件**：`AppLayout` 桌面去 TopBar、`AppSidebar`/`SettingsSidebar` 折叠按钮与审批中心迁移、`TableToolbarButton` / `ListDisplayModeSwitcher` / `ListViewStateSummary` / `DataTable` 单行合并工具栏升级。
2. **Phase 2 — 业务列表与销售看板**：迁移 10 个核心业务列表页（含 `CustomerTracking` 刷新迁移与 `BusinessJourneys` 样式对齐）及 `SalesDashboard` 右对齐改造。
3. **Phase 3 — 设置页全量收口与死代码清理**：移除 `SettingsContent` 副标题及 13 页传参，完成 4 类设置页顶部收口，删除 `CustomerEdit.vue` 及对应路由。
4. **Phase 4 — 自动化验证与浏览器验收**：执行前端 typecheck 与单元测试；在桌面端与移动端视口逐页验收。

---

## 5. 验收标准

- [ ] **桌面无 TopBar**：桌面视口下业务页与设置页均无顶部全局 Header；左侧 `AppSidebar` 可直接进入审批中心且显示待办角标；`AppSidebar` / `SettingsSidebar` 顶部可折叠展开侧栏。
- [ ] **单行工具栏规范**：所有核心列表页顶部呈现单行 `32px` 工具栏（左视图标签 + ghost 新增视图，右 `32×32px` `8px` 圆角白底描边图标组与分割线），所有图标按钮均有清晰 `Tooltip` 与 `aria-label`。
- [ ] **刷新控件统一**：`CustomerTracking`、`BusinessJourneys`、`SalesDashboard` 均使用 `TableToolbarButton`（`icon-only` + `tooltip` + `RefreshCw`）执行刷新，加载时图标旋转且禁用防连点。
- [ ] **业务旅程兼容**：业务旅程在表格/看板/图表 3 种模式间切换正常，刷新与模式切换按钮位于顶部单行最右侧，无换行、裁切或遮挡。
- [ ] **设置页干净无副标题**：13 个设置页均无灰色副标题；创建、AI 创建、返回、Tab 切换等功能与权限控制保持完整可用。
- [ ] **销售看板右对齐**：筛选与刷新按钮右对齐显示，筛选应用与刷新重载正常。
- [ ] **死代码清理干净**：`CustomerEdit.vue` 及对应路由已删除，全仓无悬空引用，构建与类型检查通过。
- [ ] **移动端零回归**：移动端视口下 TopBar、`<ApprovalIcon />`、底部导航、抽屉筛选与列表卡片展示与交互不受影响。
- [ ] **工程质量**：前端 `typecheck`、相关 `vitest` 单测与生产构建全部通过。
