# 组件契约

本领域拥有可复用组件的目标行为、状态和组合契约；视觉令牌、可访问性和响应式基础规则由[基础规范](../foundations/README.md)唯一拥有。组件分层为 `ui` → `crmwolf` → 业务组件 → `views`，只允许上层引用下层，见[组件生命周期](../governance/component-lifecycle.md)。

| 主题 | 使用场景 |
| --- | --- |
| [组件选型](registry.md) | 组件状态、替代与受限原件。 |
| [按钮](button.md) | 触发明确操作。 |
| [输入](input.md) | 收集、校验和反馈输入。 |
| [表格](table.md) | 展示信息密集型数据。 |
| [数据视图状态面板](data-view-state-panel.md) | 加载、失败与空状态。 |
| [卡片](card.md) | 分组独立内容。 |
| [列表卡片](list-card.md) | 展示紧凑、可操作的同类型列表项（非抽屉页面）。 |
| [徽标](badge.md) | 展示短文本元信息。 |
| [标签页](tabs.md) | 切换同一上下文内容。 |
| [侧栏](sidebar.md) | 一级导航。 |
| [顶部栏](topbar.md) | 页面定位与全局操作。 |
| [用户菜单](user-menu.md) | 团队、账户和会话操作。 |
| [状态徽标](status-badge.md) | 表达业务状态。 |
| [浮层表面](overlay.md) | 统一菜单、面板、提示和模态外壳。 |
| [模态框与抽屉](modal-sheet.md) | 承载临时上下文任务。 |
| [详情抽屉](detail-sheet.md) | 页面级详情与编辑抽屉。 |
| [纸面骨架与行型库](detail-sheet-rows.md) | 抽屉的顶栏、信息条、两栏分组与行型选型。 |
| [确认对话框](confirm-dialog.md) | 确认、删除与放弃更改。 |
| [操作选项卡片](action-option-card.md) | 弹窗内带说明的下一步操作。 |
| [审批通知](approval-notification.md) | 审批入口和待办语义。 |

页面如何组合这些组件见[页面模式](../patterns/README.md)。

[返回设计系统根入口](../README.md)
