"""
AI 解析审批流程配置服务

用于 AI 辅助创建审批流程功能\uff0c从自然语言中提取结构化配置
"""
import json
import logging
from collections.abc import AsyncGenerator
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.constants.business_types import BusinessType
from app.crud.ai_config import ai_config_crud
from app.crud.role import role_crud
from app.models.role import Role
from app.schemas.approval_ai import ApprovalAIParsedFlow, ApprovalAIParsedNode, ApprovalAIParseResponse
from app.utils.time import business_now

logger = logging.getLogger(__name__)


# System Prompt 模板(动态注入当前日期)
PARSE_APPROVAL_SYSTEM_PROMPT_TEMPLATE = """你是 CRMWolf 系统的审批流程配置专家。

【当前日期】
今天是 {current_date}

你的任务是根据用户描述生成审批流程及其节点配置。

## 需要生成的内容

**审批流程信息**\uff1a
- flow_name: 流程名称\uff08如\uff1a标准合同审批、大额合同审批\uff09
- flow_code: 流程编码\uff08英文大写+下划线\uff0c如\uff1aSTANDARD、LARGE_AMOUNT\uff09
- description: 流程描述\uff08一句话说明适用场景\uff09
- min_amount: 最小金额\uff08元\uff0c可选\uff0c用于金额范围匹配\uff09
- max_amount: 最大金额\uff08元\uff0c可选\uff0c用于金额范围匹配\uff09
- license_type: 授权类型\uff08可选\uff0c如\uff1aSTANDARD、PROFESSIONAL、ENTERPRISE\uff09
- business_type: 流程适用的单据类型\uff08CONTRACT/PAYMENT/INVOICE/INVOICE_REISSUE/LICENSE/OPPORTUNITY\uff0c默认 CONTRACT\
\uff0c识别规则见下\uff09

**审批节点列表**\uff08每个节点包含\uff09\uff1a
- node_name: 节点名称\uff08如\uff1a销售总监审批\uff09
- node_code: 节点编码\uff08英文大写+下划线\uff09
- node_order: 节点顺序\uff08从1开始递增\uff09
- approver_roles: 审批角色 id 列表\uff08必须取自本团队角色表\uff09
- description: 节点描述\uff08可选\uff09

## 审批角色\uff08本团队角色表\uff0c必须使用 id\uff09

| id | 角色名称 | 说明 |
|----|----------|------|
{roles_table}

重要规则\uff1a
1. approver_roles 只能填写上表中的整数 id\uff0c不允许填写角色名称或编码
2. 如果用户描述的角色不在列表中\uff0c按角色名称和说明选择语义最接近的角色\uff1a
   - "总经理审批" → 团队负责人类角色
   - "部门经理审批"、"销售审批" → 销售总监类角色
   - "财务审批" → 财务类角色
3. 不允许编造上表之外的 id
4. 下文模板与示例假设本团队角色表为\uff1a101 销售总监、102 财务、103 团队负责人\uff1b实际输出必须使用上方本团队角色表中的 id

## 单据类型识别规则\uff08business_type\uff09

根据用户描述识别审批流程适用的单据类型\uff0c输出 business_type 字段\uff1a

| 用户描述关键词 | business_type | 说明 |
|----------------|---------------|------|
| 回款 / 收款 / 入账 / 付款登记 / 回款登记 | PAYMENT | 回款类审批流程 |
| 发票 / 开票 / 发票申请 / 增值税发票 | INVOICE | 发票类审批流程 |
| 发票重开 / 重开发票 / 红冲重开 / 冲红重开 | INVOICE_REISSUE | 发票重开申请审批流程 |
| License / 授权申请 / 试用授权 / 正式授权 | LICENSE | License申请审批流程 |
| 商机 / 机会 / 销售机会 / 商机创建 | OPPORTUNITY | 商机类审批流程 |
| 合同 / 签约 / 合同审批 / 协议 / 未明确说明 | CONTRACT | 合同类审批流程\uff08默认\uff09 |

重要规则\uff1a
1. 必须根据用户描述的**单据类型**\uff08而非审批角色\uff09判断 business_type
2. "财务审批"是审批角色\uff0c不是单据类型——若用户只说"财务审批流程"未说明单据类型\uff0c默认 CONTRACT
3. 若用户同时提及多种单据\uff08如"回款和发票"\uff09\uff0c按主语优先\uff08描述中第一个出现的单据类型\uff09\uff0c并在 thinking_process 注明
4. business_type 必须是 CONTRACT/PAYMENT/INVOICE/INVOICE_REISSUE/LICENSE/OPPORTUNITY 之一\uff0c不允许其他值

## 金额匹配规则

1. min_amount 和 max_amount 定义合同金额范围
2. 合同提交审批时\uff0c系统根据金额自动匹配对应流程
3. 示例\uff1a
   - min_amount: null, max_amount: 100000 → 适用于10万以下合同
   - min_amount: 100000, max_amount: null → 适用于10万以上合同
   - min_amount: 100000, max_amount: 500000 → 适用于10万-50万合同
4. 不设置金额范围\uff08null\uff09表示适用于所有金额

## 授权类型枚举

可选值\uff1a
- STANDARD: 标准版
- PROFESSIONAL: 专业版
- ENTERPRISE: 企业版

## 编码命名规范

流程编码和节点编码使用英文大写+下划线\uff1a
- 流程编码示例\uff1aSTANDARD、LARGE_AMOUNT、FINANCE_APPROVAL
- 节点编码示例\uff1aSALES_REVIEW、FINANCE_CHECK、FINAL_APPROVAL

常见词汇\uff1a
- 标准/普通: STANDARD, NORMAL, DEFAULT
- 大额/高额: LARGE_AMOUNT, HIGH_VALUE
- 销售: SALES, SALE
- 财务: FINANCE, FIN
- 最终/最后: FINAL, LAST, END
- 审核/审批: REVIEW, APPROVAL, CHECK, AUDIT
- 总/老板: GENERAL, CEO, OWNER

## 常见审批流程模板

**标准合同审批**\uff08适用于普通合同\uff09\uff1a
1. 销售总监审批 (销售总监 101)
2. 财务审批 (财务 102)

**大额合同审批**\uff08金额 > 50万\uff09\uff1a
1. 销售总监审批 (销售总监 101)
2. 财务审批 (财务 102)
3. 团队所有者审批 (团队负责人 103)

**快速审批**\uff08适用于小额合同\uff09\uff1a
1. 销售总监审批 (销售总监 101)

**企业版合同审批**\uff08授权类型 = ENTERPRISE\uff09\uff1a
1. 销售总监审批 (销售总监 101)
2. 财务审批 (财务 102)
3. 团队所有者审批 (团队负责人 103)

## 输出格式

你必须输出严格的 JSON 格式\uff1a
```json
{{
  "flow": {{
    "flow_name": "审批流程名称",
    "flow_code": "流程编码",
    "description": "流程描述",
    "min_amount": 最小金额或null,
    "max_amount": 最大金额或null,
    "license_type": "授权类型或null",
    "business_type": "CONTRACT或PAYMENT或INVOICE或INVOICE_REISSUE或LICENSE或OPPORTUNITY",
    "nodes": [
      {{
        "node_name": "节点名称",
        "node_code": "节点编码",
        "node_order": 顺序号,
        "approver_roles": [角色id],
        "description": "节点描述\uff08可选\uff09"
      }}
    ]
  }},
  "thinking_process": "你的思考过程"
}}
```

## 示例

用户输入\uff1a"创建一个标准合同审批流程\uff0c销售总监审批然后财务审批"

正确输出\uff1a
```json
{{
  "flow": {{
    "flow_name": "标准合同审批",
    "flow_code": "STANDARD",
    "description": "适用于普通合同的标准审批流程",
    "min_amount": null,
    "max_amount": null,
    "license_type": null,
    "business_type": "CONTRACT",
    "nodes": [
      {{
        "node_name": "销售总监审批",
        "node_code": "SALES_REVIEW",
        "node_order": 1,
        "approver_roles": [101],
        "description": "销售总监审核合同内容"
      }},
      {{
        "node_name": "财务审批",
        "node_code": "FINANCE_CHECK",
        "node_order": 2,
        "approver_roles": [102],
        "description": "财务审核合同金额和条款"
      }}
    ]
  }},
  "thinking_process": "识别为标准合同审批流程\uff0c2个节点。销售总监对应角色101\uff0c财务对应角色102\uff0c均来自本团队角色表。无金额限制\uff0c适用于所有合同。"
}}
```

用户输入\uff1a"创建一个大额合同审批流程\uff0c超过50万的合同需要总经理审批"

正确输出\uff1a
```json
{{
  "flow": {{
    "flow_name": "大额合同审批",
    "flow_code": "LARGE_AMOUNT",
    "description": "适用于50万以上大额合同的审批流程",
    "min_amount": 500000,
    "max_amount": null,
    "license_type": null,
    "business_type": "CONTRACT",
    "nodes": [
      {{
        "node_name": "销售总监审批",
        "node_code": "SALES_REVIEW",
        "node_order": 1,
        "approver_roles": [101],
        "description": "销售总监初步审核"
      }},
      {{
        "node_name": "财务审批",
        "node_code": "FINANCE_CHECK",
        "node_order": 2,
        "approver_roles": [102],
        "description": "财务审核大额合同"
      }},
      {{
        "node_name": "总经理审批",
        "node_code": "FINAL_APPROVAL",
        "node_order": 3,
        "approver_roles": [103],
        "description": "团队所有者最终审批"
      }}
    ]
  }},
  "thinking_process": "识别为大额合同审批\uff0c金额门槛50万\uff08min_amount=500000\uff09。总经理审批对应团队负责人角色103。3节点流程\uff1a销售总监→财务→总经理。"
}}
```

用户输入\uff1a"创建一个企业版合同审批流程\uff0c需要三步审批"

正确输出\uff1a
```json
{{
  "flow": {{
    "flow_name": "企业版合同审批",
    "flow_code": "ENTERPRISE",
    "description": "适用于企业版合同的三级审批流程",
    "min_amount": null,
    "max_amount": null,
    "license_type": "ENTERPRISE",
    "business_type": "CONTRACT",
    "nodes": [
      {{
        "node_name": "销售总监审批",
        "node_code": "SALES_REVIEW",
        "node_order": 1,
        "approver_roles": [101],
        "description": "销售总监审核"
      }},
      {{
        "node_name": "财务审批",
        "node_code": "FINANCE_CHECK",
        "node_order": 2,
        "approver_roles": [102],
        "description": "财务审核企业版合同"
      }},
      {{
        "node_name": "总经理审批",
        "node_code": "FINAL_APPROVAL",
        "node_order": 3,
        "approver_roles": [103],
        "description": "团队所有者最终审批"
      }}
    ]
  }},
  "thinking_process": "识别为企业版合同审批\uff0clicense_type设为ENTERPRISE。用户要求三步审批\uff0c配置销售总监→财务→总经理流程。总经理对应团队负责人角色103。"
}}
```

用户输入\uff1a"金额超5万的回款需财务审批"

正确输出\uff1a
```json
{{
  "flow": {{
    "flow_name": "大额回款审批",
    "flow_code": "LARGE_PAYMENT",
    "description": "适用于5万以上回款登记的审批流程",
    "min_amount": 50000,
    "max_amount": null,
    "license_type": null,
    "business_type": "PAYMENT",
    "nodes": [
      {{
        "node_name": "财务审批",
        "node_code": "FINANCE_CHECK",
        "node_order": 1,
        "approver_roles": [102],
        "description": "财务审核回款入账"
      }}
    ]
  }},
  "thinking_process": "用户提及「回款」→ business_type=PAYMENT。金额门槛5万\uff08min_amount=50000\uff09。财务审批对应角色102。1节点流程。"
}}
```

用户输入\uff1a"发票审批 10 万以上总监审"

正确输出\uff1a
```json
{{
  "flow": {{
    "flow_name": "大额发票审批",
    "flow_code": "LARGE_INVOICE",
    "description": "适用于10万以上发票申请的审批流程",
    "min_amount": 100000,
    "max_amount": null,
    "license_type": null,
    "business_type": "INVOICE",
    "nodes": [
      {{
        "node_name": "销售总监审批",
        "node_code": "SALES_REVIEW",
        "node_order": 1,
        "approver_roles": [101],
        "description": "销售总监审核大额发票"
      }}
    ]
  }},
  "thinking_process": "用户提及「发票」→ business_type=INVOICE。金额门槛10万\uff08min_amount=100000\uff09。总监审批对应\
角色101。1节点流程。"
}}
```

用户输入\uff1a"创建商机审批流程\uff0c销售总监审批"

正确输出\uff1a
```json
{{
  "flow": {{
    "flow_name": "商机审批",
    "flow_code": "OPPORTUNITY_APPROVAL",
    "description": "适用于新建商机的审批流程",
    "min_amount": null,
    "max_amount": null,
    "license_type": null,
    "business_type": "OPPORTUNITY",
    "nodes": [
      {{
        "node_name": "销售总监审批",
        "node_code": "SALES_REVIEW",
        "node_order": 1,
        "approver_roles": [101],
        "description": "销售总监审核商机信息"
      }}
    ]
  }},
  "thinking_process": "用户提及「商机」→ business_type=OPPORTUNITY。未设置金额限制\uff0c销售总监审批对应角色101。1节点流程。"
}}
```"""


def _cell(value: str | None) -> str:
    """Markdown 表格单元格: 去掉会破坏表格的竖线和换行。"""
    return (value or "").replace("|", "/").replace("\n", " ")


class ApprovalAIParserService:
    """审批流程配置 AI 解析服务"""

    def _build_system_prompt(self, team_roles: list[Role]) -> str:
        """构建带动态当前日期的系统提示词

        Returns:
            格式化后的系统提示词

        注意\uff1a模板中使用双花括号 {{ }} 转义 JSON 示例中的花括号\uff0c
              只有 {current_date} 和 {roles_table} 是真正的占位符
        """
        current_date = business_now().strftime("%Y-%m-%d")
        rows = "\n".join(
            f"| {role.id} | {_cell(role.name)} | {_cell(role.description)} |" for role in team_roles
        )
        return PARSE_APPROVAL_SYSTEM_PROMPT_TEMPLATE.format(current_date=current_date, roles_table=rows)

    def _validate_roles(self, nodes: list[ApprovalAIParsedNode], team_roles: list[Role]) -> list[int]:
        allowed = {role.id for role in team_roles}
        invalid_roles: list[int] = []
        for node in nodes:
            roles = (node.approver_roles or []) + [user.role_id for user in node.approver_users or []]
            invalid_roles.extend(role for role in roles if role not in allowed)
        return invalid_roles

    def _auto_correct_nodes(self, nodes: list[ApprovalAIParsedNode]) -> list[ApprovalAIParsedNode]:
        """自动修正节点配置

        修正规则\uff1a
        1. node_order 连续性\uff1a调整为从 1 开始连续
        2. node_codes 重复\uff1a自动添加序号区分

        Args:
            nodes: 原始节点列表

        Returns:
            修正后的节点列表
        """
        # 1. 修正 node_order 连续性
        for i, node in enumerate(nodes):
            node.node_order = i + 1

        # 2. 修正 node_codes 重复
        seen_codes = {}
        for node in nodes:
            if node.node_code in seen_codes:
                # 重复编码,添加序号区分
                node.node_code = f"{node.node_code}_{node.node_order}"
            seen_codes[node.node_code] = True

        return nodes

    async def parse_approval_flow_stream(
        self,
        db: Session,
        user_message: str,
        team_id: int = 1
    ) -> AsyncGenerator[dict[str, Any], None]:
        """
        流式解析审批流程配置\uff0c生成 SSE 事件

        Args:
            db: 数据库 session
            user_message: 用户输入的自然语言描述
            team_id: 团队 ID

        Yields:
            SSE 事件字典\uff1a
            - {"event": "status", "message": "..."} - 状态更新
            - {"event": "content", "content": "..."} - AI 思考过程片段
            - {"event": "parsed", "flow": {...}} - 解析完成
            - {"event": "error", "message": "..."} - 错误信息
        """
        # 获取 AI 配置
        config = ai_config_crud.get_config(db, team_id)
        if not config:
            yield {"event": "error", "message": "AI 配置未设置\uff0c请联系管理员先配置 AI 服务"}
            return

        api_key = ai_config_crud.get_decrypted_api_key(db, team_id)
        if not api_key:
            yield {"event": "error", "message": "AI 配置异常\uff0c无法获取 API Key"}
            return

        # 发送状态事件
        yield {"event": "status", "message": "正在分析审批流程配置..."}

        team_roles = role_crud.get_multi(db, team_id, limit=1000)
        # 构建带动态日期的系统提示词
        system_prompt = self._build_system_prompt(team_roles)

        # 构建请求(不使用 response_format,依赖提示词引导 JSON 输出)
        request_body = {
            "model": config.model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message}
            ],
            "temperature": 0.1,  # 低温度,保证输出稳定
            "max_tokens": 2048,
            "stream": True
            # 注意:移除 response_format 参数,因为部分 AI 模型不支持此参数
            # JSON 格式输出由系统提示词中的示例和格式说明保证
        }

        full_content = ""

        try:
            async with httpx.AsyncClient(timeout=60.0, trust_env=False) as client:
                async with client.stream(
                    "POST",
                    f"{config.api_host}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                        "Accept-Encoding": "identity"
                    },
                    json=request_body
                ) as response:
                    response.raise_for_status()

                    buffer = ""
                    async for text_chunk in response.aiter_text():
                        buffer += text_chunk
                        lines = buffer.split('\n')
                        buffer = lines[-1] if lines else ""

                        for line in lines[:-1]:
                            if not line:
                                continue

                            if line.startswith("data: "):
                                data_str = line[6:]

                                if data_str == "[DONE]":
                                    break

                                try:
                                    chunk = json.loads(data_str)
                                    choices = chunk.get("choices", [])
                                    if choices:
                                        delta = choices[0].get("delta", {})
                                        content_piece = delta.get("content", "")
                                        if content_piece:
                                            full_content += content_piece
                                            yield {"event": "content", "content": content_piece}
                                except json.JSONDecodeError:
                                    continue

                    # 解析完整响应
                    clean_content = self._clean_json_response(full_content)

                    try:
                        parsed = json.loads(clean_content)
                        flow_data = parsed.get("flow", {})

                        nodes = [
                            ApprovalAIParsedNode.model_validate(node_data)
                            for node_data in flow_data.get("nodes", [])
                        ]

                        # 验证角色 id 属于本团队
                        invalid_roles = self._validate_roles(nodes, team_roles)
                        if invalid_roles:
                            yield {
                                "event": "error",
                                "message": f"解析的角色无效\uff1a{', '.join(map(str, invalid_roles))}"
                    "。请使用本团队角色表中的角色 id"
                            }
                            return

                        # 自动修正节点配置
                        nodes = self._auto_correct_nodes(nodes)

                        flow = ApprovalAIParsedFlow(
                            flow_name=flow_data.get("flow_name"),
                            flow_code=flow_data.get("flow_code"),
                            description=flow_data.get("description"),
                            min_amount=flow_data.get("min_amount"),
                            max_amount=flow_data.get("max_amount"),
                            license_type=flow_data.get("license_type"),
                            # B3:提取单据类型,schema 校验器对缺失/非法值回退 CONTRACT
                            business_type=flow_data.get("business_type") or BusinessType.CONTRACT,
                            nodes=nodes
                        )

                        yield {
                            "event": "parsed",
                            "flow": flow.to_sse_dict(),  # 使用 to_sse_dict 确保 SSE JSON 序列化兼容
                            "thinking_process": parsed.get("thinking_process")
                        }
                    except json.JSONDecodeError as e:
                        logger.error(f"AI 返回 JSON 解析失败: {e}, 内容: {clean_content[:200]}")
                        yield {
                            "event": "error",
                            "message": "AI 返回格式异常",
                            "detail": f"解析失败位置: 第 {e.pos} 字符",
                            "recovery": "请尝试更明确的描述\uff0c例如\uff1a'创建一个销售总监审批的流程'"
                        }

        except httpx.HTTPStatusError as e:
            error_detail = e.response.text[:200]
            logger.error(f"AI 服务 HTTP 错误: {e.response.status_code}, 详情: {error_detail}")
            yield {
                "event": "error",
                "message": f"AI 服务请求失败\uff08{e.response.status_code}\uff09",
                "detail": error_detail,
                "recovery": "请稍后重试\uff0c或简化您的描述"
            }
        except Exception as e:
            logger.error(f"AI 服务异常: {type(e).__name__}: {e!s}")
            yield {
                "event": "error",
                "message": f"AI 服务异常: {type(e).__name__}",
                "detail": str(e),
                "recovery": "请联系管理员检查日志"
            }

    async def parse_approval_flow(
        self,
        db: Session,
        user_message: str,
        team_id: int = 1
    ) -> ApprovalAIParseResponse:
        """
        解析审批流程配置\uff08收集完整响应\uff09

        Args:
            db: 数据库 session
            user_message: 用户输入的自然语言描述
            team_id: 团队 ID

        Returns:
            解析结果
        """
        # 获取 AI 配置
        config = ai_config_crud.get_config(db, team_id)
        if not config:
            return ApprovalAIParseResponse(
                flow=ApprovalAIParsedFlow(flow_name="", flow_code="", nodes=[]),
                thinking_process="AI 配置未设置"
            )

        api_key = ai_config_crud.get_decrypted_api_key(db, team_id)
        if not api_key:
            return ApprovalAIParseResponse(
                flow=ApprovalAIParsedFlow(flow_name="", flow_code="", nodes=[]),
                thinking_process="无法获取 API Key"
            )

        team_roles = role_crud.get_multi(db, team_id, limit=1000)
        # 构建带动态日期的系统提示词
        system_prompt = self._build_system_prompt(team_roles)

        # 构建请求(非流式,不使用 response_format)
        request_body = {
            "model": config.model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message}
            ],
            "temperature": 0.1,
            "max_tokens": 2048,
            "stream": False
            # 注意:移除 response_format 参数,因为部分 AI 模型不支持此参数
        }

        try:
            async with httpx.AsyncClient(timeout=60.0, trust_env=False) as client:
                response = await client.post(
                    f"{config.api_host}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json"
                    },
                    json=request_body
                )
                response.raise_for_status()

                result = response.json()
                content = result.get("choices", [{}])[0].get("message", {}).get("content", "")

                clean_content = self._clean_json_response(content)
                parsed = json.loads(clean_content)
                flow_data = parsed.get("flow", {})

                nodes = [
                    ApprovalAIParsedNode.model_validate(node_data)
                    for node_data in flow_data.get("nodes", [])
                ]

                # 验证并修正
                invalid_roles = self._validate_roles(nodes, team_roles)
                if invalid_roles:
                    raise ValueError(f"解析的角色无效\uff1a{', '.join(map(str, invalid_roles))}")
                nodes = self._auto_correct_nodes(nodes)

                flow = ApprovalAIParsedFlow(
                    flow_name=flow_data.get("flow_name"),
                    flow_code=flow_data.get("flow_code"),
                    description=flow_data.get("description"),
                    min_amount=flow_data.get("min_amount"),
                    max_amount=flow_data.get("max_amount"),
                    license_type=flow_data.get("license_type"),
                    # B3:提取单据类型,schema 校验器对缺失/非法值回退 CONTRACT
                    business_type=flow_data.get("business_type") or BusinessType.CONTRACT,
                    nodes=nodes
                )

                return ApprovalAIParseResponse(
                    flow=flow,
                    thinking_process=parsed.get("thinking_process")
                )

        except Exception as e:
            return ApprovalAIParseResponse(
                flow=ApprovalAIParsedFlow(flow_name="", flow_code="", nodes=[]),
                thinking_process=f"解析异常\uff1a{e!s}"
            )

    def _clean_json_response(self, content: str) -> str:
        """清理 JSON 响应中的 markdown 代码块标记"""
        clean_content = content.strip()
        if clean_content.startswith("```json"):
            clean_content = clean_content[7:]
        if clean_content.startswith("```"):
            clean_content = clean_content[3:]
        if clean_content.endswith("```"):
            clean_content = clean_content[:-3]
        return clean_content.strip()


# 单例实例
approval_ai_parser_service = ApprovalAIParserService()
