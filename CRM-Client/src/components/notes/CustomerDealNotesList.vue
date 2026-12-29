<script setup lang="ts">
/**
 * CustomerDealNotesList.vue - 客户详情第 4 页签「内部协作」中的「名下大单协作笔记 N」列表
 */
import { ChevronRight, FileText, NotebookPen } from 'lucide-vue-next'
import { DetailGroup } from '@/components/ui/detail-sheet'
import type { CustomerDealNoteSummaryItem } from '@/api/collaborationNote'
import { formatNoteStamp } from './noteFormat'

interface Props {
  items: readonly CustomerDealNoteSummaryItem[]
  loading?: boolean
  activeJourneyPublicId?: string | null
}

withDefaults(defineProps<Props>(), {
  loading: false,
  activeJourneyPublicId: null,
})

const emit = defineEmits<{
  open: [item: CustomerDealNoteSummaryItem]
}>()

function stageTone(stageKey: string): 'brand' | 'success' | 'warning' | 'danger' | 'neutral' {
  if (stageKey === 'completed') return 'success'
  if (stageKey === 'closing_soon' || stageKey === 'contract_processing') return 'brand'
  if (stageKey === 'payment_processing' || stageKey === 'invoice_processing') return 'warning'
  if (stageKey === 'lost' || stageKey === 'approval_rejected') return 'danger'
  return 'neutral'
}
</script>

<template>
  <DetailGroup
    title="名下大单协作笔记"
    :icon="NotebookPen"
    tone="brand"
    :count="items.length"
    data-testid="customer-deal-notes-list"
  >
    <template #headerExtra>
      <span class="shrink-0 text-caption text-muted-foreground">来自业务旅程 / 商机</span>
    </template>
    <div
      v-if="loading && items.length === 0"
      class="rounded-md bg-surface-inset px-space-3 py-space-2 text-caption text-muted-foreground"
    >
      正在加载名下大单协作笔记…
    </div>
    <div
      v-else-if="items.length === 0"
      class="rounded-md bg-surface-inset px-space-3 py-space-2 text-caption text-muted-foreground"
    >
      还没有关联的大单协作笔记
    </div>
    <ul v-else class="m-0 flex list-none flex-col p-0">
      <li
        v-for="item in items"
        :key="item.public_id"
        class="border-b border-hairline last:border-b-0"
      >
        <button
          type="button"
          class="flex w-full items-center gap-space-3 rounded-md px-space-2 py-space-3 text-left transition-colors hover:bg-wash-hover focus-visible:bg-wash-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
          :class="activeJourneyPublicId === item.deal_journey_public_id ? 'bg-brand/10' : ''"
          :data-testid="`customer-deal-note-item-${item.deal_journey_public_id}`"
          @click="emit('open', item)"
        >
          <span
            class="inline-flex size-control shrink-0 items-center justify-center rounded-md"
            :class="
              activeJourneyPublicId === item.deal_journey_public_id
                ? 'bg-brand/15 text-brand'
                : 'bg-surface-inset text-muted-foreground'
            "
            aria-hidden="true"
          >
            <FileText class="h-4 w-4" />
          </span>

          <div class="flex flex-1 min-w-0 flex-col gap-0.5">
            <div class="flex min-w-0 items-center gap-space-2">
              <span class="truncate text-body font-semibold text-foreground">{{ item.title }}</span>
              <span
                class="tone-surface shrink-0 rounded-sm px-space-2 py-0.5 text-caption font-medium"
                :data-tone="stageTone(item.journey_stage_key)"
              >
                {{ item.journey_stage_label }}
              </span>
            </div>
            <p class="m-0 truncate text-caption text-muted-foreground">
              {{ item.deal_journey_name }} ·
              {{ formatNoteStamp(item.updated_by?.name, item.updated_by?.role_label, item.updated_time, 'header') }}
            </p>
          </div>

          <span class="inline-flex shrink-0 items-center gap-0.5 text-caption font-medium text-brand">
            查看
            <ChevronRight class="h-3.5 w-3.5" aria-hidden="true" />
          </span>
        </button>
      </li>
    </ul>
  </DetailGroup>
</template>
