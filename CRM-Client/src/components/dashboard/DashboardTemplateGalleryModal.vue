<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { AlertCircle, Inbox, Loader2, Plus, SearchX, Sparkles, Trash2, X } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Empty,
  EmptyContent,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { ErrorState } from '@/components/crmwolf'
import { dashboardApi } from '@/api/dashboard'
import type {
  ChartTemplateCategoryCount,
  ChartTemplateItemResponse,
  DashboardAIGenerateStatus,
} from '@/schemas/dashboard'
import { useDashboardStore, type DashboardAiDraft } from '@/stores/dashboard'
import { confirmDelete } from '@/utils/confirmDialog'
import { toast } from 'vue-sonner'

interface Props {
  open: boolean
  mode?: 'add' | 'swap'
  dashboardId?: string | null
}

const props = withDefaults(defineProps<Props>(), {
  mode: 'add',
  dashboardId: null,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  'add-template': [template: ChartTemplateItemResponse]
  'customize-template': [template: ChartTemplateItemResponse]
  'create-blank': []
  'ai-generated': [draft: DashboardAiDraft]
}>()

const dashboardStore = useDashboardStore()

const activeCategory = ref<string>('recommended')
const searchQuery = ref<string>('')
const selectedKey = ref<string | null>(null)
interface AiFeedbackState {
  status: Exclude<DashboardAIGenerateStatus, 'ok'>
  title: string
  reason: string
  suggestions: string[]
}

const AI_FEEDBACK_TITLES: Record<Exclude<DashboardAIGenerateStatus, 'ok'>, string> = {
  ambiguous: '请先明确统计口径',
  unsupported: '暂不支持该分析',
  permission_denied: '暂无该对象查看权限',
  error: '生成图表失败',
}

const aiLoading = ref<boolean>(false)
const aiFeedback = ref<AiFeedbackState | null>(null)
let aiAbortController: AbortController | null = null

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

const loadError = ref<string | null>(null)
const showSkeleton = ref<boolean>(false)
let searchTimer: number | undefined
let skeletonTimer: number | undefined

watch(
  () => dashboardStore.templatesLoading,
  (loading) => {
    window.clearTimeout(skeletonTimer)
    if (!loading) {
      showSkeleton.value = false
      return
    }
    skeletonTimer = window.setTimeout(() => {
      showSkeleton.value = true
    }, 280)
  },
  { immediate: true },
)

async function fetchTemplates(): Promise<void> {
  const kw = searchQuery.value.trim()
  loadError.value = null
  try {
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
  } catch (err: unknown) {
    loadError.value = err instanceof Error ? err.message : '加载图表模板失败，请稍后重试'
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      searchQuery.value = ''
      activeCategory.value = 'recommended'
      aiFeedback.value = null
      void fetchTemplates()
    } else {
      aiAbortController?.abort()
      aiAbortController = null
      aiLoading.value = false
    }
  },
)

onBeforeUnmount(() => {
  window.clearTimeout(searchTimer)
  window.clearTimeout(skeletonTimer)
  aiAbortController?.abort()
  aiAbortController = null
})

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

async function handleAiGenerate(overridePrompt?: string): Promise<void> {
  const promptText = (overridePrompt ?? searchQuery.value).trim()
  if (promptText === '' || aiLoading.value) return
  if (overridePrompt !== undefined) {
    searchQuery.value = promptText
  }
  aiAbortController?.abort()
  const controller = new AbortController()
  aiAbortController = controller
  aiLoading.value = true
  aiFeedback.value = null
  try {
    const res = await dashboardApi.aiGenerate(
      {
        prompt: promptText,
        dashboard_id: props.dashboardId ?? null,
      },
      { signal: controller.signal },
    )
    if (controller.signal.aborted || !props.open) return
    if (res.status === 'ok' && res.config !== null) {
      const draftTitle =
        res.title !== null && res.title.trim() !== ''
          ? res.title.trim()
          : promptText.slice(0, 40)
      emit('ai-generated', {
        title: draftTitle,
        config: res.config,
        preview: res.preview ?? null,
        prompt: promptText,
      })
      return
    }
    const status = res.status === 'ok' ? 'error' : res.status
    aiFeedback.value = {
      status,
      title: AI_FEEDBACK_TITLES[status],
      reason: res.reason ?? '暂时无法根据当前描述生成图表，请调整描述后重试。',
      suggestions: res.suggestions,
    }
  } catch {
    if (controller.signal.aborted || !props.open) return
    aiFeedback.value = {
      status: 'error',
      title: AI_FEEDBACK_TITLES.error,
      reason: '暂时无法连接 AI 生成服务，请稍后重试，或直接选用下方模板。',
      suggestions: [],
    }
  } finally {
    if (aiAbortController === controller) {
      aiAbortController = null
      aiLoading.value = false
    }
  }
}

function handleSelectCategory(key: string): void {
  searchQuery.value = ''
  aiFeedback.value = null
  activeCategory.value = key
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

        <!-- Unified template search + AI chart generation bar (Design PNG 2, Q2=A, Q5=A) -->
        <div
          class="mt-space-3 flex items-center gap-space-2 rounded-pill border border-brand/60 bg-card pl-space-3 pr-1.5 transition-colors focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/20"
        >
          <Sparkles
            class="h-4 w-4 shrink-0 text-brand"
            aria-hidden="true"
          />
          <Input
            v-model="searchQuery"
            placeholder="搜索图表模板，或直接输入想看的图（如：按月看各产品签约额）"
            class="h-control-lg flex-1 border-0 bg-transparent px-1 text-body shadow-none focus-visible:ring-0"
            data-testid="template-gallery-search-input"
            @keydown.meta.enter.prevent="handleAiGenerate()"
            @keydown.ctrl.enter.prevent="handleAiGenerate()"
          />
          <Button
            v-if="searchQuery !== ''"
            type="button"
            variant="ghost"
            size="icon-sm"
            class="shrink-0 text-muted-foreground hover:text-foreground"
            aria-label="清空搜索"
            data-testid="template-gallery-clear-search-btn"
            @click="searchQuery = ''; aiFeedback = null"
          >
            <X class="size-icon-xs" aria-hidden="true" />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            data-tone="brand"
            class="tone-surface h-control-sm shrink-0 px-space-3 text-caption font-medium transition-opacity hover:opacity-90"
            :disabled="aiLoading || searchQuery.trim() === ''"
            data-testid="template-gallery-ai-generate-btn"
            @click="handleAiGenerate()"
          >
            <Loader2 v-if="aiLoading" class="size-icon-xs animate-spin motion-reduce:animate-none" aria-hidden="true" />
            <span>{{ aiLoading ? '生成中…' : 'AI 生成' }}</span>
          </Button>
        </div>

        <!-- Inline AI feedback banner (never clears searchQuery, Q5=A) -->
        <div
          v-if="aiFeedback !== null"
          class="tone-surface mt-space-3 flex flex-col gap-space-2 rounded-lg border px-space-3 py-space-2 text-left"
          :data-tone="
            aiFeedback.status === 'permission_denied' || aiFeedback.status === 'error'
              ? 'danger'
              : 'warning'
          "
          role="status"
          data-testid="template-gallery-ai-feedback"
        >
          <div class="flex items-start justify-between gap-space-2">
            <div class="flex min-w-0 items-start gap-space-2">
              <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <div class="min-w-0">
                <p class="m-0 text-caption font-semibold">{{ aiFeedback.title }}</p>
                <p class="m-0 mt-0.5 text-caption opacity-90">{{ aiFeedback.reason }}</p>
              </div>
            </div>
            <button
              type="button"
              class="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md opacity-70 transition-opacity hover:opacity-100"
              aria-label="关闭提示"
              @click="aiFeedback = null"
            >
              <X class="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>

          <div
            v-if="aiFeedback.suggestions.length > 0 || aiFeedback.status === 'error'"
            class="flex flex-wrap items-center gap-1.5 pl-6"
          >
            <button
              v-for="suggestion in aiFeedback.suggestions"
              :key="suggestion"
              type="button"
              class="inline-flex items-center gap-1 rounded-pill border border-hairline bg-card px-2.5 py-1 text-caption font-medium text-foreground transition-colors hover:border-brand/40 hover:text-brand disabled:pointer-events-none disabled:opacity-disabled"
              :disabled="aiLoading"
              data-testid="template-gallery-ai-suggestion"
              @click="handleAiGenerate(suggestion)"
            >
              <Sparkles class="h-3 w-3 shrink-0 text-brand" aria-hidden="true" />
              <span>{{ suggestion }}</span>
            </button>
            <Button
              v-if="aiFeedback.status === 'error'"
              type="button"
              variant="outline"
              size="sm"
              class="h-control-xs bg-card text-caption"
              :disabled="aiLoading"
              data-testid="template-gallery-ai-retry-btn"
              @click="handleAiGenerate()"
            >
              重试
            </Button>
          </div>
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
            @click="handleSelectCategory(cat.key)"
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
            @click="handleSelectCategory(cat.key)"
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
            class="min-h-60"
            aria-busy="true"
          >
            <div
              v-if="showSkeleton"
              class="grid grid-cols-1 gap-space-4 sm:grid-cols-2 lg:grid-cols-3"
            >
              <Skeleton v-for="n in 6" :key="n" class="h-44 rounded-lg" />
            </div>
          </div>

          <ErrorState
            v-else-if="loadError !== null"
            title="加载图表模板失败"
            :description="loadError"
          >
            <template #action>
              <Button type="button" variant="outline" size="sm" @click="fetchTemplates">
                重试
              </Button>
            </template>
          </ErrorState>

          <Empty
            v-else-if="items.length === 0"
            density="compact"
            class="h-60"
          >
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <SearchX v-if="searchQuery.trim() !== ''" aria-hidden="true" />
                <Inbox v-else aria-hidden="true" />
              </EmptyMedia>
              <EmptyTitle>未找到匹配的图表模板</EmptyTitle>
            </EmptyHeader>
            <EmptyContent class="flex-row flex-wrap items-center justify-center gap-space-2">
              <Button
                v-if="searchQuery.trim() !== ''"
                type="button"
                size="sm"
                :disabled="aiLoading"
                data-testid="template-gallery-empty-ai-btn"
                @click="handleAiGenerate()"
              >
                <Loader2 v-if="aiLoading" class="size-icon-xs animate-spin motion-reduce:animate-none" aria-hidden="true" />
                <Sparkles v-else class="size-icon-xs" aria-hidden="true" />
                {{ aiLoading ? '生成中…' : '用 AI 生成这张图' }}
              </Button>
              <Button type="button" variant="outline" size="sm" @click="emit('create-blank')">
                <Plus class="size-icon-xs" aria-hidden="true" />
                从空白自定义创建
              </Button>
            </EmptyContent>
          </Empty>

          <div v-else class="grid grid-cols-1 gap-space-4 sm:grid-cols-2 lg:grid-cols-3">
            <article
              v-for="item in items"
              :key="item.key"
              class="group relative flex flex-col gap-space-3 rounded-lg border bg-card p-space-4 text-left transition-[border-color,box-shadow] hover:shadow-2"
              :class="
                selectedTemplate?.key === item.key
                  ? 'border-brand ring-1 ring-brand shadow-1'
                  : 'border-hairline'
              "
              :data-template-key="item.key"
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
                  viewBox="0 0 140 64"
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
                  <button
                    type="button"
                    class="m-0 block w-full truncate text-left text-body font-semibold text-foreground after:absolute after:inset-0 after:rounded-lg"
                    :aria-pressed="selectedTemplate?.key === item.key"
                    @click="selectedKey = item.key"
                    @dblclick="handleAddSelected"
                  >
                    {{ item.name }}
                  </button>
                  <p class="m-0 mt-0.5 line-clamp-2 text-caption text-muted-foreground">
                    {{ item.description }}
                  </p>
                </div>

                <Button
                  v-if="item.can_delete"
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  class="relative z-10 shrink-0 text-muted-foreground opacity-0 transition-opacity hover:text-tone-danger group-hover:opacity-100 focus-visible:opacity-100"
                  :aria-label="`删除模板 ${item.name}`"
                  @click="handleDeleteTemplate(item)"
                >
                  <Trash2 class="size-icon-xs" aria-hidden="true" />
                </Button>
              </div>
            </article>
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
            :disabled="selectedTemplate === null"
            data-testid="template-gallery-customize-btn"
            @click="handleCustomizeSelected"
          >
            自定义配置
          </Button>
          <Button
            type="button"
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
