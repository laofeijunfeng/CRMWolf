<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ChevronDown, ChevronUp } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { renderActivityMarkdown } from '@/utils/activityMarkdown'

interface Props {
  content: string
  collapsible?: boolean
  maxHeight?: number
}

const props = withDefaults(defineProps<Props>(), {
  collapsible: false,
  maxHeight: 168,
})

const bodyRef = ref<HTMLElement | null>(null)
const expanded = ref(false)
const isOverflowing = ref(false)
let resizeObserver: ResizeObserver | null = null

const renderedHtml = computed(() => renderActivityMarkdown(props.content))

const shouldClamp = computed(() => props.collapsible && isOverflowing.value && !expanded.value)

const bodyStyle = computed(() => {
  if (!shouldClamp.value) return undefined
  return { maxHeight: `${props.maxHeight}px` }
})

const measureOverflow = (): void => {
  if (!props.collapsible || !bodyRef.value) {
    isOverflowing.value = false
    return
  }
  const el = bodyRef.value
  isOverflowing.value = el.scrollHeight > props.maxHeight + 4
}

const toggleExpanded = (): void => {
  expanded.value = !expanded.value
}

onMounted(() => {
  void nextTick(measureOverflow)
  if (typeof ResizeObserver !== 'undefined' && bodyRef.value) {
    resizeObserver = new ResizeObserver(() => {
      measureOverflow()
    })
    resizeObserver.observe(bodyRef.value)
  }
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
})

watch(
  () => [props.content, props.collapsible, props.maxHeight],
  () => {
    expanded.value = false
    void nextTick(measureOverflow)
  },
)
</script>

<template>
  <div class="activity-markdown-root min-w-0" data-activity-markdown>
    <div class="relative min-w-0">
      <div
        ref="bodyRef"
        class="activity-markdown-body min-w-0 text-body text-foreground [overflow-wrap:anywhere]"
        :class="{ 'overflow-hidden': shouldClamp }"
        :style="bodyStyle"
        v-html="renderedHtml"
      />
      <div
        v-if="shouldClamp"
        class="activity-markdown-fade pointer-events-none absolute inset-x-0 bottom-0 h-10"
        aria-hidden="true"
      />
    </div>
    <Button
      v-if="collapsible && isOverflowing"
      type="button"
      variant="link"
      size="sm"
      class="mt-1.5 h-auto px-0 gap-1 text-caption font-medium text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      data-activity-markdown-toggle
      @click="toggleExpanded"
    >
      <span>{{ expanded ? '收起' : '展开全文' }}</span>
      <ChevronUp v-if="expanded" class="h-3.5 w-3.5" />
      <ChevronDown v-else class="h-3.5 w-3.5" />
    </Button>
  </div>
</template>

<style scoped>
.activity-markdown-fade {
  background: linear-gradient(
    to bottom,
    transparent 0%,
    hsl(var(--background) / 0.85) 65%,
    hsl(var(--background)) 100%
  );
}

.activity-markdown-body {
  line-height: 1.65;
}

.activity-markdown-body :deep(*:first-child) {
  margin-top: 0;
}

.activity-markdown-body :deep(*:last-child) {
  margin-bottom: 0;
}

.activity-markdown-body :deep(p) {
  margin: 0.375rem 0;
}

/* 业务分区标题：品牌色短标 + 分区上边线；首个分区与紧跟导语的分区不画线 */
.activity-markdown-body :deep(h1),
.activity-markdown-body :deep(h2),
.activity-markdown-body :deep(h3),
.activity-markdown-body :deep(h4) {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin: 1.125rem 0 0.5rem;
  border-top: 1px solid hsl(var(--border));
  padding-top: 0.75rem;
  font-size: var(--font-size-body);
  font-weight: 600;
  line-height: 1.45;
  color: hsl(var(--foreground));
}

.activity-markdown-body :deep(h1)::before,
.activity-markdown-body :deep(h2)::before,
.activity-markdown-body :deep(h3)::before,
.activity-markdown-body :deep(h4)::before {
  flex: none;
  width: 3px;
  height: 13px;
  border-radius: 2px;
  background: hsl(var(--brand));
  content: '';
}

.activity-markdown-body :deep(h1:first-child),
.activity-markdown-body :deep(h2:first-child),
.activity-markdown-body :deep(h3:first-child),
.activity-markdown-body :deep(h4:first-child),
.activity-markdown-body :deep(blockquote + h3) {
  border-top: 0;
  padding-top: 0;
}

.activity-markdown-body :deep(ul),
.activity-markdown-body :deep(ol) {
  margin: 0.375rem 0;
  padding-left: 1.25rem;
}

.activity-markdown-body :deep(ul) {
  list-style-type: disc;
}

.activity-markdown-body :deep(ol) {
  list-style-type: decimal;
}

.activity-markdown-body :deep(li) {
  margin: 0.25rem 0;
}

.activity-markdown-body :deep(li::marker) {
  color: hsl(var(--muted-foreground));
}

/* 嵌套列表（如问答里的回答）：去圆点，细左线归属到上级条目 */
.activity-markdown-body :deep(li > ul),
.activity-markdown-body :deep(li > ol) {
  margin: 0.25rem 0;
  border-left: 2px solid hsl(var(--border));
  padding-left: 1rem;
  list-style: none;
  color: hsl(var(--muted-foreground));
}

.activity-markdown-body :deep(strong) {
  font-weight: 600;
  color: hsl(var(--foreground));
}

.activity-markdown-body :deep(blockquote) {
  margin: 0.5rem 0;
  border-left: 3px solid hsl(var(--brand));
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  background: hsl(var(--muted));
  padding: 0.5rem 0.75rem;
  color: hsl(var(--muted-foreground));
}

.activity-markdown-body :deep(blockquote strong) {
  color: hsl(var(--foreground));
}

.activity-markdown-body :deep(blockquote p) {
  margin: 0.125rem 0;
}

.activity-markdown-body :deep(.activity-callout) {
  --callout-tone: var(--status-info);
  border-left-color: hsl(var(--callout-tone));
  background: color-mix(in srgb, hsl(var(--callout-tone)) var(--status-bg-mix), transparent);
  color: hsl(var(--foreground));
}

.activity-markdown-body :deep(.activity-callout[data-callout='warning']) {
  --callout-tone: var(--status-warning);
}

.activity-markdown-body :deep(.activity-callout-title) {
  margin: 0 0 0.25rem;
  font-size: var(--font-size-caption);
  font-weight: 600;
  color: color-mix(in srgb, hsl(var(--callout-tone)) var(--status-fg-mix), hsl(var(--foreground)));
}

.activity-markdown-body :deep(.activity-callout ul) {
  margin: 0;
}

.activity-markdown-body :deep(a) {
  color: hsl(var(--primary));
  text-decoration: underline;
  text-underline-offset: 2px;
}

.activity-markdown-body :deep(code) {
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-sm);
  background: hsl(var(--muted));
  padding: 0.0625rem 0.375rem;
  font-family: inherit;
  font-size: var(--font-size-caption);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  color: hsl(var(--foreground));
}

.activity-markdown-body :deep(pre) {
  margin: 0.5rem 0;
  overflow-x: auto;
  border-radius: var(--radius-sm);
  background: hsl(var(--muted));
  padding: 0.625rem 0.75rem;
}

.activity-markdown-body :deep(pre code) {
  border: 0;
  background: transparent;
  padding: 0;
  font-size: inherit;
  font-weight: inherit;
  white-space: pre;
}

.activity-markdown-body :deep(hr) {
  margin: 0.625rem 0;
  border: 0;
  border-top: 1px dashed hsl(var(--border));
}

.activity-markdown-body :deep(.activity-markdown-table) {
  margin: 0.5rem 0;
  overflow-x: auto;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-sm);
}

.activity-markdown-body :deep(table) {
  width: 100%;
  border-collapse: collapse;
}

.activity-markdown-body :deep(th),
.activity-markdown-body :deep(td) {
  border-bottom: 1px solid hsl(var(--border));
  text-align: left;
  vertical-align: top;
}

.activity-markdown-body :deep(tr:last-child td) {
  border-bottom: 0;
}

.activity-markdown-body :deep(th) {
  background: hsl(var(--muted));
  padding: 0.375rem 0.625rem;
  font-size: var(--font-size-caption);
  font-weight: 600;
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
}

.activity-markdown-body :deep(td) {
  padding: 7px 10px;
  font-size: var(--font-size-body);
  font-variant-numeric: tabular-nums;
}

.activity-markdown-body :deep(td:first-child) {
  font-weight: 500;
  white-space: nowrap;
}
</style>
