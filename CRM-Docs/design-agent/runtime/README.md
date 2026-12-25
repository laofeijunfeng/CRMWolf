# 运行时规范

本目录按主题说明销售助手 `/assistant` 的运行时契约。

| 主题 | 使用场景 |
| --- | --- |
| [结构化输出](structured-output.md) | 定义 AI 输出 schema、校验和 fallback 行为。 |
| [跟进质量评估](follow-up-quality.md) | 定义跟进记录创建前的质量评分、补充问题和阈值策略。 |
| [交互编排策略](interaction-policy.md) | 选择单轮唯一用户交互动作和动作优先级。 |
| [Agent UI 平台边界](agent-ui-platform.md) | 读取任务投影、发起当前交互、展示回执和只读历史。 |
| [分析结果 UI 契约](analytics-ui-contract.md) | 冻结 ChartBlock、口径来源、分析上下文与查询修正动作。 |
| [分析澄清契约](analytics-clarification-contract.md) | 冻结口径歧义登记、澄清卡生命周期、回答状态与改问入口、相对周期。 |
| [分析归因证据契约](analytics-attribution-evidence.md) | 冻结回款率归因问题的服务端事实包：两张查询、过程、状态条与追问入口。 |
| [销售助手命令契约](assistant-command-contract.md) | 冻结确认、幂等、目标效果、对账权限及恢复。 |
| [写入策略](write-policy.md) | 冻结每一类写入的确认、幂等、结果不确定与提名方式，以及页面关键操作清单。 |

[返回 Agent 根入口](../README.md)
