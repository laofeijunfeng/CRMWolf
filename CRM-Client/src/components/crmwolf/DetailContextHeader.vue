<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowLeft, ChevronLeft, X } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator
} from '@/components/ui/breadcrumb'
import type { DetailContextNode } from '@/types/detailContext'

interface Props {
  nodes: readonly DetailContextNode[]
  canGoBack: boolean
}

const props = defineProps<Props>()
const navigationRef = ref<HTMLElement | null>(null)

function focusBackButton(): void {
  navigationRef.value
    ?.querySelector<HTMLButtonElement>('[data-testid="detail-context-back"]')
    ?.focus()
}

defineExpose({ focusBackButton })

const emit = defineEmits<{
  back: []
  close: []
  navigate: [index: number]
}>()

const objectTypeLabels: Record<DetailContextNode['type'], string> = {
  customer: '客户',
  journey: '业务旅程',
  opportunity: '商机',
  contract: '合同',
  'payment-plan': '回款计划',
  'payment-record': '回款记录',
  invoice: '发票',
  license: '授权',
  'deal-note': '客户长期笔记',
}

const getNodeLabel = (node: DetailContextNode): string => {
  const label = node.label.trim()
  return label.length > 0 ? label : objectTypeLabels[node.type]
}

const currentTitle = computed<string>(() => {
  const lastNode = props.nodes[props.nodes.length - 1]
  return lastNode ? getNodeLabel(lastNode) : '详情'
})
</script>

<template>
  <header class="detail-context-header" data-testid="detail-context-header">
    <div ref="navigationRef" class="detail-context-header__navigation">
      <Tooltip v-if="props.canGoBack">
        <TooltipTrigger as-child>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            class="detail-context-header__back"
            aria-label="返回上一级详情"
            data-testid="detail-context-back"
            @click="emit('back')"
          >
            <ArrowLeft class="h-4 w-4 detail-context-header__desktop-icon" aria-hidden="true" />
            <ChevronLeft class="detail-context-header__mobile-icon" aria-hidden="true" />
          </Button>
        </TooltipTrigger>
        <TooltipContent>返回上一级</TooltipContent>
      </Tooltip>
      <Button
        v-else
        type="button"
        variant="ghost"
        size="icon"
        class="detail-context-header__mobile-back"
        aria-label="返回"
        @click="emit('close')"
      >
        <ChevronLeft class="detail-context-header__mobile-icon" aria-hidden="true" />
      </Button>

      <h2 class="detail-context-header__mobile-title">{{ currentTitle }}</h2>
      <div v-if="$slots['mobile-right']" class="detail-context-header__mobile-right">
        <slot name="mobile-right" />
      </div>
      <span v-else class="detail-context-header__mobile-spacer" aria-hidden="true" />

      <Breadcrumb class="detail-context-header__breadcrumb">
        <BreadcrumbList>
          <template v-for="(node, index) in props.nodes" :key="`${node.type}-${node.id}`">
            <BreadcrumbSeparator v-if="index > 0" />
            <BreadcrumbItem>
              <BreadcrumbPage v-if="index === props.nodes.length - 1">
                {{ getNodeLabel(node) }}
              </BreadcrumbPage>
              <BreadcrumbLink v-else as-child>
                <button
                  type="button"
                  class="detail-context-header__crumb"
                  :aria-label="`返回${getNodeLabel(node)}`"
                  @click="emit('navigate', index)"
                >
                  {{ getNodeLabel(node) }}
                </button>
              </BreadcrumbLink>
            </BreadcrumbItem>
          </template>
        </BreadcrumbList>
      </Breadcrumb>
    </div>

    <Tooltip>
      <TooltipTrigger as-child>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          class="detail-context-header__close"
          aria-label="关闭详情"
          data-testid="detail-context-close"
          @click="emit('close')"
        >
          <X class="h-4 w-4" aria-hidden="true" />
        </Button>
      </TooltipTrigger>
      <TooltipContent>关闭</TooltipContent>
    </Tooltip>
  </header>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.detail-context-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-3;
  min-height: var(--touch-target);
  padding: $space-2 $space-6;
  border-bottom: 1px solid hsl(var(--border));
  background: hsl(var(--card));
}

.detail-context-header__navigation {
  display: flex;
  align-items: center;
  min-width: 0;
  gap: $space-1;
}

.detail-context-header__crumb {
  max-width: 220px;
  overflow: hidden;
  color: inherit;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.detail-context-header__crumb:hover {
  color: hsl(var(--brand));
}

.detail-context-header__mobile-icon,
.detail-context-header__mobile-back,
.detail-context-header__mobile-title,
.detail-context-header__mobile-right,
.detail-context-header__mobile-spacer {
  display: none;
}

@media (max-width: $bp-sm - 1) {
  .detail-context-header {
    position: sticky;
    top: 0;
    z-index: 20;
    min-height: 52px;
    padding: 6px 16px;
    gap: 10px;
    border-bottom: none;
    background: color-mix(in srgb, hsl(var(--background)) 92%, transparent);
    backdrop-filter: blur(14px);
    -webkit-backdrop-filter: blur(14px);
    flex-shrink: 0;
  }

  .detail-context-header__navigation {
    flex: 1;
    gap: 10px;
  }

  .detail-context-header__breadcrumb,
  .detail-context-header__close,
  .detail-context-header__desktop-icon {
    display: none;
  }

  .detail-context-header__back,
  .detail-context-header__mobile-back {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 38px;
    height: 38px;
    min-width: 38px;
    min-height: 38px;
    padding: 0;
    border-radius: 9999px;
    border: 1px solid hsl(var(--border) / 0.72);
    background: hsl(var(--card));
    color: hsl(var(--foreground));
    box-shadow: var(--shadow-1);
    flex-shrink: 0;
    cursor: pointer;

    &::after {
      content: '';
      position: absolute;
      inset: -3px;
    }

    &:active {
      transform: scale(var(--press-scale));
    }
  }

  .detail-context-header__mobile-icon {
    display: block;
    width: 18px;
    height: 18px;
    stroke-width: 2;
  }

  .detail-context-header__mobile-title {
    display: block;
    flex: 1;
    min-width: 0;
    margin: 0;
    text-align: center;
    font-size: var(--font-size-title);
    line-height: 1.3;
    font-weight: 600;
    color: hsl(var(--foreground));
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .detail-context-header__mobile-right {
    display: inline-flex;
    align-items: center;
    justify-content: flex-end;
    min-width: 38px;
    flex-shrink: 0;
  }

  .detail-context-header__mobile-spacer {
    display: block;
    width: 38px;
    flex-shrink: 0;
  }
}
</style>
