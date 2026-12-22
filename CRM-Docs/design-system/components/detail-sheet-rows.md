# 纸面抽屉骨架与行型库

- **用途：**规定详情抽屉的纸面骨架（顶栏、信息条、单栏分组、入口清单、纸面清单）与行型库的选型规则。
- **适用范围：**`CRM-Client/src/components/ui/detail-sheet`；所有页面级详情抽屉、内嵌详情面板与审批中心/客户追踪的详情区。
- **权威性：**本主题是抽屉骨架与行型的唯一事实来源；外壳分档见[浮层表面](overlay.md)，抽屉契约见[详情抽屉](detail-sheet.md)，数值见[令牌数值](../foundations/token-values.md#间距与布局)。
- **相关规范：**[组件索引](README.md) · [组件选型](registry.md) · [详情抽屉](detail-sheet.md) · [列表卡片](list-card.md) · [详情页](../patterns/detail-page.md) · [令牌数值](../foundations/token-values.md)

## 骨架顺序（固定）

抽屉本体是**唯一白卡**；正文自上而下只有四段，顺序不得调换：

1. `DetailSheetHead` → `DetailHero`：圆形首字头像 + 名称（标题档）+ 状态徽标 + 等宽编号；事实行只放编号与客户，由 `facts` 数组给出；`#journey` 槽放「所属旅程 ›」链接；右侧至多一个 `DetailSheetKpiBox`（无盒子，KPI 数值档）。抽屉级动作（「问助手」）不放顶栏，放关闭行（`DetailSheetBar`）行尾。
2. `DetailInfoStrip`：4 格等分，标签 `text-caption`、值 `text-body-strong`、次行 `text-caption`；格间发丝线；至多一格带进度条（`progress`）。容器或视口变窄时 2 × 2。
3. 自己的信息：`DetailFieldTable` 两列字段表（见下）；客户页此处是入口清单（`EntryRow`），交易单据是字段表。
4. 记录（附件、回款记录、变更记录、凭证、发票文件、阶段进度……有才出现）→ 档案（属性走字段表；创建人 / 创建时间 / 最后修改 收成 `DetailRecordMeta` 一行）→ 抽屉底栏由宿主提供。

**纵向间距全系统一个尺度**：正文段与段之间（信息条 → 第一个分组 / 阶段细轨 / 入口清单、清单 → 审批进度、分组 → 审批中心的事件行）是一个段落间距（桌面 `$space-6`，手机沿用 `$space-4`，数值见[令牌数值](../foundations/token-values.md#间距与布局)）；分组之间靠 DetailGroup 自带的下内边距 + 发丝线 + 上内边距（各 `$space-3`），所以上一段内容的底边到下一组标题顶边始终等于段落间距；记录信息行紧跟分组时不再加上边距（分组已有下内边距），紧跟字段表时传 `offset`；不渲染零高度的占位元素去占 flex gap（刷新进度条不显示时整个锚点不渲染）。

正文只有**一栏**：原 `DetailColumns` 两栏容器已退役，分组自上而下排列。骨架按**容器宽度**收列（容器查询），所以同一套原语嵌在并排右栏或审批中心这类窄面板里也能自适应；顶栏的徽标与编号在放不下时换到标题下一行。并排断点为宽视口 1280 起（`SPLIT_DRAWER_QUERY`，数值见[令牌数值](../foundations/token-values.md#间距与布局)），768–1279 原地替换，`< $bp-sm` 保持整块替换。

`DetailGroup` 是唯一的组容器：桌面标题 `text-body` 字重 600 + 内联 `· N` 计数（`text-caption` 500 次要色）+ 可选图标/帮助，右侧 `--control-h-sm` 图标按钮（`#action`，`Button size="icon-sm"` + Tooltip「添加××」）；组间发丝线；**不得**再给组套卡片、边框或阴影。`contained` 变体（`--surface-inset`）只用于移动端面板行与设置页只读块；桌面与移动共用的面板分组设 `mobileCard`，窄视口回到旧子面板卡片皮肤（标题入卡、计数胶囊、隐藏文字按钮）。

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
| 客户信息右栏的全部清单（授权 / 联系人 / 团队成员 / 开票信息 / 交易主体 / 部署环境 / 关联客户） | `PaperList` | 同一种表结构：列名行 + 按列对齐的行（不是卡片、行无圆角）；抬头只有「标题 · N」+「＋」（面板不再画同名分组标题）；行尾操作悬停或聚焦才出现；可复制的长值（税号、账号、地址）单行省略；授权行点开原地展开申请记录（`expandedId` + `#row-expand`）；还没有 + 能添加的入口行整行 = 添加（`addOnly`，不画箭头，点了直接弹添加框、不开空清单） |
| 审批节点（所有单据抽屉、业务旅程、回款计划、审批中心） | `ProgressDots` | 只读进度点「提交申请 › 节点 · 通过 / 驳回 › 当前节点」，最近一次驳回的理由单独一行红字；审批中心详情在进度点下面再铺纸面事件行（`ApprovalRecordRows`：时间两行 + 标题 + 署名 / 理由），操作按钮仍在组内。桌面不再用竖向步骤条，`ApprovalProcessStepper` 只留在手机卡片里 |
| 采购阶段进度（商机 / 业务旅程） | `OpportunityStageStepper`（嵌入形态） | 一根细轨：小圆节点 + `text-caption` 阶段名（尺寸见[令牌数值](../foundations/token-values.md#间距与布局)），已过黑色、当前品牌色、未到空心；不显示百分比，推进在底栏 |
| 入口（客户信息的授权/联系人/成员…、旅程页签的每条旅程、旅程里的商机/合同/回款计划/发票/授权） | `EntryRow` | `--control-h-md` 图标底块 + 名称 `text-body` 600 + 一句摘要 `text-body` 400 次要色（空写「还没有」）+ 行尾 `--control-h-sm`「＋」（`addable` + `addLabel`，无权限不传）+ 箭头；名称列宽见[令牌数值](../foundations/token-values.md#间距与布局)，`layout="flow"` 用于名称很长的旅程行；`interactive` 整行 `role=button`，Enter/Space 打开；`highlighted` 为右栏已打开的那一行（带记录块的入口行不用：展开 ≠ 选中，见下）；有自己的一串记录时给 `expandable` + `#records`，整行是原地展开开关（`aria-expanded`，箭头朝右 ↔ 朝下；展开时摘要换成 `countLabel`「N 份」），展开块随内容撑开 ≤ 200ms 只动高度，收起时块内 `inert`；焦点在块内按 Esc 先收起、焦点回行；`addOnly`：还没有 + 能添加时整行 = 添加，保留「＋」不画箭头 |
| 入口行展开块里的记录（旅程的合同 / 回款计划 / 发票 / 授权） | `EntryRecordRow` | `--entry-record-h` 行：`--entry-record-icon` 小图标片 + 名称 `text-body` 500 + 右侧灰字「编号 · 金额」+ 状态文字（按语义色 `data-tone`，不用徽标）+ 箭头（与入口行箭头同一列）；不套框、不缩进、行间不画线；`highlighted` 为右栏正打开的那条；`#actions` 悬停或聚焦才出现并顶替灰字与状态 |

入口行的两种状态分开（同 Finder / VS Code / Notion）：**展开**只是箭头转向 + 子项可见，入口行不铺任何底色；**选中**只有一行——开在右栏的那条记录行（`--wash-selected`）。所以点开一条记录后父子不会一起亮，再展开别的入口行时旧入口收起、不留底色。只有 1 份记录的入口行点行直接换右栏，它自己就是那条记录，才用选中底色。

旅程详情的 合同 / 回款计划 / 发票 / 授权 入口行（v3 图 86–92，方案 A）：≥ 2 份点行原地向下展开记录行（不是下拉浮层：没有遮罩，把下面的入口行整体推开；同一时间只展开一个入口行，最多 8 行超过在块内滚动；入口行底部一条发丝线，记录行与入口行同宽同列同底色）；展开块里点一条换右栏，路径末段是记录名（合同名 / 期次 / 发票号 / 申请编号）；只有 1 份点行直接换右栏；还没有则整行可点 = 添加（没有箭头）；无权限不可点、没有「＋」。「‹」回旅程时展开块保留、那行 `--wash-selected` 高亮；换到别的旅程全部收起。加载超过 300ms 才出两行骨架；失败一行「加载失败」+「重试」（描边），入口行不收起。

旅程详情的「档案」入口行展开的是字段表 + 记录信息行（默认收起）：展开块与入口行同一条左右边线（入口行左右各留同样的内边距，字段表不从行底下伸出去），上面留一行空；字段的规则见下文「字段展示」。

`PaperList` 是右栏清单：一行列名（`--control-h-lg` 高，`text-caption` 600 muted）+ 按同样列对齐的行（行高见[令牌数值](../foundations/token-values.md#间距与布局)），发丝线分隔（直线、与列名行同宽）；行不带圆角，悬停底是一条平直的带子、上下边就是发丝线，列宽由 `columns[].width` 给出，不用 DataTable；整行可点时 `role=button`，行内编辑/更多悬停或聚焦才出现；空清单中间留白，添加靠抬头的「＋」（抬头一级的图标按钮是 `--control-h-md`）。

`DetailRowList` 是行型集合容器：`role="list"`、整行可点（`rowInteractive`）时进入键盘可达、超过 `collapse`（默认 4）折叠为「还有 N 个」、空态用紧凑 `Empty`。窄视口行操作收进「···」菜单（`rowActions`）。行内容是行型原语时经 `#itemMain` 放入并开启 `plainRows`：桌面由行型承担内边距与悬停底，列表只提供结构；纯文本行不开启。

行内操作统一为小号图标按钮（尺寸见[令牌数值](../foundations/token-values.md#间距与布局)，`aria-label` 必填），放在行型的 `#actions`；静息隐藏，行悬停或内部任一元素聚焦（`focus-within`）时显现，无悬停设备常显。文字按钮放分组右侧（`actionLabel`）或抽屉底栏，不得塞进行内操作。

## 字段展示

- 属性对（标签 + 值）用 `DetailFieldTable`：两列键值表，标签 `text-caption` 400 次要色、固定列宽（见[令牌数值](../foundations/token-values.md#间距与布局)），值 `text-body` 400 前景色 `tabular-nums`，**长值换行不截断**（时间、公司名、地址都看得全）；行高、行间发丝线与收成一列的断点见令牌数值；`wide` 项独占一行；值为空写灰色 `-`；日期时间统一 `YYYY-MM-DD HH:mm`，不用等宽字体。`SpecTable` 只剩两种：单列清单（标签固定列宽，值可换行）与商品明细的 `:columns="3"`。
- 记录信息行 `DetailRecordMeta`：字段表底下一行小字——`record-meta__who` 包头像 + 姓名（前景色 500，主信息），其后「创建 · 时间」「最后修改 时间」灰字（次信息），分段用 `record-meta__sep`；单据抽屉里不再有只有三格的「档案」分组。
- 不可枚举的长文本行用 `DetailInfoStrip` 或 `InfoRow`；`InfoRow` 的 `tax` 变体承载税号等可复制值，`mini` 变体带顶部分隔线。
- 电话、邮箱、税号、编号在桌面端一律 `CopyableText`（品牌色 + 虚线下划线 + Toast，**不带复制图标**）；**桌面不得出现 `tel:` 链接**，拨号只在窄视口保留。
- 抽屉内唯一的盒子是 `TitleCard`（`--surface-inset`，无边框无阴影），承载开票抬头这类「信息块」；其余区块不得加盒子。

## 使用约束

- 骨架原语位于 `ui` 层，不得引用 `crmwolf/**`：`CopyableText`、`AmountText`、`StatusBadge`、`PersonAvatar`、`FieldHelpTip`、刷新条与业务动作类型一律由宿主经插槽传入。
- 抽屉内不再使用 `ListCard` 与 `DetailSheetSectionCard`；`ListCard` 仅保留给完整列表页等非抽屉场景，见[列表卡片](list-card.md)。
- 同一抽屉内的信息条格数固定 4；数据缺失时删除该格，不得留空值占位或用假数据补齐。
- 颜色只表达「好 / 需关注 / 坏」：阶段、类型不配色；时间线的旅程标签是中性胶囊（白底 + 发丝线 + 地图图标），`--chart-*` 只用于图表。

[返回组件契约](README.md)
