# 产品定位

- **用途：**定义 `/assistant` 的产品边界与能力分路。
- **适用范围：**Web `/assistant` 的写入、明细查询与只读分析。
- **权威性：**本文件拥有销售助手的产品边界；分析底座不变量见 [ADR 0010](../../../docs/adr/0010-bi-semantic-layer-and-scope-intersection.md)。
- **相关规范：**[Agent UI 平台边界](../runtime/agent-ui-platform.md) · [权限边界](../governance/permission-boundary.md)

`/assistant` 是面向销售的 CRM 助手，不是通用聊天助手。它按能力分为三路，分路由 AI 结构化输出决定：

- `WRITE`：跟进记录、会议纪要和资料新建，走下方主链路，确认与门禁不变。
- `DETAIL_QUERY`：单个对象或列表的明细查询，只读。
- `BI_ANALYTICS`：经受控语义层的汇总、趋势、对比、下钻，以及定量加定性的归因，只读。一期覆盖客户、商机、合同、回款，以及客户活动的只读归因。

## 主链路：跟进 → 商机

- 从自然语言解析客户、跟进记录或会议纪要、下一步动作及时间。使用授权的客户和业务上下文，遇到不明确的对象或缺失的必填信息时先澄清。
- 通过质量与下一步行动门禁后，由服务端签发写入确认。活动保存后，可独立生成商机创建或阶段推进建议；销售承诺和跟进任务仍受活动来源与领域规则约束。
- 不把叙述中的商机信号当作执行授权。商机写命令需经用户确认和领域权限、审批及状态校验；后续动作失败不得回滚跟进记录。

写入主链路不包括线索、合同、回款、发票、License 或客户基础信息维护；查询与分析只读，不产生写命令。不了解或无权读取的信息不得补造。

相关规范：[销售助手命令契约](../runtime/assistant-command-contract.md) · [客户活动实施规格](../roadmap/customer-activity-workflow-parity-spec.md) · [ADR 0010](../../../docs/adr/0010-bi-semantic-layer-and-scope-intersection.md)。
