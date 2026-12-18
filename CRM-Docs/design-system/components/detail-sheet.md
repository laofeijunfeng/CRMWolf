# 详情抽屉

- **用途：**规定页面级详情、编辑抽屉的唯一承载组件与组合方式。
- **适用范围：**components 领域；`CRM-Client/src/components/ui/detail-sheet` 及所有页面级右侧抽屉。
- **权威性：**本主题是 DetailSheet 的实现契约；任务边界与焦点规则由[模态框与抽屉](modal-sheet.md)拥有，外壳分档由[浮层表面](overlay.md)拥有。
- **相关规范：**[组件索引](README.md) · [组件选型](registry.md) · [纸面骨架与行型库](detail-sheet-rows.md) · [模态框与抽屉](modal-sheet.md) · [浮层表面](overlay.md) · [详情页](../patterns/detail-page.md) · [响应式与移动端](../foundations/responsive-mobile.md)

## 导出

`ui/detail-sheet` 导出 DetailSheet、DetailSheetContent、DetailSheetSurface、DetailSheetHeader、DetailSheetTitle、DetailSheetDescription、DetailSheetFooter，以及纸面骨架原件 DetailSheetHead、DetailHero、DetailInfoStrip、DetailColumns、DetailGroup、DetailRowList、DetailSheetKpiBox、DetailSheetSkeleton 与行型库（PersonRow、EntityRow、PlanRow、FileRow、EventRow、EnvRow、RelationRow、ProgressDots、TitleCard、SpecTable、InfoRow）。页面可直接引用；`ui/sheet` 为受限原件，页面不得直接导入，见[受限原件](registry.md#受限原件)。

## 组件

- **DetailSheetSurface：**推荐入口。`open` + `update:open` 受控；`embedded` 为真时不渲染抽屉，直接在当前容器内铺满内容（用于详情页内嵌同一份内容）；`elevated` 用于叠在其他浮层之上；`title` 为抽屉提供无障碍名称（渲染为隐藏的 DetailSheetTitle），内容未自带 DetailSheetTitle 时必须传入——可内嵌的内容不得直接使用 DetailSheetTitle，因其依赖 Dialog 上下文。默认插槽承载内容。
- **DetailSheetContent：**桌面端右侧悬浮圆角抽屉，使用 `--card` 表面、视口四周留白、`--radius-xl` 圆角、`--hairline` 描边与 `--shadow-3` 阴影，搭配 `--scrim-sheet` 轻透遮罩；宽度为视口四分之三并设上限。窄视口全屏并使用动态视口高度、避开安全区域；内边距为 0，由内容自行排布。`elevated` 同上。
- **Header / Title / Description / Footer：**与 Sheet 同构；标题字号见[令牌数值](../foundations/token-values.md#控件与版式)的浮层标题。
- **DetailSheetHead / DetailHero：**桌面端顶栏。Head 提供 `$space-6` 内边距与底部分隔线，`< $bp-sm` 整块隐藏；Hero 为圆形首字头像 + 浮层标题档名称 + 徽标 + 等宽编号 + 事实行，右侧至多一个 KPI。属性、编号与状态的具体内容由宿主经插槽给出。
- **DetailInfoStrip：**4 格等分信息条（标签 `text-caption`、值 `text-body-strong`、次行 `text-caption`），格间发丝线，至多一格带进度条；窄视口 2 列。
- **DetailColumns / DetailGroup / DetailRowList：**两等栏容器（窄视口单列）、小标题 + 内联计数 + 发丝线的分组容器、行型集合容器（折叠「还有 N 个」、整行可点、行操作悬停显现）。详见[纸面骨架与行型库](detail-sheet-rows.md)。
- **DetailSheetKpiBox：**顶栏右侧指标（仅用于合同、商机、业务旅程、回款计划、回款记录、线索等带核心金额/概率指标的抽屉）；无盒子，KPI 数值档等宽数字，档位 `default` / `brand` / `warning` / `success` / `danger`。
- **DetailSheetFieldGrid / DetailSheetField：**旧属性网格，仅用于尚未改版的内嵌面板；新桌面详情一律用 `SpecTable` 或行型库。
- **DetailSheetSkeleton：**纸面骨架加载屏，替代裸加载文案与 CSS 旋转器；错误态使用居中错误块并附带 `RefreshCw` 图标的重试按钮。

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
