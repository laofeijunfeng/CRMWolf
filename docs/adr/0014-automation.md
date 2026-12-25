# ADR-0014：团队自动化（首版）架构与安全边界

- 状态：已采纳（CRM-308）
- 日期：2026-12-25
- 关联范围：`CRM-Server/app/models/automation.py`、`CRM-Server/app/services/automation/`、`CRM-Server/app/api/automations.py`、`CRM-Server/migrations/versions/193_automations.py`、`CRM-Client/src/views/settings/automation/`

## 背景

原「设置 → 提醒规则（`/settings/reminder-rules`）」仅覆盖固定字段定时提醒，无法支撑面向业务场景的「事后分析、起草、确认后写入」助手型自动化；同时未来系统需要为「条件满足当场生效」的联动规则预留统一入口。

## 核心决策

1. **统一入口与双分组定位**
   - 设置导航以「自动化（`/settings/automation`）」替代原「提醒规则」；旧路径 `/settings/reminder-rules` 自动重定向至 `/settings/automation?migrated=1` 并展示一次性迁移提示。
   - 列表分为「助手型流程（事后判断 · 写入前确认）」与「联动规则（条件满足 · 当场生效，首版仅占位不提供新建）」。
   - 复用现有 4 项权限码 `automation:read / create / edit / publish`，不新增权限码、不走团队所有者旁路（`allowOwnerBypass: false`）。

2. **六表数据模型与版本冻结**
   - 新增 `crm_automations`（含冗余 `last_run_id` 优化列表查询）、`crm_automation_versions`（不可变发布快照）、`crm_automation_events`（事务内事件收件箱与幂等去重表）、`crm_automation_runs`、`crm_automation_run_steps`、`crm_automation_confirmations`。
   - 草稿编辑与线上运行严格分离：编辑仅更新 `draft_config_json` 与 `draft_revision`；发布时生成不可变版本快照并启用；运行绑定触发时的 `version_id`，后续编辑不影响在途运行。
   - 历史版本支持「恢复为草稿」，需重新发布才影响线上。

3. **只读 Agent 沙箱与严格写入确认门禁**
   - Agent 步骤运行在自动化负责人（`owner_id`）的只读权限子集内：签发短生命周期 `purpose="agent_worker"` 令牌，剔除全部写权限，并通过进程内 ASGI 传输（`httpx.ASGITransport`）复用既有只读工具（7 个只读工具白名单）。
   - 执行前校验负责人是否仍为团队在职成员，失效时自动暂停自动化并通知管理员转交负责人。
   - 单步受最大工具步数（默认 6、上限 12）、单步超时、单次估算成本上限与团队日配额（`ConfigType.AUTOMATION`）共同约束；对结论中的金额/比例指标执行工具输出事实落地核验。
   - **写入前必须人工确认**：首版仅开放 3 类可确认写入动作（`follow_up_task`、`customer_activity`、`contact_supplement`）；合同/回款/发票/审批/权限等高风险变更在目录、校验、Agent 提名和执行四层硬拦截。
   - 确认卡支持独立确认页 `/automation-confirm/:publicId`（无需 `automation:read` 权限即可由确认人打开），支持确认人编辑草稿（带乐观锁 `expected_version`），确认落库时实时复核操作人对目标客户/联系人的写权限；无权限时卡片保持 `PENDING` 不失效且不写入 CRM；超时 7 天自动过期。
   - 新增客户动态与 AI 整理评分任务统一纳入 `submission_source = 'AUTOMATION'`，在 `crm_customer_activities` 与 `crm_customer_activity_ai_jobs` 的 CHECK 约束中同步放行，并与确认卡状态更新在同一数据库事务内原子提交。

4. **旧提醒规则无损迁移与防重水位**
   - 迁移脚本 `193_automations.py` 将原 `crm_reminder_rules` 中可执行规则（v1 可执行对象与全部 v2 规则）迁移为已发布的 `scheduled_reminder` 自动化（`version=1`），并将 `crm_reminder_rule_runs` 历史发送记录写入 `crm_automation_events`（`source_kind='legacy_waterline'`、`status='PROCESSED'`），确保切换后首次扫描不重发已通知记录。
   - 保留 `crm_reminder_rules` 与 `crm_reminder_rule_runs` 物理表用于回滚安全，代码层完全移除旧接口与旧页面。

5. **事件触发防环与保留策略**
   - CRM 写路径在事务提交前通过 SAVEPOINT 写入 `crm_automation_events`，提交后异步唤醒消费器；由自动化写入产生的 `submission_source='AUTOMATION'` 客户动态不回灌 `ACTIVITY_ADDED` 事件，防止循环触发。
   - 运行记录默认保留 90 天，定期清理时跳过仍存在 `PENDING` 确认卡的运行记录。

## 后果与约束

- 后续实现「联动规则」时可直接在 `crm_automations`（`kind='linkage'`）与列表第二分组内演进，无需再调整设置导航或权限目录。
- 试运行（`dry_run=true`）走完整只读链路但不发飞书通知、不生成确认卡、不写入 CRM，且不计入正式运行总数。
