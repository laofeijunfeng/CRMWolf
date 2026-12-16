# 分析澄清契约

- **用途：**冻结 `/assistant` 经营分析里口径歧义、澄清卡生命周期、回答状态与改问入口、相对时间的服务端契约（CRM-286）。
- **适用范围：**`crm.agent.ui.v1` 的澄清 `InteractionBlock`（`business_action="bi_clarify"`）、`NoticeBlock.actions`、回答状态 notice；服务端 `app/services/agent/bi/ambiguity_registry.py`、`relative_period.py`、`orchestrator.py`。
- **权威性：**本文件拥有上述字段与裁决顺序；分析结果字段见[分析结果 UI 契约](analytics-ui-contract.md)，底座不变量见 [ADR 0010](../../../docs/adr/0010-bi-semantic-layer-and-scope-intersection.md)，五条不变量不变。
- **相关规范：**[交互编排策略](interaction-policy.md) · [Agent UI 平台边界](agent-ui-platform.md)

## 裁决顺序（模型只提名，服务端裁决）

1. 提取器在 `ambiguities` 提名登记歧义词（`key` + 原话逐字 `phrase`）；服务端只校验 key 已登记、phrase 出现在原话里，不做关键词匹配。
2. 登记词、整句只有这一项、本轮未锁定 → 服务端用登记候选加本轮周期生成选项，≥2 个通过校验 → 出卡；否则该词列入没有回答，有效候选作改问入口。
3. 上一轮已锁定该口径（`locked_definitions`）→ 不出卡，按锁定的候选查询。
4. 未登记歧义只看规划器一次：`mode="clarify"` 且 ≥2 个通过校验的候选 → 出卡；否则列入没有回答，有效候选作改问入口。提取器已判为未登记概念、且服务端已签发改问入口的项不出卡（模型不得用自拟阈值把它变成选择题），保留点名与改问。
5. 提取器的 `purpose="clarify"` 不再单独产生任何文字回复；没有选项的「请确认口径」类文字已取消。

## 歧义词登记（`ambiguity_registry.py`）

| key | 触发词 | 候选口径 | 日期字段 |
| --- | --- | --- | --- |
| `performance` | 业绩 | 有效合同签约额 `contract.contract_total_amount`；已确认回款额 `payment.confirmed_payment_amount`；赢单商机金额 `opportunity.won_amount` | `signing_date` / `payment_date` / `actual_closing_date` |
| `health` | 健康度 | 无可执行候选；改问：客户状态分布、已确认回款额、赢单金额 | — |

登记是代码内声明、增量注册；新增词需要产品确认候选口径。选项文案（label、definition）以登记为准，不由模型现写。

## 相对周期（`relative_period.py`）

- 模型输出 `period{unit, offset, length}`，不换算日期；服务端按业务时区取一次「今天」，一轮只有一个锚点。
- `offset=0`：当前周期首日（`length>1` 时往前推 `length-1` 个周期）到今天；`offset<0`：上一个完整周期。本周按周一起算。
- 周期绑定到目标 `time_field`，未指定时用主题 `business_date`（衍生指标用共有日期字段）；同一字段上的模型日期筛选被周期覆盖。

## 澄清卡生命周期

| 事件 | 服务端 | 客户端 |
| --- | --- | --- |
| 出卡 | `state=ACTIVE`，签发 `IssuedClarificationRecord`（30 分钟 TTL），`query_ui.clarification_expires_at` | 唯一主交互，单选即点即查；不带上一轮条件 |
| 选中 | 记录 `consumed_at` / `selected_value`；`clarification_frozen` + `clarification_selected_value` → 投影 `SUBMITTED`，`submitted_values.choice` | 折叠为「… · 已选「…」」+「已处理」 |
| 30 分钟未选 | 投影 `EXPIRED`；提交返回 409 `ACTION_EXPIRED` | 折叠 +「已过期」，摘要追加「请重新说明口径」 |
| 用户直接问下一句 | 卡不再是最后一条助手消息 → 投影 `READ_ONLY`；提交返回 409 `ACTION_EXPIRED` | 只读折叠；候选不算已确认 |
| 重复提交 | 409 `ACTION_ALREADY_CONSUMED`；同一 `client_request_id` 重放返回原结果 | 刷新后显示已选 |
| 选中后查询瞬时失败 | `query_ui` 写「查询没完成 · 可以重试」notice + `retry:<entry_id>`；`command_json.clarification_retryable=true` | 结果位置可重试；`POST /conversation/entries/{id}/retry` 重跑已存选项，不调模型、不再出卡 |

## 回答状态与改问入口

| 字段 | 类型 | 长度 / 枚举 | 必填 |
| --- | --- | --- | --- |
| `NoticeBlock.actions` | `QueryRefinementAction[]` | 0–3；`BI_ANALYTICS` 没回答项按需 | 否 |
| 回答状态 notice | `NoticeBlock`，`id=b_notice_bi_status_1` | 多项：`info` / 全未答：`warning` | 条件 |
| 没回答 notice | `NoticeBlock`，`id=b_notice_bi_unanswered_<n>` | `warning` | 条件 |

- 状态条文案：多项 → 「已回答 N 项，M 项没有回答」；整句只有一项且未答 → 「这项没有回答：X」，此时不再另发该项 notice。「项」= 请求的指标数 + 逐字具名的未登记概念；分组、时间、范围不算项。
- 没回答项标题「没有回答：X」，原因取固定类别 `unregistered_metric` / `unclear_condition` / `ambiguous_term` / `permission_denied` / `query_limit`。
- 改问入口来自三处：登记项的候选、提取器提名的登记目标（服务端套周期与筛选后逐个校验）、被拒绝目标的确定性放宽；只剩 1 个时服务端补一个姐妹入口（分组 → 合计，未分组 → 按金额段），保证至少 2 个。
- `actions` 只放 `query_refinement`：完整查询由服务端存、绑定 `action_id`，客户端只回传 `action_id`，走 `/conversation/refinement` 确定性执行；含澄清卡的消息里未答项不带 `actions`。
- 顺序：上下文 / 卡 → 状态条 → 结果块 → 没回答项 → 分析限制 → 文字。状态条与没回答项在 `audit_bi_blocks` 里按服务端重建结果逐字比对，篡改即丢弃。
- 回款率归因问题的回答状态条由服务端事实包改写为「只给可核对的数据，不判断原因」，见[分析归因证据契约](analytics-attribution-evidence.md)。

## 交付状态

| 契约 | 已支持 | `/assistant` 已接线 | 本次改变 | 验证证据 |
| --- | --- | --- | --- | --- |
| 歧义词登记 / 相对周期 / 澄清卡生命周期 / `NoticeBlock.actions` | 是 | 是 | CRM-286 新增 | 单测 + 真实页面双模型验收 |
| 回款率归因证据包（状态条变体、两张表、追问入口） | 是 | 是 | CRM-287 新增 | 单测 + 真实页面双模型验收 |

[返回运行时规范](README.md)
