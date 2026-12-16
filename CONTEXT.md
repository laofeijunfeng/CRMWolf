# CRMWolf Domain Context

## 当前领域

本上下文记录 CRMWolf 客户活动（跟进记录、会议纪要）的稳定术语和不变量。现行领域与写入合同见：

- `CRM-Docs/design-agent/runtime/assistant-command-contract.md`
- `CRM-Docs/design-agent/roadmap/customer-activity-workflow-parity-spec.md`
- `docs/adr/0001-customer-activity-workflow-parity.md`

## 当前入口边界（CRM-37）

- 默认入口是销售助手 `/assistant`；旧 Web `/agent` 仅重定向，不恢复旧对话。旧运行日志设置入口退役，原 URL 显示缺页。
- 旧 Web `POST /v1/agent/chat/stream` 拒绝新输入（HTTP 410）。飞书合法业务事件仅协议确认，不创建入站业务记录/频道会话，不调用旧 Agent、不回执或回复，也不写跟进。
- 飞书解密、配置归属、App ID/Token 校验和 URL verification 保留；飞书登录和独立审批通知不受影响。隐藏机器人设置不清除历史凭据。
- 已受理旧回合按原执行/恢复规则收尾，可能晚到写入；不重放或撤销已成功原子，不补发飞书旧回复。这不授权接收新的确认、补充或表情。
- 销售助手与页面表单仍遵守下列稳定不变量。旧 Agent 规则只约束其已受理工作和保留的领域能力，不表示入口仍开放。
- 决策依据：`docs/adr/0003-legacy-agent-entry-retirement.md`。本次不删除历史数据、密钥或表结构，不恢复已下线的档案补全入口。会话结构只通过桥接迁移补齐，失败时保留已有行。

## 销售助手任务完成展示（CRM-102）

- `/assistant` 正常完成使用宿主级分隔线“本次任务已完成”，不显示 AI 头像、气泡或重复收尾正文；活动写入与后续事项结果卡保留，聊天继续开放。
- 会话读模型 `outcome=task_completed` 只由明确完成事件及其自身 `COMPLETED`、无等待、无错误快照生成；仅携带完成快照的拒绝回复不能被转换。每任务稳定标识为 `completion:<task_id>`，实时、刷新、恢复和历史分页按任务去重。
- 等待后续处理、取消、失败及结果待核对不产生完成标记；不改变业务完成、确认、写入、权限或恢复规则。
- 新增 outcome 枚举要求前后端同批发布、同批回滚；无数据库迁移，不扩展 `crm.agent.ui.v1` block 协议。

## 销售助手活动确认卡（CRM-103）

- 具体变化最多一条；仅在当前原话、已接受的客户承诺动作和授权历史摘要可校验为同一事项时生成。无历史、销售自身行动、重复承诺或证据不足不生成变化，不阻塞既有确认。明确延期保留已解析日期/时刻，不改变日期澄清与写入门禁。
- 新冻结预览使用可选 `comparison` / `context_status`；历史 `change_signal` / `change_summary` 只读兼容，不升级成已验证变化。类型修订沿用冻结证据，确认执行不重新调用模型。
- 确认主区保留业务事实与最多一条具体变化；参考商机、历史摘要和参考说明统一收进“查看参考与依据”，评分、日期原话与整理来源再分层。历史摘要不能标作客户原话；默认时刻紧邻时间值标注。
- 复用 `crm.agent.ui.v1` facts，保留评分与业务字段，不以末端截断满足容量。新冻结字段需前后端同批发布；回滚版本必须可读取这些可选字段，不改已有冻结命令或指纹。真实模型与四断点页面验收通过前，不视为完成发布验证。

## 销售助手直接新建资料（CRM-165）

- `/assistant` 可直接新建联系人、开票抬头、部署信息、客户和商机；一条资料一个实体任务，只有提交的表单写入，打字只补充表单。页面表单与既有 CRM 接口不变。
- 活动提交后先处理跟进后资料提议，再处理商机与后续任务建议；选中的提议另开子任务。
- 写入沿用 claim → CRM 事实 + 效果 → 回执；重复记录不覆盖、不重复创建；提交未知只核对一次，不自动重试。
- 决策依据：`docs/adr/0005-assistant-direct-entity-create.md`。迁移 172 新增 `task_kind` / `parent_task_id`；前后端同批发布，回滚前先结清 ACTIVE 实体任务。

## 销售助手时间结构化与同句动作合并（CRM-170）

- 时间语义由模型在 `ModelTemporalMention` 中输出可选结构化字段，服务端通过唯一入口 `compute_temporal` 完成日历计算与校验（`action_evidence` 共用），正则仅做交叉核对；双方冲突时进入 `AMBIGUOUS` 追问，不静默采信任一侧。
- 同一句内共用单一时间的多个 `SALES`/`PLANNED` 动作按原文顺序以「，并」合并为一个下一步并共享 mention；不同时间不合并，`PRIMARY` 选项追加「（YYYY-MM-DD）」。存在已解析销售跟进日期时，不得静默清空 `next_follow_time`，必须进入 `DATE` 追问。
- 决策依据：`docs/adr/0006-assistant-temporal-model-structured.md`。无数据库迁移，兼容不含新增可选字段的历史草稿。

## 销售助手 BI 只读分析（CRM-275）

- `/assistant` 分为 `WRITE`、`DETAIL_QUERY`、`BI_ANALYTICS` 三路，由 AI 结构化输出分路；写入链路不变，查询两路只读。
- 模型只产出强类型 `CRMQuerySpec`，BI 由主题注册表编译器生成 SQL；口径只取 `customer_analysis_rules.py` 与 `*_chart_stats.py` 的规则，数字由 SQL 与服务端 `Decimal` 计算，模型不做算术。
- 查询按 `team_id` 隔离，跨模块取各模块列表页 `:own` 谓词的交集；裁剪必须经 `provenance.scope_clipped` 披露。`crm.agent.ui.v1` 封闭追加 `ChartBlock`、`AnalysisContextBlock`、`provenance` 与 `refinement_patch`，字段见 `CRM-Docs/design-agent/runtime/analytics-ui-contract.md`。
- 决策依据：`docs/adr/0010-bi-semantic-layer-and-scope-intersection.md`。本次仅文档契约，无代码与数据库迁移；新增 block 须前后端同批发布、同批回滚。

## 销售助手口径澄清（CRM-286）

- 口径歧义是服务端事实：歧义词在 `app/services/agent/bi/ambiguity_registry.py` 登记（首批「业绩」「健康度」），模型只在结构化输出里提名命中哪个登记项，选项文案、定义与查询条件由服务端生成；是否澄清仍由模型提名决定，不用关键词触发。
- 相对时间由服务端换算：模型输出 `period{unit, offset, length}`，不计算日期；服务端按业务时区取一次「今天」并绑定到业务日期，同一轮所有指标共用一个窗口。
- 回答状态由服务端给出：已答 / 未答按请求项计数，没回答项的原因取固定类别，改问入口是服务端签发的 `query_refinement`；没有选项的「请确认口径」文字回复取消，候选不足按「没有回答」处理；服务端已给出改问入口的未登记概念不被模型提名的卡覆盖，入口不足 2 个时服务端按登记指标补足。
- 澄清卡是可恢复的等待状态：选中即执行已存选项、不调模型、不重新出卡；30 分钟未选投影为 `EXPIRED`，用户已问下一句则投影为 `READ_ONLY`，两种情况提交都返回 `ACTION_EXPIRED`；选中后查询瞬时失败只重跑已存选项。
- 决策依据：`docs/adr/0010-bi-semantic-layer-and-scope-intersection.md` 附录与 `CRM-Docs/design-agent/runtime/analytics-clarification-contract.md`。无数据库迁移；`NoticeBlock.actions` 前后端同批发布、同批回滚。

## 销售助手回款率归因证据（CRM-287）

- 「回款率为什么下降、哪些客户影响了回款」这类问题由服务端事实包回答：提取器判 `purpose="attribution"` 且 target 含在册指标 `payment_rate` 时，用两张在册查询替换模型 target——按月回款率环比上月（按 `created_time`，与销售看板一致）与逾期未回款按客户前 3（`overdue_amount` + 按合同去重的 `overdue_contract_count`）；用户没说时间时默认近 60 天。
- 只给可核对的数据，不判断原因：过程末步「判断原因与客户贡献（本次不做）」恒为已跳过，状态条固定「只给可核对的数据，不判断原因」；不读跟进做归因、不调归因模型，回答里不出现因果句。「最近跟进」是事实列。
- 没有回款查看权限时不出表，只写「没有查看权限」；仅本人权限时沿用口径来源的范围标签与裁剪说明。逾期口径只统计有效合同，与回款计划列表「已逾期」在草稿 / 作废合同下可能差一笔，口径条写明。
- 决策依据：`docs/adr/0010-bi-semantic-layer-and-scope-intersection.md` 附录与 `CRM-Docs/design-agent/runtime/analytics-attribution-evidence.md`。无数据库迁移、无 UI 协议字段变化；新增列经同一审计重建比对。

## 领域词汇

- **客户活动（Customer Activity）**：客户下的跟进记录或会议纪要。本期只有“新增”和“删除”，没有修改操作。
- **销售助手路径**：用户经 `/assistant` 完成语义解析、整理、评分、下一步行动门禁和冻结确认后，由 `/v1/assistant` 经 `create_final_from_assistant2` 一次性写入最终活动。
- **页面表单路径**：用户通过页面表单提交原始活动，接口立即保存并登记 durable `CustomerActivityAIJob`，由后台异步完成整理、评分和既有后处理。
- **最终评分（Final Evaluation）**：canonical evaluator 对最终整理稿产出的唯一业务评分。只保存最终结果，不保存中间分数、评分历史或补充前低分过程。
- **下一步行动门禁（Next-action Gate）**：评分通过后对下一步行动进行的独立判断。缺失或模糊行动需要追问；明确动作无时间不猜日期；明确暂无下一步时保留原因或复查条件。
- **AIJob**：页面表单活动的 durable 整理/评分任务。它可 claim、续租、恢复、重试和在活动删除或 revision 过期时静默跳过。
- **PostCommitJob**：页面表单活动最终化后的 durable 后处理任务，不阻塞、不回滚活动事实。销售助手 2.0 独立登记跟进任务投影，不走旧 Agent 后处理。
- **商机建议**：活动完成后独立生成的商机候选/建议，不属于活动写入事务。高置信度匹配已有商机时静默去重；新商机使用 `/assistant` 中服务端签发的确认及提交流程，接受建议不等同已创建。
- **操作原子（Command Atomicity）**：创建客户、创建活动、创建商机、推进商机阶段分别是独立原子；一个原子失败不能回滚另一个已成功原子。
- **Activity Revision**：活动最终化后的版本栅栏。后台任务必须校验版本，不能用旧结果覆盖新事实。
- **客户绑定**：销售助手在任务中保存已确认客户引用；有效补充复用并校验该客户，显式切换客户时重新解析。旧流程的 checkpoint 只用于已受理的历史工作。
- **Cutover watermark**：T20 一次性历史切换第一次运行确定的时间水位；后续重跑不得扩大范围。
- **Cutover evidence**：迁移运行键、watermark、接管/跳过/替代/保留计数的持久证据，固定运行键完成后重跑为 no-op。
- **输入噪音（Input Noise）**：粘贴记录里不承载业务事实的片段，第一批只有发言时间戳和渠道提及。由分类模型标注、服务端核对，只能减少提问，不改原文、引用或偏移（ADR 0004）。
- **客户初始补全（Customer Initial Enrichment）**：客户首次成为正式客户后，由 durable job 在后台只补缺失、允许自动补全的客户主数据；不阻塞客户创建，不覆盖人工值。
- **重复记录（Duplicate Record）**：同一客户下规范化后相同的联系人手机号、开票抬头税号或部署服务器地址。规范化规则在 `app/utils/dedupe_normalizer.py`，空值不参与判重；新建和修改返回 409 `DUPLICATE_RECORD`，`duplicate` 给出已有记录的 id 和名称；并发由 `(customer_id, *_dedupe_key)` 唯一索引兜底。不同客户之间不算重复。
- **实体任务（Entity Task）**：`task_kind` 为 `contact_create`、`invoice_title_create`、`deployment_create`、`customer_create` 或 `opportunity_create` 的助手任务，一个任务只新建一条资料（ADR 0005）。
- **待补充（Pending Draft）**：本人仍为 ACTIVE 的实体任务，包括「稍后补充」搁置的表单和跟进后资料子任务。只是导航入口，打开时按会话版本切换焦点，不写入。
- **跟进后资料（Profile Proposals）**：活动提交后从同一原文提议的联系人、开票抬头、部署信息；不属于活动写入事务，选中后另开子任务。
- **字段来源（FieldSource）**：实体表单每个值的服务端来源（原文、推导、默认、用户选择、补充、规范化、自动生成、客户默认），由服务端转成来源文案，前端不推导。

## 稳定不变量

1. 销售助手活动必须携带最终整理稿和最终评分一次写入，不创建 AIJob，不重复评分。
2. 页面表单活动先保存原始内容并创建 AIJob；接口不等待模型，不提前创建 PostCommitJob。
3. 活动写入、后台任务投影和商机建议彼此独立；后台失败不能回滚主活动。
4. 低于 60 分的旧 Agent 活动不写入、不创建商机建议，只问一个最关键的补充问题；旧 Agent 与页面表单补充后重新解析完整用户语义。销售助手 2.0 按 ADR 0001 第 7 条局部合并并重评最终整稿。
5. 客户未匹配时只说明“没有匹配客户”，不自动创建客户、不创建线索。销售助手新建客户只能由用户明确发起并提交表单（ADR 0005）。
6. 写入范围止步于商机，不实现线索、回款、合同等后续业务的写入；客户、商机、合同、回款的只读明细与 BI 分析按 ADR 0010 执行。
7. 活动删除不新增“删除评分”；后台任务保留证据并静默标记为跳过，不能继续写回。
8. 线索历史与 `/assistant` 展示方式不变；客户详情「客户动态」按统一时间线展示；`/assistant` 商机交互由服务端投影，不使用旧重型弹窗，也不把补录中的表单视为写入结果。
9. 旧活动修改、手工 process/evaluate、同步模式和旧处理 service 不作为长期兼容轨保留。
10. T20 只接管未完成历史活动；已完成活动不重新整理、不重新评分；旧 PostCommitJob 按活动最终化状态分别替代、保留或跳过。
11. `activity_kind` 是客户活动唯一 canonical 字段；旧 `method` 只允许在线索历史边界适配器中转换，不能回到客户活动运行时主链路。
12. 确认写入在不可重试业务拒绝后必须退役该确认 continuation；已成功原子保留，剩余原子另开任务，不得重放已成功 create。
13. 客户初始补全失败不回滚客户。
