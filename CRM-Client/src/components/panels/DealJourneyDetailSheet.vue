<script setup lang="ts">
/**
 * DealJourneyDetailSheet.vue - 从业务旅程管理页打开的独立旅程抽屉（单抽屉 75%）
 *
 * 电脑端与客户详情里的并排右栏同一套（v3 图 96–97）：入口行原地展开 / 一份直开；点一条整个抽屉换成该记录，
 * 抬头是路径「客户 › 旅程 › 记录名」（路径最多三级，不再走 5 层面包屑下钻），‹ 回旅程时展开保留、那条高亮。
 * 手机端（< 768px）沿用原来的 5 层下钻栈，不变。
 */
import { computed } from 'vue'
import { DetailSheetContent, DetailSheet, DetailSheetTitle } from '@/components/ui/detail-sheet'
import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { DetailContextNode } from '@/types/detailContext'

interface Props {
  customerId: string | null
  customerName?: string | undefined
  journeyId: string | null
  journeyName?: string | undefined
  visible: boolean
  elevated?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  customerName: '',
  journeyName: '',
})
const emit = defineEmits<{
  'update:visible': [value: boolean]
  refresh: []
  'view-customer': [customerId: string]
}>()

const visibleModel = computed<boolean>({
  get: () => props.visible,
  set: value => emit('update:visible', value),
})

function closeSheet(): void {
  emit('update:visible', false)
}

const isMobile = useMobileViewport()

// 路径第一段「客户」：点它回到客户详情（管理页已监听 view-customer）
const customerPrefix = computed<DetailContextNode[]>(() => {
  if (isMobile.value || props.customerId === null) return []
  const name = props.customerName?.trim()
  return [{ type: 'customer', id: props.customerId, label: name !== undefined && name !== '' ? name : '客户详情', source: 'customer-detail' }]
})
</script>

<template>
  <DetailSheet v-if="visible" v-model:open="visibleModel">
    <DetailSheetContent v-bind="elevated ? { elevated: true } : {}">
      <DetailSheetTitle class="sr-only">{{ journeyName || '业务旅程详情' }}</DetailSheetTitle>
      <DealJourneyDetailHost v-bind="elevated ? { elevated: true } : {}"
        v-if="customerId !== null && journeyId !== null"
        :customer-id="customerId"
        :customer-name="customerName"
        :journey-id="journeyId"
        :journey-name="journeyName ?? ''"
        :context-prefix="customerPrefix"
        :max-depth="isMobile ? 5 : 2"
        :header-min-nodes="isMobile ? 1 : 3"
        @close="closeSheet"
        @refresh="emit('refresh')"
        @view-customer="emit('view-customer', $event)"
      />
    </DetailSheetContent>
  </DetailSheet>
</template>
