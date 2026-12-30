# CRM Agent UI 平台边界

- **用途：**定义 `/assistant` 各类回答与卡片的可见载体、主交互和历史回放边界。
- **适用范围：**`crm.agent.ui.v1` 在 `/assistant` 的投影与渲染：问答回答、口径卡、分析结果、写入确认卡；`WRITE` / `DETAIL_QUERY` / `BI_ANALYTICS` 是旧对话里 `metadata.route` 的历史取值。
- **权威性：**本文件拥有语义到载体的映射；分析类字段由[分析结果 UI 契约](analytics-ui-contract.md)冻结，澄清卡、回答状态与改问入口由[分析澄清契约](analytics-clarification-contract.md)冻结。
- **相关规范：**[销售助手命令契约](assistant-command-contract.md) · [交互编排策略](interaction-policy.md) · [ADR 0010](../../../docs/adr/0010-bi-semantic-layer-and-scope-intersection.md) · [ADR 0011](../../../docs/adr/0011-sales-assistant-3-loop-and-write-nomination.md)（3.0 入口规则与清理标准） · [ADR 0012](../../../docs/adr/0012-sales-assistant-multi-conversation-and-input-area.md)（会话、输入区与偏好约定） · [ADR 0013](../../../docs/adr/0013-sales-assistant-trace-eval-and-uncovered-questions.md)（每轮记录、重新回答动作与评测）

`/assistant` 的销售助手任务表仍是业务权威。Web 只渲染 `crm.agent.ui.v1` 的 blocks，入口是 `AgentUIMessage`。`ConversationMessage.text` 继续保存，供搜索和没有界面时回看，页面不再把它和卡片一起画出来。

投影在读取对话时完成，不另写一份任务状态。一条助手消息只有一个需要回应的交互：

写入确认前只说明将执行什么，不得声称已完成；确认后也必须以服务端权威回执为准。一条最终回复只能有一个主确认目标：需要确认活动时，不同时展示等待决策的后续建议。确认 / 取消是同一张卡的两个命令，不构成多个主交互（「修改内容」表单已随 CRM-296 删除，改内容直接打字说）。

## 回答类型

一句话得到哪种回答由服务端按本轮结果决定，不由模型分路，也不用关键词或正则（CRM-297 起旧的一次分类入口已删除）；任务级等待开启时不锁输入，写入提名不落到等待中的任务——只读提问照常回答且等待保留，另开一条任务或只问一次（见[交互编排策略](interaction-policy.md#等待期间)）。

| 本轮结果 | `metadata.route` | 载体 |
| --- | --- | --- |
| 写入提名开出任务 | `WORKFLOW` | 下方写入表，确认与门禁规则不变 |
| 问答回答 | `QUERY` | 文字、过程块，`MetricGroupBlock` / `ChartBlock` / `TableBlock`（带 `provenance`）或 `EntityListBlock` + 分页 |
| 口径卡 | `CLARIFY` | choice InteractionBlock |
| 旧对话里的明细查询（历史回看） | `QUERY` | `TableBlock`，或既有 `EntityListBlock` + 分页 |

## 写入载体

| 来源 | 可见块 |
| --- | --- |
| 普通回复 | TextBlock |
| 边界选择、客户/商机/活动类型、时间候选 | choice InteractionBlock |
| 缺字段 | text_input InteractionBlock，可另附已确认事实 |
| 活动或提案确认 | confirmation InteractionBlock，事实只来自冻结预览；被纠正改过的事实行带可选 `previous_value`（旧值），排在未改行下方 |
| 活动、商机或任务操作已提交 | ActionResultBlock，展示权威回执；可用时附 `entity_ref`，创建商机进入审批时标注“待审批” |
| 已分类失败 | ErrorBlock，标题看错误码，不看句子 |
| 未知提交结果 | NoticeBlock，不提供盲目重试 |
| 历史交互 | READ_ONLY，没有 submit_action_id |

P1 投影约定（接入后适用，不作验收声明）：

| 来源 | 可见块 |
| --- | --- |
| 接受商机创建提议后的补录、活动确认前就地编辑 | form InteractionBlock，表单提交走服务端签发的等待；前一步“是否创建”不授权写入 |
| 未完成任务汇总处置 | `selection_mode="multiple"` 的 choice InteractionBlock；单次提交，逐条复核与独立提交 |
| 汇总处置结算 | 展示逐条结果，区分已完成、保持、过期、失败或待核对；不以整体成功掩盖部分失败 |

交互提交仍翻译成现有 assistant command / choice。时间消歧的手动日期仍走底部输入框和同一个等待。确认里的「改为…」类型选项是行内次要命令，不是第二个交互块；「修改内容」表单按钮与 `request_edit` 的客户端映射已删除（CRM-296），改内容直接打字说。

## 会话与输入区的协议追加

按 [ADR 0010](../../../docs/adr/0010-bi-semantic-layer-and-scope-intersection.md) 第 6 条在 `crm.agent.ui.v1` 内封闭追加，不新开版本；规则见 [ADR 0012](../../../docs/adr/0012-sales-assistant-multi-conversation-and-input-area.md)。

| 追加 | 含义与渲染位置 |
| --- | --- |
| `AskQuestionAction.write` | `suggested_actions` 里的追问带 `write` 标记（会发起写入）。`ask_question` 只渲染在输入框上方的快捷提问里，不再出现在回答下方；`write` 为真时前置圆点，点击仍先出确认卡 |
| `ReanswerAction` / `ConversationMessage.reask_text` | `suggested_actions` 里的重新回答动作只出现在只读回答动作栏的「重新回答」菜单里，回答下方不再另出一行按钮；`reask_text` 只在点选口径卡或门槛卡的那条用户消息上出现（卡片背后的原问题），「编辑重问」回填它而不是所选项 |
| `ConversationView.title` / `waiting_hint` | 顶栏的会话标题；输入区上方的等待提示，`text` 是服务端文案，`task_public_id` 是「去确认」要滚到的任务 |
| `ConversationMessage.records` | 用户消息带的记录标签：`kind`（客户 / 商机 / 合同）、`id` 与服务端解析的 `name` |
| 能力动作 `abbr` | `/` 菜单操作行右侧的拼音首字母 |
| `ConversationMessage.merged_write_card` | 这条回答提名了 `task` 里的写入任务，该任务的第一张卡并入同一条消息；宿主在该等待到来时重读会话，不另推一张卡 |
| `ReopenConfirmationAction` | 「没有写入」提示条里的「回到确认卡」：宿主发送 `reopen_confirmation`，不是追问，不与「可以改问：」同行 |
| `AssistantTaskView.edits` | 当前确认卡上被最近一次纠正改动的事实行（键 → 旧值），只读 |
| `OpenPageAction` | 受控页面直达动作：配置故障 `ErrorBlock.actions` 使用 `page="ai_config"`（「前往 AI 配置」，不落库，读会话时按 `ai:manage \| system:config` 动态投影，普通销售不可见，CRM-323）；跟进草稿整理失败或超时的 `ErrorBlock` / `NoticeBlock` 内部使用 `page="customer_activities"` + 可选 `customer_public_id`（「前往客户动态 →」，已绑定且有权限时直达客户详情「客户动态」页签，未绑定客户时前往客户列表，CRM-336） |

- 会话：`ConversationView.pending_choice` 里的两选一边界卡（`wait_assignment` 或 `task_boundary`）由宿主渲染，是一次性提问，被用户的下一句取代后只读。`ConversationSummary.pending` 与 `GET /v1/assistant/pending-summary` 是同一份分类，供历史列表、侧边栏与移动端 Tab 徽标、顶栏计数、输入区上方的待处理摘要。
- 输入区四层自上而下：快捷提问、输入框、上下文指示（从详情页带入的记录）、工具与发送；每段会话是一个独立的组件实例。
- 只读回答与可重试临时故障（超时、暂不可达、整理结果异常，琥珀色提示条）的动作栏带「有用 / 没用 / 复制 / 重新回答 / 编辑重问 / 这一轮的记录」，是否出现以服务端签发的重新回答动作为准；不可重试配置故障（未配置完成、模型认证失败、模型协议或参数不兼容）改用红色 `ErrorBlock` 明说原因与「本次未写入 CRM」，不签发 `reanswer` 动作且服务端拒绝重放，卡片下方仅保留「复制 / 这一轮的记录」（CRM-323）。移动端断点下 `TableBlock` 改为卡片列表，交互的底部操作纵向堆叠、主操作在上。视觉规则见[助手页](../../design-system/patterns/assistant-page.md)。

## 过程块与追踪的协议追加

按 [ADR 0013](../../../docs/adr/0013-sales-assistant-trace-eval-and-uncovered-questions.md) 在 `crm.agent.ui.v1` 内封闭追加，不新开版本；过程块是追踪记录的唯一投影，实时与刷新后同源。

| 追加 | 含义与渲染位置 |
| --- | --- |
| `ProcessItem.calls[]` | 步骤下每个工具调用的来源、条件、状态、耗时、命中、空结果、截断、权限裁剪及原因、是否重试、失败码与说明；渲染在该步骤的展开区。参数摘要不进这里，只在「这一轮的记录」抽屉里 |
| `ProcessItem.model_ms` / `rejected` | 本步模型提名的用时；提名被服务端驳回。过程块不单独渲染这两个字段：步骤行显示整步耗时，被驳回的步骤靠步骤说明写明原因；模型与工具耗时的拆分见「这一轮的记录」 |

## 查询与分析语义矩阵

[规则] 接入后适用，不作验收声明；各载体接线状态见[分析结果 UI 契约](analytics-ui-contract.md)。一个语义只用一个载体；有结构化结果时 TextBlock 只写定性归因，不复述数字。

| 语义 | 唯一载体 | 允许组合 | 主交互 | 状态层 | 动作归属 | 权威来源 | 验证方式 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| KPI 数字 | MetricGroupBlock | 可与图表、明细同发 | 否 | Envelope | 修正动作在 `suggested_actions` | SQL 聚合 + 服务端 `Decimal` | 契约测试 + `verify_route` 复现 |
| 趋势、分布、构成、漏斗 | ChartBlock | 可与 KPI、明细同发 | 否 | Envelope | 下钻 `drilldown_action_id` | 主题注册表编译器 | 契约测试 + 真实页面 |
| 明细 | TableBlock，或 EntityListBlock + 分页 | 可与 KPI、图表同发 | 否 | Envelope | 分页重放已存查询；`provenance.verify_route` 核对（CRM-305） | 记录登记的字段投影 + 列表页同一可见范围 | 列表页对照 + 字段名对照 |
| 口径、周期、范围、裁剪 | `provenance`（随所属 block；记录查询结果也带，CRM-305） | 不单独成块 | 否 | — | `verify_route` 核对 | 编译器 / 记录登记 + 权限交集 | 裁剪披露用例 |
| 继承的上下文 | AnalysisContextBlock | 至多 1 个，置顶 | 否 | Envelope | 无 | 已存 `CRMQuerySpec` | 多轮用例 |
| 歧义澄清 | choice InteractionBlock，`submit_on_select=true`，`business_action="bi_clarify"` | 不与结果块、修正动作同发 | 是 | Interaction：ACTIVE → SUBMITTED / EXPIRED / READ_ONLY 由服务端投影 | 服务端签发 `submit_action_id`，历史无；候选来自歧义词登记 | 回放用例 + 真实页面双模型 |
| 回答状态 | NoticeBlock `b_notice_bi_status_1` | 在结果块之前，可与没回答项同发 | 否 | Envelope | 无 | 服务端按请求项计数 | 部分回答用例 |
| 改问入口 | NoticeBlock.`actions`（`query_refinement`） | 只随没回答项；澄清卡所在消息不带 | 否 | Envelope | 服务端存查询，客户端只回传 `action_id` | 登记候选 / 确定性放宽 | 点击即查用例 |
| 选中后查询失败 | NoticeBlock「查询没完成 · 可以重试」+ `retry` 动作 | 单独；卡保持已选 | 否 | Envelope | `POST /conversation/entries/{id}/retry` 重跑已存选项 | 已消费的 `IssuedClarificationRecord` | 重跑不再出卡用例 |
| 定性归因 | TextBlock | 随结果块，不复述数字 | 否 | Envelope | 无 | 模型基于服务端事实 | 评测 |
| 查询失败 | ErrorBlock（`QUERY_*`、`PERMISSION_DENIED`、`UPSTREAM_TIMEOUT`） | 单独 | 否 | Envelope | `retryable` 只是布尔语义 | 服务端错误码 | 错误码用例 |

本页可以展示只读的明细与分析结果，但不新做后台异步任务列表（ADR 0007）。共享 block 的圆角和边框跟随 CRMWolf 面板，不改全局色板；图表系列只用 `--chart-1..5`。

命令权限、幂等和恢复见[销售助手命令契约](assistant-command-contract.md)。
