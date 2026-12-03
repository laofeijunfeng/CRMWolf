/** 与后端 LICENSE_ENTITY_SEPARATOR 一致：License 实体名为「中文版本 · 客户名」。 */
export const LICENSE_ENTITY_SEPARATOR = ' · '

export interface ApprovalEntityNameParts {
  /** 始终完整展示的部分（License 为版本）。 */
  head: string
  /** 可截断的部分（License 为客户名）；无则为 null。 */
  tail: string | null
}

/**
 * 拆分审批实体名。仅 LICENSE 按首个分隔符拆为版本 + 客户名（客户名本身可能含 ·）；
 * 其它类型整串作为 head。空值返回 null。
 */
export function splitApprovalEntityName(
  businessType: string | null | undefined,
  entityName: string | null | undefined,
): ApprovalEntityNameParts | null {
  if (entityName == null || entityName === '') return null
  if (businessType !== 'LICENSE') return { head: entityName, tail: null }
  const index = entityName.indexOf(LICENSE_ENTITY_SEPARATOR)
  if (index < 0) return { head: entityName, tail: null }
  return {
    head: entityName.slice(0, index),
    tail: entityName.slice(index + LICENSE_ENTITY_SEPARATOR.length),
  }
}
