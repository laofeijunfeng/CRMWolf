# CRMWolf 销售助手规范

现行入口是 Web `/assistant`，通过 `/v1/assistant` 录入客户活动，并在活动提交后独立处理跟进任务及商机建议；也提供只读的明细查询与经营分析（[ADR 0010](../../docs/adr/0010-bi-semantic-layer-and-scope-intersection.md)）。旧 `/agent` 不再接收新输入，见 [ADR 0003](../../docs/adr/0003-legacy-agent-entry-retirement.md)。3.0 起 `/assistant` 回答 CRM 内的任何问题、代为发起已有写入，入口规则、循环上限与切换清理标准见 [ADR 0011](../../docs/adr/0011-sales-assistant-3-loop-and-write-nomination.md)。

模型负责提取语义、证据和候选；服务端负责校验真实对象、确定唯一当前交互、授权、幂等与执行。页面只投影权威任务状态和回执，不通过文案推断业务结果。

| 查阅 | 规范 |
| --- | --- |
| 产品边界 | [产品定位](foundations/product-positioning.md) |
| 前端与交互 | [Agent UI 平台边界](runtime/agent-ui-platform.md) · [交互编排策略](runtime/interaction-policy.md) · [分析结果 UI 契约](runtime/analytics-ui-contract.md) |
| 模型与质检 | [结构化输出](runtime/structured-output.md) · [跟进质量评估](runtime/follow-up-quality.md) |
| 写入与恢复 | [销售助手命令契约](runtime/assistant-command-contract.md) · [权限边界](governance/permission-boundary.md) |
| 领域规则 | [客户活动实施规格](roadmap/customer-activity-workflow-parity-spec.md) · [ADR 0001](../../docs/adr/0001-customer-activity-workflow-parity.md) |
| 3.0 规则与评审基准 | [ADR 0011](../../docs/adr/0011-sales-assistant-3-loop-and-write-nomination.md) · [设计规范 v2.0（归档）](../requirements/2026-12-16-sales-assistant-3-design-spec-v2.0.md) · [PRD v1.6（归档）](../requirements/2026-12-16-sales-assistant-3-prd-v1.6.md) |
| 多会话与输入区（CRM-294） | [ADR 0012](../../docs/adr/0012-sales-assistant-multi-conversation-and-input-area.md) |
| 追踪、评测与没覆盖问题（CRM-295） | [ADR 0013](../../docs/adr/0013-sales-assistant-trace-eval-and-uncovered-questions.md) |
| 文档与评审 | [治理规范](governance/README.md) |
