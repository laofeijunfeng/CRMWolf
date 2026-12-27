# 令牌数值

- **用途：**全部设计数值的文档镜像。
- **适用范围：**foundations 领域；所有组件、模式与页面。
- **权威性：**本主题是设计数值的唯一事实来源，不参与规则优先级；运行时唯一入口为 `CRM-Client/src/styles/base.css` 的 `:root`，两者必须同步修改。
- **相关规范：**[foundations 索引](README.md) · [颜色令牌](color-tokens.md) · [设计系统根入口](../README.md)

系统只有亮色主题，不定义 `.dark`、`dark:` 变体或 `prefers-color-scheme`。其他文档只引用令牌名，不得重复书写色值或像素表。

## 颜色

| 令牌 | 解析值 | 用途 |
| --- | --- | --- |
| `--background` / `--sidebar-background` | `#F2F2F7`（桌面与移动端统一） / `#FFFFFF`（配合 `--surface-glass` 78% 磨砂） | 列表与主画布 / 侧栏悬浮磨砂玻璃岛表面。 |
| `--card` / `--popover` | `#FFFFFF` | 雕塑卡片、表格条目卡与浮层表面。 |
| `--muted` | `#EFEFF4` | 辅助背景、微瓷砖、表头槽位、看板列。 |
| `--foreground` | `#1D1D1F` | 主信息与输入值（Apple 深炭，对比度 >15:1）。 |
| `--muted-foreground` | `#636366` | 次级、辅助与占位文字（Apple Secondary Label，在 `#FFF`/`#F2F2F7` 上 ≥5.2:1）。 |
| `--border` / `--input` | `#E5E5EA` | 描边与输入框边框（卡片表面优先使用 `--hairline`）。 |
| `--primary` / `--brand` | `#1D1D1F` / `#0071E3` | 主操作按钮 / 链接、活动导航、选中、焦点与品牌标识。 |
| `--ring` / 焦点轮廓 | `= --brand` / `2px` 实线，外偏移 `2px` | 按钮、链接等非输入元素的焦点环，50% 不透明度（`*:focus-visible`）；输入类控件聚焦不画轮廓，改为 `1px` `--brand` 边框 + `2px` `--brand` 15% 柔光、偏移 `0`，错误态改用 `--destructive`。 |
| `--ring-input` | `#007FFF` | 输入与选择控件悬停边框。 |
| `--accent` / `--wash-hover` / `--wash-selected` | `#f5f5f6` / 前景色 4% / 8% 半透明 | 悬停等值色 / 嵌入式行悬停与选中；叠白 = `#f5f5f6` / `#ebebec`。 |
| `--canvas-ambient` | 3 组极轻径向光晕（`--brand` 6.5%、`--status-info` 5.5%、`--status-success` 3.5%）叠 `--background` | 桌面主工作区柔和环境光画布。 |
| `--surface-glass` / `--surface-glass-border` / `--surface-glass-blur` | `rgb(255 255 255 / 0.78)` / `rgb(255 255 255 / 0.82)` / `28px` | 悬浮磨砂玻璃岛（侧栏、浮层控件）底色、描边与模糊半径。 |
| `--surface-table-header` / `--surface-table-header-blur` / `--surface-table-footer-fade` | `rgb(252 252 253 / 0.84)` / `18px` / 四段平滑画布渐隐渐变 | 桌面列表吸顶表头防透字毛玻璃表面 / 分页胶囊顶部的画布渐隐过渡。 |
| `--surface-segmented` / `--hairline` | `rgb(0 0 0 / 0.045)` / `rgb(0 0 0 / 0.055)` | 分段胶囊轨道底色 / Bento 卡片与条目卡极轻发丝线描边。 |
| `--surface-inset` | `color-mix(in srgb, hsl(var(--muted)) 45%, hsl(var(--card)))` | 纸面抽屉抬头卡与内嵌面板的浅灰内陷底（无边框无阴影）。 |

## 状态语气

| 令牌 | 解析值 | 用途 |
| --- | --- | --- |
| `--brand-indicator` | `= --brand`（`#0071E3`） | 品牌活跃指示点、图表主系列与进度条起始色。 |
| `--status-success` / `--status-success-indicator` | `#248A3D` / `#34C759` | 成功文字基色（≥4.5:1） / 高饱和成功指示色（圆点、图表、进度）。 |
| `--status-warning` / `--status-warning-indicator` | `#C96A00` / `#FF9500` | 警告文字基色（≥4.5:1） / 高饱和警告指示色（圆点、图表、进度）。 |
| `--status-danger` / `--status-danger-indicator` | `#FF3B30` / `#FF3B30`（`3 100% 59.4%`） | 危险文字基色（`text-tone-danger` 混合 ≥4.5:1） / 高饱和危险指示色。 |
| `--status-info` / `--status-info-indicator` | `#5856D6` / `#5856D6` | 信息文字基色与高饱和指示色（Apple Indigo，图表次系列、进度条结束色）。 |
| `--status-neutral` | `= --muted-foreground` | 中性状态。 |
| `--progress-gradient` | `linear-gradient(90deg, --brand-indicator, --status-info-indicator)` | 默认进度条品牌蓝→靛紫渐变填充。 |
| `text-tone-brand` / `success` / `warning` / `danger` / `info` | 基色 `--status-fg-mix` + 前景 | 状态色的图标与文字（Tailwind `text-tone-*`）；不得直接用基色做图标或文字。 |
| `--status-bg-mix` / `--status-fg-mix` / `--status-border-mix` / `--status-hover-mix` | `12%` / `62%` / `24%` / `88%` | 语气浅底 = 基色 12%；语气文字 = 基色 62% + 前景 38%（在 `--card`/`--background`/浅底上 ≥4.5:1，不放 `--muted`/悬停水洗上）；描边 = 基色 24%；语义按钮悬停 = 88% 叠前景。 |
| `--chart-1…5` | brand-indicator / success-indicator / warning-indicator / info-indicator / muted-foreground | 图表高饱和系列色。 |

状态只通过 `data-tone="brand|success|warning|danger|info"` 或缺省中性使用，不使用 Tailwind 色阶类。

## 圆角与阴影

| 令牌 | 解析值 | 用途 |
| --- | --- | --- |
| `--radius-sm/md/lg/xl/pill` | `8` / `10` / `16` / `22` / `980px` | 紧凑标签 / 导航与输入控件 / 嵌入式子卡与表格条目卡（`--radius`） / 顶层 Bento 雕塑卡、悬浮侧栏与 DetailSheet 外壳 / 主按钮与分段胶囊；`rounded-full` 为 `9999px`。 |
| `--mobile-card/panel/hero/dock/sheet/alert-radius` | `20` / `14` / `22` / `26` / `26` / `24px` | 仅 <768px：无框卡片 / 详情内子面板卡片 / Hero 汇总卡 / 悬浮底栏 / 底部抽屉顶圆角 / 居中警示弹窗。 |
| `--shadow-1` | `0 1px 2px rgb(0 0 0 / .03), 0 8px 24px -8px rgb(0 0 0 / .055), inset 0 1px 0 rgb(255 255 255 / .92)` | Bento 雕塑卡与条目卡静息漫射阴影（含顶部极细高光）。 |
| `--shadow-2` | `0 2px 6px rgb(0 0 0 / .04), 0 14px 32px -10px rgb(0 0 0 / .085), inset 0 1px 0 rgb(255 255 255 / .95)` | 悬浮侧栏、卡片悬停态、菜单与下拉浮层。 |
| `--shadow-3` | `0 12px 48px -8px rgb(0 0 0 / .12), 0 4px 16px -4px rgb(0 0 0 / .06), inset 0 1px 0 rgb(255 255 255 / .95)` | DetailSheet 抽屉与模态浮层。 |
| `--mobile-card-shadow` / `--mobile-dock-shadow` | `0 1px 2px rgb(15 23 42 / .03), 0 6px 18px rgb(15 23 42 / .045)` / `0 10px 30px -6px rgb(15 23 42 / .12), 0 2px 6px rgb(15 23 42 / .05)` | 仅 <768px：无框白卡漫射阴影 / 磨砂浮岛阴影；`--mobile-dock-bg` 为 `rgb(255 255 255 / .94)`，`--mobile-dock-border` 为 `rgb(255 255 255 / .85)`，`--mobile-hero-gradient` 为顶部 10% 品牌色浅晕。 |
| `--scrim-sheet` / `--scrim-modal` | `rgb(2 8 23 / 0.16)` / `rgb(2 8 23 / 0.32)` | 抽屉轻遮罩 / 弹窗中遮罩（禁止纯黑高不透明）。 |

## 控件与版式

| 令牌 | 解析值 | 用途 |
| --- | --- | --- |
| `--control-h-xs/sm/md/lg`；`--control-px-xs/sm/md/lg` | `24` / `28` / `32` / `36px`；`8` / `10` / `12` / `14px` | 控件高度（桌面默认 md）；控件水平内边距。 |
| `--control-gap-sm/md` | `4` / `6px` | 图标与文字间距（xs·sm / md·lg）。 |
| `--icon-xs/sm/lg`；`--mobile-avatar/action-icon/dot-size` | `14` / `16` / `18px`；`44` / `36` / `8px` | 图标尺寸；仅 <768px 软渐变 Monogram / 一键致电按钮 / 单焦点状态圆点。 |
| `--touch-target` / `--menu-min-width`；移动端输入字号 | `44px` / `160px`；`16px` | 移动端可点下限（含输入控件） / Menu 浮层最小宽度（右键菜单、下拉菜单）；防 iOS 缩放，`base.css` 统一设置。 |
| `--popover-w-sm/md`；`--dialog-w-sm/md/lg/xl/full` | `280` / `380px`；`440` / `560` / `720` / `960px` / `90vw` | Panel 浮层标准宽（列配置/搜索 / 筛选/排序）；Dialog 宽档（默认 md，AlertDialog 固定 sm），窄视口统一 `calc(100vw - 2rem)`。 |
| `text-kpi` / `var(--font-size-kpi)` | `32/36px · 650 · -0.04em` | Bento Hero KPI 数值（配合 `tabular-nums`）。 |
| `text-display` / `var(--font-size-display)`；`text-title` / `var(--font-size-title)` | `24/32px · 600`；`18/28px · 600` | 展示标题；页面主标题、浮层标题（Dialog/Sheet/AlertDialog）。 |
| `text-body-strong` / `var(--font-size-body-strong)` | `16/24px · 500` | 区块标题、卡片标题。 |
| `text-body` / `var(--font-size-body)` | `14/20px · 400` | 正文；正文不得使用 13px。scoped SCSS 字号必须用 `var(--font-size-*)` / `var(--line-height-*)`，不得写裸 px。Label 与列表主字段用 body + `font-medium`。 |
| `var(--font-size-control-sm)` | `13px` | 仅限 sm 控件内文字（筛选栏、工具栏、Tabs），不得用于正文。 |
| 数值列 / 正文行长 | `tabular-nums` / ≤ 72 字符 | 金额、数量、日期列等宽数字（`td[data-numeric]` 自动生效）/ 说明、帮助文字等长段落最大行长。 |
| `text-caption` / `var(--font-size-caption)` | `12/16px · 400` | 次要备注。 |
| `--disabled-opacity` | `0.5` | 所有禁用态。 |

## 动效

| 令牌 | 解析值 | 用途 |
| --- | --- | --- |
| `--ease-standard` | `cubic-bezier(.4, 0, .2, 1)` | 全部过渡曲线。 |
| `--duration-base` / `--duration-overlay`；`--press-scale` / 动画上限 | `150ms` / `200ms`；`0.98` / `300ms` | 状态、悬停、按压 / 浮层进出；按压缩放 / 任何动画不得超过。 |

## 间距与布局

| 令牌 | 解析值 | 用途 |
| --- | --- | --- |
| `$space-1/2/3/4/6/8`（Tailwind `*-space-N` 档，如 `p-space-1`） | `4` / `8` / `12` / `16` / `24` / `32px` | 间距尺度。根字号 14px 下 Tailwind rem 档（`p-1`、`gap-2`）会缩放为 3.5 / 7px，新代码不得使用。 |
| `--page-padding` | `24px`（<768px 为 `16px`） | 页面内边距，含列表页顶部。 |
| `--assistant-column` / `--sidebar-width` | `960px`（<768px 为 `100%`） / `220px` | 助手页阅读列（对话与输入同轴，卡片占满阅读列） / 桌面侧栏宽度。 |
| `--topbar-height` / `--context-tabs-height`；`--mobile-dock-height` / `--mobile-sheet-max-h` | `56px` / `36px`；`62px` / `90dvh` | 顶栏 / 上下文标签栏；仅 <768px 悬浮底栏高度 / 表单底部抽屉上限（含 `36px×4px` 拖动手柄）。 |
| 卡片内边距 / 卡片间距 / 模块间距 | `$space-4` / `$space-4` / `$space-6`（移动端由 `--mobile-*` 阶梯令牌统一控制） | 容器节奏。 |
| `--mobile-page-x` / `--mobile-body-top` / `--mobile-body-bottom` | `16px` / `8px` / `24px` | 仅 <768px：移动端页面/详情容器左右边距、顶部留白、底部基础留白（叠加 `--safe-bottom`）。 |
| `--mobile-section-gap` / `--mobile-group-gap` / `--mobile-list-card-gap`；`--mobile-card-pad` / `--mobile-tile-gap` | `12px` / `8px` / `12px`；`16px` / `8px` | 仅 <768px：详情独立业务卡间距（与列表卡片一致） / 关联组件紧邻间距（Hero↔Segmented Tabs） / 列表流卡片间距；卡片标准内边距 / 卡内微瓷砖与 KPI 网格间距。 |
| 纸面抽屉骨架 | 首字头像 `56px`、KPI `32/36px · 650`、信息条值 `16/24px · 600`（次行 `12/16px`）、分组标题 `14/20px · 600`（窄视口 `12/16px · 500`）、分组行 `min-height: 24px`、并排两栏无间距、中间一条发丝线（断点 `1280px`）、入口行 `min-height: 52px`（图标底块 `32px / 8px` 圆角，名称列 `60px` 起；行无圆角，悬停底是直边带子）、入口行展开块记录行 `--entry-record-h` `40px`（图标片 `--entry-record-icon` `20px / 8px` 圆角、图标 `12px`，名称距行左 `36px`，最多 8 行后块内滚动）、纸面清单列名行 `36px` / 行 `56px`（列宽 190 / 224 / 104 + 操作 86；行分隔线直线、与列名行同宽，行无圆角、悬停底即整行）、快捷输入条 `44px`、阶段轨节点 `10px`（连接线 `2px`）、字段网格 4/3/1 列（断点 `900px` / `520px`，标签列 `76px`，值 `14/20px · 400`，行高 `28px`；档案同网格）、行型 `40px`（人员 `40px`、部署 `36px`、关系 `44px`）、抬头卡内边距 `16px 20px`、行内操作悬停或聚焦显现 | 详情抽屉纸面骨架与行型库（`ui/detail-sheet`），见[纸面骨架与行型库](../components/detail-sheet-rows.md)。、字段表 `DetailFieldTable` 标签列宽 `88px`（单列 `96px`）、行高 `34px`、列间距 `24px`、行间发丝线、容器 `<560px` 收成一列、记录信息行 `DetailRecordMeta` `12/20px`（上边距与上内边距各 `12px`，顶部发丝线）、关闭行与路径抬头 `55px`（内边距 `12 / 24 / 10 / 12px`，行首按钮 `--control-h-md`）、正文段落间距 `24px`（手机 `16px`；分组间下内边距 `12px` + 发丝线 + 上内边距 `12px`，分组标题到内容 `6px`）、流程轨 `ProgressDots`：节点 `10px`、连接线 `2px`（`--border`，走过的前景色，对齐圆点中心）、名称 `12/16px`（当前 `600`）、名称下小字 `12/16px` 最宽 `240px` 可换行、当前节点品牌色 + `3px` 光晕、步骤间距 `8px`、上下内边距 `4px` | |
| 桌面列表条目卡 / 列引导条 / 分页底条；嵌入表行高 | 卡片 `56px`（compact `44px`）、行距 `8/6px` / 表头 `32px` / 底条 `44px`；嵌入表 `44px` | 数据表格（模板 3 与嵌入态）。 |
| 列表 / 菜单行高 | `--menu-row-h` `36px`（单行）/ `--menu-row-h-double` `52px`（双行） | 菜单项、紧凑列表行；双行含主次两行文字。 |
| `$bp-xs/sm/md/lg` | `375` / `768` / `1024` / `1440px` | 断点，与 Tailwind `screens` 一致。 |
| `--safe-top` / `--safe-bottom`；移动端视口高度 | `env(safe-area-inset-top/bottom, 0px)`；`min(100vh, 100dvh)` | 安全区域；动态视口。 |
| `--z-sticky` / `--z-mobile-dock` / `--z-sheet` / `--z-overlay` / `--z-tooltip` / `--z-modal-elevated` / `--z-alert-top` | `10` / `95` / `200` / `1000` / `1100` / `1200` / `1300` | 层级阶梯：吸底操作栏与粘性表头 / 仅 <768px 悬浮磨砂底栏（`MobileBottomNav`） / 详情抽屉遮罩与内容（`DetailSheet`，内容 `+1`） / 标准弹窗、Popover、Menu、Select、Combobox / Tooltip 与高阶嵌套 Sheet / 高阶嵌套 Dialog 与 AlertDialog（内容 `+1`） / 顶层确认弹窗（`AlertDialog` 最高优先级，内容 `+1`）。 |
