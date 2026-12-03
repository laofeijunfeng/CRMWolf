import { z } from 'zod'

const NullableStringSchema = z.string().nullable()

export const PermissionResponseSchema = z.object({
  id: z.number(),
  code: z.string(),
  name: z.string(),
  resource: z.string(),
  action: z.string(),
  scope: NullableStringSchema,
  description: NullableStringSchema,
  is_active: z.boolean().default(true),
  created_at: z.string(),
  updated_at: z.string(),
}).passthrough()

export const PermissionCatalogItemSchema = z.object({
  id: z.number(),
  code: z.string(),
  name: z.string(),
  kind: z.enum(['scope', 'feature']),
  description: NullableStringSchema.optional(),
  requires: z.array(z.string()).default([]),
})

export const PermissionCatalogGroupSchema = z.object({
  key: z.string(),
  name: z.string(),
  permissions: z.array(PermissionCatalogItemSchema),
})

export const PermissionCatalogResponseSchema = z.object({
  groups: z.array(PermissionCatalogGroupSchema),
})

export const RoleResponseSchema = z.object({
  id: z.number(),
  team_id: z.number(),
  name: z.string(),
  description: NullableStringSchema,
  template_key: NullableStringSchema,
  template_pending_count: z.number().default(0),
  member_count: z.number().default(0),
  created_at: z.string(),
  updated_at: z.string(),
}).passthrough()

export const RoleWithPermissionsSchema = RoleResponseSchema.extend({
  permissions: z.array(PermissionResponseSchema),
})

export const RoleTemplateSyncSchema = z.object({
  role_id: z.number(),
  template_key: NullableStringSchema,
  pending: z.array(PermissionResponseSchema),
})

export const RoleUserResponseSchema = z.object({
  id: z.number(),
  name: z.string(),
  email: z.string(),
  avatar_url: z.string().nullable().optional(),
  status: z.string(),
}).passthrough()

export const RoleMutationResponseSchema = z.object({
  message: z.string(),
}).passthrough()

export type PermissionResponse = z.infer<typeof PermissionResponseSchema>
export type PermissionCatalogItem = z.infer<typeof PermissionCatalogItemSchema>
export type PermissionCatalogGroup = z.infer<typeof PermissionCatalogGroupSchema>
export type RoleResponse = z.infer<typeof RoleResponseSchema>
export type RoleWithPermissions = z.infer<typeof RoleWithPermissionsSchema>
export type RoleTemplateSync = z.infer<typeof RoleTemplateSyncSchema>
export type RoleUserResponse = z.infer<typeof RoleUserResponseSchema>
export type RoleMutationResponse = z.infer<typeof RoleMutationResponseSchema>
