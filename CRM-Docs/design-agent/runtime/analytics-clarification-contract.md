# 分析澄清契约

- **用途：**冻结 `/assistant` 经营分析里口径歧义、澄清卡生命周期、回答状态与改问入口、相对时间的服务端契约（CRM-286；3.0 起由循环签发，CRM-297 清理 2.0 规划器的部分）。
- **适用范围：**`crm.agent.ui.v1` 的澄清 `InteractionBlock`（`business_action="bi_clarify"`）、`NoticeBlock.actions`、回答状态 notice；服务端 `app/services/agent/bi/ambiguity_registry.py`、`relative_period.py`、`orchestrator.py`（口径卡签发、已签发记录校验与免模型重跑）、`spec_semantics.py`。
- **权威性：**本文件拥有上述字段与裁决顺序；分析结果字段见[分析结果 UI 契约](analytics-ui-contract.md)，底座不变量见 [ADR 0010](../../../docs/adr/0010-bi-semantic-layer-and-scope-intersection.md)。
- **相关规范：**[交互编排策略](interaction-policy.md) · [Agent UI 平台边界](agent-ui-platform.md)

## 裁决顺序（模型只提名，服务端裁决）

1. 循环提名 `ask(kind=registered_ambiguity)` 并点名一个登记歧义词；服务端只校验 key 已登记，不做关键词匹配。未登记的歧义由循环自己提问或如实说明，不出这张卡。
2. 服务端用登记候选生成选项（每个候选是一条已登记查询），≥2 个 → 出卡；登记项没有可执行候选时如实说明没有这个口径。
3. 登录人给该词保存过默认含义（我的偏好）→ 不出卡，按该含义执行点击后会执行的同一查询，回答写明「按你的偏好」；门槛类提问永远不自动作答。
4. 选中即执行已存选项，不调模型、不重新出卡；执行结果签发的改问与下钻是服务端的 `query_refinement`，走 `/conversation/refinement` 确定性执行。

## 歧义词登记（`ambiguity_registry.py`）

| key | 触发词 | 候选口径 | 日期字段 |
| --- | --- | --- | --- |
| `performance` | 业绩 | 有效合同签约额 `contract.contract_total_amount`；已确认回款额 `payment.confirmed_payment_amount`；赢单商机金额 `opportunity.won_amount` | `signing_date` / `payment_date` / `actual_closing_date` |
| `health` | 健康度 | 无可执行候选；循环如实说明并给替代问法 | — |

登记是代码内声明、增量注册；新增词需要产品确认候选口径。选项文案（label、definition）以登记为准，不由模型现写。

## 相对周期（`relative_period.py`）

- 模型不换算日期；服务端按业务时区取一次「今天」，一轮只有一个锚点。
- `offset=0`：当前周期首日（`length>1` 时往前推 `length-1` 个周期）到今天；`offset<0`：上一个完整周期。本周按周一起算。
- 周期绑定到主题的 `business_date`（衍生指标用共有日期字段）。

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
| `NoticeBlock.actions` | `QueryRefinementAction[]` | 0–3；分析结果没回答项按需 | 否 |
| 回答状态 notice | `NoticeBlock`，`id=b_notice_bi_status_1` | 多项：`info` / 全未答：`warning` | 条件 |
| 没回答 notice | `NoticeBlock`，`id=b_notice_bi_unanswered_<n>` | `warning` | 条件 |

- 状态条文案：多项 → 「已回答 N 项，M 项没有回答」；整句只有一项且未答 → 「这项没有回答：X」，此时不再另发该项 notice。「项」= 请求的指标数。
- 没回答项标题「没有回答：X」，原因取固定类别 `unclear_condition` / `permission_denied` / `query_limit`（规划器专用的 `unregistered_metric`、`ambiguous_term` 随 2.0 入口删除，CRM-297）。
- 改问入口由服务端签发：口径卡重跑与改问重跑的结果按已登记的指标与维度给出候选，只剩 1 个时补一个姐妹入口（分组 → 合计，未分组 → 按金额段），保证至少 2 个。
- `actions` 只放 `query_refinement`：完整查询由服务端存、绑定 `action_id`，客户端只回传 `action_id`，走 `/conversation/refinement` 确定性执行；含澄清卡的消息里未答项不带 `actions`。
- 顺序：上下文 / 卡 → 状态条 → 结果块 → 没回答项 → 分析限制 → 文字。状态条与没回答项在 `audit_bi_blocks` 里按服务端重建结果逐字比对，篡改即丢弃。
- 回款率趋势与逾期清单结果的标题、列与变化格式见[分析归因展示事实](analytics-attribution-evidence.md)。

## 交付状态

| 契约 | 已支持 | `/assistant` 已接线 | 本次改变 | 验证证据 |
| --- | --- | --- | --- | --- |
| 歧义词登记 / 相对周期 / 澄清卡生命周期 / `NoticeBlock.actions` | 是 | 是 | CRM-286 新增，CRM-297 改为由循环签发 | 单测 `test_assistant_multi_conversation.py`、`test_assistant_bi_card_replay.py` |

[返回运行时规范](README.md)
