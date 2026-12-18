<script setup lang="ts">
/**
 * DealJourneysPanel.vue - 业务旅程面板组件
 *
 * 纸面抽屉骨架：DetailGroup（标题 · 计数 + 新建入口）+ DetailRowList + EntityRow；
 * 移动端（< 768px）沿用分行皮肤与行内「复制」按钮。
 * 技术栈：shadcn-vue + base.css 设计令牌
 */
import { computed, nextTick, watch } from 'vue'
import { Copy } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import AmountText from '@/components/crmwolf/AmountText.vue'
import { DetailGroup, DetailRowList, EntityRow } from '@/components/ui/detail-sheet'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { DealJourney } from '@/api/dealJourney'
import { dealJourneyPurchaseTypeLabel } from '@/utils/dealJourney'

interface Props {
  customerId: string
  journeys: DealJourney[]
  showAdd?: boolean
  canCopy?: boolean
  highlightedJourneyId?: string | null
  restoreFocusJourneyId?: string | null
}

const props = withDefaults(defineProps<Props>(), {
  showAdd: false,
  canCopy: false,
  highlightedJourneyId: null,
  restoreFocusJourneyId: null
})

const emit = defineEmits<{
  add: []
  view: [journeyPublicId: string]
  copy: [journey: DealJourney]
}>()

const isMobile = useMobileViewport()

const handleAdd = (): void => {
  emit('add')
}

const handleView = (journey: DealJourney): void => {
  emit('view', journey.public_id)
}

const handleCopy = (journey: DealJourney): void => {
  emit('copy', journey)
}

/** 高亮行必须留在 DOM 里才能恢复焦点：有高亮旅程时不折叠 */
const collapse = computed<number | false>(() => (props.highlightedJourneyId !== null && props.highlightedJourneyId !== '' ? false : 4))

watch(
  () => props.restoreFocusJourneyId,
  async (journeyId): Promise<void> => {
    if (journeyId === undefined || journeyId === null || journeyId === '') return
    await nextTick()
    const row = document.querySelector(`[data-list-card-row-id="${journeyId}"]`)
    if (row instanceof HTMLElement) row.focus()
  },
  { immediate: true }
)
</script>

<template>
  <DetailGroup
    class="min-w-0"
    title="业务旅程"
    :count="journeys.length"
    mobile-card
    :action-label="showAdd ? '新建商机' : undefined"
    @action="handleAdd"
  >
    <DetailRowList
      :items="journeys"
      empty-text="暂无业务旅程"
      row-interactive
      plain-rows
      :collapse="collapse"
      :highlighted-item-id="highlightedJourneyId"
      @row-click="handleView"
    >
      <template #itemMain="{ item }">
        <EntityRow v-if="!isMobile" :name="item.name">
          <!-- 名称 + 阶段 · 金额 · 采购类型 -->
          <template #name>
            <div class="flex min-w-0 flex-col">
              <span class="truncate text-body font-medium text-foreground">{{ item.name }}</span>
              <span class="block min-w-0 truncate text-caption text-muted-foreground">
                <span>{{ item.current_board_stage_label }}</span>
                <span> · </span>
                <AmountText :value="item.amount" size="sm" tone="primary" />
                <span v-if="dealJourneyPurchaseTypeLabel(item.purchase_type) !== null">
                  · {{ dealJourneyPurchaseTypeLabel(item.purchase_type) }}
                </span>
              </span>
            </div>
          </template>
          <template v-if="canCopy && item.primary_opportunity !== null" #actions>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              class="h-7 w-7"
              data-testid="copy-customer-journey-opportunity"
              :aria-label="`复制 ${item.name} 的商机`"
              @click="handleCopy(item)"
            >
              <Copy class="w-4 h-4" aria-hidden="true" />
            </Button>
          </template>
        </EntityRow>
        <span v-else class="font-medium text-foreground truncate">
          {{ item.name }}
        </span>
      </template>

      <!-- 移动端沿用分行皮肤与行内复制 -->
      <template v-if="isMobile" #itemMeta="{ item }">
        <span>{{ item.current_board_stage_label }}</span>
        <span> · </span>
        <AmountText :value="item.amount" size="sm" tone="primary" />
        <span v-if="dealJourneyPurchaseTypeLabel(item.purchase_type) !== null">
          · {{ dealJourneyPurchaseTypeLabel(item.purchase_type) }}
        </span>
      </template>

      <template v-if="isMobile" #itemActions="{ item }">
        <Button
          v-if="canCopy && item.primary_opportunity !== null"
          type="button"
          variant="ghost"
          size="sm"
          class="h-7 px-2 text-muted-foreground hover:text-foreground"
          data-testid="copy-customer-journey-opportunity"
          @click.stop="handleCopy(item)"
        >
          <Copy class="w-3.5 h-3.5 mr-1" aria-hidden="true" />
          复制
        </Button>
      </template>
    </DetailRowList>
  </DetailGroup>
</template>
