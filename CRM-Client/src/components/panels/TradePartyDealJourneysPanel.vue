<script setup lang="ts">
/**
 * TradePartyDealJourneysPanel.vue - 「替其他客户签约的业务旅程」只读面板
 *
 * 列出主商机当前把本客户选为交易主体的旅程。旅程仍属于各自客户，这里只读：
 * 没有新建、复制，点一行由客户详情原地打开旅程详情。
 * 纸面抽屉骨架：DetailGroup（标题 · 计数 + 说明）+ DetailRowList + EntityRow；移动端（< 768px）沿用分行皮肤。
 * 技术栈：shadcn-vue + base.css 设计令牌
 */
import { Building2 } from 'lucide-vue-next'
import AmountText from '@/components/crmwolf/AmountText.vue'
import FieldHelpTip from '@/components/crmwolf/FieldHelpTip.vue'
import { DetailGroup, DetailRowList, EntityRow } from '@/components/ui/detail-sheet'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { BusinessJourneyListItem } from '@/api/dealJourney'
import { dealJourneyPurchaseTypeLabel } from '@/utils/dealJourney'

interface Props {
  journeys: BusinessJourneyListItem[]
  loading?: boolean
}

withDefaults(defineProps<Props>(), {
  loading: false
})

const emit = defineEmits<{
  view: [journey: BusinessJourneyListItem]
}>()

const isMobile = useMobileViewport()

const TITLE_HELP = '合同跟这家客户签、款由它付、发票开给它（商机里的「交易主体」）。旅程属于对应客户，这里只读，不能新建、复制或推进。'
</script>

<template>
  <DetailGroup
    class="min-w-0"
    title="替其他客户签约的业务旅程"
    :count="journeys.length"
    mobile-card
  >
    <template #titleHelp>
      <FieldHelpTip label="替其他客户签约的业务旅程说明">
        {{ TITLE_HELP }}
      </FieldHelpTip>
    </template>

    <DetailRowList
      :items="journeys"
      :loading="Boolean(loading)"
      row-interactive
      plain-rows
      @row-click="emit('view', $event)"
    >
      <template #itemMain="{ item }">
        <EntityRow v-if="!isMobile" :name="item.name">
          <!-- 名称 + 所属客户 + 阶段 · 金额 · 采购类型 -->
          <template #name>
            <div class="flex min-w-0 flex-col">
              <span class="truncate text-body font-medium text-foreground">{{ item.name }}</span>
              <div class="flex items-center gap-1.5 text-caption text-muted-foreground truncate">
                <Building2 class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>客户 {{ item.customer_name }}</span>
              </div>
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
        </EntityRow>
        <div v-else class="min-w-0">
          <div class="font-medium text-foreground truncate">
            {{ item.name }}
          </div>
          <div class="flex items-center gap-1.5 text-caption text-muted-foreground truncate">
            <Building2 class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>客户 {{ item.customer_name }}</span>
          </div>
        </div>
      </template>

      <!-- 移动端沿用分行皮肤 -->
      <template v-if="isMobile" #itemMeta="{ item }">
        <span>{{ item.current_board_stage_label }}</span>
        <span> · </span>
        <AmountText :value="item.amount" size="sm" tone="primary" />
        <span v-if="dealJourneyPurchaseTypeLabel(item.purchase_type) !== null">
          · {{ dealJourneyPurchaseTypeLabel(item.purchase_type) }}
        </span>
      </template>
    </DetailRowList>
  </DetailGroup>
</template>
