# ADR 0012：销售助手多会话、输入区与偏好约定

- **状态：**已接受（CRM-294「销售助手输入区与会话：快捷提问、当前上下文、我的偏好和问法」）。提测门禁的评审结论待补，见评审记录。
- **日期：**2026-12-18
- **取代关系：**不取代任何 ADR。本 ADR 细化 [ADR 0011](0011-sales-assistant-3-loop-and-write-nomination.md) 第 1 条的等待期间裁决（写入提名何时另开任务、何时只问一次）与第 3 条「跨会话只经我的偏好生效」，并落实其第 6 条清理表中的「等待时锁输入框的前端逻辑」；[ADR 0010](0010-bi-semantic-layer-and-scope-intersection.md) 第 6 条的封闭扩展方式不变，本 ADR 追加的协议字段都按它进入 `crm.agent.ui.v1`。
- **范围：**`/assistant` 的会话数据模型与地址栏、记录引用校验、等待期间的服务端规则与输入区禁用条件、待处理分类、快捷提问与问法、我的偏好与团队约定、回答反馈、`crm.agent.ui.v1` 追加字段、迁移 189 与 190、降级守卫与回滚边界。问答循环上限、写入提名与确认粒度仍由 ADR 0011 约束，本 ADR 不改。

## 背景

- 会话模型是一人一段：`crm_assistant_conversations` 上的 `uq_assistant_conversation_owner` 只把主键与 owner 配对，等价于每人最多一行；任务不归属会话；`/assistant` 没有地址栏标识，换话题只能在同一段里继续，刷新与分享只能回到最近一段。
- 等待卡（确认、表单、选择）和两选一的边界卡打开时锁住输入框，用户必须先处理卡片才能提问。这与 ADR 0011 第 1 条「有等待且是只读提问 → 进循环，原等待保留」相悖；ADR 0011 第 6 条已把「等待时锁输入框的前端逻辑」列入清理表（只删等待锁，不删结果待核对的锁），[交互编排策略](../../CRM-Docs/design-agent/runtime/interaction-policy.md)「等待卡打开时不插入查询」约定随实施修订。
- 用户带入的记录只有 `@客户` 一种，从详情页带来的记录不在请求契约里；循环签发的 `ask_question` 建议动作只显示在回答下方，与输入区脱节。
- 「待处理」的数字分散在侧边栏、移动端 Tab 与输入区，各自计算，可能不一致。
- ADR 0011 第 3 条把「我的偏好」留作跨会话口径的唯一去路（出处写「按你的偏好」），但没有数据、门禁与接口；团队约定没有载体。

## 决策

第 1–6 条是会话与等待的不变量，第 7–9 条是快捷提问、偏好、约定与反馈的边界，下游实现不得变通；第 10 条是界面协议追加与页面组合。

### 1. 一个用户多段会话，任务归属会话

- 会话仍只对其 owner（`team_id + user_id`）可见，他人的、已删除的与不存在的会话同样对待；变化只在数量：一个 owner 可以持有多段会话。
- 任务属于一段会话：`crm_assistant_tasks.conversation_id`（可空外键，索引 `(conversation_id, status)`）。`conversation_id` 为空的只允许是迁移前 owner 从未开过会话的旧任务；owner 的第一段会话建立时，这些任务随之归入。
- 迁移 [`189_assistant_multi_conversation`](../../CRM-Server/migrations/versions/189_assistant_multi_conversation.py)：删除 `uq_assistant_conversation_owner`；`crm_assistant_conversations` 新增 `title`、`title_edited`、`last_active_time`、`deleted_time` 与列表索引 `(team_id, user_id, deleted_time, last_active_time)`，存量会话的 `last_active_time` 取创建时间；`crm_assistant_tasks` 按 `(team_id, user_id)` 回填 `conversation_id`——迁移前每人至多一段会话，连接不产生歧义；列里原有的旧值一律不采用（旧版本留下的是归档表的编号，会与他人会话的编号撞上）。没有会话的任务先留空，在其 owner 首次建会话时归入。迁移在 MySQL 与 SQLite 上都可执行，升降级有单元测试。
- 降级守卫：只要任一 owner 持有多段会话，或存在已软删除的会话，降级即拒绝。上一版本假设每人恰好一段会话。

### 2. 每个请求指名会话，地址栏可还原

- 除 `POST /conversation/open`（打开 owner 最近一段，没有则建第一段）外，每个 `/conversation/*` 请求都带 `conversation_id`，服务端按 owner 解析这段会话。
- `/assistant` 的地址栏保留三个参数：`c=<会话 public_id>`（当前会话）、`ctx=<kind>:<id>`（从详情页带入的记录，`kind` 为 customer / opportunity / contract）、`task=<任务 public_id>`（要滚到的卡片）。记录名称不进地址栏。每段会话是一个独立的页面组件实例，输入草稿按会话隔离。
- 会话进行中切换走开时，这一轮交给后台继续；完成后「去确认」打开的是它所在的那段会话（`?c=`），每段会话各自一条交接记录，回到该会话时由它自己接管结果，不重复提示。

### 3. 列表、重命名与删除

- `GET /v1/assistant/conversations`：owner 的会话按最近活动倒序，游标是最后一行的活动键；`q` 匹配标题与 owner 在该会话里说过的话；每行带自己的 `pending` 计数（第 6 条）。`POST /v1/assistant/conversations` 新建会话，最近一段仍是空的直接复用，不堆积空会话。
- 默认标题取 owner 的第一句话（前 20 字），重命名后不再被覆盖。`PATCH /conversations/{public_id}` 重命名：要求 `expected_version`，但不递增会话版本——标题不是轮次状态。
- `DELETE /conversations/{public_id}` 是软删除（写 `deleted_time`），对 owner 不可见、不可恢复，重复删除仍返回 204。同一事务里把这段会话的全部 ACTIVE 任务置为 `CANCELLED`（动作 `conversation_deleted`）：作废的只是未发送的草稿，已写入的业务事实、回执与效果记录不动。
- 删除的拒绝条件：会话有请求在处理中，或任一任务有活动轮次、提交结果未知、未决的提议 claim、冻结待结算的汇总处置，返回 409，不删除任何内容。
- 不存在、已删除或他人的会话：`/conversation/*` 返回 404（与 `/conversations/*` 一致），客户端按「会话不可用」处理。
- 「你是在回答上面的问题，还是另说一件事？」选「另说一件事」后，这句话的写入提名直接另开任务，不再问第二遍，`@` 带入的客户随这句话进入写入门禁；重新回答（再答一次）沿用原问题的记录。

### 4. 记录引用先校验、后受理

- 文本发送（`POST /conversation/messages` 与 `/conversation/messages/stream`）可带 `records[{kind, id, source}]`：`kind` 为 customer / opportunity / contract，最多 3 条、每类至多 1 条；`source` 为 `mention`（`@` 手选）或 `page`（详情页带入），只用来决定优先级。客户端只报 id。
- 服务端在受理（claim）之前，按时间线同一套可见性规则校验每一条记录：不存在、属于其他团队或超出读范围时整次发送返回 409（「指定的记录不存在或你没有查看权限」），不存任何内容。通过校验的记录把解析出的名称一并存下，回显标签用这个名称，模型也只看到 id 与名称。
- 手选优先：同一类记录既有 `@` 手选又有页面带入时，以手选为准。写入门禁的客户绑定取这条客户，等同于原来的 `mentioned_customer_public_id`。
- `@` 搜索：客户始终可搜；商机、合同只在持有对应查看权限时出现在候选里。前端按权限过滤只是体验，可见性仍由上面的服务端校验裁决。

### 5. 等待期间：写入提名不落到等待中的任务，输入不因等待上锁

ADR 0011 第 1 条的顺序不变，以下是服务端裁决细则：

- 只读提问：进循环作答，任务级等待原样保留，等待中的任务不被推进。
- 写入提名且存在任务级等待：模型提名写入即另开任务，原草稿保留，不触碰等待中的任务（CRM-296 Q1=A 取代原「由写入转交的现有分类判定」；转交已随 ADR 0011 第 4 条的正式提名工具删除）。纠正当前草稿由模型提名为 `answer_wait(correction)`；只有它指向的等待与当前等待对不上时，才问一次「你是在回答上面的问题，还是另说一件事？」。
- 文本永远不是确认（ADR 0011 第 1 条）：交给等待的文本至多是补充或带逐字引文的纠正；`answer_wait` 提名「确认」只把原卡重新显示，不推进任务。
- 边界卡（`wait_assignment` 或 `task_boundary`）是一次性提问：用户的下一句即取代它，新句按 ADR 0011 第 1 条的顺序重新裁决，原卡留在历史里只读，不能再提交。
- `POST /conversation/focus` 接受该会话任一仍有等待的 ACTIVE 任务：只移动焦点，把它当前的等待作为实时卡片显示，不签发写入。
- 输入区不因等待上锁：等待卡与两选一边界卡打开时输入框照常可用。输入框只在加载中、处理中、结果待核对与发送结果未知时禁用，并用一行文字说明原因。结果待核对的锁保留（ADR 0011 第 6 条）；移动端输入胶囊的 `locked` 态同样只覆盖处理中与结果待核对。

### 6. 一份待处理分类

- `GET /v1/assistant/pending-summary` 把 owner 全部会话里的 ACTIVE 任务分为三类：`confirm`（等待决定：CONFIRMATION、CONFIRMATION_EDIT、PROPOSAL_FORM、FOLLOW_UP_DISPOSITION、PROFILE_PROPOSALS）、`supplement`（等待内容：FIELD、OBJECT_SELECTION、ACTIVITY_KIND、ENTITY_FORM、ENTITY_DEFERRED）、`reconcile`（提交结果未知，或有未决的提议 claim）。只在处理中、没有等待的任务不计入。
- 侧边栏徽标、移动端 Tab 徽标、顶栏计数、输入区上方的待处理摘要和历史列表每行的 `pending` 都取自这一份分类，任何位置不得自行统计。

### 7. 快捷提问与问法

- 输入框上方最多 3 个快捷提问，按语境只取一处：有等待时是补填、取消这条、问别的；回答后是最新一条回答的 `ask_question` 建议动作，下一条消息发出后消失；空闲时是固定示例，带入客户时带客户名。`ask_question` 不再显示在回答下方。
- `AskQuestionAction.write=true` 表示这个问题会发起写入，前端以前置圆点标识；点击只是把文字发出去，仍经同一写入提名与确认卡，不构成授权。
- `/` 菜单分两段：上半是能力目录给出的操作，每行带拼音首字母 `abbr`，输入时同样匹配；下半是「我的问法」。我的问法是个人保存的问法（`GET/POST /v1/assistant/saved-questions`、`PATCH/DELETE /saved-questions/{public_id}`，每人最多 50 条），不是团队共享；选中只回填输入框，不发送；「把这次提问存为问法」把最近一次提问存为问法。

### 8. 我的偏好与团队约定是提示数据，不是权限

- 我的偏好（`GET/PUT /v1/assistant/preferences`，PUT 整体替换）：角色说明、回答风格、已登记歧义词的默认含义、反馈分享方式（`always` / `ask` / `never`）。默认含义只接受已登记的词（`GET /v1/assistant/ambiguity-terms`）和已登记的候选含义；未登记的被拒绝、不保存，登记表不再提供的含义在读取时丢弃。
- 命中已登记歧义且有偏好默认含义时不出澄清卡，直接按该含义执行点击后会执行的同一确定性查询，回答写明口径来自偏好（「按你的偏好」）。门槛类提问永远不自动作答；按偏好执行失败时保留普通澄清卡，问题不丢。
- 团队约定（`GET /v1/assistant/conventions`；写入口需权限 `assistant:convention:manage:team`）分两种：`guidance` 是已发布且启用的正文每轮进入提示；`knowledge` 只有标题进入提示，正文经只读循环工具 `lookup_knowledge` 按标题读取（一步，占步数预算，单步 5 秒；团队范围取自服务端执行上下文，不取模型参数）。
- 约定的编辑只改草稿，不影响回答；发布后才生效，每份可单独停用。上限由服务端强制：单份约定正文至多 100000 字，写入时校验；启用中的指导合计至多 `ASSISTANT_GUIDANCE_MAX_CHARS`（30000 字），发布与启用时校验；`lookup_knowledge` 返回的知识正文按 `ASSISTANT_KNOWLEDGE_MAX_CHARS`（100000 字）截断。普通成员只读到已发布的正文。
- 权限归属：`assistant:convention:manage:team` 在目录里属 settings 分组、feature 类，进入团队所有者模板，不进 OPT_IN。迁移 [`190_assistant_settings`](../../CRM-Server/migrations/versions/190_assistant_settings.py) 只插入权限行：新团队随模板获得，既有团队在角色页看到「模板有更新」后，于该角色的权限面板「查看并同步」授予（[ADR 0009](0009-team-scoped-roles.md)）。
- 边界：偏好与约定以 JSON 数据进入用户提示，系统提示只有一条优先规则——与规则冲突时以规则为准。它们不扩大可查范围、不替换已登记的口径规则、不跳过确认；权限、口径与确认仍由服务端裁决。

### 9. 回答反馈

- 只读回答带「有用 / 没用」：`POST /v1/assistant/conversation/entries/{entry_id}/feedback`（`conversation_id`、`rating`、`share_consent`）。只能评价 owner 自己已完成的只读回答。
- 是否分享由服务端按偏好决定，客户端不能指定：`always` 分享，`ask` 只在本次同意时分享，`never` 不分享；未保存的偏好按 `ask` 处理。反馈不改变回答，也不触发任何写入。

### 10. 封闭协议追加与页面组合

按 ADR 0010 第 6 条在 `crm.agent.ui.v1` 内追加，不新开版本：

| 追加字段 | 含义 | 渲染位置 |
| --- | --- | --- |
| `AskQuestionAction.write` | 该问题会发起写入 | 输入框上方的快捷提问，前置圆点 |
| `ConversationView.title` | 会话标题（默认取自第一句话，或 owner 改过） | 顶栏，可重命名 |
| `ConversationView.waiting_hint{text, task_public_id}` | 焦点任务等待的服务端文案与要滚到的卡片 | 输入区上方的反馈条，右侧「去确认」 |
| `ConversationMessage.records[{kind, id, name}]` | 已发消息带的记录与解析出的名称 | 该条用户消息的记录标签 |
| 能力动作 `abbr` | 拼音首字母 | `/` 菜单操作行右侧 |

- 问答循环契约随之追加两处：`answer` 提名可带 `suggestions`（至多 3 条，标签加 write 标记），服务端签发为 `ask_question` 动作；新增只读工具 `lookup_knowledge`（第 8 条）。
- 页面组合：一条顶栏（标题可重命名、新建会话、历史会话、待处理、会话菜单）；输入区四层自上而下为快捷提问、输入框、左下角上下文指示、工具与发送。视觉与交互规则见[助手页](../../CRM-Docs/design-system/patterns/assistant-page.md)，端点见[销售助手命令契约](../../CRM-Docs/design-agent/runtime/assistant-command-contract.md)。
- 入口文案以「问任何事」为主、以「描述一次客户沟通」为辅，不再以「交给我整理」作唯一引导（ADR 0011 第 6 条）；输入区不再有「请先处理上方的待办卡片」的锁定提示。

## 结果与风险

- 迁移 189 是带数据回填的迁移，ADR 0011 的「切换与清理不含数据迁移」自此不再适用于会话表。用户一旦新建或删除过会话，数据库就不能降级，回滚只能是应用回滚；早于 189 的应用版本按「每人一段」运行，只作最后手段。
- 删除对 owner 不可恢复：没有回收站或撤销入口。产品不提供恢复，靠 409 守卫拦住处理中与待核对的会话。
- 输入不因等待上锁后，用户可在等待期间连续发送多句。顺序仍由会话租约与 ADR 0011 第 1 条的固定顺序裁决；边界卡被下一句取代后不再可答，这是设计选择，不另设提示。
- 偏好与约定是用户或管理员可写的文本，进入提示后有被当作指令的风险。防线是「数据而非指令」的提示写法、系统提示里的一条优先规则和服务端裁决；指导每轮全文进提示，成本与延迟随篇幅上升，由 3 万字预算封顶。
- `lookup_knowledge` 占一步预算：读取知识可能挤占数据查询的步数，由模型提名权衡，服务端不另给预算。
- 等待提示与待处理摘要都是服务端文案与计数，规则变更须同批修改服务端，前端不得自行拼文案。

## 验证与回滚

- 文档：运行 `bash CRM-Docs/scripts/check-doc-location.sh`、`node CRM-Docs/scripts/check-design-system-docs.js` 与链接可达检查；design-agent 单文件不超过 100 行。
- 下游实现须证明：他人的会话不可读写；删除只作废草稿、不动已写事实，处理中与待核对时返回 409；迁移 189 在多会话或软删除存在后拒绝降级；不可见的记录使整次发送不落库，手选覆盖页面带入；等待中的任务不因写入提名被推进，文本不构成确认，边界卡被下一句取代后只读；等待卡打开时输入框可用，结果待核对时仍禁用；各处徽标与 `pending-summary` 一致；未登记的默认含义与超预算的发布被拒绝；`lookup_knowledge` 只读本团队已发布且启用的知识；反馈分享按偏好执行。
- 回滚：前后端同批回滚应用；迁移 189 与 190 保留在数据库，不随应用回滚降级（第 1 条的降级守卫）。迁移 190 的降级删除四张设置表，并只在没有任何角色引用时删除权限行——团队特意授予的权限不因降级丢失。

## 评审记录

- **门禁**：CRM-294 的两个人类门禁——方案门禁「进入开发」，提测门禁「提测」。
- **负责人**：CRM-294 负责人。
- **评审记录**：见 HiFox 任务 CRM-294 评论（提测时补）。
