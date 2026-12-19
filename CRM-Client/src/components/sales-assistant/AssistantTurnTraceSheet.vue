<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'

import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import {
  DetailHero,
  DetailSheet,
  DetailSheetContent,
  DetailSheetDescription,
  DetailSheetHead,
  DetailSheetTitle,
  MobileDetailBar,
} from '@/components/ui/detail-sheet'
import DataViewStatePanel from '@/components/crmwolf/DataViewStatePanel.vue'
import FeedbackAlert from '@/components/crmwolf/FeedbackAlert.vue'
import { formatElapsed } from '@/components/agent-ui/agentUIProcess'
import { assistantApi } from '@/api/assistant'
import type { EntryTrace } from '@/schemas/assistantTrace'
import type { FeedbackError } from '@/types/feedback'
import { assistantApiErrorDetail } from './assistantApiError'
import AssistantTraceStepList from './AssistantTraceStepList.vue'

const TRACE_FAILURE_TITLE = '记录没有取到，请稍后再试。'
const EMPTY_TRACE_TITLE = '这一轮没有可回看的记录。'
const UNREADABLE_RECORDS = (count: number): string => `另有 ${count} 条记录无法读取，没有显示。`
/** One earlier attempt is「上一次尝试」; several are counted back from the latest one. */
const attemptLabel = (index: number, total: number): string => (
  total === 1 ? '上一次尝试' : `更早的尝试（${total - index}）`
)

const props = defineProps<{
  open: boolean
  /** The reply entry whose turn is shown; read again on every open. */
  entryId: string | null
  conversationId: string
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
}>()

const trace = shallowRef<EntryTrace | null>(null)
const loading = ref(false)
const loadFailed = ref(false)
/** The server's own explanation of a failed read, when it gave one. */
const failureDetail = ref('')
let requestSequence = 0

const load = async (): Promise<void> => {
  const entryId = props.entryId
  const conversationId = props.conversationId
  if (entryId === null || conversationId === '') return
  const sequence = ++requestSequence
  loading.value = true
  loadFailed.value = false
  failureDetail.value = ''
  try {
    const result = await assistantApi.getEntryTrace(entryId, conversationId)
    if (sequence !== requestSequence) return
    trace.value = result
  } catch (error) {
    if (sequence !== requestSequence) return
    trace.value = null
    loadFailed.value = true
    failureDetail.value = assistantApiErrorDetail(error, '')
  } finally {
    if (sequence === requestSequence) loading.value = false
  }
}

watch(
  () => [props.open, props.entryId] as const,
  ([open]) => {
    if (!open) return
    trace.value = null
    void load()
  },
  { immediate: true }
)

const failure = computed<FeedbackError>(() => ({
  title: TRACE_FAILURE_TITLE,
  description: failureDetail.value,
  retryable: true,
}))
/** Empty only when nothing at all is on record; unreadable records and earlier attempts are still something to look back at. */
const isEmpty = computed(() => {
  const current = trace.value
  return current !== null && current.steps.length === 0 && current.invalid_steps === 0 && current.previous.length === 0
})
/** `N 步 · X 秒`, or only `N 步` when the turn was not timed; empty when nothing was recorded. The paper head shows it wide, the body repeats it on narrow viewports. */
const stepSummary = computed<string>(() => {
  const current = trace.value
  if (current === null || current.steps.length === 0) return ''
  return current.elapsed_ms === 0
    ? `${current.steps.length} 步`
    : `${current.steps.length} 步 · ${formatElapsed(current.elapsed_ms)}`
})
const headFacts = computed<string[]>(() => (stepSummary.value === '' ? [] : [stepSummary.value]))
</script>

<template>
  <DetailSheet :open="open" @update:open="emit('update:open', $event)">
    <DetailSheetContent data-assistant-trace-sheet>
      <DetailSheetTitle class="sr-only">这一轮的记录</DetailSheetTitle>
      <DetailSheetDescription class="sr-only">
        这一轮每一步查了什么、每次调用的来源、条件、命中、耗时和结果。
      </DetailSheetDescription>
      <MobileDetailBar title="这一轮的记录" @back="emit('update:open', false)" />
      <DetailSheetHead>
        <DetailHero title="这一轮的记录" initial="录" :facts="headFacts" />
      </DetailSheetHead>
      <div class="min-h-0 flex-1 overflow-y-auto" data-assistant-trace-body>
        <div class="flex flex-col gap-space-6 p-space-6">
          <template v-if="loading">
            <p class="m-0 text-caption text-muted-foreground" role="status" aria-live="polite" data-assistant-trace-state="loading">加载中…</p>
            <DataViewStatePanel state="loading" loading-type="list" :loading-rows="4" />
          </template>
          <FeedbackAlert
            v-else-if="loadFailed"
            :error="failure"
            density="compact"
            data-assistant-trace-state="error"
            @retry="load"
          />
          <DataViewStatePanel
            v-else-if="isEmpty"
            state="empty"
            :empty-title="EMPTY_TRACE_TITLE"
            data-assistant-trace-state="empty"
          />
          <template v-else-if="trace !== null">
            <p
              v-if="stepSummary !== ''"
              class="m-0 text-caption text-muted-foreground tabular-nums sm:hidden"
              data-assistant-trace-summary
            >{{ stepSummary }}</p>
            <AssistantTraceStepList :steps="trace.steps" />
            <p
              v-if="trace.invalid_steps > 0"
              class="m-0 text-caption text-muted-foreground"
              role="status"
              data-assistant-trace-unreadable
            >{{ UNREADABLE_RECORDS(trace.invalid_steps) }}</p>
            <Collapsible
              v-for="(attempt, index) in trace.previous"
              :key="index"
              class="border-t border-hairline pt-space-4"
              data-assistant-trace-previous
            >
              <CollapsibleTrigger as-child>
                <Button type="button" variant="ghost" size="sm">{{ attemptLabel(index, trace.previous.length) }}</Button>
              </CollapsibleTrigger>
              <CollapsibleContent :unmount-on-hide="false" class="pt-space-4">
                <AssistantTraceStepList :steps="attempt.steps" />
              </CollapsibleContent>
            </Collapsible>
          </template>
        </div>
      </div>
    </DetailSheetContent>
  </DetailSheet>
</template>
