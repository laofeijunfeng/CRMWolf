import { computed, ref, watch, type ComputedRef, type Ref, type WatchSource } from 'vue'

export interface UseSettingsPaginationOptions {
  defaultPageSize?: number
  resetOn?: WatchSource<unknown> | WatchSource<unknown>[]
}

export interface UseSettingsPaginationResult<T> {
  page: Ref<number>
  pageSize: Ref<number>
  total: ComputedRef<number>
  paginatedItems: ComputedRef<T[]>
  handlePageChange: (nextPage: number) => void
  handlePageSizeChange: (nextPageSize: number) => void
  resetPage: () => void
}

const normalizePositiveInt = (value: number, fallback: number): number => {
  if (!Number.isFinite(value)) return fallback
  const intValue = Math.trunc(value)
  return intValue >= 1 ? intValue : fallback
}

export function useSettingsPagination<T>(
  items: Ref<readonly T[]> | ComputedRef<readonly T[]>,
  options: UseSettingsPaginationOptions = {},
): UseSettingsPaginationResult<T> {
  const defaultPageSize = normalizePositiveInt(options.defaultPageSize ?? 20, 20)
  const page = ref(1)
  const pageSize = ref(defaultPageSize)

  const total = computed(() => items.value.length)
  const maxPage = computed(() => Math.max(1, Math.ceil(total.value / Math.max(1, pageSize.value))))

  const clampPage = (value: number): number => {
    const normalized = normalizePositiveInt(value, 1)
    return Math.min(normalized, maxPage.value)
  }

  const paginatedItems = computed<T[]>(() => {
    const size = Math.max(1, pageSize.value)
    const currentPage = clampPage(page.value)
    const start = (currentPage - 1) * size
    return items.value.slice(start, start + size)
  })

  const handlePageChange = (nextPage: number): void => {
    page.value = clampPage(nextPage)
  }

  const handlePageSizeChange = (nextPageSize: number): void => {
    pageSize.value = normalizePositiveInt(nextPageSize, defaultPageSize)
    page.value = 1
  }

  const resetPage = (): void => {
    page.value = 1
  }

  watch([total, pageSize], () => {
    const clamped = clampPage(page.value)
    if (clamped !== page.value) {
      page.value = clamped
    }
  })

  if (options.resetOn !== undefined) {
    watch(options.resetOn, () => {
      page.value = 1
    })
  }

  return {
    page,
    pageSize,
    total,
    paginatedItems,
    handlePageChange,
    handlePageSizeChange,
    resetPage,
  }
}
