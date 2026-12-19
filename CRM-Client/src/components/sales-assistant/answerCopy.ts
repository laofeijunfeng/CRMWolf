import { formatAgentUIValue } from '@/components/agent-ui/agentUIFormatting'
import { flattenAgentUIBlocks, type AgentUIBlock, type AgentUIRenderableBlock } from '@/schemas/agent-contracts/ui-blocks'

// A Markdown table cell cannot hold a pipe or a line break.
const tableCell = (text: string): string => text.replace(/\|/g, '\\|').replace(/\r?\n/g, ' ')

const tableMarkdown = (block: Extract<AgentUIRenderableBlock, { type: 'table' }>): string => {
  const header = `| ${block.columns.map((column) => tableCell(column.label)).join(' | ')} |`
  const divider = `| ${block.columns.map(() => '---').join(' | ')} |`
  const rows = block.rows.map((row) => {
    const values = new Map(row.cells.map((cell) => [cell.column_key, cell.value] as const))
    const cells = block.columns.map((column) => {
      const value = values.get(column.key)
      return value === undefined ? '' : tableCell(formatAgentUIValue(value))
    })
    return `| ${cells.join(' | ')} |`
  })
  return [header, divider, ...rows].join('\n')
}

const lines = (parts: (string | null | undefined)[]): string => (
  parts.filter((part): part is string => part !== null && part !== undefined && part !== '').join('\n')
)

/** What one block contributes to the copied answer; process and navigation-only blocks contribute nothing. */
const blockText = (block: AgentUIRenderableBlock): string | null => {
  switch (block.type) {
    case 'text': return block.text
    case 'metric_group': return block.metrics.map((metric) => `${metric.label}：${formatAgentUIValue(metric.value)}`).join('\n')
    case 'table': return tableMarkdown(block)
    case 'entity_list': return block.items.map((item) => `- ${item.entity_ref.display_name}`).join('\n')
    case 'notice': return lines([block.title, block.text])
    case 'error': return lines([block.title, block.message])
    case 'timeline': return block.items.map((item) => lines([item.title, item.description])).join('\n')
    case 'interaction': return block.prompt
    default: return null
  }
}

/** The answer as Markdown for 「复制」: text, metrics, tables, record lists, timelines, notices, errors and the card prompt in display order, never the process block. */
export const composeAnswerMarkdown = (blocks: readonly AgentUIBlock[]): string => (
  flattenAgentUIBlocks(blocks)
    .map(blockText)
    .filter((text): text is string => text !== null && text.trim() !== '')
    .join('\n\n')
)
