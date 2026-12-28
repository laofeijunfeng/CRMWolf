/**
 * Zod schemas for CRM-318 desktop multi-select batch actions & per-item receipts.
 * Maps CRM-Server/app/schemas/batch.py.
 */
import { z } from 'zod'

export const BATCH_ACTION_MAX_ITEMS = 50

export const BatchItemRefSchema = z.object({
  id: z.string().min(1),
  expected_version: z.number().int().nonnegative().nullable().optional(),
})

export type BatchItemRef = z.infer<typeof BatchItemRefSchema>

export const BatchActionSkippedObjectSchema = z.object({
  object_type: z.string(),
  public_id: z.string(),
  label: z.string().nullable().optional(),
  reason_code: z.string(),
  reason: z.string(),
})

export type BatchActionSkippedObject = z.infer<typeof BatchActionSkippedObjectSchema>

export const BatchActionResultItemSchema = z.object({
  id: z.string(),
  name: z.string().nullable().optional(),
  status: z.enum(['succeeded', 'partial', 'failed']),
  code: z.string(),
  message: z.string(),
  version: z.number().int().nonnegative().nullable().optional(),
  transferred_opportunities: z.number().int().nonnegative().default(0),
  transferred_contracts: z.number().int().nonnegative().default(0),
  skipped_objects: z.array(BatchActionSkippedObjectSchema).default([]),
})

export type BatchActionResultItem = z.infer<typeof BatchActionResultItemSchema>

export const BatchActionSummaryResponseSchema = z.object({
  action: z.string(),
  total_count: z.number().int().nonnegative(),
  succeeded_count: z.number().int().nonnegative(),
  partial_count: z.number().int().nonnegative(),
  failed_count: z.number().int().nonnegative(),
  items: z.array(BatchActionResultItemSchema).default([]),
})

export type BatchActionSummaryResponse = z.infer<typeof BatchActionSummaryResponseSchema>
