# ADR 0010：BI 语义层与权限最小交集

- **状态：**已接受（CRM-275，史诗 CRM-274「/assistant 生产级 BI 可问答 Agent 底座」）。第 1 条中「分路由 AI 结构化输出决定」与「未声明指标即拒绝」两处表述已由 [ADR 0011](0011-sales-assistant-3-loop-and-write-nomination.md) 取代（CRM-291，销售助手 3.0）；第 1 条中未被取代的部分、第 2–6 条继续有效；两份附录的规则继续有效，其中依赖规划器、提取器与固定取证步骤的机制由 ADR 0011 第 2 条的循环承接。
- **日期：**2026-12-13
- **范围：**`/assistant` 只读查询的分路（`DETAIL_QUERY` / `BI_ANALYTICS`）、`CRMQuerySpec`、主题注册表编译器、跨模块权限交集、查询资源防护与审计、`crm.agent.ui.v1` 分析类载体。写入主链路不变。

## 背景

- 查询链路是 `ConversationService._route` → `_handle_query` → `CRMQueryAgentExecutor` → `DefaultCRMQueryExecutor`，经既有 API 适配器做明细查询。只注册客户、联系人、客户活动、部署信息、跟进任务、已完成工作 6 类资源；商机、合同、回款计划、回款、发票、License 返回 `QUERY_UNSUPPORTED`，`metrics` / `group_by` 已在 `CRMQuerySpec` 声明但被拒绝（`app/services/agent/query/policy.py`），`CRMQuerySpec` 尚无 `time_window` 字段。
- 经营口径分散：`app/services/customer_analysis_rules.py` 定义有效合同、商机状态与回款健康度；`customer_chart_stats.py`、`opportunity_chart_stats.py`、`contract_chart_stats.py`、`payment_record_chart_stats.py` 各自维护金额分桶并在内存中聚合页面图表。已有两处分歧：金额分桶客户侧 `<100k`、商机/合同/回款侧 `<=100k`；`valid_contract_clause()` 排除 DRAFT 与 REVOKED，合同图表页只排除 REVOKED（`app/api/contracts.py:1273`）。
- 各模块 `:own` 谓词不同：客户为负责人或有效 `crm_customer_members`；商机、合同为负责人；回款计划为 `Contract.owner_id`；回款记录有三种（列表/图表 `Contract.creator_id`，统计汇总 `Contract.owner_id OR PaymentRecord.creator_id`，回款计划 `Contract.owner_id`）。权限码只有 `:view:own|all`（销售看板另有 `team`），没有部门级，也没有 `customer_activity:view:*`；客户活动读取继承客户可见性。
- 数据库为 MySQL 8.0。写操作审计走 `OperationLogService.log`，查询没有审计。
- 让模型写 SQL 或自己算数，服务端无法证明口径、租户隔离和权限，数字也对不上列表页。

## 决策

第 2–5 条是 BI 底座不变量，下游实现不得变通；第 1 条中未被 [ADR 0011](0011-sales-assistant-3-loop-and-write-nomination.md) 取代的部分（声明式语义层、不做自由 Text-to-SQL、编译器只接受已登记对象）同样有效；第 6 条约定协议扩展方式；两份附录的规则继续有效，其规划器、提取器与固定取证步骤的机制由 ADR 0011 第 2 条的循环承接。

### 1. 声明式语义层，不做自由 Text-to-SQL

- 模型只产出强类型 `CRMQuerySpec`，按 `lane` 判别：`DETAIL_QUERY` 沿用现有 API 适配器执行器；`BI_ANALYTICS` 启用 `metrics`、`group_by` 并新增 `time_window`，由确定性编译器按主题注册表（Theme Declaration）生成 SQL。按 `lane` 判别的入口分派随入口分路一并被 [ADR 0011](0011-sales-assistant-3-loop-and-write-nomination.md) 第 1 条取代；`CRMQuerySpec` 与编译器保留。
- 编译器只接受注册表声明的主题、指标、维度、过滤器和关联路径：未声明返回 `QUERY_UNSUPPORTED`，组合非法返回 `QUERY_INVALID`。新增主题只增量注册 Theme Declaration，不改编译器，不在 prompt 中放 SQL。「未声明指标即拒绝」已由 [ADR 0011](0011-sales-assistant-3-loop-and-write-nomination.md) 第 3 条取代：字段与口径规则登记后，指标由服务端通用计算；编译器只接受已登记对象这一约束不变。
- 分路由 AI 结构化输出决定：`WRITE` → `WORKFLOW`，`DETAIL_QUERY` / `BI_ANALYTICS` → `QUERY`，需要澄清 → `CLARIFY`。已由 [ADR 0011](0011-sales-assistant-3-loop-and-write-nomination.md) 第 1 条取代：3.0 入口不做闭世界分路，进入问答循环；3.0 切换前运行时仍按本条执行。不用正则或关键词做顶层路由（ADR 0002）继续有效。

### 2. 单一口径源

- 有效合同、商机状态、回款健康度与分桶常量只取 `customer_analysis_rules.py` 及 `*_chart_stats.py` 的规则部分（常量、条件子句、分桶）；BI 层不复制公式。
- 聚合在 SQL 中完成，不复用 `*_chart_stats` 的内存聚合路径。
- 背景中的两处分歧由下游子需求在口径源内收敛后再接入对应指标；BI 层不另定第三种口径。

### 3. 零 LLM 算术

- 汇总、均值、占比、同比/环比都由 SQL 聚合加服务端 `Decimal` 计算；服务端同时给出 `AgentUIValue.display`，页面优先显示它。
- 模型只做意图结构化，以及基于服务端事实（Grounded Facts）的定性归因；`TextBlock` 不复述原始数字。

### 4. 团队隔离与跨模块最小权限交集

- 每条查询按登录上下文的 `team_id` 过滤，不接受模型或客户端提供的团队。
- 每个模块使用自己列表页的 `:own` 谓词，保证 `verify_route` 打开的列表能复现同一数字。`customer_members` 只在本就使用它的模块（客户）生效，不统一改成「负责人或客户成员」。
- 跨模块关联取各模块谓词的交集。例：`customer:view:all` + `payment:view:own` 时，回款一侧按回款 `:own` 裁剪。
- 发生裁剪时 `ProvenanceMetadata.scope_clipped=true` 并给出 `scope_clip_reason`，页面必须展示；不得把裁剪后的结果说成全团队数据。所涉模块全无读权限时返回 `PERMISSION_DENIED`。

### 5. 查询资源防护

- 每条 SELECT 在 `START TRANSACTION READ ONLY` 内执行，并以 `MAX_EXECUTION_TIME(5000)`（优化器提示或会话变量）限时 5 秒。MySQL 8.0 没有 `statement_timeout`，此组合即等价于 PostgreSQL 的 `statement_timeout=5s`。
- 时间跨度默认 ≤366 天，趋势 ≤730 天；分组基数 ≤100，TopN ≤50。超出时编译器先放粗时间粒度（周、月），仍超出返回 `QUERY_LIMIT_EXCEEDED`；超时返回 `UPSTREAM_TIMEOUT`。
- 每次 BI 执行写一条结构化审计日志，沿用 `OperationLogService.log` 的字段形状（`event_type`、`event_action`、`resource_type`、`operator_id`、`team_id`），记录主题、指标、维度、时间窗、是否裁剪、行数、耗时与结果码，不记录结果数据。

### 6. UI 协议封闭扩展

- 在 `crm.agent.ui.v1` 内追加，不新开版本；服务端模型保持 `extra="forbid", strict=True`。新增 block 必须同批扩展服务端 `AgentUIBlock` 与客户端 `ui-blocks.ts`，允许组合的还要进入 `CompositePart`；未知 block 按 `ui-envelope.ts` 现有规则 fail-closed 降级。
- 字段冻结见[分析结果 UI 契约](../../CRM-Docs/design-agent/runtime/analytics-ui-contract.md)，载体与分路见 [Agent UI 平台边界](../../CRM-Docs/design-agent/runtime/agent-ui-platform.md)。
- `QueryRefinementAction` 只携带只读的 `refinement_patch` 描述；客户端只回传 `EntityActionInput{type, action_id}`，服务端执行与 `action_id` 绑定的已存修正，沿用分页重放先例，不信任客户端提交的补丁。

## 结果与风险

- 数字可复现、可核对；代价是每个新指标都要注册声明，表达力受注册表约束。「每个新指标都要注册声明」已由 [ADR 0011](0011-sales-assistant-3-loop-and-write-nomination.md) 第 3 条取代：登记字段与口径规则，指标通用计算。
- 本 ADR 只冻结契约，不改代码。服务端子需求按第 1–5 条实现，前端子需求按分析结果 UI 契约实现。
- 回款记录 `:own` 有三种谓词。收敛前 BI 回款指标与 `verify_route` 必须指向同一列表页谓词；收敛属于后续工作。
- 金额分桶与有效合同两处分歧未收敛前，相关指标不得上线。
- `payment_record_chart_stats.py` 没有 `team_id` 参数，只能复用其规则，不能复用其聚合。
- 客户端只处理 `retry` 动作（`SalesAssistantChat.vue` 约 1207 行），zod 中 `query_refinement` 只认 `{action_id, label, type}`；增加 `refinement_patch` 必须前后端同批发布。
- 单独的只读数据库账号是后续加固项，不在本期。

## 验证与回滚

- 本次只有文档：运行 `CRM-Docs/scripts/check-doc-location.sh`，检查相对链接可达与 design-agent 单文件 ≤100 行。
- 下游实现须证明：跨团队查询零泄漏；裁剪场景页面可见披露；同一筛选经 `verify_route` 列表复现数字；超时与超限返回对应错误码；展示数字全部来自服务端 `display`。
- 回滚：撤回本 ADR 及相关文档。下游新增 block 落地后，前后端同批回滚。

## 附录：口径歧义登记、相对周期与回答状态（CRM-286）

第 2–5 条不变量不变；第 1 条未被 ADR 0011 取代的部分不变。本附录只在既有语义层与封闭协议内追加三类服务端事实；字段与裁决顺序见[分析澄清契约](../../CRM-Docs/design-agent/runtime/analytics-clarification-contract.md)。本附录的规则继续有效；「未登记歧义只看规划器一次」的机制由 [ADR 0011](0011-sales-assistant-3-loop-and-write-nomination.md) 第 2 条的循环承接。

- **歧义词登记是语义层的一种声明**（`app/services/agent/bi/ambiguity_registry.py`）：登记项把业务词映射到已登记指标与业务日期，选项文案以登记为准。模型只在结构化输出里提名命中哪个登记项，服务端校验提名并生成选项与查询条件；是否澄清仍由模型的结构化提名决定，不用关键词或正则触发。
- **相对周期由服务端换算**：模型输出 `period{unit, offset, length}`，不再计算日期。服务端按业务时区取一次「今天」，把周期绑定到目标的业务日期（主题 `business_date`；衍生指标用共有日期字段）；同一轮所有指标共用这一个窗口。
- **回答状态与澄清卡生命周期是服务端事实**：已答 / 未答按请求项计数并投影为 notice；没回答项的原因取固定类别，改问入口是服务端签发的 `QueryRefinementAction`（`NoticeBlock.actions`，同批进服务端模型与客户端 zod）。澄清卡的 SUBMITTED / EXPIRED / READ_ONLY 由服务端按已消费记录、签发 TTL 和会话位置投影；选中后查询失败只重跑已存选项，不调模型、不再出卡。
- **出卡裁决**：登记项命中且整句只有这一项即出卡（≥2 个通过校验的候选），未登记歧义只看规划器一次；没有选项的「请确认口径」类文字回复取消，候选不足按「没有回答」处理；服务端已给出改问入口的未登记概念不被模型提名的卡覆盖，改问入口不足 2 个时由服务端按登记指标补足。

## 附录：回款率归因的服务端事实包（CRM-287）

第 2–5 条不变量不变；第 1 条未被 ADR 0011 取代的部分不变；字段与文案见[分析归因证据契约](../../CRM-Docs/design-agent/runtime/analytics-attribution-evidence.md)。本附录的规则继续有效；提取器判 `purpose`、替换 target 与固定过程末步的机制由 [ADR 0011](0011-sales-assistant-3-loop-and-write-nomination.md) 第 2 条的循环承接，归因问题在 3.0 可读跟进，但每条结论指向具体记录；「不判断原因、不读跟进」随固定取证包一起被替换，「只给可核对的数据」保留。

- **归因问题的可核对事实由服务端确定**：提取器判 `purpose="attribution"` 且 target 含在册指标 `payment_rate` 时，服务端用两张在册查询（按月回款率环比上月、逾期未回款按客户前 3）替换模型 target；数字只来自编译器，原因与客户贡献一律不判断。
- **按列去重的计数是语义层的一种声明**：`count` 指标可带 `field`，表示按该列去重计数（如 `overdue_contract_count`）；带列的计数不得用于时间轴，策略直接拒绝。
- **展示仍经同一审计**：新增的逐行变化与最近跟进列由 `audit_bi_blocks` 按同一套辅助函数重建比对；无 migration、无 UI 协议字段变化。

## 附录：对象字段登记、口径统一与只读数据面收口（CRM-305）

第 2–5 条不变量不变；第 1 条未被 ADR 0011 取代的部分不变。本附录只把登记、口径与可见范围三处的来源写准；字段与文案见 `CONTEXT.md`「对象字段登记、口径统一与只读数据面收口」。

- **记录对象的登记与主题登记同构**：每个可查对象登记一次中文名、字段（键、中文名、类型、算子、可排序、关联）、业务日期与显式的可见范围规则；投影直接取已登记字段，登记在导入时自检。目录、表头、过程块与来源行都从这一份登记取中文名，不再各自拼标签，也不再用空权限重建目录。
- **口径子句与派生指标各只有一个定义处**：「未删除且未撤销的合同」「未作废的回款计划」「已确认入账的回款记录」是共享子句函数；业务旅程的商机金额、合同金额、待回款金额与回款进度在同一口径模块里带文字定义一次，页面接口、列表筛排与主题聚合共用同一组表达式。BI「回款率」仍是独立定义，不与旅程「回款进度」混用。
- **编译器接受带表达式的已登记字段**：主题可以登记分组派生表，字段声明来源表与列，编译器按需左连接并按名取列；表达式在登记时构造一次作为启动自检。这是底座唯一的新能力，不新增工具，不改问答循环。
- **可见范围从规则推导，数据仍由页面接口裁决**：目录可见性与范围标签来自登记规则；业务旅程沿用页面接口的同一判据（查看客户或查看商机权限，或客户的有效协作成员），以旅程行的键写相关子查询，页面查询与聚合共用同一函数。字段级权限（旅程的合同 / 回款字段）在没有对应查看权限时直接拒绝筛选、排序与聚合并写明所需权限——比逐行成员判定更窄，属有意收紧；发生范围裁剪必须在出处里披露。

