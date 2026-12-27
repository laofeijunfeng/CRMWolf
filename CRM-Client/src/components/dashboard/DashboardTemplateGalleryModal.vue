<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Plus, Search, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import type {
  ChartTemplateCategoryCount,
  ChartTemplateItemResponse,
} from '@/schemas/dashboard'
import { useDashboardStore } from '@/stores/dashboard'
import { confirmDelete } from '@/utils/confirmDialog'
import { toast } from 'vue-sonner'

interface Props {
  open: boolean
  mode?: 'add' | 'swap'
}

const props = withDefaults(defineProps<Props>(), {
  mode: 'add',
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  'add-template': [template: ChartTemplateItemResponse]
  'customize-template': [template: ChartTemplateItemResponse]
  'create-blank': []
}>()

const dashboardStore = useDashboardStore()

const activeCategory = ref<string>('recommended')
const searchQuery = ref<string>('')
const selectedKey = ref<string | null>(null)

const categories = computed<ChartTemplateCategoryCount[]>(
  () => dashboardStore.templatesResponse?.categories ?? [],
)

const systemCategories = computed<ChartTemplateCategoryCount[]>(() =>
  categories.value.filter((c) => c.key !== 'team' && c.key !== 'personal'),
)

const customCategories = computed<ChartTemplateCategoryCount[]>(() =>
  categories.value.filter((c) => c.key === 'team' || c.key === 'personal'),
)

const items = computed<ChartTemplateItemResponse[]>(
  () => dashboardStore.templatesResponse?.items ?? [],
)

const selectedTemplate = computed<ChartTemplateItemResponse | null>(
  () => items.value.find((item) => item.key === selectedKey.value) ?? items.value[0] ?? null,
)

let searchTimer: number | undefined

async function fetchTemplates(): Promise<void> {
  const kw = searchQuery.value.trim()
  const res = await dashboardStore.loadTemplates({
    category: kw !== '' ? null : activeCategory.value,
    q: kw !== '' ? kw : null,
  })
  if (res.items.length > 0) {
    const stillExists = res.items.some((item) => item.key === selectedKey.value)
    if (!stillExists) {
      selectedKey.value = res.items[0]?.key ?? null
    }
  } else {
    selectedKey.value = null
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      searchQuery.value = ''
      activeCategory.value = 'recommended'
      void fetchTemplates()
    }
  },
)

watch(activeCategory, () => {
  if (!props.open) return
  if (searchQuery.value.trim() !== '') return
  void fetchTemplates()
})

watch(searchQuery, () => {
  if (!props.open) return
  window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => {
    void fetchTemplates()
  }, 180)
})

async function handleDeleteTemplate(item: ChartTemplateItemResponse): Promise<void> {
  const confirmed = await confirmDelete(`图表模板「${item.name}」`)
  if (!confirmed) return
  try {
    await dashboardStore.deleteTemplate(item.public_id)
    toast.success('已删除模板')
    await fetchTemplates()
  } catch {
    toast.error('删除模板失败')
  }
}

function handleAddSelected(): void {
  const tpl = selectedTemplate.value
  if (tpl === null) return
  emit('add-template', tpl)
}

function handleCustomizeSelected(): void {
  const tpl = selectedTemplate.value
  if (tpl === null) return
  emit('customize-template', tpl)
}

type TemplateThumbKind =
  | 'funnel'
  | 'stage_duration'
  | 'historical_snapshot'
  | 'bar'
  | 'horizontal_bar'
  | 'line'
  | 'donut'
  | 'kpi'

function miniChartKind(item: ChartTemplateItemResponse): TemplateThumbKind {
  if (item.chart_type === 'funnel') return 'funnel'
  if (item.config.analysis_mode === 'stage_duration') return 'stage_duration'
  if (item.config.analysis_mode === 'historical_snapshot' && item.chart_type === 'line') {
    return 'historical_snapshot'
  }
  return item.chart_type
}
</script>

<template>
  <Dialog :open="open" @update:open="emit('update:open', $event)">
    <DialogContent
      size="xl"
      class="flex max-h-[85vh] flex-col gap-0 overflow-hidden p-0"
    >
      <DialogHeader class="border-b border-hairline px-space-6 py-space-4" data-testid="dashboard-template-gallery-modal">
        <DialogTitle class="text-title text-foreground">
          {{ mode === 'swap' ? '更换图表模板' : '添加图表' }}
        </DialogTitle>
        <DialogDescription class="sr-only">
          从推荐模板、业务场景模板、团队模板或个人模板中选择图表，或点击空白自定义配置
        </DialogDescription>

        <!-- Search input bar (Q2=A: pure template search, no fake AI button) -->
        <div class="relative mt-space-3">
          <Search
            class="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <Input
            v-model="searchQuery"
            placeholder="搜索图表模板（如：签约额、商机、回款、跟进、发票）"
            class="h-control-lg rounded-pill pl-9 text-body"
            data-testid="template-gallery-search-input"
          />
        </div>
      </DialogHeader>

      <!-- Main two-pane gallery body -->
      <div class="grid min-h-0 flex-1 grid-cols-1 md:grid-cols-[200px_minmax(0,1fr)]">
        <!-- Left category sidebar -->
        <aside
          class="flex flex-row gap-1 overflow-x-auto border-b border-hairline bg-surface-inset p-space-3 md:flex-col md:overflow-y-auto md:border-b-0 md:border-r"
          aria-label="模板分类"
        >
          <button
            v-for="cat in systemCategories"
            :key="cat.key"
            type="button"
            class="flex shrink-0 items-center justify-between rounded-md px-space-3 py-2 text-left text-body transition-colors"
            :class="
              activeCategory === cat.key && searchQuery.trim() === ''
                ? 'tone-surface font-medium'
                : 'text-foreground hover:bg-wash-hover'
            "
            :data-tone="activeCategory === cat.key && searchQuery.trim() === '' ? 'brand' : undefined"
            @click="() => { searchQuery = ''; activeCategory = cat.key }"
          >
            <span>{{ cat.label }}</span>
            <span class="ml-space-2 text-caption tabular-nums text-muted-foreground">{{ cat.count }}</span>
          </button>

          <div class="my-space-2 hidden border-t border-hairline md:block" />

          <button
            v-for="cat in customCategories"
            :key="cat.key"
            type="button"
            class="flex shrink-0 items-center justify-between rounded-md px-space-3 py-2 text-left text-body transition-colors"
            :class="
              activeCategory === cat.key && searchQuery.trim() === ''
                ? 'tone-surface font-medium'
                : 'text-foreground hover:bg-wash-hover'
            "
            :data-tone="activeCategory === cat.key && searchQuery.trim() === '' ? 'brand' : undefined"
            @click="() => { searchQuery = ''; activeCategory = cat.key }"
          >
            <span>{{ cat.label }}</span>
            <span class="ml-space-2 text-caption tabular-nums text-muted-foreground">{{ cat.count }}</span>
          </button>

          <button
            type="button"
            class="mt-space-1 flex shrink-0 items-center gap-1.5 rounded-md px-space-3 py-2 text-left text-body font-medium text-brand transition-colors hover:bg-wash-hover"
            data-testid="template-gallery-blank-btn"
            @click="emit('create-blank')"
          >
            <Plus class="h-4 w-4" aria-hidden="true" />
            <span>空白自定义</span>
          </button>
        </aside>

        <!-- Right thumbnail grid -->
        <div class="min-h-0 overflow-y-auto p-space-6">
          <div
            v-if="dashboardStore.templatesLoading"
            class="grid grid-cols-1 gap-space-4 sm:grid-cols-2 lg:grid-cols-3"
          >
            <Skeleton v-for="n in 6" :key="n" class="h-44 rounded-lg" />
          </div>

          <div
            v-else-if="items.length === 0"
            class="flex h-60 flex-col items-center justify-center gap-space-3 text-center"
          >
            <p class="m-0 text-body text-muted-foreground">未找到匹配的图表模板</p>
            <Button type="button" variant="outline" size="sm" @click="emit('create-blank')">
              <Plus class="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
              从空白自定义创建
            </Button>
          </div>

          <div v-else class="grid grid-cols-1 gap-space-4 sm:grid-cols-2 lg:grid-cols-3">
            <div
              v-for="item in items"
              :key="item.key"
              role="button"
              tabindex="0"
              class="group relative flex flex-col gap-space-3 rounded-lg border bg-card p-space-4 text-left transition-all hover:shadow-2"
              :class="
                selectedTemplate?.key === item.key
                  ? 'border-brand ring-1 ring-brand shadow-1'
                  : 'border-hairline'
              "
              :data-template-key="item.key"
              @click="selectedKey = item.key"
              @dblclick="handleAddSelected"
              @keydown.enter.prevent="selectedKey = item.key"
            >
              <!-- Visual mini chart thumbnail -->
              <div class="flex h-24 w-full items-center justify-center rounded-md bg-surface-inset px-space-4">
                <!-- Conversion Funnel thumbnail (matches Design PNG 2 card 2) -->
                <svg
                  v-if="miniChartKind(item) === 'funnel'"
                  viewBox="0 0 140 64"
                  class="h-16 w-32"
                  aria-hidden="true"
                >
                  <rect x="8" y="8" width="124" height="8" rx="4" fill="hsl(var(--brand-indicator))" />
                  <rect x="8" y="21" width="90" height="8" rx="4" fill="hsl(var(--brand-indicator) / 0.8)" />
                  <rect x="8" y="34" width="56" height="8" rx="4" fill="hsl(var(--brand-indicator) / 0.56)" />
                  <rect x="8" y="47" width="38" height="8" rx="4" fill="hsl(var(--status-success-indicator))" />
                </svg>

                <!-- Stage Dwell Bottleneck thumbnail (matches Design PNG 2 card 3) -->
                <svg
                  v-else-if="miniChartKind(item) === 'stage_duration'"
                  viewBox="0 0 140 64"
                  class="h-16 w-32"
                  aria-hidden="true"
                >
                  <rect x="8" y="8" width="42" height="8" rx="4" fill="hsl(var(--muted-foreground) / 0.55)" />
                  <rect x="8" y="21" width="76" height="8" rx="4" fill="hsl(var(--status-warning-indicator))" />
                  <rect x="8" y="34" width="120" height="8" rx="4" fill="hsl(var(--status-danger-indicator))" />
                  <rect x="8" y="47" width="34" height="8" rx="4" fill="hsl(var(--muted-foreground) / 0.55)" />
                </svg>

                <!-- Historical Snapshot Trend thumbnail (matches Design PNG 2 card 4) -->
                <svg
                  v-else-if="miniChartKind(item) === 'historical_snapshot'"
                  viewBox="0 0 140 64"
                  class="h-16 w-32"
                  aria-hidden="true"
                >
                  <rect x="8" y="8" width="34" height="46" rx="2" fill="hsl(var(--muted))" />
                  <line
                    x1="42"
                    y1="8"
                    x2="42"
                    y2="54"
                    stroke="hsl(var(--brand-indicator))"
                    stroke-width="1.2"
                    stroke-dasharray="3 2"
                  />
                  <path
                    d="M42,46 L68,38 L94,30 L114,22 L130,14 L130,54 L42,54 Z"
                    fill="hsl(var(--brand-indicator) / 0.14)"
                  />
                  <path
                    d="M42,46 L68,38 L94,30 L114,22 L130,14"
                    fill="none"
                    stroke="hsl(var(--brand-indicator))"
                    stroke-width="2.2"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                  />
                </svg>

                <!-- Bar thumbnail -->
                <svg
                  v-else-if="miniChartKind(item) === 'bar'"
                  class="h-16 w-32"
                  aria-hidden="true"
                >
                  <line
                    v-if="item.config.target_value !== null"
                    x1="8"
                    y1="16"
                    x2="132"
                    y2="16"
                    stroke="hsl(var(--brand-indicator))"
                    stroke-width="1.5"
                    stroke-dasharray="4 3"
                  />
                  <rect x="14" y="34" width="16" height="24" rx="3" fill="hsl(var(--brand-indicator))" />
                  <rect x="38" y="24" width="16" height="34" rx="3" fill="hsl(var(--brand-indicator))" />
                  <rect x="62" y="18" width="16" height="40" rx="3" fill="hsl(var(--status-info-indicator))" />
                  <rect x="86" y="12" width="16" height="46" rx="3" fill="hsl(var(--brand-indicator))" />
                  <rect x="110" y="26" width="16" height="32" rx="3" fill="hsl(var(--brand-indicator))" />
                </svg>

                <!-- Horizontal bar thumbnail -->
                <svg
                  v-else-if="miniChartKind(item) === 'horizontal_bar'"
                  viewBox="0 0 140 64"
                  class="h-16 w-32"
                  aria-hidden="true"
                >
                  <rect x="10" y="8" width="114" height="9" rx="4.5" fill="hsl(var(--brand-indicator))" />
                  <rect x="10" y="22" width="88" height="9" rx="4.5" fill="hsl(var(--brand-indicator) / 0.8)" />
                  <rect x="10" y="36" width="60" height="9" rx="4.5" fill="hsl(var(--status-info-indicator))" />
                  <rect x="10" y="50" width="42" height="9" rx="4.5" fill="hsl(var(--status-success-indicator))" />
                </svg>

                <!-- Line thumbnail -->
                <svg
                  v-else-if="miniChartKind(item) === 'line'"
                  viewBox="0 0 140 64"
                  class="h-16 w-32"
                  aria-hidden="true"
                >
                  <path
                    d="M12,50 L44,38 L76,34 L108,22 L128,14 L128,56 L12,56 Z"
                    fill="hsl(var(--brand-indicator) / 0.1)"
                  />
                  <path
                    d="M12,50 L44,38 L76,34 L108,22 L128,14"
                    fill="none"
                    stroke="hsl(var(--brand-indicator))"
                    stroke-width="2.5"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                  />
                  <path
                    d="M12,54 L44,46 L76,48 L108,34 L128,28"
                    fill="none"
                    stroke="hsl(var(--status-info-indicator))"
                    stroke-width="2"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                  />
                </svg>

                <!-- Donut thumbnail -->
                <svg
                  v-else-if="miniChartKind(item) === 'donut'"
                  viewBox="0 0 140 64"
                  class="h-16 w-32"
                  aria-hidden="true"
                >
                  <circle cx="48" cy="32" r="20" fill="none" stroke="hsl(var(--muted))" stroke-width="8" />
                  <circle
                    cx="48"
                    cy="32"
                    r="20"
                    fill="none"
                    stroke="hsl(var(--brand-indicator))"
                    stroke-width="8"
                    stroke-dasharray="72 126"
                    transform="rotate(-90 48 32)"
                  />
                  <circle
                    cx="48"
                    cy="32"
                    r="20"
                    fill="none"
                    stroke="hsl(var(--status-warning-indicator))"
                    stroke-width="8"
                    stroke-dasharray="32 126"
                    stroke-dashoffset="-74"
                    transform="rotate(-90 48 32)"
                  />
                  <rect x="82" y="20" width="46" height="6" rx="3" fill="hsl(var(--foreground) / 0.25)" />
                  <rect x="82" y="34" width="36" height="6" rx="3" fill="hsl(var(--muted-foreground) / 0.3)" />
                </svg>

                <!-- KPI thumbnail -->
                <div v-else class="flex w-full items-center justify-between px-space-2">
                  <div class="flex flex-col gap-1">
                    <span class="text-title font-display font-semibold tabular-nums text-foreground">
                      ¥1,486万
                    </span>
                    <span class="tone-surface inline-flex w-fit rounded-pill px-space-2 py-0.5 text-caption" data-tone="success">
                      +12.4%
                    </span>
                  </div>
                  <svg viewBox="0 0 48 24" class="h-6 w-12" aria-hidden="true">
                    <path
                      d="M2,18 L14,14 L26,16 L36,8 L46,4"
                      fill="none"
                      stroke="hsl(var(--brand-indicator))"
                      stroke-width="2"
                      stroke-linecap="round"
                    />
                  </svg>
                </div>
              </div>

              <div class="flex items-start justify-between gap-space-2">
                <div class="min-w-0">
                  <p class="m-0 truncate text-body font-semibold text-foreground">{{ item.name }}</p>
                  <p class="m-0 mt-0.5 line-clamp-2 text-caption text-muted-foreground">
                    {{ item.description }}
                  </p>
                </div>

                <Button
                  v-if="item.can_delete"
                  type="button"
                  variant="ghost"
                  size="icon"
                  class="h-control-sm w-7 shrink-0 text-muted-foreground opacity-0 transition-opacity hover:text-destructive group-hover:opacity-100"
                  :aria-label="`删除模板 ${item.name}`"
                  @click.stop="handleDeleteTemplate(item)"
                >
                  <Trash2 class="h-3.5 w-3.5" aria-hidden="true" />
                </Button>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- Bottom footer bar -->
      <footer class="flex items-center justify-between gap-space-3 border-t border-hairline bg-card px-space-6 py-space-4">
        <div class="min-w-0 text-body text-muted-foreground">
          <template v-if="selectedTemplate !== null">
            已选：<strong class="font-medium text-foreground">{{ selectedTemplate.name }}</strong>
          </template>
          <template v-else>请选择一个图表模板或空白自定义</template>
        </div>

        <div class="flex shrink-0 items-center gap-space-2">
          <Button
            type="button"
            variant="outline"
            class="rounded-pill"
            :disabled="selectedTemplate === null"
            data-testid="template-gallery-customize-btn"
            @click="handleCustomizeSelected"
          >
            自定义配置
          </Button>
          <Button
            type="button"
            class="rounded-pill"
            :disabled="selectedTemplate === null"
            data-testid="template-gallery-add-btn"
            @click="handleAddSelected"
          >
            {{ mode === 'swap' ? '应用此模板' : '添加到看板' }}
          </Button>
        </div>
      </footer>
    </DialogContent>
  </Dialog>
</template>
