# 分析结果 UI 契约

- **用途：**冻结 `/assistant` 只读分析结果在 `crm.agent.ui.v1` 中的字段、类型、长度与枚举。
- **适用范围：**`ChartBlock`、`ProvenanceMetadata`、`AnalysisContextBlock`、`QueryRefinementAction`，以及 `MetricGroupBlock` / `TableBlock` 的口径字段。澄清卡生命周期、`NoticeBlock.actions` 与回答状态见[分析澄清契约](analytics-clarification-contract.md)。
- **权威性：**本文件拥有上述字段契约；回答类型与载体见 [Agent UI 平台边界](agent-ui-platform.md)，底座不变量见 [ADR 0010](../../../docs/adr/0010-bi-semantic-layer-and-scope-intersection.md)。
- **相关规范：**[交互编排策略](interaction-policy.md) · [权限边界](../governance/permission-boundary.md) · [颜色 Token](../../design-system/foundations/color-tokens.md)

## 通用规则

- [规则] 在 `crm.agent.ui.v1` 内追加，服务端模型 `extra="forbid", strict=True`，未列字段拒绝。新 block 同批进入服务端 `AgentUIBlock` 与客户端 `ui-blocks.ts`；`ChartBlock` 同时进入 `CompositePart`。客户端遇未知 block 继续 fail-closed。
- [规则] 数值一律用 `AgentUIValue`（`number` 或 `money`，`money` 带 3 位 `currency`）。`display` 由服务端用 `Decimal` 算好，页面优先展示，不自行换算。
- [规则] 表中「1–n」为字符串长度或数组条数的闭区间；「否」表示可为 `null`，「条件」按长度 / 枚举列所述。

## ChartBlock（`type: "chart"`）

| 字段 | 类型 | 长度 / 枚举 | 必填 |
| --- | --- | --- | --- |
| `id` | string | 1–128 | 是 |
| `chart_type` | enum | `bar` \| `line` \| `donut` \| `funnel` \| `horizontal_bar` | 是 |
| `title` | string | 1–200 | 是 |
| `unit` | string | 1–20 | 否 |
| `series` | ChartSeries[] | 1–8；恰 1 条 `primary` 且居首；`donut` / `funnel` 只有这 1 条 | 是 |
| `categories` | ChartCategory[] | `line` 以外必填：`bar` / `horizontal_bar` 1–50，`donut` 1–6，`funnel` 1–8；`line` 为 `null` | 条件 |
| `points` | ChartPoint[] | 仅 `line` 必填，1–100；其余为 `null` | 条件 |
| `drilldown_action_template` | DrilldownTemplate | 见下 | 否 |
| `stacked` | boolean | 仅多系列柱图/横向条图堆叠渲染，默认 `false`（未启用时省略） | 否 |
| `target_value` | number | ≥0，目标参考线数值；与 `target_display` 成对出现 | 否 |
| `target_display` | string | 1–64，服务端格式化的目标线展示文案 | 否 |
| `target_label` | string | 1–40，自定义目标线标签（仅 `target_value` 存在时可设） | 否 |
| `header_badge` | ChartHeaderBadge | 图表标题右侧状态徽标（如停留中位数/快照起算提示） | 否 |
| `bucket_tones` | Tone[] | 与 `categories`/`points` 等长的语义色数组（`neutral`/`brand`/`success`/`warning`/`danger`） | 否 |
| `funnel_steps` | ChartFunnelStep[] | 仅 `funnel` 允许，与 `categories` 等长，携带步进/总转化率与流失数 | 否 |
| `snapshot_meta` | ChartSnapshotMeta | 历史快照趋势专用：起算日期、未建档计数与当期索引 | 否 |
| `dashboard_save` | ChartDashboardSaveSpec | 聊天图表保存到数据看板的完整只读配置或不可保存原因 | 否 |
| `provenance` | ProvenanceMetadata | 见下 | 是 |
- `donut` 超过 6 项时服务端合并为前 5 项 +「其他」；`bar` 取 TopN；`line` 超过 100 点时编译器放粗粒度。空结果不发 ChartBlock，改发 `info` NoticeBlock。
- 系列颜色按 `series` 顺序取 `--chart-1..5`，数字用 `tabular-nums`，不另定色板。

| 子结构字段 | 类型 | 长度 / 枚举 | 必填 |
| --- | --- | --- | --- |
| `series[].key` | string | 1–128，块内唯一 | 是 |
| `series[].label` | string | 1–200 | 是 |
| `series[].role` | enum | `primary` \| `comparison` | 是 |
| `series[].comparison_kind` | enum | `previous_period`（上期）\| `year_over_year`（去年同期）\| `segment`（同期另一分组）；`primary` 为 `null`，`comparison` 必填 | 条件 |
| `series[].values` | AgentUIValue[] | 与 `categories` 或 `points` 等长同序；缺数为 `value: null` | 是 |
| `categories[].key` / `label` | string | 1–128（块内唯一）/ 1–200 | 是 |
| `categories[].drilldown_action_id` | string | 1–128；仅在有 `drilldown_action_template` 时出现 | 否 |
| `points[].key` / `label` | string | 该粒度区间起始日 `YYYY-MM-DD`（升序唯一）/ 1–50 | 是 |
| `drilldown_action_template.label` | string | 1–200，如「查看该阶段商机」 | 是 |
| `drilldown_action_template.dimension` | string | 1–128，被下钻的维度 key | 是 |
| `header_badge.label` / `tone` / `dot` | string / enum / boolean | 1–64 / 5 档语义色 / 是否带圆点 | 是 |
| `funnel_steps[].key` / `label` / `count` / `display` | string / string / int / string | 1–128 / 1–200 / ≥0 / 1–64 | 是 |
| `funnel_steps[].step_rate` / `overall_rate` / `dropoff_count` | number / number / int | `0–100` 百分比 / `0–100` 百分比 / ≥0 | 是 |
| `funnel_steps[].is_terminal` / `terminal_polarity` | boolean / enum | 是否终态 / `positive` \| `negative` \| `null` | 否 |
| `snapshot_meta.snapshot_start_date` / `pre_snapshot_count` / `current_bucket_index` | string \| null / int / int \| null | `YYYY-MM-DD` / ≥0 / ≥0 | 否 |
| `dashboard_save.saveable` / `default_title` | boolean / string | 是否可一键保存到数据看板 / 默认标题（1–120） | 是 |
| `dashboard_save.config` | DashboardWidgetConfig \| null | `saveable=true` 必填，与 `/v1/dashboards/query` 同构的完整配置 | 条件 |
| `dashboard_save.disabled_reason` | string \| null | `saveable=false` 必填（1–200），向用户说明不可保存的原因 | 条件 |

`drilldown_action_id` 是服务端签发的修正动作 id，点击规则同 `QueryRefinementAction`。

## ProvenanceMetadata

`ChartBlock` 必填。`MetricGroupBlock`、`TableBlock` 追加可选 `provenance`：聚合产出与记录查询产出都必填（CRM-305 起）；只有记录结果不汇总，`metric_definition` 写「{对象}明细：按登记字段返回记录，不做汇总」，旅程派生字段写口径模块里的定义原文。不是查询结果的表格为 `null`。

| 字段 | 类型 | 长度 / 枚举 | 必填 |
| --- | --- | --- | --- |
| `metric_definition` | string | 1–500，口径说明 | 是 |
| `time_window.start` / `end` | string | `YYYY-MM-DD`，`end` 含当天且 ≥ `start`；跨度 ≤366 天，`line` ≤730 天 | 是 |
| `time_window.grain` | enum | `day` \| `week` \| `month` \| `quarter` \| `year` | 是 |
| `time_window.label` | string | 1–50，如「2026 年 11 月」 | 是 |
| `scope_label` | string | 1–200，如「本团队 · 我负责的合同」 | 是 |
| `scope_clipped` | boolean | — | 是 |
| `scope_clip_reason` | string | 1–500；`scope_clipped=true` 时必填，否则 `null` | 条件 |
| `verify_route.name` | string | 1–128，前端登记的列表路由名 | 是 |
| `verify_route.query` | object<string, string> | 0–20 键；键 1–64，值 0–500 | 是 |

- 裁剪时页面必须展示 `scope_clip_reason`。`verify_route` 打开的列表用同一模块 `:own` 谓词，必须复现该数字。
- 客户端只为白名单路由名生成链接，未知名不显示核对入口。记录查询的核对入口按对象登记（旅程、客户、商机、合同、线索、回款计划、回款记录、发票、审批、客户追踪、产品管理）；`time_window.label` 在业务日期无条件时为「截至 <查询当天>」、有起止时为「<起> 至 <止>」；时间跨度超过 366 天的记录查询与聚合同样被拒绝（`QUERY_LIMIT_EXCEEDED`），不出结果。按受保护字段筛选、排序或聚合被拒绝时不出 `provenance`；投影里因权限隐藏的字段为空，由 `warnings`（`PARTIAL_RESULT`）说明缺哪个权限，不算范围裁剪（`scope_clipped` 仍为 `false`）。

## AnalysisContextBlock（`type: "analysis_context"`）

顶部上下文胶囊：只在本轮继承了上一轮条件时发出；每条消息至多 1 个，位于 `blocks` 首位，不进入 `CompositeBlock`。只列条件及来源，口径、范围与裁剪仍只由 `provenance` 承载。

| 字段 | 类型 | 长度 / 枚举 | 必填 |
| --- | --- | --- | --- |
| `id` | string | 1–128 | 是 |
| `context_id` | string | 1–128，服务端签发的不透明 id，绑定已存 `CRMQuerySpec` | 是 |
| `subject` | string | 1–200，主题与指标 | 是 |
| `items[].key` | string | 1–128；`items` 1–12 条 | 是 |
| `items[].target` | enum | `filter` \| `dimension` \| `time_window` \| `metric` | 是 |
| `items[].label` / `display` | string | 1–50 / 1–200 | 是 |
| `items[].origin` | enum | `inherited` \| `current` | 是 |

## QueryRefinementAction（`type: "query_refinement"`）

| 字段 | 类型 | 长度 / 枚举 | 必填 |
| --- | --- | --- | --- |
| `action_id` / `label` | string | 1–128 / 1–200 | 是 |
| `refinement_patch` | object \| null | `BI_ANALYTICS` 签发时必填；其余省略或 `null`，兼容既有 `{action_id, label, type}` | 条件 |
| `refinement_patch.ops` | PatchOp[] | 1–8 | `refinement_patch` 非空时是 |
| `ops[].op` | enum | `set` \| `remove` | 是 |
| `ops[].target` | enum | `filter` \| `dimension` \| `time_window` \| `metric` | 是 |
| `ops[].key` | string | 1–128 | 是 |
| `ops[].display` | string | 1–200，修正后的取值；`remove` 为被移除的条件 | 是 |

- `refinement_patch` 只供展示。服务端签发时存下完整修正并绑定 `action_id`、会话与 `context_id`；客户端只回传 `EntityActionInput{type: "entity_action", action_id}`，服务端不接受客户端补丁。
- 修正动作放在 `suggested_actions`（与其它动作共享 ≤10），是次要动作而非主交互；含澄清 InteractionBlock 的消息不发修正动作。动作可用性由服务端裁决，失效时返回已分类错误。

## 交付状态

| 契约 | 已支持 | `/assistant` 已接线 | 验证证据 |
| --- | --- | --- | --- |
| ChartBlock / ProvenanceMetadata / AnalysisContextBlock | 是 | 是 | 单测 + 真实页面 |
| QueryRefinementAction（含 `refinement_patch`） | 是 | 是 | 单测 + 回放用例 |
| ChartBlock（CRM-315 堆叠/目标线/高级形态/`dashboard_save`） | 是 | 是 | 单测 + Playwright |
| MetricGroupBlock / TableBlock（含 `provenance`） | 是 | 是 | 单测 + `verify_route` 复现 |
