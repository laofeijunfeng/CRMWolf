# 组件选型

- **用途：**登记可复用组件的状态、替代关系与受限原件，作为选型入口。
- **适用范围：**components 领域；覆盖 `components/crmwolf` 全部导出与助手页的业务组合。
- **权威性：**本主题是组件状态与替代关系的唯一事实来源；状态流转见[组件生命周期](../governance/component-lifecycle.md)。
- **相关规范：**[组件索引](README.md) · [组件生命周期](../governance/component-lifecycle.md) · [令牌数值](../foundations/token-values.md#控件与版式)
## 状态

`stable` 契约满足[契约要求](../governance/component-lifecycle.md#契约要求)并经评审，可直接使用；`candidate` 已在用、契约缺失或未达标；`restricted` 仅允许在 `ui/**`、`crmwolf/**` 内使用；`deprecated` 不再新增引用；`remove` 计划删除；`removed` 已删除。契约列「待补」表示尚无组件契约。阶段 1 的 DataTable、DetailSheet、Field 系列、ConfirmDialog、DataViewStatePanel、StatusBadge 契约已补，评审通过后转 `stable`。本表只做索引与分层，规则以契约文档为准。
## 字段与输入
| 组件 | 层 | 状态 | 用途 | 替代 | 契约 |
| --- | --- | --- | --- | --- | --- |
| TouchInput | crmwolf | removed | 旧触控输入 | InputField | — |
| InputField | crmwolf | candidate | 单行输入字段 | — | [输入](input.md#实现契约) |
| SelectField | crmwolf | candidate | 下拉选择字段 | — | [输入](input.md#实现契约) |
| TextareaField | crmwolf | candidate | 多行输入字段 | — | [输入](input.md#实现契约) |
| DateField | crmwolf | candidate | 日期字段 | — | [输入](input.md#实现契约) |
| CheckboxField | crmwolf | candidate | 复选字段 | — | [输入](input.md#实现契约) |
| MultiSelectField | crmwolf | candidate | 多选字段 | — | [输入](input.md#实现契约) |
| SegmentedChoiceControl | crmwolf | candidate | 分段单选；可带说明行、分组、逐项禁用与多选 | — | [助手页](../patterns/assistant-page.md#选项) |
| ProductIntentPicker | crmwolf | candidate | 产品意向选择 | — | 待补 |
| SelectionSummary | crmwolf | candidate | 已选项摘要 | — | 待补 |
| SearchableSelectField | crmwolf | candidate | 可搜索选择字段 | — | [输入](input.md#实现契约) |
| IndustryHierarchySelectField | crmwolf | candidate | 行业层级选择 | — | 待补 |
| FieldHelpTip | crmwolf | candidate | 字段内联帮助提示 | — | 待补 |
| FormCollapsibleSection | crmwolf | candidate | 可折叠表单分组 | — | 待补 |
## 导航

| 组件 | 层 | 状态 | 用途 | 替代 | 契约 |
| --- | --- | --- | --- | --- | --- |
| ContextTabs | crmwolf | candidate | 上下文标签页 | — | [标签页](tabs.md) |
| DetailContextHeader | crmwolf | candidate | 详情上下文头部 | — | 待补 |
| DetailContextHost | crmwolf | candidate | 详情上下文容器 | — | 待补 |
| TopBarTabs | crmwolf | candidate | 顶部栏标签页 | — | [标签页](tabs.md) |
## 数据展示

| 组件 | 层 | 状态 | 用途 | 替代 | 契约 |
| --- | --- | --- | --- | --- | --- |
| DataTable | crmwolf | candidate | 数据表格 | — | [表格](table.md#实现契约) |
| DataTableSearch | crmwolf | candidate | 表格搜索 | — | 待补 |
| DataTableExportDialog | crmwolf | candidate | 表格导出 | — | 待补 |
| DataTableSummaryRow | crmwolf | candidate | 表格底部全量汇总行（吸底 + 点击列切换指标） | — | 待补 |
| MobileListSummaryBar | crmwolf | candidate | 移动端列表顶部全量汇总条 | — | 待补 |
| InlineEditCell、BatchActionBar | crmwolf | candidate | 桌面端安全白名单行内即改单元格；底部居中悬浮深色胶囊批量操作栏 | — | 待补 |
| TableToolbarButton | crmwolf | candidate | 表格工具栏按钮 | — | 待补 |
| TableToolbarBuilderPanel | crmwolf | candidate | 工具栏配置面板 | — | 待补 |
| TableRowActions | crmwolf | candidate | 行操作 | — | 待补 |
| DesktopTableRowActions | crmwolf | candidate | 宽视口行操作 | — | 待补 |
| ListFilterPopover | crmwolf | candidate | 列表筛选 | — | 待补 |
| ListSortPopover | crmwolf | candidate | 列表排序 | — | 待补 |
| ColumnConfigPopover | crmwolf | candidate | 列配置 | — | 待补 |
| ListDisplayModeSwitcher | crmwolf | candidate | 列表/看板模式切换 | — | 待补 |
| ListViewStateSummary、ListAdvancedTools | crmwolf | candidate | 无框筛选/排序激活状态条；列表高级工具容器 | — | 待补 |
| TableRowContextMenuContent | crmwolf | candidate | 表格行右键与 Shift+F10 菜单 | — | 待补 |
| MultiSelect | crmwolf | candidate | 多选 | — | 待补 |
| ListCard | crmwolf | restricted | 列表卡片（仅非抽屉页面；详情抽屉内改用行型库） | DetailRowList | [列表卡片](list-card.md) |
| AmountText | crmwolf | candidate | 金额文本 | — | 待补 |
| CopyableText | crmwolf | candidate | 可复制文本 | — | 待补 |
| FileAttachment | crmwolf | candidate | 附件 | — | 待补 |
| FilePreviewDialog | crmwolf | candidate | 文件预览 | — | 待补 |
| HoverInfo | crmwolf | candidate | 悬停说明 | — | 待补 |
| StatusBadge | crmwolf | candidate | 业务状态 | — | [状态徽标](status-badge.md) |
| ApprovalStatusBadge | crmwolf | candidate | 审批状态（带图标） | — | [状态徽标](status-badge.md) |
| DetailSheet | ui | candidate | 详情抽屉（`ui/detail-sheet`），页面可直接使用 | `ui/sheet` | [详情抽屉](detail-sheet.md) |
| DetailSheetHead、DetailHero、DetailInfoStrip、DetailSplitSheet、DetailSplitHeader、EntryRow、EntryRecordRow、PaperList、DetailGroup、DetailRowList、PersonRow、EntityRow、PlanRow、FileRow、EventRow、EnvRow、RelationRow、ProgressDots、TitleCard、SpecTable、InfoRow | ui | candidate | 纸面抽屉骨架（单栏 + 两级并排）、入口行、纸面清单与行型库（`ui/detail-sheet`） | DetailColumns（两等栏容器，已删除）、DetailSheetSectionCard、抽屉内 ListCard | [纸面骨架与行型库](detail-sheet-rows.md) |
| MobileMonogram、MobileStatusDot、MobileAttributeCard、MobileInfiniteSentinel | crmwolf | candidate | 仅窄视口：软渐变首字头像 / 单焦点状态圆点 / 详情属性卡片 / 无限滚动哨兵 | — | 待补 |
## 反馈

| 组件 | 层 | 状态 | 用途 | 替代 | 契约 |
| --- | --- | --- | --- | --- | --- |
| DataViewStatePanel | crmwolf | candidate | 空、错、加载状态（三层密度规范：`default` / `compact`） | 手写状态块、EmptyState | [状态面板](data-view-state-panel.md) |
| ErrorState | crmwolf | candidate | 错误、无权限状态块（Error ≠ Empty，不得用 `ui/empty` 替代） | `<Empty>` 错误误用 | [状态面板](data-view-state-panel.md#使用约束) |
| LoadingSkeleton | crmwolf | candidate | 加载骨架 | — | 待补 |
| LiveRegion | crmwolf | candidate | 读屏播报 | — | 待补 |
| ConfirmDialog | crmwolf | candidate | 确认操作 | 原生 `confirm()` | [确认对话框](confirm-dialog.md) |
| RenameDialog | crmwolf | candidate | 重命名 | — | 待补 |
| SaveViewDialog | crmwolf | candidate | 保存自定义视图弹窗（支持个人/团队共享范围） | — | 待补 |
| FormErrorSummary | crmwolf | candidate | 表单错误汇总 | — | 待补 |
| FeedbackAlert | crmwolf | candidate | 语义内联反馈提示 | — | 待补 |
## 业务组合

| 组件 | 层 | 状态 | 用途 | 替代 | 契约 |
| --- | --- | --- | --- | --- | --- |
| AgentUIMessage、AgentUIInteractionBlock、AgentUICompactTaskList、AgentUIProcessBlock | 业务组合 | candidate | 助手页：消息分发、待办卡片、选项、表单、执行过程 | — | [助手页](../patterns/assistant-page.md) |
| AgentUIBanner、AgentUITextBlock、AgentUINoticeBlock、AgentUIErrorBlock、AgentUIActionResultBlock、AgentUITableBlock、AgentUIEntityListBlock、AgentUIEntityCardBlock、AgentUIMetricGroupBlock、AgentUITimelineBlock、AgentUIPaginationBlock、AgentUIActionBar | 业务组合 | candidate | 助手页：反馈条、文本与数据块 | — | [助手页](../patterns/assistant-page.md) |
| AgentUIProcessCallDetail | 业务组合 | candidate | 助手页：过程块步骤展开后的调用详情（来源 / 条件 / 命中 / 耗时 / 结果） | 手写调用明细 | [助手页](../patterns/assistant-page.md) |
| AssistantMessageActions | 业务组合 | candidate | 助手页：只读回答下方的操作行（有用 / 没用 / 复制 / 重新回答 / 编辑重问 / 这一轮的记录） | 宿主内联操作行 | [助手页](../patterns/assistant-page.md) |
| AssistantTurnTraceSheet、AssistantTraceStepList | 业务组合 | candidate | 助手页：「这一轮的记录」右侧抽屉与每一步、每次调用的行列表 | 直接引用 `ui/sheet` | [助手页](../patterns/assistant-page.md) · [详情抽屉](detail-sheet.md) |
## 受限原件

| 原件 | 状态 | 页面改用 |
| --- | --- | --- |
| `ui/alert-dialog` | restricted | [确认对话框](confirm-dialog.md)的 `confirm*` 函数 |
| `ui/sheet` | restricted | DetailSheet（`ui/detail-sheet`） |
| `ui/table` | removed | DataTable |
| `ui/form` | restricted | [`*Field` 系列](input.md#实现契约) |
## 已知问题
- `crmwolf/index.ts` 导出通用 crmwolf 组件；`ui` 原件从 `@/components/ui/*` 直接引用；`crmwolf/chart/*` 为图表分析专用原语，按需直接引用。
## 删除清单
以下组件已在阶段 3 与纸面抽屉改造后删除（状态 `removed`），删除前已确认无动态导入与全局注册；不得重新引入。crmwolf：TouchInput、TouchCard。ui：`app-drawer`、`toggle-group`、`table`、`drawer`、`bubble`、`message`、`message-scroller`、`combobox/ComboboxEmpty`、`DetailSheetSectionCard`。业务组件：CustomerDetailSidebar、HoverPreviewTooltip、`panels/PaymentRecordsPanel`、BusinessJourneyListTools、`agent/CRMAgentChat`（已由销售助手替代）。
