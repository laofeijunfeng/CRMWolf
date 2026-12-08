# 详情抽屉

- **用途：**规定页面级详情、编辑抽屉的唯一承载组件与组合方式。
- **适用范围：**components 领域；`CRM-Client/src/components/ui/detail-sheet` 及所有页面级右侧抽屉。
- **权威性：**本主题是 DetailSheet 的实现契约；任务边界与焦点规则由[模态框与抽屉](modal-sheet.md)拥有，外壳分档由[浮层表面](overlay.md)拥有。
- **相关规范：**[组件索引](README.md) · [组件选型](registry.md) · [模态框与抽屉](modal-sheet.md) · [浮层表面](overlay.md) · [详情页](../patterns/detail-page.md) · [响应式与移动端](../foundations/responsive-mobile.md)

## 导出

`ui/detail-sheet` 导出 DetailSheet、DetailSheetContent、DetailSheetSurface、DetailSheetHeader、DetailSheetTitle、DetailSheetDescription、DetailSheetFooter，以及桌面端详情内容原件 DetailSheetKpiBox、DetailSheetFieldGrid、DetailSheetField、DetailSheetSectionCard、DetailSheetSkeleton。页面可直接引用；`ui/sheet` 为受限原件，页面不得直接导入，见[受限原件](registry.md#受限原件)。

## 组件

- **DetailSheetSurface：**推荐入口。`open` + `update:open` 受控；`embedded` 为真时不渲染抽屉，直接在当前容器内铺满内容（用于详情页内嵌同一份内容）；`elevated` 用于叠在其他浮层之上；`title` 为抽屉提供无障碍名称（渲染为隐藏的 DetailSheetTitle），内容未自带 DetailSheetTitle 时必须传入——可内嵌的内容不得直接使用 DetailSheetTitle，因其依赖 Dialog 上下文。默认插槽承载内容。
- **DetailSheetContent：**桌面端右侧悬浮圆角抽屉，使用 `--card` 表面、视口四周留白、`--radius-xl` 圆角、`--border` 描边与 `--shadow-3` 阴影，搭配 `--scrim-sheet` 轻透遮罩；宽度为视口四分之三并设上限。窄视口全屏并使用动态视口高度、避开安全区域；内边距为 0，由内容自行排布。`elevated` 同上。
- **Header / Title / Description / Footer：**与 Sheet 同构；标题字号见[令牌数值](../foundations/token-values.md#控件与版式)的浮层标题。
- **DetailSheetKpiBox：**桌面端顶栏右侧指标盒（仅用于合同、商机、业务旅程、回款计划、回款记录、线索等带核心金额/概率指标的抽屉）；内置等宽数字（`tabular-nums`）与语义色档位（`default` / `brand` / `warning` / `success` / `danger`）。
- **DetailSheetSectionCard：**统一白底卡片容器（`--card`、`--border`、`--shadow-1`），带 `border-b` 卡片头与 `$space-4` 内边距；审批流、提示横幅与附件区亦应包裹在标准卡片内。
- **DetailSheetFieldGrid / DetailSheetField：**桌面端 4 列（低于 `$bp-md` 降为 2 列，备注/长文本 `wide` 通栏）属性网格；每项标签固定线性图标 + 辅助字号 `text-muted-foreground`，字段值固定正文字号 `font-medium text-foreground` 且自然换行，数字/金额/日期/编码/电话/百分比统一 `tabular-nums`（编码/税号/账号叠加 `font-mono`）。
- **DetailSheetSkeleton：**卡片化加载骨架屏，替代裸加载文案与 CSS 旋转器；错误态使用居中错误卡片并附带 `RefreshCw` 图标的重试按钮。

## 使用约束

- 页面不得覆盖抽屉宽度、圆角、阴影或层级；不使用 Dialog 的 `size` 档位。
- 内容区内部滚动，页面背景不得横向滚动。
- 抽屉内的编辑在关闭前有未保存内容时调用 `confirmDiscardChanges('close')`，见[确认对话框](confirm-dialog.md)。
- 同一对象的详情只走一条抽屉轨道，不叠第二层详情抽屉。
- 桌面端顶栏统一圆形首字头像 + 浮层标题（不截断换行）+ 状态/类型徽标 + 底部分隔线；存在页签（如客户详情）时置于顶栏首行下方。
- 桌面端主体统一 `$space-6` 内边距与 `$space-6` 卡片间距；底栏严格遵循「实体级操作归底栏，子项创建归子卡片头部」的分工：单任务区至多 1 个黑色主按钮（Primary），仅用于核心状态流转或保存提交（如提交审批、保存、转化、赢单），辅助实体操作（如编辑、复制）统一使用 `variant="outline"`，子项创建入口不得在桌面端底栏与子卡片头部重复出现。
- 当桌面端底栏无可用操作时隐藏 `DetailSheetFooter`，不得渲染空白底栏；移动端（`< $bp-sm`）保留顶栏 `DetailSheetAddMenu` 与底部吸底操作栏作为保底入口。
- 详情抽屉内禁止使用浏览器原生 `title` 属性承载业务提示或风险说明，必须统一使用系统 `Tooltip` 组件（`ui/tooltip`），确保桌面悬停与键盘聚焦（`Tab`）均可触发且视觉一致。

[返回组件契约](README.md)
