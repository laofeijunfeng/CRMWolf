# 质量门禁

- **用途：**定义 Agent 文档和实现的最低质量检查。
- **适用范围：**Agent PR、需求变更、功能扩展。
- **权威性：**本文件拥有 Agent 质量门禁规则。
- **相关规范：**[文档写作](authoring.md) · [权限边界](permission-boundary.md)

## 文档检查

- 每个 Markdown 文件不超过 100 行。
- 新增主题必须从根 README 可达。
- 规则冲突时更新唯一事实来源。

## 语义检查

顶层自然语言意图路由不得使用正则、关键词或硬编码分类来替代结构化语义判断。这个边界与 [ADR 0002](../../../docs/adr/0002-root-semantic-route-recovery.md) 中旧 Agent 的路由教训一致，但不把旧 Root 架构带入 `/assistant`。`temporal_evidence.py` 只做日历计算和交叉核对，不得作为时间语义的唯一来源（详见 [ADR 0006](../../../docs/adr/0006-assistant-temporal-model-structured.md)）。

语义结果必须由 AI structured output 产生，并通过 schema 校验。

## 写命令检查

业务写入以当前用户身份，经领域写服务及访问策略完成。

检查签发确认、冻结载荷、团队与对象权限、幂等、防重放及未知结果的恢复边界。

## 观测检查

按轮次和阶段关联模型调用、错误、写命令及确认状态；用户按服务端事件和回执区分处理中、确定失败、结果待核对和已提交。
循环的每一轮都留下一步一条的追踪记录（含每次模型调用）；过程块与「这一轮的记录」取自同一份记录，内部错误的原文不得进入用户可见字段。
发布前跑一次真实模型版评测并留存报告：固定脚本版与页面-助手同数套件随单测全过（含四维切片、`write_gate` 与 `no_business_writes`），真实模型报告经 `scripts/check_assistant_loop_live_eval_gate.py` 核对已确认达标线（[ADR 0013](../../../docs/adr/0013-sales-assistant-trace-eval-and-uncovered-questions.md)）。
