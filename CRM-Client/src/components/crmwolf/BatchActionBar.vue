<script setup lang="ts">
/**
 * BatchActionBar - 桌面端列表底部居中悬浮深色胶囊批量操作栏（CRM-318，对齐图 4）
 * 仅桌面端展示；按当前页签和用户权限动态传入可执行动作。
 */
import type { BatchActionBarItem } from '@/composables/useBatchCommand'
export type { BatchActionBarItem }

interface Props {
  selectedCount: number
  /** 计数单位，例如「家客户」或「条线索」 */
  entityLabel: string
  actions: readonly BatchActionBarItem[]
}

defineProps<Props>()

const emit = defineEmits<{
  action: [key: string]
  clear: []
}>()
</script>

<template>
  <div
    v-if="selectedCount > 0"
    class="batch-action-bar pointer-events-auto hidden items-center gap-space-3 rounded-pill bg-primary px-space-4 py-space-2 text-primary-foreground shadow-3 sm:inline-flex"
    role="region"
    aria-label="批量操作栏"
    data-testid="batch-action-bar"
  >
    <div class="inline-flex items-center gap-space-2 whitespace-nowrap">
      <span class="text-control-sm text-primary-foreground/80">已选</span>
      <span
        class="inline-flex h-control-xs items-center rounded-pill bg-brand px-space-2 text-caption font-semibold tabular-nums text-brand-foreground"
        data-testid="batch-action-selected-count"
      >
        {{ selectedCount }} {{ entityLabel }}
      </span>
    </div>

    <span v-if="actions.length > 0" class="h-4 w-px shrink-0 bg-primary-foreground/20" aria-hidden="true" />

    <div class="inline-flex items-center gap-space-2">
      <button
        v-for="item in actions"
        :key="item.key"
        type="button"
        class="inline-flex h-control items-center justify-center whitespace-nowrap rounded-pill border border-transparent px-space-3 text-control-sm font-semibold transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand disabled:cursor-not-allowed disabled:opacity-disabled"
        :class="
          item.variant === 'primary'
            ? 'bg-card text-foreground hover:enabled:bg-card/90'
            : 'bg-primary-foreground/15 text-primary-foreground hover:enabled:bg-primary-foreground/25'
        "
        :disabled="item.disabled"
        :data-testid="`batch-action-btn-${item.key}`"
        @click="emit('action', item.key)"
      >
        {{ item.label }}
      </button>

      <button
        type="button"
        class="inline-flex h-control items-center whitespace-nowrap rounded-pill border-0 bg-transparent px-space-2 text-control-sm text-primary-foreground/75 transition-colors hover:text-primary-foreground focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
        data-testid="batch-action-clear"
        @click="emit('clear')"
      >
        取消选择
      </button>
    </div>
  </div>
</template>
