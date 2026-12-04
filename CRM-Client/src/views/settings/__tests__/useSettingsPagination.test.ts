import { describe, expect, it } from 'vitest'
import { computed, nextTick, ref } from 'vue'
import { useSettingsPagination } from '@/views/settings/useSettingsPagination'

describe('useSettingsPagination', () => {
  it('defaults to page 1 with 20 items per page and slices items accurately', () => {
    const source = ref(Array.from({ length: 45 }, (_, index) => index + 1))
    const pagination = useSettingsPagination(source)

    expect(pagination.page.value).toBe(1)
    expect(pagination.pageSize.value).toBe(20)
    expect(pagination.total.value).toBe(45)
    expect(pagination.paginatedItems.value).toHaveLength(20)
    expect(pagination.paginatedItems.value[0]).toBe(1)
    expect(pagination.paginatedItems.value[19]).toBe(20)

    pagination.handlePageChange(3)
    expect(pagination.page.value).toBe(3)
    expect(pagination.paginatedItems.value).toEqual([41, 42, 43, 44, 45])
  })

  it('resets to page 1 when pageSize changes and clamps out-of-range page updates', () => {
    const source = ref(Array.from({ length: 25 }, (_, index) => index + 1))
    const pagination = useSettingsPagination(source)

    pagination.handlePageChange(2)
    expect(pagination.page.value).toBe(2)

    pagination.handlePageSizeChange(10)
    expect(pagination.pageSize.value).toBe(10)
    expect(pagination.page.value).toBe(1)
    expect(pagination.paginatedItems.value).toHaveLength(10)

    pagination.handlePageChange(99)
    expect(pagination.page.value).toBe(3)
    expect(pagination.paginatedItems.value).toEqual([21, 22, 23, 24, 25])
  })

  it('clamps page automatically when source data shrinks and resets when filter changes', async () => {
    const search = ref('')
    const allItems = ref(Array.from({ length: 50 }, (_, index) => `item-${index + 1}`))
    const filtered = computed(() => {
      const keyword = search.value.trim()
      if (keyword === '') return allItems.value
      return allItems.value.filter(item => item.includes(keyword))
    })

    const pagination = useSettingsPagination(filtered, { resetOn: search })

    pagination.handlePageChange(3)
    expect(pagination.page.value).toBe(3)

    // Shrinking underlying data clamps page down from 3 to 2
    allItems.value = allItems.value.slice(0, 25)
    await nextTick()
    expect(pagination.page.value).toBe(2)
    expect(pagination.paginatedItems.value).toEqual(['item-21', 'item-22', 'item-23', 'item-24', 'item-25'])

    // Changing filter resets page back to 1 even when multiple pages remain
    allItems.value = Array.from({ length: 50 }, (_, index) => `item-${index + 1}`)
    await nextTick()
    pagination.handlePageChange(2)
    search.value = 'item-'
    await nextTick()
    expect(pagination.page.value).toBe(1)
  })
})
