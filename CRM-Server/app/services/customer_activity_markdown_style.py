"""Customer-activity Markdown layout rules shared by every LLM prompt that writes activity bodies.

The frontend renderer (``ActivityMarkdownContent``) styles ``###`` sections, ``> [!WARNING]`` /
``> [!NOTE]`` callouts and tables; these rules keep LLM output inside that vocabulary.
"""

ACTIVITY_MARKDOWN_STYLE_RULES = """正文排版规范（Markdown）：
- 按信息量选择版式，不要为了套格式而扩写或拆分：
  - 简短（1-2 句、单一事实）：直接写一句自然的话，不加标题、不加列表。
  - 中等（2-4 个要点）：用 `- **标签**：说明` 列表，不加标题。
  - 较长或多议题：按业务语义分节，用 `### 客户反馈`、`### 当前进展`、`### 下一步` 等小标题；没有内容的小节直接省略。
- 风险、异议与阻塞写成 `> [!WARNING]` 提示块，每条另起一行 `> - 风险内容`；补充背景写成 `> [!NOTE]` 提示块。
- 仅当 2 条及以上并列条目具有相同属性时才使用表格，最多 3 列。
- 原文已有的 Markdown（标题、列表、加粗、引用、代码块）或分条序号保留并优化，不要压平成纯文本。
- 使用真实换行符；禁止原始 HTML 标签、系统内部编号（如 `act_...`）以及活动类型、发生时间等系统元信息。"""

MEETING_MARKDOWN_STYLE_RULES = """会议纪要补充规范：
- 分节顺序：开头用 `>` 引用写会议背景与参会人员。
- 随后依次为 `### 核心结论`、`### 会议要点`、`### 客户诉求`、`### 行动计划`、`### 关键问答`。
- 风险放在最后的 `> [!WARNING]` 提示块；没有内容的小节直接省略。
- 行动计划只写人类可读信息：有负责人或截止时间时用 `| 负责人 | 事项 | 截止时间 |` 表格，否则用列表。
- 会议要点不要重复客户诉求、核心结论、风险与异议中已写过的事实。"""
