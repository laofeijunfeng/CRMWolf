# 数据视图状态面板

- **用途：**统一页面与区块的加载、失败、空状态呈现。
- **适用范围：**components 领域；`crmwolf/DataViewStatePanel.vue` 及全部读取型视图。
- **权威性：**本主题是读取状态呈现的实现契约；可访问播报规则由[无障碍](../foundations/accessibility.md)拥有。
- **相关规范：**[组件索引](README.md) · [组件选型](registry.md) · [表格](table.md) · [列表页](../patterns/list-page.md) · [按钮](button.md) · [无障碍](../foundations/accessibility.md)

## 属性

| 属性 | 说明 | 默认 |
| --- | --- | --- |
| `state` | `loading` / `error` / `empty` / `ready`；ready 渲染默认插槽 | 必填 |
| `loadingType` · `loadingRows` | 默认骨架类型（list / card / table）与行数 | card · 3 |
| `errorTitle` · `errorDescription` | 失败文案 | 「加载失败」·「请检查网络连接后重试。」 |
| `emptyReason` | 空状态原因（`no-data` / `filtered` / `not-created` / `forbidden`），自动映射默认文案 | — |
| `emptyTitle` · `emptyDescription` | 空状态文案（显式传入时覆盖 `emptyReason` 默认文案） | 「暂无数据」· 空 |
| `density` | 空状态密度：`default`（标准） / `compact`（紧凑） | `default` |
| `class` | 外层样式，不得覆盖页面滚动容器 | — |

事件：`retry`，由默认「重新加载」按钮触发。

## 插槽

- `loading`：替换默认骨架。
- `error-action`：替换默认「重新加载」按钮。
- `empty-media`：空状态标题上方的图标位。
- `empty-action`：空状态下的后续动作。
- 默认插槽：ready 时的内容。

## 空状态三层密度规范

所有空状态统一复用 `components/ui/empty` 原语（默认 `variant="plain"` 无边框，仅上传/拖放区使用 `variant="dashed"`），禁止另建第三套空状态组件或手写空状态块：

1. **Standard（`density="default"`）**：页面、列表与主标签页空态（`DataViewStatePanel`、`DataTable`）。宽裕留白（`py-9 px-6`），标题使用 `--font-size-body` 略大档位、说明使用 `--font-size-control-sm`，可选标准图标尺寸 `EmptyMedia variant="icon"`，最多 1 个主 CTA。
2. **Compact（`density="compact"`）**：卡片、详情子面板、看板空列、图表与附件区（`ListCard`、`DataViewStatePanel(density="compact")`、`FileAttachment`、`AreaTrendChart`）。紧凑最小高度配合 `--font-size-body` 柔和正文（具体数值见[令牌数值](../foundations/token-values.md)）；卡片头部已有「+ 添加 / + 新建 / 管理成员」等入口时，空态内不重复放置 CTA。
3. **Inline（下拉/选择器）**：`CommandEmpty` 及 Combobox 下拉空态，统一使用 `py-6 text-center text-sm text-muted-foreground` 与 `role="status"`。

## 使用约束

- 页面不得另建 EmptyState 或手写空、错、加载块；DataTable 已内置本组件，见[表格](table.md#实现契约)。
- 错误态与无权限态必须使用 `ErrorState` 或 `DataViewStatePanel state="error"`，不得用 `<Empty>` 承载错误反馈。
- 空状态区分 `no-data` / `filtered` / `not-created` / `forbidden`，筛选无匹配时展示「未找到匹配结果」与清除筛选动作，不泄露无数据时的「暂无某对象」标题。
- 加载区域带 `role="status"` 与 `aria-busy`，骨架本身对读屏隐藏。

[返回组件契约](README.md)
