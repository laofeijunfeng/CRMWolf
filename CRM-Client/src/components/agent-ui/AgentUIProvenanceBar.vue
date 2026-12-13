<script setup lang="ts">
import { computed } from 'vue'
import { AlertTriangle, ArrowRight } from 'lucide-vue-next'

import type { ProvenanceMetadata, VerifyRoute } from '@/types/agentUi'

const VERIFY_ROUTE_LABELS: Readonly<Record<string, string>> = {
  Contracts: '去合同列表核对',
  Customers: '去客户列表核对',
  Opportunities: '去商机列表核对',
  PaymentPlans: '去回款计划核对',
  PaymentRecords: '去回款记录核对',
}

const props = defineProps<{
  provenance: ProvenanceMetadata
  disabled?: boolean | undefined
}>()

const emit = defineEmits<{
  'verify-route': [route: VerifyRoute]
}>()

const verifyLabel = computed(() => VERIFY_ROUTE_LABELS[props.provenance.verify_route.name] ?? '去原列表核对')

const timeWindowTitle = computed(() => (
  `${props.provenance.time_window.start} 至 ${props.provenance.time_window.end}`
))

const scopeTitle = computed(() => (
  props.provenance.scope_clipped && props.provenance.scope_clip_reason != null && props.provenance.scope_clip_reason.trim() !== ''
    ? `${props.provenance.scope_label}（${props.provenance.scope_clip_reason}）`
    : props.provenance.scope_label
))

const onVerifyClick = (): void => {
  if (props.disabled === true) return
  emit('verify-route', props.provenance.verify_route)
}
</script>

<template>
  <footer
    class="flex flex-wrap items-center justify-between gap-x-space-3 gap-y-space-2 border-t border-hairline bg-muted/35 px-space-3 py-space-2 text-caption text-muted-foreground"
    data-agent-ui-provenance
  >
    <div class="flex min-w-0 flex-wrap items-center gap-x-space-2 gap-y-space-1">
      <span class="min-w-0 break-words" data-provenance-definition>
        口径：{{ provenance.metric_definition }}
      </span>
      <span aria-hidden="true" class="text-border">·</span>
      <span
        class="shrink-0 tabular-nums"
        :title="timeWindowTitle"
        data-provenance-window
      >
        {{ provenance.time_window.label }}
      </span>
      <span
        class="inline-flex max-w-full items-center gap-1 rounded-pill border px-2 py-0.5 text-caption font-medium"
        :class="provenance.scope_clipped
          ? 'border-warning/25 bg-warning/10 text-warning'
          : 'border-hairline bg-card/80 text-muted-foreground'"
        :title="scopeTitle"
        :data-scope-clipped="provenance.scope_clipped ? 'true' : 'false'"
        data-provenance-scope
      >
        <AlertTriangle
          v-if="provenance.scope_clipped"
          class="size-3 shrink-0"
          aria-hidden="true"
        />
        <span class="truncate">{{ provenance.scope_label }}</span>
      </span>
    </div>
    <button
      type="button"
      class="inline-flex min-h-8 shrink-0 items-center gap-1 rounded-md px-2 text-caption font-medium text-brand transition-colors hover:bg-brand/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 disabled:pointer-events-none disabled:opacity-50"
      :disabled="disabled === true"
      :aria-label="verifyLabel"
      data-provenance-verify
      @click="onVerifyClick"
    >
      <span>{{ verifyLabel }}</span>
      <ArrowRight class="size-3.5 shrink-0" aria-hidden="true" />
    </button>
  </footer>
</template>
