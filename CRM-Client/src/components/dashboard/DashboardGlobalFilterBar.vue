<script setup lang="ts">
import { computed, ref } from 'vue'
import { BookmarkPlus, Check, Filter, RotateCcw } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import type {
  DashboardGlobalFilters,
  DashboardMemberOption,
  DashboardOptionItem,
} from '@/schemas/dashboard'
import { createEmptyGlobalFilters } from '@/stores/dashboard'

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

const hasAnyFilter = computed<boolean>(() => {
  const f = props.modelValue
  return (
    (f.date_preset !== null && f.date_preset !== undefined && f.date_preset !== '') ||
    (f.start_date !== null && f.start_date !== undefined && f.start_date !== '') ||
    (f.end_date !== null && f.end_date !== undefined && f.end_date !== '') ||
    f.owner_ids.length > 0 ||
    f.product_ids.length > 0
  )
})

const summaryLabel = computed<string>(() => {
  const f = props.modelValue
  const parts: string[] = []
  if (f.date_preset !== null && f.date_preset !== undefined && f.date_preset !== '') {
    const found = props.datePresets.find((p) => p.value === f.date_preset)
    parts.push(found?.label ?? f.date_preset)
  } else if (
    (f.start_date !== null && f.start_date !== undefined && f.start_date !== '') ||
    (f.end_date !== null && f.end_date !== undefined && f.end_date !== '')
  ) {
    parts.push(`${f.start_date ?? '起始'} ~ ${f.end_date ?? '至今'}`)
  }

  if (f.owner_ids.length > 0) {
    if (f.owner_ids.length === 1) {
      const m = props.members.find((item) => item.id === f.owner_ids[0])
      parts.push(m?.name ?? '1 位成员')
    } else {
      parts.push(`${f.owner_ids.length} 位成员`)
    }
  } else if (parts.length > 0 && props.members.length > 0) {
    parts.push(`全部成员 (${props.members.length})`)
  }

  if (f.product_ids.length > 0) {
    if (f.product_ids.length === 1) {
      const p = props.products.find((item) => item.value === f.product_ids[0])
      parts.push(p?.label ?? '1 个产品')
    } else {
      parts.push(`${f.product_ids.length} 个产品`)
    }
  }

  return parts.length > 0 ? `筛选 · ${parts.join(' / ')}` : '筛选'
})

const filteredMembers = computed<DashboardMemberOption[]>(() => {
  const kw = memberSearch.value.trim().toLowerCase()
  if (kw === '') return props.members
  return props.members.filter(
    (m) =>
      m.name.toLowerCase().includes(kw) ||
      (m.email !== null && m.email !== undefined && m.email.toLowerCase().includes(kw)),
  )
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
  updateFilters({
    date_preset: isSame ? null : value,
    start_date: null,
    end_date: null,
  })
}

function updateCustomDate(bound: 'start_date' | 'end_date', raw: string | number): void {
  const str = String(raw).trim()
  updateFilters({
    date_preset: null,
    [bound]: str === '' ? null : str,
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
  emit('update:modelValue', createEmptyGlobalFilters())
}
</script>

<template>
  <Popover v-model:open="open">
    <PopoverTrigger as-child>
      <button
        type="button"
        class="inline-flex h-control-lg max-w-xs items-center gap-space-2 rounded-pill border px-control-lg text-control-sm font-medium transition-colors"
        :class="
          hasAnyFilter
            ? 'tone-surface border-brand/25'
            : 'border-hairline bg-card text-foreground hover:bg-wash-hover'
        "
        :data-tone="hasAnyFilter ? 'brand' : undefined"
        data-testid="dashboard-global-filter-trigger"
      >
        <Filter class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span class="truncate">{{ summaryLabel }}</span>
      </button>
    </PopoverTrigger>

    <PopoverContent align="end" class="w-popover-md p-space-4">
      <div class="flex flex-col gap-space-4">
        <div class="flex items-center justify-between">
          <div>
            <p class="m-0 text-body font-semibold text-foreground">全局临时筛选</p>
            <p class="m-0 text-caption text-muted-foreground">同步重算整板卡片，不修改已保存配置</p>
          </div>
          <Button
            v-if="hasAnyFilter"
            type="button"
            variant="ghost"
            size="sm"
            class="h-control-sm px-space-2 text-caption"
            @click="handleReset"
          >
            <RotateCcw class="mr-1 h-3 w-3" aria-hidden="true" />
            重置
          </Button>
        </div>

        <!-- 1. Date Range -->
        <section class="flex flex-col gap-space-2">
          <span class="text-caption font-medium text-muted-foreground">时间范围</span>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="preset in datePresets"
              :key="preset.value"
              type="button"
              class="rounded-pill border px-space-3 py-1 text-caption transition-colors"
              :class="
                modelValue.date_preset === preset.value
                  ? 'border-brand bg-brand text-brand-foreground'
                  : 'border-border bg-card text-foreground hover:bg-wash-hover'
              "
              @click="selectDatePreset(preset.value)"
            >
              {{ preset.label }}
            </button>
          </div>
          <div class="grid grid-cols-2 gap-space-2">
            <Input
              type="date"
              :model-value="modelValue.start_date ?? ''"
              aria-label="开始日期"
              class="h-control text-caption"
              @update:model-value="updateCustomDate('start_date', $event)"
            />
            <Input
              type="date"
              :model-value="modelValue.end_date ?? ''"
              aria-label="结束日期"
              class="h-control text-caption"
              @update:model-value="updateCustomDate('end_date', $event)"
            />
          </div>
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
            v-if="members.length > 6"
            v-model="memberSearch"
            placeholder="搜索成员姓名…"
            class="h-control-sm text-caption"
          />
          <div class="flex max-h-32 flex-wrap gap-1.5 overflow-y-auto py-0.5">
            <button
              v-for="member in filteredMembers"
              :key="member.id"
              type="button"
              class="inline-flex items-center gap-1 rounded-pill border px-space-2 py-1 text-caption transition-colors"
              :class="
                modelValue.owner_ids.includes(member.id)
                  ? 'border-brand bg-brand/10 text-brand font-medium'
                  : 'border-border bg-card text-foreground hover:bg-wash-hover'
              "
              @click="toggleOwner(member.id)"
            >
              <Check
                v-if="modelValue.owner_ids.includes(member.id)"
                class="h-3 w-3"
                aria-hidden="true"
              />
              <span>{{ member.name }}{{ member.is_me ? '（我）' : '' }}</span>
            </button>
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
          <div class="flex max-h-28 flex-wrap gap-1.5 overflow-y-auto py-0.5">
            <button
              v-for="prod in products"
              :key="prod.value"
              type="button"
              class="inline-flex items-center gap-1 rounded-pill border px-space-2 py-1 text-caption transition-colors"
              :class="
                modelValue.product_ids.includes(prod.value)
                  ? 'border-brand bg-brand/10 text-brand font-medium'
                  : 'border-border bg-card text-foreground hover:bg-wash-hover'
              "
              @click="toggleProduct(prod.value)"
            >
              <Check
                v-if="modelValue.product_ids.includes(prod.value)"
                class="h-3 w-3"
                aria-hidden="true"
              />
              <span>{{ prod.label }}</span>
            </button>
          </div>
        </section>

        <!-- Footer: Save as new dashboard -->
        <div
          v-if="hasAnyFilter && canSaveAsNew"
          class="flex items-center justify-between border-t border-hairline pt-space-3"
        >
          <span class="text-caption text-muted-foreground">保留当前筛选组合？</span>
          <Button
            type="button"
            variant="outline"
            size="sm"
            class="h-control-sm"
            @click="() => { open = false; emit('save-as-new') }"
          >
            <BookmarkPlus class="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
            另存为新看板
          </Button>
        </div>
      </div>
    </PopoverContent>
  </Popover>
</template>
