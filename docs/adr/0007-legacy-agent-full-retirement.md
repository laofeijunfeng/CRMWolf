# ADR 0007：旧 AI Agent 全量退役与分阶段数据归档清理

- **状态：**已接受（CRM-186 方案，取代 ADR 0003 中「不删表、不做整体旧代码清理」两句；ADR 0003 其余条款继续有效）
- **日期：**2026-11-29
- **范围：**销售助手 `/assistant` 后台异步任务面板下线、旧 AI Agent 1.0 API/后台恢复任务/客户智能写侧/编排代码整体退役，以及阶段二可审计归档与清理流程。

## 背景

ADR 0003 已关闭旧 AI Agent 1.0 的 Web 与飞书新输入，并在入口退役阶段明确「不清凭据、不删表、不扩成全站 404，也不做整体旧代码清理」。随着销售助手 2.0（`/assistant`）与页面表单 AI 链路稳定运行，旧 Agent 1.0 残留的 API 路由、后台恢复扫描任务、客户智能写/刷新钩子、旧前端死代码及「后台异步任务」面板已不再服务活跃业务，反而持续产生无效扫描日志、历史死数据写入与维护负担。

## 决策

本 ADR **显式取代** ADR 0003「决策」与「结果与风险」中关于「不删表、不扩成全站 404、不做整体旧代码清理」及保留旧 Web 410 / 旧回合恢复的条款，改为分两阶段彻底退役：

1. **阶段一（代码退役，零删表、零删数据）：**
   - 销售助手下线「后台异步任务」面板与 `GET /v1/assistant/operations`，保持 `CRM-Docs/design-agent/runtime/agent-ui-platform.md` 为唯一平台边界。
   - 整体删除旧 AI Agent 路由与端点：`/v1/agent/*`、`/v1/agent-query/*`、`GET /health/customer-intelligence`、`GET /v1/customers/intelligence/runs`、`GET /v1/customers/{customer_id}/agent-submissions/{submission_id}`，统一返回 HTTP 404。
   - 前端删除 `/agent`、`/settings/agent-run-log` 旧路由及 `src/api/agent.ts` 死代码，补齐通用通配 404 路由（`/:pathMatch(.*)*` → `NotFound.vue`）。
   - 移除后台恢复调度 `agent_turn_execution_recovery` 与 `customer_opportunity_suggestion_recovery` 及无主 `CUSTOMER_INTELLIGENCE_*` 配置；清理客户智能写/刷新链路及所有业务入口钩子，保证新建/更新业务对象后对 `crm_customer_intelligence_runs`、`crm_agent_workflow_actions`、`crm_agent_async_operations` 零写入。
   - 拆分保留页面表单活跃依赖的 `crm_agent_idempotency_keys` 至独立最小模块 `app/{models,crud,schemas}/ai_write_idempotency.py`（移除对 `crm_agent_sessions.id` 的 ORM 外键声明）；`CompletedWorkAPIAdapter` 改为进程内直调 `work_summary_service.list_completed_work`。
   - 保留 `customer_intelligence_context_service.py`（只读上下文聚合）、`customer_enrichment_job_service.py`、`customer_activity_ai_job_service.py`、`follow_up_confirmation_delivery_*` 与销售助手 2.0 / 查询引擎基础组件。
   - **不在此阶段修改 Alembic head 删表**，确保阶段一上线与回滚均不破坏存量表结构。

2. **阶段二（独立数据归档与清理，阶段一稳定观察后执行）：**
   - 通过 `CRM-Server/scripts/archive_and_prune_legacy_agent_data.py` 对退役表及 `crm_langgraph_checkpoint*` 中旧前缀线程（`customer-profile%`、`crm_agent%`）全量导出为 `<table>.jsonl.gz` + `schema.sql` + `checkpoints_legacy_threads.jsonl.gz` + `manifest.json`（含行数与 SHA256），默认归档至 `/var/backups/crmwolf/crm-186-retirement-YYYYMMDD/` 并保留 90 天。
   - 行数、gzip 与 SHA256 校验全部通过后，按每批 1000 行（`DELETE ... LIMIT 1000`）渐进清理旧前缀 checkpoint 行，显式排除 `confirmation_delivery`、`customer_activity_post_commit`、`customer_initial_enrichment` 等在用前缀。
   - 数据归档与 checkpoint 清理完成后，再通过独立阶段二 Alembic 迁移删除 14 张退役表：`crm_agent_sessions`、`crm_agent_messages`、`crm_agent_tool_calls`、`crm_agent_workflow_actions`、`crm_agent_ui_actions`、`crm_agent_memory_entries`、`crm_agent_query_result_sets`、`crm_agent_async_operations`、`crm_agent_async_operation_events`、`crm_agent_turn_executions`、`crm_agent_checkpoint_migration_journal`、`crm_customer_intelligence_runs`、`crm_customer_activity_agent_origins`、`crm_customer_opportunity_suggestion_jobs`（保留 `crm_agent_idempotency_keys`）。

3. **ADR 0003 持续有效条款（明确保留）：**
   - 飞书入口（`app/api/im_bots.py`、`app/services/im_feishu.py`）继续保留解密、配置归属、App ID、Token、事件身份、URL verification 与立即协议 ACK 最小闭环。
   - 第三方凭据与 OAuth 登录/审批通知字段及能力继续保留。
   - `crm_langgraph_checkpoint*` 表及在用业务线程继续保留，不受旧线程清理影响。

## 结果与风险

- 阶段一上线后，启动日志与运行态彻底消除旧 Agent 恢复扫描与旧智能后台刷新；页面表单 AI 确认创建、客户初始补全、跟进确认中心与销售助手 2.0 不受影响。
- 两阶段完全解耦：阶段一可标准 Git revert 秒级回滚；阶段二回滚仅从 `schema.sql` 与 `manifest.json` 归档恢复结构与历史数据，严禁重放旧 Agent 执行或重启旧恢复任务。
