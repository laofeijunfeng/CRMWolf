<template>
  <Tooltip v-if="parts?.tail">
    <TooltipTrigger as-child>
      <span class="flex min-w-0 max-w-full">
        <span class="shrink-0">{{ parts.head }}</span>
        <span class="min-w-0 truncate">{{ LICENSE_ENTITY_SEPARATOR }}{{ parts.tail }}</span>
      </span>
    </TooltipTrigger>
    <TooltipContent class="max-w-sm whitespace-pre-wrap">{{ entityName }}</TooltipContent>
  </Tooltip>
  <span v-else>{{ parts?.head ?? '-' }}</span>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { LICENSE_ENTITY_SEPARATOR, splitApprovalEntityName } from '@/utils/approvalEntityName'

const props = defineProps<{
  businessType: string
  entityName: string | null | undefined
}>()

const parts = computed(() => splitApprovalEntityName(props.businessType, props.entityName))
</script>
