<script setup lang="ts">
import { computed } from 'vue'
import { DetailSheetContent, DetailSheet, DetailSheetTitle } from '@/components/ui/detail-sheet'
import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'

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
        @close="closeSheet"
        @refresh="emit('refresh')"
        @view-customer="emit('view-customer', $event)"
      />
    </DetailSheetContent>
  </DetailSheet>
</template>
