<script setup lang="ts">
/**
 * RecentFormalActivitiesSection.vue - Q5=A 业务旅程 / 商机左栏「最近正式客户跟进（对照只读）」
 *
 * - 常驻展示最近最多 5 条正式客户跟进（本旅程优先，不足补客户最近跟进并标明范围）；
 * - 点击条目在左栏原地展开/收起全文只读对照，不打断右栏正在编辑的协作笔记。
 */
import { ref } from 'vue'
import { ChevronDown, ChevronUp } from 'lucide-vue-next'
import type { RecentFormalActivityItem } from '@/api/collaborationNote'
import { formatNoteRelativeTime } from './noteFormat'

interface Props {
  activities: readonly RecentFormalActivityItem[]
  loading?: boolean
}

withDefaults(defineProps<Props>(), {
  loading: false,
})

const expandedIds = ref<Record<number, boolean>>({})

function toggleExpanded(id: number): void {
  const current = expandedIds.value[id] === true
  expandedIds.value = {
    ...expandedIds.value,
    [id]: !current,
  }
}
</script>

<template>
  <section
    class="flex min-w-0 flex-col border-t border-hairline pt-space-4"
    data-testid="recent-formal-activities"
  >
    <header class="mb-space-2 flex items-center justify-between gap-space-2">
      <h3 class="m-0 inline-flex items-center gap-space-2 text-body font-semibold text-foreground">
        最近正式客户跟进（对照只读）
        <span class="font-medium text-muted-foreground tabular-nums">{{ activities.length }}</span>
      </h3>
    </header>

    <div v-if="loading && activities.length === 0" class="py-space-2 text-caption text-muted-foreground">
      正在加载最近正式客户跟进…
    </div>
    <div v-else-if="activities.length === 0" class="py-space-2 text-caption text-muted-foreground">
      暂无正式客户跟进记录
    </div>
    <ul v-else class="m-0 flex list-none flex-col p-0">
      <li
        v-for="item in activities"
        :key="item.id"
        class="border-b border-hairline last:border-b-0"
        data-testid="recent-formal-activity-item"
      >
        <button
          type="button"
          class="flex w-full flex-col gap-space-1 rounded-sm px-space-1 py-space-2 text-left transition-colors hover:bg-wash-hover focus-visible:bg-wash-hover focus-visible:outline-none"
          :aria-expanded="expandedIds[item.id] === true"
          @click="toggleExpanded(item.id)"
        >
          <div class="flex min-w-0 items-center gap-space-2">
            <span class="flex-1 min-w-0 break-words text-body font-semibold text-foreground">
              {{ item.activity_kind_label }} · {{ item.title }}
              <template v-if="item.effectiveness_score !== null && item.effectiveness_score !== undefined">
                （{{ item.effectiveness_score }} 分）
              </template>
            </span>
            <span
              v-if="item.scope === 'customer'"
              class="shrink-0 rounded-sm bg-surface-inset px-space-2 py-0.5 text-caption text-muted-foreground"
            >
              {{ item.scope_label }}
            </span>
            <ChevronUp
              v-if="expandedIds[item.id] === true"
              class="h-3.5 w-3.5 shrink-0 text-muted-foreground"
              aria-hidden="true"
            />
            <ChevronDown
              v-else
              class="h-3.5 w-3.5 shrink-0 text-muted-foreground"
              aria-hidden="true"
            />
          </div>
          <p class="m-0 line-clamp-2 text-caption text-muted-foreground">
            {{ formatNoteRelativeTime(item.occurred_at) }}
            <template v-if="item.summary !== ''"> · {{ item.summary }}</template>
          </p>
        </button>

        <div
          v-if="expandedIds[item.id] === true"
          class="mx-space-1 mb-space-2 rounded-md bg-surface-inset px-space-3 py-space-2"
          data-testid="recent-formal-activity-expanded"
        >
          <p class="m-0 whitespace-pre-wrap break-words text-body leading-relaxed text-foreground">
            {{ item.full_content !== '' ? item.full_content : item.summary }}
          </p>
          <div
            v-if="item.owner_name !== null && item.owner_name !== undefined && item.owner_name !== ''"
            class="mt-space-1 text-caption text-muted-foreground"
          >
            跟进人：{{ item.owner_name }} · 仅只读对照
          </div>
        </div>
      </li>
    </ul>
  </section>
</template>
