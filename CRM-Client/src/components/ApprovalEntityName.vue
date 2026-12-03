<template>
  <span v-if="parts?.tail" class="flex min-w-0 max-w-full" :title="entityName ?? undefined">
    <span class="shrink-0">{{ parts.head }}</span>
    <span class="min-w-0 truncate">{{ LICENSE_ENTITY_SEPARATOR }}{{ parts.tail }}</span>
  </span>
  <span v-else>{{ parts?.head ?? '-' }}</span>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { LICENSE_ENTITY_SEPARATOR, splitApprovalEntityName } from '@/utils/approvalEntityName'

const props = defineProps<{
  businessType: string
  entityName: string | null | undefined
}>()

const parts = computed(() => splitApprovalEntityName(props.businessType, props.entityName))
</script>
