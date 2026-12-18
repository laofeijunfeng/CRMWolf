# 纸面抽屉骨架与行型库

- **用途：**规定详情抽屉的纸面骨架（顶栏、信息条、两栏分组）与行型库的选型规则。
- **适用范围：**`CRM-Client/src/components/ui/detail-sheet`；所有页面级详情抽屉、内嵌详情面板与审批中心/客户追踪的详情区。
- **权威性：**本主题是抽屉骨架与行型的唯一事实来源；外壳分档见[浮层表面](overlay.md)，抽屉契约见[详情抽屉](detail-sheet.md)，数值见[令牌数值](../foundations/token-values.md#间距与布局)。
- **相关规范：**[组件索引](README.md) · [组件选型](registry.md) · [详情抽屉](detail-sheet.md) · [列表卡片](list-card.md) · [详情页](../patterns/detail-page.md) · [令牌数值](../foundations/token-values.md)

## 骨架顺序（固定）

抽屉本体是**唯一白卡**；正文自上而下只有四段，顺序不得调换：

1. `DetailSheetHead` → `DetailHero`：圆形首字头像 + 名称（标题档）+ 状态徽标 + 等宽编号；事实行（客户、编号、日期等）由 `facts` 数组给出，分隔点由组件生成；右侧至多一个 `DetailSheetKpiBox`（无盒子，KPI 数值档）。`#stack` 槽放头像栈。
2. `DetailInfoStrip`：4 格等分，标签 `text-caption`、值 `text-body-strong`、次行 `text-caption`；格间发丝线；至多一格带进度条（`progress`）。容器或视口变窄时 2 列。
3. `DetailColumns`：`#main` / `#aside` 两等栏（间距见[令牌数值](../foundations/token-values.md#间距与布局)），容器或视口变窄时单列。
4. 组内行；抽屉底栏由宿主提供。

骨架按**容器宽度**收列（容器查询），所以同一套原语嵌在审批中心下钻这类窄面板里也能自适应；顶栏的徽标与编号在放不下时换到标题下一行。

`DetailGroup` 是唯一的组容器：小标题 `text-caption` 字重 500 + 内联 `· N` 计数 + 可选图标/帮助，右侧文字按钮（`actionLabel` 或 `#action`）；组间发丝线；**不得**再给组套卡片、边框或阴影。`contained` 变体（`--surface-inset`）只用于移动端面板行与设置页只读块；桌面与移动共用的面板分组设 `mobileCard`，窄视口回到旧子面板卡片皮肤（标题入卡、计数胶囊、隐藏文字按钮）。

## 行型选型

| 场景 | 行型 | 关键信息 |
| --- | --- | --- |
| 人（联系人、成员、负责人） | `PersonRow` | 圆形首字头像；名称 `text-body` 字重 500；职位/角色次行；电话、邮箱用 `CopyableText` 放 `trailing` |
| 实体（商机、合同、旅程、回款、发票、产品） | `EntityRow` | 名称可点（`interactive` 渲染 `.detail-entity-link`）；`sub` 次行；金额走 `#amount`（`AmountText`）；状态走 `#badges`（`StatusBadge`） |
| 回款/收款计划 | `PlanRow` | 期次序号、名称、日期、金额、状态五列 |
| 文件与附件 | `FileRow` | 文件名 + 元信息（大小、上传人、时间）；操作用 `#actions` |
| 时间线事件、跟进记录 | `EventRow` | 时间、标题、正文摘要 |
| 部署环境 | `EnvRow` | 名称、地址（等宽）、环境标记 |
| 关联客户、交易主体 | `RelationRow` | 名称 + 城市/抬头数等元信息 |
| 审批节点 | `ProgressDots` | 只读进度点；需要可交互流程用 `ApprovalProcessStepper` |

`DetailRowList` 是行型集合容器：`role="list"`、整行可点（`rowInteractive`）时进入键盘可达、超过 `collapse`（默认 4）折叠为「还有 N 个」、空态用紧凑 `Empty`。窄视口行操作收进「···」菜单（`rowActions`）。行内容是行型原语时经 `#itemMain` 放入并开启 `plainRows`：桌面由行型承担内边距与悬停底，列表只提供结构；纯文本行不开启。

行内操作统一为小号图标按钮（尺寸见[令牌数值](../foundations/token-values.md#间距与布局)，`aria-label` 必填），放在行型的 `#actions`；静息隐藏，行悬停或内部任一元素聚焦（`focus-within`）时显现，无悬停设备常显。文字按钮放分组右侧（`actionLabel`）或抽屉底栏，不得塞进行内操作。

## 字段展示

- 属性对（标签 + 值）用 `SpecTable`：默认单列（标签固定列宽见[令牌数值](../foundations/token-values.md#间距与布局)，值可换行），商品明细用 `columns="3"`。
- 不可枚举的长文本行用 `DetailInfoStrip` 或 `InfoRow`；`InfoRow` 的 `tax` 变体承载税号等可复制值，`mini` 变体带顶部分隔线。
- 电话、邮箱、税号、编号在桌面端一律 `CopyableText`（主色 + 虚线 + 复制图标 + Toast）；**桌面不得出现 `tel:` 链接**，拨号只在窄视口保留。
- 抽屉内唯一的盒子是 `TitleCard`（`--surface-inset`，无边框无阴影），承载开票抬头这类「信息块」；其余区块不得加盒子。

## 使用约束

- 骨架原语位于 `ui` 层，不得引用 `crmwolf/**`：`CopyableText`、`AmountText`、`StatusBadge`、`PersonAvatar`、`FieldHelpTip`、刷新条与业务动作类型一律由宿主经插槽传入。
- 抽屉内不再使用 `ListCard` 与 `DetailSheetSectionCard`；`ListCard` 仅保留给完整列表页等非抽屉场景，见[列表卡片](list-card.md)。
- 同一抽屉内的信息条格数固定 4；数据缺失时删除该格，不得留空值占位或用假数据补齐。

[返回组件契约](README.md)
