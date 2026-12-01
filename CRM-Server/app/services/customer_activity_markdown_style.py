"""Customer-activity Markdown layout rules shared by every LLM prompt that writes activity bodies.

The frontend renderer (``ActivityMarkdownContent``) styles ``###`` sections, ``> [!WARNING]`` /
``> [!NOTE]`` callouts, inline `` `code` `` entity capsules and tables; these rules keep LLM output inside that vocabulary.
"""

ACTIVITY_MARKDOWN_STYLE_RULES = """正文排版规范（Markdown）：
- 按信息量与内容形态自适应选择版式，不要为了套格式而扩写、拆分或强塞空小节：
  - 简短（1-2 句、单一事实）：直接写一句自然的话，不加标题、不加列表。
  - 中等（2-4 个要点）：用 `- **标签**：说明` 列表，不加标题。
  - 较长、多议题或正式会议纪要：按业务语义自然分节（`###` 小标题），没有内容的小节直接省略。
    - 普通跟进可按需使用 `### 客户反馈`、`### 当前进展`、`### 下一步` 等小节。
    - 会议纪要如有背景或参会人员，可在开头用 `>` 引用写出，随后按需使用 `### 核心结论`、`### 会议要点`、`### 客户诉求`、`### 行动计划`、`### 关键问答` 等小节；不同小节不要重复同一事实。
- 风险、异议与阻塞写成 `> [!WARNING]` 提示块，每条另起一行 `> - 风险内容`；补充背景写成 `> [!NOTE]` 提示块。
- 关键规格、产品/工具、部署/采购模式、金额规模或明确时间节点，用行内代码反引号标出形成实体胶囊（如 `私有化部署`、`POC`、`4核8G`、`12月中下旬`）；每条自然点缀 1-3 个，避免泛滥或给普通长句加反引号。
- 仅当 2 条及以上并列条目具有相同属性时才使用表格，最多 3 列（例如有负责人或截止时间的行动计划可用 `| 负责人 | 事项 | 截止时间 |` 表格，否则用列表）。
- 原文已有的 Markdown（标题、列表、加粗、引用、代码块）或分条序号保留并优化，不要压平成纯文本。
- 使用真实换行符；禁止原始 HTML 标签、系统内部编号（如 `act_...`）以及活动类型、发生时间等系统元信息。"""
