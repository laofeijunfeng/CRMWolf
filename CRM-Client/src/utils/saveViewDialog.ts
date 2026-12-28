import { ref } from 'vue'
import type { ViewPreferenceScope } from '@/api/viewPreference'

export interface SaveViewDialogOptions {
  title?: string | undefined
  initialName?: string | undefined
  initialScope?: ViewPreferenceScope | undefined
  canShareToTeam: boolean
  filterCount: number
  filterPreview?: string | undefined
  sortCount: number
  sortPreview?: string | undefined
  hasSummaries?: boolean | undefined
  maxLength?: number | undefined
}

export interface SaveViewDialogResult {
  name: string
  scope: ViewPreferenceScope
}

export interface ResolvedSaveViewDialogOptions {
  title: string
  initialName: string
  initialScope: ViewPreferenceScope
  canShareToTeam: boolean
  filterCount: number
  filterPreview: string
  sortCount: number
  sortPreview: string
  hasSummaries: boolean
  maxLength: number
}

const saveViewDialogState = ref<{
  visible: boolean
  options: ResolvedSaveViewDialogOptions
  resolve: ((value: SaveViewDialogResult | null) => void) | null
}>({
  visible: false,
  options: {
    title: '另存为视图',
    initialName: '',
    initialScope: 'personal',
    canShareToTeam: false,
    filterCount: 0,
    filterPreview: '',
    sortCount: 0,
    sortPreview: '',
    hasSummaries: true,
    maxLength: 100,
  },
  resolve: null,
})

export function saveViewDialog(options: SaveViewDialogOptions): Promise<SaveViewDialogResult | null> {
  if (saveViewDialogState.value.resolve !== null) {
    saveViewDialogState.value.resolve(null)
  }
  const initialScope: ViewPreferenceScope =
    options.canShareToTeam && options.initialScope === 'team' ? 'team' : 'personal'

  return new Promise((resolve) => {
    saveViewDialogState.value = {
      visible: true,
      options: {
        title: options.title ?? '另存为视图',
        initialName: options.initialName ?? '',
        initialScope,
        canShareToTeam: options.canShareToTeam,
        filterCount: options.filterCount,
        filterPreview: options.filterPreview ?? '',
        sortCount: options.sortCount,
        sortPreview: options.sortPreview ?? '',
        hasSummaries: options.hasSummaries ?? true,
        maxLength: options.maxLength ?? 100,
      },
      resolve,
    }
  })
}

export function useSaveViewDialogState(): typeof saveViewDialogState {
  return saveViewDialogState
}

export function confirmSaveViewDialog(result: SaveViewDialogResult): void {
  const resolver = saveViewDialogState.value.resolve
  saveViewDialogState.value.visible = false
  saveViewDialogState.value.resolve = null
  resolver?.(result)
}

export function cancelSaveViewDialog(): void {
  const resolver = saveViewDialogState.value.resolve
  saveViewDialogState.value.visible = false
  saveViewDialogState.value.resolve = null
  resolver?.(null)
}
