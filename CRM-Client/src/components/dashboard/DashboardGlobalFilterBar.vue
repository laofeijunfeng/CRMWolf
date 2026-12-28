<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, Filter } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { DatePicker } from '@/components/ui/date-picker'
import { Input } from '@/components/ui/input'
import { Popover, PopoverAnchor, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { PersonAvatar, TableToolbarButton } from '@/components/crmwolf'
import type {
  DashboardGlobalFilters,
  DashboardMemberOption,
  DashboardOptionItem,
} from '@/schemas/dashboard'
import { createEmptyGlobalFilters } from '@/stores/dashboard'
import { parseLocalDate, serializeLocalDate } from './dashboardPalette'

interface Props {
  modelValue: DashboardGlobalFilters
  datePresets: DashboardOptionItem[]
  members: DashboardMemberOption[]
  products: DashboardOptionItem[]
  canSaveAsNew?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  canSaveAsNew: true,
})

const emit = defineEmits<{
  'update:modelValue': [value: DashboardGlobalFilters]
  'save-as-new': []
}>()

const open = ref(false)
const memberSearch = ref('')
const productSearch = ref('')
const draftStartDate = ref<string | null>(props.modelValue.start_date ?? null)
const draftEndDate = ref<string | null>(props.modelValue.end_date ?? null)
const dateRangeError = ref('')

watch(
  () => [open.value, props.modelValue.start_date, props.modelValue.end_date] as const,
  ([isOpen, start, end]) => {
    if (!isOpen) {
      draftStartDate.value = start ?? null
      draftEndDate.value = end ?? null
      dateRangeError.value = ''
      return
    }
    draftStartDate.value = start ?? null
    draftEndDate.value = end ?? null
    if (
      draftStartDate.value === null ||
      draftEndDate.value === null ||
      draftStartDate.value <= draftEndDate.value
    ) {
      dateRangeError.value = ''
    }
  },
)

const hasDateFilter = computed<boolean>(() => {
  const f = props.modelValue
  return (
    (f.date_preset !== null && f.date_preset !== undefined && f.date_preset !== '') ||
    (f.start_date !== null && f.start_date !== undefined && f.start_date !== '') ||
    (f.end_date !== null && f.end_date !== undefined && f.end_date !== '')
  )
})

const hasAnyFilter = computed<boolean>(
  () =>
    hasDateFilter.value ||
    props.modelValue.owner_ids.length > 0 ||
    props.modelValue.product_ids.length > 0,
)

const activeFilterCount = computed<number>(
  () =>
    (hasDateFilter.value ? 1 : 0) +
    (props.modelValue.owner_ids.length > 0 ? 1 : 0) +
    (props.modelValue.product_ids.length > 0 ? 1 : 0),
)

const startDateValue = computed<Date | null>(() => parseLocalDate(draftStartDate.value))
const endDateValue = computed<Date | null>(() => parseLocalDate(draftEndDate.value))

const filteredMembers = computed<DashboardMemberOption[]>(() => {
  const kw = memberSearch.value.trim().toLowerCase()
  if (kw === '') return props.members
  return props.members.filter(
    (m) =>
      m.name.toLowerCase().includes(kw) ||
      (m.email !== null && m.email !== undefined && m.email.toLowerCase().includes(kw)),
  )
})

const filteredProducts = computed<DashboardOptionItem[]>(() => {
  const kw = productSearch.value.trim().toLowerCase()
  if (kw === '') return props.products
  return props.products.filter((p) => p.label.toLowerCase().includes(kw))
})

function updateFilters(patch: Partial<DashboardGlobalFilters>): void {
  emit('update:modelValue', {
    date_preset: patch.date_preset !== undefined ? patch.date_preset : props.modelValue.date_preset,
    start_date: patch.start_date !== undefined ? patch.start_date : props.modelValue.start_date,
    end_date: patch.end_date !== undefined ? patch.end_date : props.modelValue.end_date,
    owner_ids: patch.owner_ids !== undefined ? patch.owner_ids : [...props.modelValue.owner_ids],
    product_ids: patch.product_ids !== undefined ? patch.product_ids : [...props.modelValue.product_ids],
  })
}

function selectDatePreset(value: string | null): void {
  const isSame = props.modelValue.date_preset === value
  draftStartDate.value = null
  draftEndDate.value = null
  dateRangeError.value = ''
  updateFilters({
    date_preset: isSame ? null : value,
    start_date: null,
    end_date: null,
  })
}

function handleDateChange(bound: 'start_date' | 'end_date', value: Date | null): void {
  const serialized = serializeLocalDate(value)
  if (bound === 'start_date') {
    draftStartDate.value = serialized
  } else {
    draftEndDate.value = serialized
  }

  const nextStart = draftStartDate.value
  const nextEnd = draftEndDate.value
  if (nextStart !== null && nextEnd !== null && nextStart > nextEnd) {
    dateRangeError.value = '开始日期不能晚于结束日期'
    return
  }

  dateRangeError.value = ''
  updateFilters({
    date_preset: null,
    start_date: nextStart,
    end_date: nextEnd,
  })
}

function toggleOwner(id: string): void {
  const current = props.modelValue.owner_ids
  const next = current.includes(id) ? current.filter((v) => v !== id) : [...current, id]
  updateFilters({ owner_ids: next })
}

function toggleProduct(id: string): void {
  const current = props.modelValue.product_ids
  const next = current.includes(id) ? current.filter((v) => v !== id) : [...current, id]
  updateFilters({ product_ids: next })
}

function handleReset(): void {
  draftStartDate.value = null
  draftEndDate.value = null
  dateRangeError.value = ''
  emit('update:modelValue', createEmptyGlobalFilters())
}

function handleSaveAsNew(): void {
  open.value = false
  emit('save-as-new')
}

function handlePopoverInteractOutside(event: Event): void {
  const originalEvent = (event as CustomEvent<{ originalEvent?: Event }>).detail?.originalEvent
  const target = (originalEvent?.target ?? event.target) as HTMLElement | null
  if (target?.closest('[data-reka-popper-content-wrapper], [data-date-picker-select-content]')) {
    event.preventDefault()
  }
}

defineExpose({
  openPopover: (): void => {
    open.value = true
  },
})
</script>

<template>
  <Popover v-model:open="open">
    <PopoverAnchor as-child>
      <span class="inline-flex">
        <Tooltip>
          <TooltipTrigger as-child>
            <PopoverTrigger as-child>
              <TableToolbarButton
                icon-only
                :active="hasAnyFilter"
                :count="activeFilterCount"
                aria-label="全局筛选"
                data-testid="dashboard-global-filter-trigger"
              >
                <Filter class="size-icon-sm" aria-hidden="true" />
              </TableToolbarButton>
            </PopoverTrigger>
          </TooltipTrigger>
          <TooltipContent>全局筛选</TooltipContent>
        </Tooltip>
      </span>
    </PopoverAnchor>

    <PopoverContent
      align="end"
      class="w-popover-md p-space-4"
      @interact-outside="handlePopoverInteractOutside"
    >
      <div class="flex flex-col gap-space-4">
        <div>
          <p class="m-0 text-body font-semibold text-foreground">全局临时筛选</p>
          <p class="m-0 text-caption text-muted-foreground">同步重算整板卡片，不修改已保存配置</p>
        </div>

        <!-- 1. Date Range -->
        <section class="flex flex-col gap-space-2">
          <span class="text-caption font-medium text-muted-foreground">时间范围</span>
          <div class="flex flex-wrap gap-space-2">
            <button
              v-for="preset in datePresets"
              :key="preset.value"
              type="button"
              class="rounded-pill border px-space-3 py-space-1 text-caption transition-colors"
              :class="
                modelValue.date_preset === preset.value
                  ? 'tone-surface border-brand/30 font-medium text-tone-brand'
                  : 'border-border bg-card text-foreground hover:bg-wash-hover'
              "
              :data-tone="modelValue.date_preset === preset.value ? 'brand' : undefined"
              @click="selectDatePreset(preset.value)"
            >
              {{ preset.label }}
            </button>
          </div>
          <div class="grid grid-cols-2 gap-space-2">
            <DatePicker
              :model-value="startDateValue"
              placeholder="开始日期"
              :aria-invalid="dateRangeError !== '' || undefined"
              class="text-caption"
              @update:model-value="handleDateChange('start_date', $event)"
            />
            <DatePicker
              :model-value="endDateValue"
              placeholder="结束日期"
              :aria-invalid="dateRangeError !== '' || undefined"
              class="text-caption"
              @update:model-value="handleDateChange('end_date', $event)"
            />
          </div>
          <p
            v-if="dateRangeError !== ''"
            class="m-0 text-caption text-tone-danger"
            role="alert"
          >
            {{ dateRangeError }}
          </p>
        </section>

        <!-- 2. Sales Members -->
        <section class="flex flex-col gap-space-2">
          <div class="flex items-center justify-between">
            <span class="text-caption font-medium text-muted-foreground">销售成员</span>
            <button
              v-if="modelValue.owner_ids.length > 0"
              type="button"
              class="text-caption text-brand hover:underline"
              @click="updateFilters({ owner_ids: [] })"
            >
              全部成员
            </button>
          </div>
          <Input
            v-if="members.length > 0"
            v-model="memberSearch"
            placeholder="搜索成员姓名…"
            aria-label="搜索成员姓名"
            class="h-control-sm text-caption"
          />
          <div class="flex max-h-32 flex-wrap gap-space-2 overflow-y-auto py-space-1">
            <button
              v-for="member in filteredMembers"
              :key="member.id"
              type="button"
              class="inline-flex items-center gap-space-1 rounded-pill border px-space-2 py-space-1 text-caption transition-colors"
              :class="
                modelValue.owner_ids.includes(member.id)
                  ? 'tone-surface border-brand/30 font-medium text-tone-brand'
                  : 'border-border bg-card text-foreground hover:bg-wash-hover'
              "
              :data-tone="modelValue.owner_ids.includes(member.id) ? 'brand' : undefined"
              @click="toggleOwner(member.id)"
            >
              <PersonAvatar size="xs" :name="member.name" :seed="member.id" :show-name="false" />
              <span>{{ member.name }}{{ member.is_me ? '（我）' : '' }}</span>
              <Check
                v-if="modelValue.owner_ids.includes(member.id)"
                class="size-icon-xs shrink-0"
                aria-hidden="true"
              />
            </button>
            <p
              v-if="filteredMembers.length === 0"
              class="m-0 py-space-2 text-caption text-muted-foreground"
            >
              暂无匹配成员
            </p>
          </div>
        </section>

        <!-- 3. Products -->
        <section v-if="products.length > 0" class="flex flex-col gap-space-2">
          <div class="flex items-center justify-between">
            <span class="text-caption font-medium text-muted-foreground">所属产品</span>
            <button
              v-if="modelValue.product_ids.length > 0"
              type="button"
              class="text-caption text-brand hover:underline"
              @click="updateFilters({ product_ids: [] })"
            >
              全部产品
            </button>
          </div>
          <Input
            v-model="productSearch"
            placeholder="搜索产品名称…"
            aria-label="搜索产品名称"
            class="h-control-sm text-caption"
          />
          <div class="flex max-h-28 flex-wrap gap-space-2 overflow-y-auto py-space-1">
            <button
              v-for="prod in filteredProducts"
              :key="prod.value"
              type="button"
              class="inline-flex items-center gap-space-1 rounded-pill border px-space-2 py-space-1 text-caption transition-colors"
              :class="
                modelValue.product_ids.includes(prod.value)
                  ? 'tone-surface border-brand/30 font-medium text-tone-brand'
                  : 'border-border bg-card text-foreground hover:bg-wash-hover'
              "
              :data-tone="modelValue.product_ids.includes(prod.value) ? 'brand' : undefined"
              @click="toggleProduct(prod.value)"
            >
              <Check
                v-if="modelValue.product_ids.includes(prod.value)"
                class="size-icon-xs shrink-0"
                aria-hidden="true"
              />
              <span>{{ prod.label }}</span>
            </button>
            <p
              v-if="filteredProducts.length === 0"
              class="m-0 py-space-2 text-caption text-muted-foreground"
            >
              暂无匹配产品
            </p>
          </div>
        </section>

        <!-- Footer: Reset & Save as new dashboard (no icons on footer buttons) -->
        <div
          v-if="hasAnyFilter"
          class="flex items-center justify-between gap-space-2 border-t border-hairline pt-space-3"
        >
          <Button
            type="button"
            variant="ghost"
            size="sm"
            class="h-control-sm text-caption"
            @click="handleReset"
          >
            重置筛选
          </Button>
          <Button
            v-if="canSaveAsNew"
            type="button"
            variant="outline"
            size="sm"
            class="h-control-sm"
            @click="handleSaveAsNew"
          >
            另存为新看板
          </Button>
        </div>
      </div>
    </PopoverContent>
  </Popover>
</template>
