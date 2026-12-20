# 浮层表面

- **用途：**统一临时浮起面板的视觉合同，不合并交互组件。
- **适用范围：**菜单、面板、提示和模态浮层的外壳。
- **权威性：**本主题是浮层视觉分档的唯一事实来源。令牌值由[圆角与层级](../foundations/radius-elevation.md)拥有。
- **相关规范：**[组件索引](README.md) · [圆角与层级](../foundations/radius-elevation.md) · [排版](../foundations/typography.md) · [间距与布局](../foundations/spacing-layout.md) · [模态框与抽屉](modal-sheet.md) · [用户菜单](user-menu.md) · [表格](table.md)

## 选择分档

用户看到的是浮在页面上的面板，不区分 ContextMenu、HoverCard 或 Popover 的技术实现。交互模型保持各自组件；外壳必须同一套表面。

- **Menu：**右键菜单、下拉菜单、Select 与 Combobox 列表。紧凑操作项，无遮罩。
- **Panel：**筛选、排序、字段配置和内容型 Hover 卡片。可有标题或分组，无遮罩。
- **Tooltip：**一行说明或截断预览。体积小，不承担操作面板。
- **Modal：**必须先处理的对话框与抽屉。有遮罩；任务边界由[模态框与抽屉](modal-sheet.md)拥有。

不得把 Menu 做成 Modal 的内边距和遮罩，也不得把 Panel 画成控件圆角。

## 表面合同

颜色遵循[颜色令牌](../foundations/color-tokens.md)。圆角、阴影和叠放遵循[圆角与层级](../foundations/radius-elevation.md)：

- 交互型 Menu 与 Panel 一律使用 **100% 不透明实底 `--popover` 表面（禁止半透明毛玻璃透底）**、`--radius-xl` 与 `--shadow-2`；Menu 最小宽度 `--menu-min-width`，Panel 采用标准宽度档位（紧凑型 `--popover-w-sm` / 表单筛选型 `--popover-w-md`），统一使用 `$space-3`（`p-space-3`）内边距。
- 纯只读悬停提示：Tooltip 使用 `--radius-md` 与 `--shadow-2`；图表悬停读数 Tooltip（如 `AreaTrendChart`）不承担点击交互，允许保留轻毛玻璃（`--surface-glass`）以透出下方数据线。
- Modal（Dialog / AlertDialog / Sheet）主体一律使用 `--card` 表面、`--radius-xl` 与 `--shadow-3`，确保在 `--background` 画布上保持纯白对比。
- 遮罩使用语义令牌：抽屉类（Sheet / DetailSheet）用 `--scrim-sheet`，模态弹窗（Dialog / AlertDialog）用 `--scrim-modal`，禁止使用高不透明纯黑遮罩。
- 数值见[令牌数值](../foundations/token-values.md#圆角与阴影)。

Menu 容器使用紧凑内边距，菜单项行高 `--menu-row-h`（单行）/ `--menu-row-h-double`（双行），触发器上 `aria-haspopup=menu`，关闭后焦点回到触发器；Panel 容器默认使用 `$space-3` 统一内边距（若内容分 header/body/footer 三段时，各段水平内边距亦对齐 `$space-3`）。标题使用正文半粗，菜单项使用正文中等，辅助信息使用说明字号，均见[排版](../foundations/typography.md)。图标使用 `--icon-sm`，与文字间距使用关联元素间距。
Panel 标题栏的 X 只关闭浮层，不清空内容。清空、恢复默认放在底栏次按钮。底栏主次按钮只用文字，不加装饰图标；添加条件可以保留加号。表单控件高度跟随输入。内容型 Hover 的标题和留白跟随 Panel，金额与阶段可以保留更高密度。

## 落地边界

新浮层改 `ui/*Content` 默认表面或 crmwolf 封装，不在页面覆盖圆角和阴影。Modal 宽度只用 `DialogContent size` 五档（见[模态框与抽屉](modal-sheet.md#宽度)）；其余浮层的内容宽度、打开延迟和触发方式仍由各组件拥有。窄视口规则遵循[响应式与移动端](../foundations/responsive-mobile.md)。动效遵循[动效与性能](../foundations/motion-performance.md)。
