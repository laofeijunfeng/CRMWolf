# 分析归因证据契约

- **用途：**冻结 `/assistant` 经营分析里「归因 + 回款率」这类问题的回答方式：只给可核对的数据，不判断原因（CRM-287）。
- **适用范围：**`crm.agent.ui.v1` 中由服务端事实包产生的过程步骤、回答状态条、两张 `TableBlock` 与追问入口；服务端 `app/services/agent/bi/attribution_evidence.py`、`orchestrator.py` 的证据分支。
- **权威性：**本文件拥有事实包的触发、查询、列与文案契约；表格与口径字段见[分析结果 UI 契约](analytics-ui-contract.md)，回答状态与改问入口见[分析澄清契约](analytics-clarification-contract.md)，底座不变量见 [ADR 0010](../../../docs/adr/0010-bi-semantic-layer-and-scope-intersection.md)。
- **相关规范：**[Agent UI 平台边界](agent-ui-platform.md) · [交互编排策略](interaction-policy.md)

## 触发（模型只提名，服务端裁决）

- [规则] 提取器输出 `purpose="attribution"`，且某个 target 在 `payment` 主题上含在册指标 `payment_rate`，即进入证据分支；判定只看结构化输出，不做关键词匹配。
- [规则] 证据分支用两张在册查询替换模型的全部 target；模型给的其它指标本轮不答。
- [规则] 其它归因问题（合同金额、已确认回款金额等）沿用既有归因路径，本文件不改变其行为。

## 两张查询（`attribution_evidence.py`）

| 查询 | 主题与指标 | 轴 | 周期 |
| --- | --- | --- | --- |
| 两期回款率 | `payment.payment_rate`（已确认回款金额 / 看板合同金额） | `created_time` 按月，`compare_period="mom"` | target 上已绑定的闭区间；没有则近 60 天 |
| 逾期未回款客户 | `payment_plan.overdue_amount` + `overdue_contract_count` | `contract.customer` 分组，前 3，按逾期金额降序，`status = OVERDUE` | 无时间窗（当前状态），口径来源写「截至 今天」 |

- [规则] 两张查询走既有的两次提交预算、策略校验、权限交集、5 秒只读守护与审计日志；数字只由 SQL 与服务端 `Decimal` 产生。
- [规则] `overdue_contract_count` 是按列去重的计数指标（`count(field="contract_id")`，`base_rule="overdue_plan"`）；带列的 count 不得用于时间轴（策略拒绝 `QUERY_INVALID`）。

## 过程与状态

- 过程固定 4 步：`route` 识别数据分析意图 → `evidence_trend` 查询两期回款率 → `evidence_overdue` 查询逾期未回款客户 → `attribution` 判断原因与客户贡献（本次不做）。末步状态恒为 `SKIPPED`，说明固定为「没有两期同口径的客户级数据，本次不判断原因或贡献。」；两张查询在提交前 `RUNNING`，成功 `COMPLETED`，被拒或失败 `FAILED`。
- [规则] 证据分支不读跟进记录做归因、不调用归因模型；回答里不出现因果句。
- 回答状态条（`b_notice_bi_status_1`）：至少一张查询有结果时为 `info`，标题「只给可核对的数据，不判断原因」，正文「要说明「哪些客户拉低了回款率」，需要两期同口径的客户级数据；下面是与问题相关的趋势和逾期清单。」；两张查询都没有结果时回到通用的「已回答 / 没有回答」状态条与没回答项（如「没有「回款率」的查看权限。」）。

## 表格（`TableBlock`，`provenance` 必填）

| 槽位 | `id` | 标题 | 列 |
| --- | --- | --- | --- |
| 主结果 | `b_table_1` | 月度回款率与上期对比 | 月份 / 本期回款率 / 上期回款率 / 变化 |
| 补充结果 | `b_table_1_supplement` | 逾期未回款 Top 3 客户（点击客户可打开详情） | 客户 / 逾期金额 / 逾期合同 / 最近跟进 |

- 月份标签：窗口首月不完整时加「（自 DD 日起）」，末月不完整时加「（至 DD 日）」。
- 变化：本期 − 上期，比率用百分点「+2.4pt / -4.7pt」，金额与数量沿用登记格式；任一值为空时不给该格。
- 客户格带 `entity_ref`，点击打开客户详情；最近跟进是「MM-DD·摘要」（该客户最新一条跟进，超过 24 字截断），没有记录时为「暂无跟进记录」；它是事实列，不是原因。
- 逾期为空：补充槽位不发表格，改为无标题的 `info` notice「当前没有逾期未回款的客户」。
- 口径来源沿用 `provenance`：登记口径定义、周期、范围标签与裁剪原因、核对入口（回款率 → `PaymentRecords`，逾期 → `PaymentPlans` 且 `status=OVERDUE`）。

## 审计与追问

- [规则] 审计按同一套辅助函数重建列头、月标签、变化格与最近跟进格；任何不一致的格子被丢弃并记「部分展示数据无法与对应查询结果核对，已不予展示。」；标题只接受服务端标题或主序列标签。
- 追问入口是服务端签发的 `query_refinement`，绑定本轮分析上下文后进入底部动作条：「按负责人看逾期」（逾期金额按合同负责人分组）、「看逾期合同前 10」（按合同分组，合同可点开）。
- 已知差异：逾期只统计有效合同（排除草稿 / 作废），回款计划列表的「已逾期」不排除；两边只在草稿 / 作废合同下的逾期计划上相差一笔。核对链接只负责跳转列表页，列表页不消费筛选参数。

## 交付状态

| 契约 | 已支持 | `/assistant` 已接线 | 验证证据 |
| --- | --- | --- | --- |
| 触发、两张查询、4 步过程、证据状态条、两张表格、追问入口 | 是 | 是 | 单测（`test_bi_attribution_evidence.py`、`test_bi_orchestrator.py`、`test_bi_golden_eval.py`、`test_assistant_bi_conversation.py`）+ 真实页面双模型 |

[返回运行时规范](README.md)
