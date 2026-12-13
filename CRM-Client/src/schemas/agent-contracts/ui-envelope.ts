import { z } from 'zod'

import { AgentUIActionSchema } from './ui-actions'
import { AgentUIBlockSchema, AnalysisContextItemSchema } from './ui-blocks'

export const AgentUIMetadataSchema = z.object({
  display: z.enum(['MESSAGE', 'STATE_UPDATE']).default('MESSAGE'),
  route: z.enum(['QUERY', 'WORKFLOW', 'CLARIFY', 'CHITCHAT']).nullable().optional(),
  result_set_id: z.string().min(1).max(128).nullable().optional(),
  accessibility_label: z.string().max(10000).nullable().optional(),
  analysis_context_chips: z.array(AnalysisContextItemSchema).max(12).nullable().optional()
}).strict()

export const AgentUIEnvelopeSchema = z.object({
  schema_version: z.literal('crm.agent.ui.v1'),
  message_id: z.number().int().positive(),
  turn_id: z.string().min(1).max(128),
  role: z.enum(['user', 'assistant', 'system']),
  state: z.enum(['streaming', 'final', 'failed']),
  blocks: z.array(AgentUIBlockSchema).max(30),
  suggested_actions: z.array(AgentUIActionSchema).max(10).default([]),
  metadata: AgentUIMetadataSchema
}).strict().superRefine((envelope, context) => {
  const blockIds = envelope.blocks.flatMap(block => (
    block.type === 'composite' ? [block.id, ...block.blocks.map(part => part.id)] : [block.id]
  ))
  if (new Set(blockIds).size !== blockIds.length) {
    context.addIssue({ code: z.ZodIssueCode.custom, message: 'block ids must be unique within an envelope', path: ['blocks'] })
  }
  const contextIndices = envelope.blocks
    .map((block, idx) => (block.type === 'analysis_context' ? idx : -1))
    .filter(idx => idx !== -1)
  if (contextIndices.length > 1 || (contextIndices.length === 1 && contextIndices[0] !== 0)) {
    context.addIssue({ code: z.ZodIssueCode.custom, message: 'at most one analysis_context block is allowed and it must be first', path: ['blocks'] })
  }
  const actionIds = envelope.suggested_actions.map(action => action.action_id)
  if (new Set(actionIds).size !== actionIds.length) {
    context.addIssue({ code: z.ZodIssueCode.custom, message: 'suggested action ids must be unique within an envelope', path: ['suggested_actions'] })
  }
})

export type AgentUIEnvelope = z.infer<typeof AgentUIEnvelopeSchema>

const DEGRADED_BLOCK_TEXT = '这部分内容暂时无法显示'

/**
 * Replaces each block that fails its own schema with a warning notice so one bad
 * block cannot blank the whole message. Interaction blocks degrade fail-closed:
 * the notice has no submit. Envelope-level rules still apply after this step.
 */
export function degradeInvalidAgentUIBlocks(raw: unknown): unknown {
  if (typeof raw !== 'object' || raw === null || !Array.isArray((raw as { blocks?: unknown }).blocks)) return raw
  const envelope = raw as { blocks: unknown[] }
  let degraded = false
  const blocks = envelope.blocks.map((block, index) => {
    if (AgentUIBlockSchema.safeParse(block).success) return block
    degraded = true
    const id = (block as { id?: unknown } | null)?.id
    return {
      id: typeof id === 'string' && id.length >= 1 && id.length <= 128 ? id : `degraded_block_${index}`,
      type: 'notice',
      tone: 'warning',
      text: DEGRADED_BLOCK_TEXT
    }
  })
  return degraded ? { ...envelope, blocks } : raw
}

/** Render-side envelope: strict contract after per-block degradation. */
export const RenderableAgentUIEnvelopeSchema = z.preprocess(degradeInvalidAgentUIBlocks, AgentUIEnvelopeSchema)
