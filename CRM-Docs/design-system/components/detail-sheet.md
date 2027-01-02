# 详情抽屉

- **用途：**规定页面级详情、编辑抽屉的唯一承载组件与组合方式，含两级并排（目录 + 焦点）。
- **适用范围：**components 领域；`CRM-Client/src/components/ui/detail-sheet` 及所有页面级右侧抽屉。
- **权威性：**本主题是 DetailSheet 的实现契约；任务边界与焦点规则由[模态框与抽屉](modal-sheet.md)拥有，外壳分档由[浮层表面](overlay.md)拥有。
- **相关规范：**[组件索引](README.md) · [组件选型](registry.md) · [抽屉骨架与记录行](detail-sheet-rows.md) · [模态框与抽屉](modal-sheet.md) · [浮层表面](overlay.md) · [详情页](../patterns/detail-page.md) · [响应式与移动端](../foundations/responsive-mobile.md)

## 导出

`ui/detail-sheet` 导出外壳 DetailSheet、DetailSheetContent、DetailSheetSurface、DetailSheetHeader、DetailSheetTitle、DetailSheetDescription、DetailSheetFooter、DetailSheetBar，骨架 DetailSheetHead、DetailHero、DetailSheetKpiBox、DetailInfoStrip、DetailSheetCanvas、DetailGroup、DetailSheetSkeleton，卡内内容 DetailRowList、DetailRecordRow、DetailMoreBar、DetailIconButton、DetailFieldTable、DetailRecordMeta、ProgressDots、StageSegments、SpecTable，以及并排容器 DetailSplitSheet、DetailSplitHeader、PaperList。页面可直接引用；`ui/sheet` 为受限原件，页面不得直接导入，见[受限原件](registry.md#受限原件)。

## 组件

- **DetailSheetSurface：**推荐入口。`open` + `update:open` 受控；`embedded` 为真时不渲染抽屉，直接在当前容器内铺满内容（用于详情页内嵌同一份内容）；`elevated` 用于叠在其他浮层之上；`title` 为抽屉提供无障碍名称（渲染为隐藏的 DetailSheetTitle），内容未自带 DetailSheetTitle 时必须传入——可内嵌的内容不得直接使用 DetailSheetTitle，因其依赖 Dialog 上下文。默认插槽承载内容。
- **DetailSheetContent：**桌面端右侧悬浮圆角抽屉，使用 `--card` 表面、视口四周留白、`--radius-xl` 圆角、`--hairline` 描边与 `--shadow-3` 阴影，搭配 `--scrim-sheet` 轻透遮罩；宽度为视口四分之三并设上限。窄视口全屏并使用动态视口高度、避开安全区域；内边距为 0，由内容自行排布。`elevated` 同上。
- **Header / Title / Description / Footer：**与 Sheet 同构；标题字号见[令牌数值](../foundations/token-values.md#控件与版式)的浮层标题。
- **DetailSheetBar：**桌面端抽屉的关闭行。行首「×」（`close-label` 写明关的是哪个抽屉，如「关闭合同详情」）关整张抽屉，行尾 `#extra` 放抽屉级动作（「问助手」这类原来在顶栏右上角的按钮），下面一条发丝线；与并排右栏的路径抬头同高同线（同用 DetailSplitHeader 的规格：`--control-h-md` 行首按钮、同一套内边距，行尾与顶栏内容同一条右边线）。单抽屉时它是抽屉第一行；并排宿主由 DetailSplitSheet 把它放在目录栏顶部（`bar-extra` 透传）。抽屉里只要有它，外壳右上角的「×」就不画，顶栏右侧也不再预留关闭位。`< $bp-sm` 不显示，走移动顶栏的「‹」与右上角圆形「×」。
- **DetailSheetHead / DetailHero：**桌面端顶栏，纯白。Head 提供 `$space-6` 内边距与底部分隔线（没有 DetailSheetBar 的抽屉右侧多留一段给外壳的「×」），`#tabs` 放通栏页签条，`< $bp-sm` 整块隐藏；Hero 为圆角头像片 + 浮层标题档名称 + 徽标，第二行是编号胶囊 + 事实；`#journey` 槽放交易单据的「所属旅程 ›」（一级打开时有，从旅程二级打开时没有）；`#kpi` 至多一个关键数字。顶栏右侧不放动作按钮（归关闭行）。客户详情顶栏不放关键数字。属性、编号与状态的具体内容由宿主经插槽给出。
- **DetailInfoStrip：**顶栏里的摘要托盘，浅灰圆角底、等宽一行（通常 4 格），标签 `text-caption`、值 `text-body-strong`、次行 `text-caption`，格间发丝线；容器窄时 2 列。
- **DetailSheetCanvas：**正文画布，抽屉里唯一的滚动区，轻灰底铺满；内容列挂 `sheet-canvas__body`。右栏的清单、阅读与笔记编辑不用它。
- **DetailGroup / DetailRowList / DetailRecordRow / DetailMoreBar / DetailIconButton：**画布上的独立白卡（卡头 + 正文；没有内容、加载中、加载失败压成卡头一行）、通栏行列表（最多露 2 条，其余原地展开）、唯一的记录行、折叠条、行尾图标按钮。详见[抽屉骨架与记录行](detail-sheet-rows.md)。
- **DetailFieldTable / DetailRecordMeta：**字段表与记录信息行。「标签 + 值」的属性一律用 DetailFieldTable：两列键值表，值换行不截断；创建人 / 创建时间 / 最后修改（发票多审批人 / 开票时间）不进表，收成画布上的一行小字 DetailRecordMeta。详见[字段展示](detail-sheet-rows.md#字段展示)。
- **ProgressDots / StageSegments：**审批流程轨；采购阶段的横向色块条（电脑端）。
- **DetailSplitSheet / DetailSplitHeader：**并排容器。`mode` 为 `single`（只渲染目录，自身透明；第一行是 DetailSheetBar）/ `split`（目录与焦点各 50%，同一块白底、中间一条发丝线；目录抬头是关闭行「×」关整个抽屉，焦点抬头 = 行首按钮 + 路径段 + `#focus-extra`，两条抬头同高、底线连成一条；**二级不画路径**——一级就在左边，右栏行首是「×」关闭右栏；只有三级下钻（二级看不见了）才画「‹ 一级 › 二级 › 三级」，两态都发 `back`，由宿主决定退哪层）/ `replace`（窄桌面原地替换：关闭行和焦点抬头并成一行「× 关整张 + ‹ 退回上一级」，行首永远是「‹」，二级同样不画路径，下钻了才画；目录看不见，它的 `bar-extra` 也不出现；其下焦点通栏占满）。整个详情又被放进别人的右栏时传 `hide-bar`，不再多画一条关闭行。目录插槽在三种模式下始终挂载，换模式不重建目录。单抽屉 ↔ 并排只动外壳的宽（右边距固定、左边缘往左长 / 往右收，`--duration-overlay`，宽与 `max-width` 一起过渡），右栏内容在纸内淡入 + 右移 `$space-6` 到位。`path` 段除当前段外可点，emits `back` / `navigate(index)` / `close`；只有一段时按标题渲染（清单 / 阅读抽屉在下钻的原地替换模式下）。宿主经 `useDetailSplitFocus` 持有焦点状态（模式、路径、`‹` `×` Esc 的退法、关右栏后焦点还原）；断点 `SPLIT_DRAWER_QUERY`（宽视口 1280 起，数值见[令牌数值](../foundations/token-values.md#间距与布局)）。
- **PaperList：**右栏白纸上的清单（列名行 + 对齐的行，不用 DataTable），见[右栏白纸](detail-sheet-rows.md#右栏白纸)。
- **DetailSheetKpiBox：**顶栏右侧指标（仅用于合同、商机、业务旅程、回款计划、回款记录、线索等带核心金额/概率指标的抽屉）；无盒子，`text-kpi` 档（前景色，不按语义着色）。
- **DetailSheetFieldGrid / DetailSheetField：**旧属性网格，只剩手机端在用；桌面详情一律用 `DetailFieldTable`。
- **DetailSheetSkeleton：**几张白卡形状的骨架屏，替代裸加载文案与 CSS 旋转器；错误态使用居中错误块并附带 `RefreshCw` 图标的重试按钮。

## 使用约束

- 页面不得覆盖抽屉宽度、圆角、阴影或层级；不使用 Dialog 的 `size` 档位。
- 内容区内部滚动，页面背景不得横向滚动。
- 抽屉内的编辑在关闭前有未保存内容时调用 `confirmDiscardChanges('close')`，见[确认对话框](confirm-dialog.md)。
- **一级打开 › 二级并排 › 三级下钻，层级相对入口**：列表页打开的详情是一级（单抽屉 75%）；在它里面打开的下一件东西是二级，进右栏——一级留作左栏目录（不带底栏，当前行高亮），右栏抬头只有行首「×」关右栏、**不画路径**（一级就在左边，路径是多余的）；在二级里再打开才是三级下钻——右栏换成下一件、二级看不见了，抬头才画「‹ 一级 › 二级 › 三级」，行首「‹」逐级退。所有一级入口同一套：客户（业务旅程 / 客户动态阅读 / 长期笔记；旅程里的记录是三级）、业务旅程（商机 / 合同 / 回款计划 / 回款记录 / 发票 / 授权 / 长期笔记）、合同 / 商机 / 发票 / 回款记录 / 回款计划（「所属旅程 ›」）、审批单（来源单据与关联客户，只读不再往下点）。路径最多三段，末段写记录名（合同名 / 期次 / 发票号 / 申请编号 / 商机名）；单据之间不互链，也不摆别的单据的字段，关联一律经旅程看；同一对象的详情只走一条抽屉轨道，不叠第二层详情抽屉。`‹`、路径上级段与 Esc 逐级退右栏，右栏空了 Esc 才关整个抽屉，关闭后焦点回到打开它的那一行。手机端（`< $bp-sm`）不走并排：原地替换或旧下钻栈。
- 交易单据与客户 / 业务旅程 / 线索抽屉的桌面底栏统一配方：左侧「至多一个黑色胶囊 = 当前下一步」「描边 = 其他流转」「描边红字（`outline-danger`）= 危险」，右侧固定「编辑」；纯文字、同一高度；无权限隐藏不禁用；左右都为空时整条底栏不出现。并排时目录不带底栏（客户页 / 业务旅程 / 单据做左栏时；审批中心左栏保留审批动作底栏）。
- **关闭在左上角，动作在关闭行行尾**：桌面端每个一级抽屉第一行都是 DetailSheetBar（行首「×」+ 发丝线），并排时它是目录栏抬头、与右栏路径抬头同高同线；外壳右上角的「×」不再出现，顶栏右上角整条留给关键数字 / 所属旅程，原来在右上角的抽屉级动作（「问助手」）归关闭行行尾。行首「×」只关整张抽屉，右栏行首的「×」/「‹」只退右栏——两个「×」各在自己那一栏的最左，不挨着；窄桌面原地替换时关闭行与路径抬头并成一行。手机端沿用移动顶栏「‹」+ 右上角圆形「×」。
- 桌面端顶栏统一圆角头像片 + 浮层标题（不截断换行）+ 状态/类型徽标 + 摘要托盘 + 底部分隔线；存在页签（如客户详情）时置于托盘下方。业务旅程抬头不放「所属客户」入口（去客户从列表进）。
- 桌面端主体统一 `$space-6` 左右内边距；底栏严格遵循「实体级操作归底栏，子项创建归白卡卡头右侧「＋ 添加××」，单条记录的动作归记录行行尾」的分工：同一个动作不得在底栏与卡头重复出现。
- 当桌面端底栏无可用操作时隐藏 `DetailSheetFooter`，不得渲染空白底栏；移动端（`< $bp-sm`）保留顶栏 `DetailSheetAddMenu` 与底部吸底操作栏作为保底入口。
- 详情抽屉内禁止使用浏览器原生 `title` 属性承载业务提示或风险说明，必须统一使用系统 `Tooltip` 组件（`ui/tooltip`），确保桌面悬停与键盘聚焦（`Tab`）均可触发且视觉一致。
- 界面里不写「怎么用」的说明句；空态写「还没有」，不写「暂无 ××」；加载超过 300ms 才出骨架（`DetailSheetSkeleton` 自带延迟）。

## 桌面与移动的元素分工

桌面（`>= $bp-sm`）是灰白分层的抽屉；手机沿用卡片皮肤（`MobileAttributeCard` 与分组卡），同一份数据两边各按下面的方式呈现。本节只约定桌面；手机列是现状记录，改动另立需求：

| 元素 | 电脑端 | 手机端 |
| --- | --- | --- |
| 电话、邮箱、税号、编号 | 可复制胶囊（`CopyableText variant="chip"`），提示「已复制××」，没有 `tel:` 链接 | 号码是 `tel:` 链接 |
| 行内操作（编辑、删除、下载、登记回款……） | 常显在行尾，`--control-h-sm` 高 | 常显，或收进「···」菜单 |
| 信息条 | 顶栏里的浅灰托盘，一行四格 | 2×2，无底色 |
| 分组 | 轻灰画布上的独立白卡，单列；宽视口两级并排（左目录、右焦点） | 单栏卡片（`mobile-card` 分组、`MobileAttributeCard`） |
| 集合 | 露 2 条，其余原地展开；0 条压成卡头一行 | 全量展示 |
| 关闭与底栏 | 关闭行（左上角「×」）；底栏左状态流转与危险操作（至多一个主按钮）、右编辑 | 移动顶栏「‹」+ 右上角「×」+ `DetailSheetAddMenu`，底部吸底操作栏 |

[返回组件契约](README.md)
