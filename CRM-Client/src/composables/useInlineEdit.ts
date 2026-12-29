/**
 * Global single-active-cell coordinator & conflict helpers for desktop inline editing (CRM-318).
 */
import { ref, type Ref } from 'vue'
import { isAxiosError } from 'axios'


export type InlineEditType = 'currency' | 'number' | 'text' | 'date' | 'select' | 'industry'

export interface InlineEditOption {
  value: string | number
  label: string
  disabled?: boolean
  inactive?: boolean
  indicatorClass?: string
  avatarUrl?: string | null | undefined
  avatarSeed?: string | number | null | undefined
}

export interface InlineEditCoordinator {
  activeInlineEditCellId: Ref<string | null>
  claim: () => void
  release: () => void
  isActive: () => boolean
}
const activeInlineEditCellId = ref<string | null>(null)
const cancelHandlers = new Map<string, () => void>()

let cellIdCounter = 0

export function createInlineEditCellId(prefix = 'inline-cell'): string {
  cellIdCounter += 1
  return `${prefix}-${cellIdCounter}`
}

export function useInlineEditCoordinator(cellId: string, onForceClose: () => void): InlineEditCoordinator {
  function claim(): void {
    const previous = activeInlineEditCellId.value
    if (previous !== null && previous !== cellId) {
      const closePrevious = cancelHandlers.get(previous)
      closePrevious?.()
    }
    cancelHandlers.set(cellId, onForceClose)
    activeInlineEditCellId.value = cellId
  }

  function release(): void {
    cancelHandlers.delete(cellId)
    if (activeInlineEditCellId.value === cellId) {
      activeInlineEditCellId.value = null
    }
  }

  function isActive(): boolean {
    return activeInlineEditCellId.value === cellId
  }

  return {
    activeInlineEditCellId,
    claim,
    release,
    isActive,
  }
}

export function isVersionConflictError(error: unknown): boolean {
  if (isAxiosError(error)) {
    return error.response?.status === 409
  }
  const maybeStatus = (error as { response?: { status?: number }; status?: number } | null)?.response?.status
    ?? (error as { status?: number } | null)?.status
  return maybeStatus === 409
}

export function extractInlineEditErrorMessage(error: unknown, fallback = '保存失败，请稍后重试'): string {
  if (isVersionConflictError(error)) {
    return '该记录已被他人修改，请刷新后重试'
  }
  if (isAxiosError(error)) {
    const data = error.response?.data as { detail?: unknown; message?: unknown } | undefined
    if (typeof data?.detail === 'string' && data.detail.trim() !== '') {
      return data.detail.trim()
    }
    if (
      data?.detail !== null
      && typeof data?.detail === 'object'
      && 'message' in data.detail
      && typeof (data.detail as { message?: unknown }).message === 'string'
    ) {
      return ((data.detail as { message: string }).message).trim()
    }
    if (typeof data?.message === 'string' && data.message.trim() !== '') {
      return data.message.trim()
    }
  }
  if (error instanceof Error && error.message.trim() !== '') {
    return error.message.trim()
  }
  return fallback
}
