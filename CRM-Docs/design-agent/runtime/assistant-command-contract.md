# 销售助手命令契约

适用于 Web `/assistant` → `/v1/assistant`。任务、轮次、签发动作和命令账本由服务端持有；模型只提名，不授权或执行写入。同步请求、持久任务及恢复不得引入 LangGraph、LangChain 或旧 Agent 编排器。领域原子以 [ADR 0001](../../../docs/adr/0001-customer-activity-workflow-parity.md) 为准，交互与回放见 [Agent UI 平台边界](agent-ui-platform.md)。

## 请求、确认与账本

- 写入门禁只有一份声明（CRM-306）：能力目录、提名裁决、实体任务、商机提案、活动确认与页面命令都读取 `app/services/write_policy.py`，每类写入的确认、幂等、结果不确定与提名方式见[写入策略](write-policy.md)。
- 接收按 `(team_id, user_id, client_request_id)` 和请求指纹去重。同键同载荷补读原任务、轮次及结果，在检查当前等待前识别重放；同键不同载荷报冲突。提交后的持久轮次才可发 SSE `accepted`；断流不取消已受理工作。`/conversation/messages/stream` 的后台任务自持数据库会话（请求级会话在流开始前已关闭），条目完成状态必须由该会话提交。
- 写入仅由当前服务端签发的 `action_id`、`expected_version`、允许的动作和冻结载荷授权。任务按版本和预期状态原子更新（CAS）；过期、篡改、越权或不匹配的动作不写入，状态冲突返回最新投影。历史卡片只读。
- 活动确认冻结团队、用户、客户、活动类型、原文、最终稿、最终评分、`submission_id` 和载荷指纹。确认不再调用模型、不重新评分；领域写服务复核当前用户权限及目标状态。
- 活动经 `create_final_from_assistant2` 以 `ASSISTANT_2` 来源落库，`(team_id, submission_id)` 防重，复用记录必须匹配冻结指纹和目标。活动事实、冻结命令执行回执及任务结算同事务提交，不创建 AIJob 或交给旧 Agent 后处理。活动后的商机、阶段推进和任务处置各自独立；批量提交不合并各条命令事务，后续失败不撤销已成功原子。
- 商机命令调用目标服务前先持久化 `proposal_command_claim`。服务端生成 `command_id`，将团队、操作者、任务、候选、来源 revision、冻结指纹与目标绑定；阶段命令还绑定预期快照和版本。账本不是可编辑草稿，也不是成功证明。

## 目标提交归因

`crm_assistant_crm_effects` 以 `(team_id, command_id, effect_kind)` 唯一标识效果；效果和对应 CRM 事实在目标服务的同一物理事务提交。重放只认原命令、原操作者及原指纹；不同指纹或不兼容的效果类型拒绝。对账核对目标身份与预期状态，不能凭同名对象、相同操作者、常规操作日志或阶段变化推测成功。

| `effect_kind` | 权威证据 |
| --- | --- |
| `opportunity_create` | 商机 public ID 和审批实例随创建提交。已创建待审批不等于审批通过。 |
| `opportunity_stage` | 商机 public ID、原快照/版本、新阶段快照及递增版本随阶段推进提交。 |
| `contact_create` / `invoice_title_create` / `deployment_create` / `customer_create` | 助手直接新建的记录标识与效果同事务提交；重复记录不写效果，claim 记 `NO_EFFECT`（ADR 0005）。 |
| `opportunity_auto_won` | 自动赢单的独立后续提交；同一命令的阶段回执不证明赢单。不确定时保留已确认的阶段效果，不重推阶段。 |

正常执行只有核实目标效果后才记录 `SUCCEEDED`；有精确效果但缺助手回执时，以原命令补一次回执，claim 标为 `RECONCILED` 并退役旧等待。无归因标识的历史 claim 不补造成功。

## 直接新建资料与待补充

- 实体任务只接受 `ENTITY_FORM` 的 `submit_form{form_revision, values}` 写入；`choice=cancel|defer` 取消或搁置，文字只合并进表单。提交时服务端重新校验权限、字段与重复。
- 发卡前查重（CRM-296）：表单签发前按 CRM 自己的重复键查一次（联系人手机号、开票抬头税号、部署服务器地址、客户名称；商机只在表单完整且命中同一条采购时）。命中签发 `OBJECT_SELECTION` 字段 `entity_duplicate`，候选只有 `use_existing`（用已有的，不新建）与 `cancel`；选 `use_existing` 时服务端再查一次，仍命中则以已有记录回执结束任务（`entity_existing`，不 claim、不写入），已不命中则回到表单。无权查看的已有客户不出这张卡，只以表单错误「已存在，请联系负责人」提示；查重查询失败时照常发卡。
- 数据库异常后只读一次效果：确定无效果则 `NO_EFFECT` 并重开表单，否则 `UNKNOWN`，交给命令核对。
- `GET /v1/assistant/pending-drafts`：本人本团队 ACTIVE 的实体任务（跨本人全部会话），最近修改优先，最多 50 条；每行带 `conversation_public_id`（草稿所在的会话，打开前先切到该会话；只有从未归入会话的旧任务为空）。
- `POST /v1/assistant/conversation/focus`：带 `conversation_id`、`task_public_id` 与 `expected_version`，把会话焦点移到该会话里任一仍有等待的 ACTIVE 任务，其当前等待作为实时卡片显示；只移动焦点，不签发写入。版本不符、会话有进行中的请求或待选项、任务已结束或没有等待时返回 409。

## 多会话与待处理

一个用户可持有多段会话，任务归属一段会话；会话只对其 owner 可见，他人的、已删除的与不存在的会话同样对待。除 `POST /conversation/open` 外，每个 `/conversation/*` 请求都带 `conversation_id`。规则见 [ADR 0012](../../../docs/adr/0012-sales-assistant-multi-conversation-and-input-area.md)。

- `GET /v1/assistant/conversations`：本人会话按最近活动倒序，`q` 匹配标题与本人在该会话里说过的话，按活动键游标分页，每行带 `pending` 计数。`POST /conversations` 新建会话，最近一段空会话直接复用。
- `PATCH /conversations/{public_id}`：重命名，要求 `expected_version`，不递增会话版本。
- `DELETE /conversations/{public_id}`：软删除，对本人不可恢复。同一事务把该会话全部 ACTIVE 任务置为 `CANCELLED`（动作 `conversation_deleted`），已写入的业务事实、回执与效果记录不动；重复删除仍返回 204。会话有请求在处理中，或任一任务有活动轮次、提交结果未知、未决的提议 claim、冻结待结算的汇总处置时返回 409，不删除。
- `GET /v1/assistant/pending-summary`：本人全部会话的 ACTIVE 任务按三类计数——`confirm`（CONFIRMATION、CONFIRMATION_EDIT、PROPOSAL_FORM、FOLLOW_UP_DISPOSITION、PROFILE_PROPOSALS）、`supplement`（FIELD、OBJECT_SELECTION、ACTIVITY_KIND、ENTITY_FORM、ENTITY_DEFERRED）、`reconcile`（提交结果未知或有未决的提议 claim）。侧边栏、移动端 Tab、顶栏、输入区摘要与历史列表同用这一份。
- `POST /v1/assistant/conversation/entries/{entry_id}/feedback`：对本人已完成的只读回答评「有用 / 没用」（`useful` / `not_useful`）；是否分享按本人偏好 `always` / `ask` / `never` 由服务端决定，客户端的 `share_consent` 只在 `ask` 时生效。
- 文本发送可带 `records[{kind, id, source}]`（客户 / 商机 / 合同，至多 3 条、每类至多 1 条）。服务端在受理前按时间线可见性规则逐条校验，不可见的整次发送返回 409、不存任何内容；`mention`（`@` 手选）优先于 `page`（页面带入）的同类记录，写入门禁的客户绑定取手选优先的客户。
- 个人设置：`GET/PUT /v1/assistant/preferences`、`GET /v1/assistant/ambiguity-terms`、`GET /v1/assistant/conventions`（写入口需 `assistant:convention:manage:team`）、`GET/POST /v1/assistant/saved-questions` 与 `PATCH/DELETE /saved-questions/{public_id}`。偏好与约定只作为提示数据进入循环，不扩大权限、不替换登记口径、不跳过确认。
- 迁移 [`189_assistant_multi_conversation`](../../../CRM-Server/migrations/versions/189_assistant_multi_conversation.py) 给 `crm_assistant_tasks` 加 `conversation_id` 并回填；任一用户持有多段会话或存在已删除会话时降级拒绝。迁移 [`190_assistant_settings`](../../../CRM-Server/migrations/versions/190_assistant_settings.py) 建偏好、约定、问法、反馈四张表并插入权限 `assistant:convention:manage:team`（目录 settings 分组、feature 类，进入团队所有者模板，不进 OPT_IN）：新团队随模板获得，既有团队在角色页同步模板后授予。

## 写入提名、纠正与回到确认卡（CRM-296）

- 循环模型只提名写入能力键：只记录用 `nominate_write{capability}`，先查再写在 `answer` 上带 `capability`（服务端要求此前至少一次成功的只读调用），截图没说清用 `activity_from_image`。服务端按登录人权限编出的目录裁决（不在目录、本轮只读、一步多于一个写入均驳回并计步），受理后把提名和新的 180 秒起点写回条目，以幂等键 `conv-create-{entry}` 开一条任务（活动、实体或截图选择），并在同一请求里以 `conv-turn-{entry}` 受理它的首个 `text` 轮次，进入原有整理、评分与确认流。开任务前再按登录人权限核对该能力对应的新建权限，没有则不开任务。租约过期后重发同一请求时复用已落盘的提名：不再问模型，也不重复开任务。`handoff_write` 转交动作与旧分类器在这条路径上的调用已删除。
- 先查再写的回答消息带 `merged_write_card=true`：该任务的第一张等待卡并入这条消息（过程块 + 一个展示槽 + 一张卡），不另成一条消息；之后的轮次照常独立。
- 有任务级等待时纠正草稿：循环提名 `answer_wait{answer_kind="correction", target_wait_id, corrections[]}`，每项 `{field, value, quote}` 且 `quote` 必须是原句里的连续片段（1 到 6 项）。服务端合成一次 `correct_activity{values, correction_quotes}`：一次重评、一次重签、版本只加一；任一引文对不上则原卡重显、任务不动。新卡的快照带 `edits`（改动事实键 → 旧值），事实行带可选 `previous_value`。
- `reopen_confirmation`（经 `/conversation/commands`，不带 `action_id`、`expected_version`、文本或选项）：只对「ACTIVE、无等待、`last_error_code=PERMISSION_DENIED`、冻结命令为 REJECTED 且指纹有效、没有已写入回执」的活动任务受理；服务端把同一冻结命令重新置为 PENDING 并签发新卡（动作 `reopen_confirmation`），不重新整理、不重评。其余任务返回 `STATE_CONFLICT`。「回到确认卡」与「查看权限」只在任务此刻仍满足上述条件时出现在那条「没有写入」上（读模型查实时任务）；重新签发的卡沿用上一张卡的「已改」旧值。确认卡不再签发 `secondary_action=request_edit`；`request_edit` 输入种类与 `CONFIRMATION_EDIT` 处理路径只为发布瞬间正在修改的任务保留。

## 追踪记录与没覆盖的问题

- 每种循环结果都在会话条目上写 `loop_trace`（一步一条：提名的模型调用挂在本步；每个工具调用带工具、参数摘要、来源、条件、核对入口、状态、耗时、命中、空结果、截断、权限裁剪及原因、失败码与面向用户的说明；只读重试保留第一次失败）与 `loop_outcome`（终态，答不了时带原因）。写入提名（`nominate_write`，含先查再写回答上带的能力）与回答等待同样留痕，被驳回的提名也计一步；纯提名的任务流过程块由轮次阶段组成，先查再写则把循环步骤与阶段步骤并进同一条消息；同一条目再跑一次循环时，前一次的记录留在历史里。记录不含用户原句、结果明细与隐藏推理。
- 来源与条件由服务端从已校验的调用和数据层的结果生成：实体的名称由服务端按登录人权限解析后写入，解析不到时只写记录类型，模型给的名称不进入；知识标题只在数据层匹配到已发布文档后写入。参数摘要是提名 JSON 的截断，按约定保留。
- `GET /v1/assistant/conversation/entries/{entry_id}/trace?conversation_id=`：只读；会话或条目不属于当前登录人、已删除或不存在时返回 404。落库记录逐条校验，校验不过的步骤和不是记录的调用丢弃并计入 `invalid_steps`；切换前的记录按原样返回（没有 `call_index` 的并行调用按位置补上）。同一条目重试把已完成的记录留在 `previous[]`（最近 3 次），`attempts` 是 1 加保留的历史条数。
- 过程块条目是追踪记录的唯一投影：实时事件发送的就是随后落库的 `process` 块条目（封闭追加 `ProcessItem.calls / model_ms / rejected`），刷新时原样读出、不再二次转写；参数摘要不进过程块。
- 模型提名失败是独立终态：`loop_outcome.kind="error"`，回答「模型这次没有回应，没查完。已查到的部分保留。」，不写条目的根失败码，重试入口是重新回答。循环内部意外出错同样收在 `error`：已完成的步骤留痕，出错的那一步记为失败（说明固定为「助手内部出错，这一步没有查完。」），回答「这次没查完（助手内部出错）。可以重新回答。」。门槛卡只为查询契约接受的候选签发（门槛只作用于占比）；选中后才发现不能计算时按「按这个门槛计算失败」收尾，不报 500。
- 所有只读结果都签发重新回答动作（含门槛候选生成不了、候选不能用于这个指标、口径卡不可用这三类答不了）；等口径选择的卡片消息不签发。口径卡被回答后，提问那一轮里等待的步骤记为已完成并写明所选口径。门槛选择后的回答走同一执行器，写明「口径由你确认」；口径卡点选后的回答把管道自己的步骤写进 `loop_trace`，没有回答时记为 `cannot_answer` 并留一步失败。口径卡或门槛卡的点选轮在用户消息上带 `reask_text`（销售当时输入的原问题，不含服务端为图片补的识别文字），「编辑重问」回填它而不是所选项；「重新回答」同样重问原问题。
- 答不了的原因为 `not_in_crm` 或 `unsupported_combination` 时，向 `crm_assistant_uncovered_questions` 记一行（原因、模型写的「缺什么」不超过 1000 字、时间；按 `(team_id, entry_public_id)` 唯一；不含用户原句），随条目完成同一事务提交。迁移 [`191_assistant_uncovered_questions`](../../../CRM-Server/migrations/versions/191_assistant_uncovered_questions.py) 只建这张表。
- `GET /v1/assistant/uncovered-questions/weekly?weeks=12`（取 1–52）：本团队按业务时区 ISO 周的计数与最近 20 条示例；需要与指标登记申请相同的管理员权限（`ai:manage` 或 `system:config`），否则 403。
- 口径登记申请（CRM-306）：`POST /metric-requests/{public_id}/reject` 的理由必填（空理由 422，申请保持待处理）；`POST /metric-requests/{public_id}/retire` 停用已生效的口径，理由必填，停用后助手恢复询问；两者与管理员列表同一权限。`GET /metric-requests/mine` 只要登录，返回本人在本团队的申请、状态与原因。批准时服务端用 CRM-305 的登记校验这份口径，不通过保持待处理并说明原因；生效方式见[写入策略](write-policy.md)。

## 错误分类与恢复

| 类别 | 处理 |
| --- | --- |
| 业务缺口、未找到、候选歧义 | 仅真实可补的缺口才补字段；歧义先选择，不凭名称杜撰或写入目标。 |
| 权限拒绝、校验拒绝、配置错误 | 不报成功或假装内容缺失。已确定不可重试的业务拒绝退役确认；唯一例外是写入前的权限复核被拒（确定没写）：卡片退役、冻结内容保留，可经 `reopen_confirmation` 重新签发。明确的用户拒绝和旧阶段变化导致的跳过不是技术失败。 |
| `STATE_CONFLICT` | 补读最新权威状态，旧卡不可提交，不自动替用户确认。 |
| `RETRYABLE_DEPENDENCY_FAILURE` 等已知安全失败 | 仅在服务端允许、原任务/轮次仍匹配、版本及租约有效且幂等门禁通过时重处理原轮次。不重发原文或签发替代写入。 |
| `UNKNOWN_COMMIT_RESULT` | 可能已经提交但无足够证据；展示“结果待核对”而非成功或确定失败，保留先前的真实回执，不提供写入重试。 |

用户拒绝（`REFUSED` 语义）不是执行失败，不调用目标服务；前置条件变化且确定未调用时可 `SKIPPED`；业务拒绝且有确定未执行的证据才记 `REJECTED`。越过可能提交的边界后，不能把缺少回执当成 `SKIPPED` 或 `REJECTED`。

- 断线、刷新或迟到响应先补读原 `turn_id`（按 `after_seq`）并同步任务；若尚不知请求是否受理，按原请求键恢复，不能换键再写。任务、轮次和命令结果分开判断；租约恢复以持久状态继续，不重新解析整段对话。
- 已 `CLAIMED` 的商机命令只核对目标效果，临近或超过租约也不能自动重发。没有效果记录、读失败或无法归因不构成“未调用”证明；保留 `UNKNOWN` 或待核对，不用新卡掩盖它。没有确定未执行的证据时不得裁决拒绝；已 `STARTED` 且无法证明未提交时也一样。
- 同步/核对不是重试授权。`reprocess_allowed` 由服务端针对原轮次单独判断；正在运行的有效租约、已被更新轮次取代、活动已提交或提交未知均不允许盲目重处理。

## 模型调用观测

每次模型调用尝试（含重试）写一条 `assistant_model_call` 结构化日志，字段为 `stage`、`duration_ms`、`attempt`、`result`（`success`、`cancelled` 或失败码）。`stage` 沿用进度流的阶段名（`route`、`classify`、`locate`、`structure`、`judge`、`quality_gate`、`propose`），能力探测记为 `capability`，其余记为 `other`。P50/P95 由日志汇总，进程内不保留统计窗口。未知阶段名只记警告、不发进度事件，不中断本轮。
循环的每次提名同时记在它所在步骤的 `model_calls`（阶段、模型名、用时、结果、失败码），随「这一轮的记录」回看。

## 命令核对权限（迁移 149）

- 迁移 [`149_assistant_command_reconciliation_permission.py`](../../../CRM-Server/migrations/versions/149_assistant_command_reconciliation_permission.py)（revision `149_assistant_command_operator`）为 opt-in 角色 `ASSISTANT_COMMAND_OPERATOR` 授予 `assistant:commands:reconcile:team`，不自动赋给团队成员或既有角色。
- `GET /v1/assistant/unknown-commands`：普通团队成员仅可查本团队自己的 `UNKNOWN`；具该权限的核对员可查本团队 `CLAIMED` 与 `UNKNOWN`。团队从登录上下文取得；列表只给命令、任务和动作引用、状态、类型和核对时间，不含客户原文或表单明细。
- `POST /v1/assistant/unknown-commands/{action_public_id}/adjudicate`：仅具该权限者可在本团队裁决未决 claim，必须记录操作者与理由。成功须有精确目标提交效果，拒绝须有确定未执行的证据；无法证明时保持待核对。裁决不授权 CRM 写入、不恢复旧卡、不重试命令。

成功裁决核对当前签名确认或冻结表单、原操作者、命令指纹与目标效果。命令标记 `RECONCILED`、旧等待撤销、精确回执追加在同一事务；仅从已有冻结队列继续。当前没有持久的确定未执行证据来源，因此 `REJECTED` 返回 409，保留待核对。

源码入口：[`turns.py`](../../../CRM-Server/app/services/assistant/turns.py)、[`confirmation.py`](../../../CRM-Server/app/services/assistant/confirmation.py)、[`proposals.py`](../../../CRM-Server/app/services/assistant/proposals.py)、[`crm_effects.py`](../../../CRM-Server/app/services/assistant/crm_effects.py) 和 [`api/assistant.py`](../../../CRM-Server/app/api/assistant.py)。本文描述现行边界，不是旧 TRD 验收记录，也不证明本次运行验证通过。
