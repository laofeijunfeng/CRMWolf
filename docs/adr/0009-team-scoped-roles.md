# ADR 0009：角色按团队隔离 + 岗位模板

- **状态：**已接受（CRM-232，史诗 CRM-227「角色权限体系重建」）
- **日期：**2026-12-03
- **范围：**`roles` 表结构、团队创建、角色管理页、团队管理员判断、审批流程审批人、AI 审批流程生成。

## 背景

`roles` 是全局表，所有团队共用同一行「销售」。任一团队的管理员改了角色权限，其他团队一起变；角色用代码常量（`TEAM_ADMIN`、`SALES_DIRECTOR` 等）识别，新增岗位要改代码；审批节点存角色代码字符串，AI 生成审批流程也只能从写死的角色表里选。

## 决策

### 角色归属团队

- `roles` 新增 `team_id`（外键 `teams.id`），唯一约束改为 `(team_id, name)`：不同团队可以有同名角色，同一团队内不能重名。
- 删除 `roles.code`。角色只用 `id` 引用；需要识别内置岗位时用 `template_key`。
- 所有角色查询、授权、成员分配都按当前团队过滤；访问其他团队的角色返回 404（不暴露是否存在）。

### 岗位模板

- `CRM-Server/app/permissions/catalog.py` 的 `TEMPLATES` 定义 7 个岗位模板：团队所有者、销售总监、销售、财务、售前、交付、只读高管。权限条目上的模板标记决定每个模板的默认权限。
- 创建团队时按模板复制 7 个角色及授权（`role_crud.create_from_templates`），创建者获得团队所有者角色。
- 模板角色记录 `template_key` 和 `template_synced_codes`（上次同步时的模板权限基线）。团队可以自由修改模板角色的名称和权限，修改只影响本团队。

### 模板更新：提示，不自动下发

- 模板新增权限后，`template_codes(key) - template_synced_codes` 即为待同步权限，角色列表返回 `template_pending_count`，角色页显示「模板有更新 · 同步」。
- 只有团队成员确认同步（`POST /v1/roles/{id}/template-sync`，需要 `permission:manage`）才会授予；同步只增不减，不收回团队已有的权限，并推进基线。
- 不再在应用启动时自动给角色授权或补种角色。

### 身份判断

- 团队管理员 = 持有 `template_key == "team_owner"` 的角色；销售总监同理用 `sales_director`。不按角色名判断。
- 团队所有者角色不可删除；有成员的角色不可删除。

### 审批

- 审批节点 `approver_roles` 存本团队角色 id（int），`approver_users[].role_id` 为选择成员时所在的角色。保存流程时校验角色属于当前团队、成员仍属于该角色（`validate_node_roles`）。普通流程编辑与 AI 生成走同一校验。
- AI 审批流程生成把当前团队的角色表（id、名称、描述）注入提示词，输出角色 id；团队自定义角色同样可选。删除 `app/constants/approval_roles.py`。

## 迁移

`180_team_scoped_roles` 把全局角色复制到每个团队：

- `TEAM_ADMIN`/`SALES_DIRECTOR`/`SALES_MEMBER`/`FINANCE` 映射到 `team_owner`/`sales_director`/`sales`/`finance`，复制到每个团队并带上原授权；
- 其他全局角色只复制到实际有成员使用它的团队（`template_key` 为空，视为自定义角色）；
- 售前、交付、只读高管按迁移内冻结的模板补齐，名称冲突时追加「（模板）」；
- 用户角色、审批节点的角色引用改写为团队内角色 id。

降级会把角色合并回全局表，团队间的差异无法还原（有损）。

## 后果

- 新增岗位不需要改代码：团队直接新建角色并勾选权限。
- 新增内置模板权限需要团队手动同步；未同步的团队保持原样。
- 依赖角色代码的脚本和接口不再可用；`/me/roles` 返回 `{id, name, template_key}`。
