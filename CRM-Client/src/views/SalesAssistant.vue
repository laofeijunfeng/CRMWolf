<script setup lang="ts">
import { computed, onActivated, onDeactivated, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import { useHeaderStore } from '@/stores/header'
import { usePageTitleStore } from '@/stores/pageTitle'
import SalesAssistantChat from '@/components/sales-assistant/SalesAssistantChat.vue'
import { parseContextRecord, type AssistantContextRecord } from '@/components/sales-assistant/assistantContextRecord'
import { assistantApiErrorDetail } from '@/components/sales-assistant/assistantApiError'
import { assistantConversationsApi } from '@/api/assistantConversations'

const pageTitleStore = usePageTitleStore()
const headerStore = useHeaderStore()
const route = useRoute()
const router = useRouter()

const setupHeader = (): void => {
  pageTitleStore.setTitle('销售助手')
  headerStore.clear()
}

const clearHeader = (): void => {
  pageTitleStore.reset()
  headerStore.clear()
}

defineOptions({ name: 'SalesAssistant' })

/** The first string of a query value, or '' when it is missing, null or a list. */
const firstQueryString = (value: unknown): string => (typeof value === 'string' ? value.trim() : '')

/** Which conversation the address bar names; absent means the owner's latest one. */
const CONVERSATION_QUERY_KEY = 'c'
const CONTEXT_QUERY_KEY = 'ctx'
const TASK_QUERY_KEY = 'task'

const routeConversationId = computed<string | null>(() => {
  const raw = firstQueryString(route.query[CONVERSATION_QUERY_KEY])
  return raw === '' ? null : raw
})

/** `ctx=customer:<id>` is the fallback when the detail page's stash is gone (a shared link, a reload); it carries no name. */
const routeContextRecord = computed<AssistantContextRecord | null>(() => {
  const raw = firstQueryString(route.query[CONTEXT_QUERY_KEY])
  const separator = raw.indexOf(':')
  if (separator <= 0) return null
  const kind = raw.slice(0, separator)
  const id = raw.slice(separator + 1)
  return parseContextRecord({ kind, id, name: '' })
})

const routeTaskId = computed<string | null>(() => {
  const raw = firstQueryString(route.query[TASK_QUERY_KEY])
  return raw === '' ? null : raw
})

// Every conversation gets its own component instance, so switching never carries one
// conversation's draft, scroll position or in-flight state into another.
const mountKey = ref(0)
const creating = ref(false)

const replaceQuery = (query: Record<string, string>): void => {
  void router.replace({ path: route.path, query, hash: route.hash })
}

type SwitchTarget =
  | { kind: 'latest' }
  | { kind: 'id'; conversationId: string; taskPublicId?: string }
  | { kind: 'new' }

const switchTo = async (target: SwitchTarget): Promise<void> => {
  if (target.kind === 'new') {
    if (creating.value) return
    creating.value = true
    try {
      const created = await assistantConversationsApi.createConversation(crypto.randomUUID())
      replaceQuery({ [CONVERSATION_QUERY_KEY]: created.public_id })
    } catch (error) {
      // A failed create keeps the current conversation; the next click tries again.
      toast.error(assistantApiErrorDetail(error, '新建会话失败，请重试。'))
    } finally {
      creating.value = false
    }
    return
  }
  if (target.kind === 'id') {
    replaceQuery({
      [CONVERSATION_QUERY_KEY]: target.conversationId,
      ...(target.taskPublicId === undefined ? {} : { [TASK_QUERY_KEY]: target.taskPublicId })
    })
    return
  }
  if (Object.keys(route.query).length === 0) {
    // The address bar already points at the latest conversation, so there is nothing to navigate;
    // the chat remounts directly instead of staying on the conversation that was just deleted.
    mountKey.value += 1
    return
  }
  replaceQuery({})
}

// Dropping the carried record only rewrites the address bar: the conversation must not reload for it.
let contextDropped = false
const dropRouteContext = (): void => {
  const query = Object.fromEntries(Object.entries(route.query).filter(([key]) => key !== CONTEXT_QUERY_KEY))
  contextDropped = true
  void router.replace({ path: route.path, query, hash: route.hash })
}

watch(
  () => [route.path, route.query[CONVERSATION_QUERY_KEY], route.query[CONTEXT_QUERY_KEY], route.query[TASK_QUERY_KEY]],
  () => {
    if (route.name !== 'SalesAssistant') return
    if (contextDropped) {
      contextDropped = false
      return
    }
    mountKey.value += 1
  }
)

onMounted(setupHeader)
onActivated(setupHeader)
onDeactivated(clearHeader)
onUnmounted(clearHeader)
</script>

<template>
  <div class="sales-assistant-page">
    <SalesAssistantChat
      :key="`${routeConversationId ?? 'latest'}:${mountKey}`"
      :conversation-id="routeConversationId"
      :context-record="routeContextRecord"
      :focus-task-id="routeTaskId"
      @switch-conversation="switchTo"
      @context-dropped="dropRouteContext"
    />
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.sales-assistant-page {
  display: flex;
  flex-direction: column;
  height: 100%;
  flex: 1;
  min-height: 0;
  padding: var(--page-padding) var(--page-padding) calc(var(--page-padding) + var(--safe-bottom));
}

@media (max-width: $bp-sm - 1) {
  .sales-assistant-page {
    padding: $space-2 $space-3 0;
  }
}
</style>
