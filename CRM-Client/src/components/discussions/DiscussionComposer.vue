<script lang="ts">
let grantCheckboxSeq = 0
</script>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { AtSign, ChevronDown, Loader2, Send } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Checkbox } from '@/components/ui/checkbox'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  internalDiscussionApi,
  type AttachableTargetItem,
  type DiscussionEntityType,
  type MentionCandidateItem,
  type MentionCandidatesResponse,
  type RedactedMentionCandidate,
} from '@/api/internalDiscussion'
import {
  avatarInitialForName,
  avatarToneForUser,
  detectMentionTrigger,
  type ActiveMentionTrigger,
  type DiscussionComposerSubmitPayload,
} from './discussionFormat'

interface Props {
  entityType: DiscussionEntityType
  entityId: string
  customerName?: string
  placeholder?: string
  submitLabel?: string
  compact?: boolean
  mode?: 'full' | 'redacted'
  attachableTargets?: AttachableTargetItem[]
  redactedCandidates?: RedactedMentionCandidate[]
  submitting?: boolean
  autofocus?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  customerName: '',
  placeholder: '输入内部讨论，敲 @ 提醒同事...',
  submitLabel: '发送讨论',
  compact: false,
  mode: 'full',
  attachableTargets: () => [],
  redactedCandidates: () => [],
  submitting: false,
  autofocus: false,
})

const emit = defineEmits<{
  submit: [payload: DiscussionComposerSubmitPayload]
  cancel: []
  'dirty-change': [dirty: boolean]
}>()
const textareaRef = ref<HTMLTextAreaElement | null>(null)
const content = ref('')
const selectedTargetKey = ref<string>(`${props.entityType}:${props.entityId}`)

const pickedCandidates = ref<Map<number, MentionCandidateItem>>(new Map())
const grantCollaboratorsChecked = ref(true)
const grantCheckboxId = `discussion-grant-collaborator-checkbox-${++grantCheckboxSeq}`

const mentionOpen = ref(false)
const mentionTrigger = ref<ActiveMentionTrigger | null>(null)
const mentionLoading = ref(false)
const mentionResponse = ref<MentionCandidatesResponse | null>(null)
const activeIndex = ref(0)

let debounceTimer: number | undefined
let abortController: AbortController | null = null

const currentTarget = computed<AttachableTargetItem>(() => {
  const found = props.attachableTargets.find(
    t => `${t.entity_type}:${t.entity_id}` === selectedTargetKey.value,
  )
  if (found) return found
  if (props.attachableTargets.length > 0 && props.attachableTargets[0]) {
    return props.attachableTargets[0]
  }
  return {
    entity_type: props.entityType,
    entity_id: props.entityId,
    label: '',
    short_label: '',
  }
})

watch(
  () => [props.entityType, props.entityId, props.attachableTargets.length],
  () => {
    const exists = props.attachableTargets.some(
      t => `${t.entity_type}:${t.entity_id}` === selectedTargetKey.value,
    )
    if (!exists) {
      selectedTargetKey.value = `${props.entityType}:${props.entityId}`
    }
    mentionResponse.value = null
  },
)

const displayCustomerName = computed(() => {
  const fromResp = mentionResponse.value?.customer_name
  if (fromResp !== undefined && fromResp !== '') return fromResp
  if (props.customerName !== '') return props.customerName
  return '该客户'
})

const canGrantCollaborator = computed(
  () => props.mode === 'full' && (mentionResponse.value?.can_grant_collaborator ?? false),
)

const flatCandidates = computed<MentionCandidateItem[]>(() => {
  if (props.mode === 'redacted') {
    const keyword = (mentionTrigger.value?.query ?? '').trim().toLowerCase()
    return props.redactedCandidates
      .filter(c => {
        if (!keyword) return true
        return `${c.name} ${c.role_subtitle}`.toLowerCase().includes(keyword)
      })
      .map(c => ({
        user_id: c.user_id,
        name: c.name,
        avatar_url: c.avatar_url ?? null,
        role_subtitle: c.role_subtitle,
        access_tag: 'authorized' as const,
        access_label: '同串参与者',
        has_entity_access: true,
        is_customer_owner: false,
        is_customer_member: false,
        can_be_granted_collaborator: false,
      }))
  }
  const resp = mentionResponse.value
  if (!resp) return []
  return [...resp.customer_team, ...resp.authorized_team, ...resp.unauthorized_team]
})

const activeMentionedCandidates = computed<MentionCandidateItem[]>(() => {
  const result: MentionCandidateItem[] = []
  for (const candidate of pickedCandidates.value.values()) {
    if (content.value.includes(`@${candidate.name}`)) {
      result.push(candidate)
    }
  }
  return result
})

const unauthorizedMentioned = computed<MentionCandidateItem[]>(() => {
  if (props.mode === 'redacted') return []
  return activeMentionedCandidates.value.filter(
    c => !c.has_entity_access && c.can_be_granted_collaborator,
  )
})

const unauthorizedNamesText = computed(() =>
  unauthorizedMentioned.value.map(c => c.name).join('、'),
)

const isDirty = computed(() => content.value.trim().length > 0)
const canSubmit = computed(() => isDirty.value && !props.submitting)
watch(isDirty, (dirty) => emit('dirty-change', dirty), { flush: 'sync' })

async function loadMentionCandidates(query: string): Promise<void> {
  if (props.mode === 'redacted') {
    activeIndex.value = 0
    return
  }
  if (abortController) {
    abortController.abort()
  }
  abortController = new AbortController()
  mentionLoading.value = true
  try {
    const resp = await internalDiscussionApi.listMentionCandidates({
      entityType: currentTarget.value.entity_type,
      entityId: currentTarget.value.entity_id,
      q: query,
      signal: abortController.signal,
    })
    mentionResponse.value = resp
    activeIndex.value = 0
    const freshById = new Map<number, MentionCandidateItem>()
    for (const item of [...resp.customer_team, ...resp.authorized_team, ...resp.unauthorized_team]) {
      freshById.set(item.user_id, item)
    }
    const updated = new Map<number, MentionCandidateItem>()
    for (const [uid, existing] of pickedCandidates.value.entries()) {
      updated.set(uid, freshById.get(uid) ?? existing)
    }
    pickedCandidates.value = updated
  } catch (err: unknown) {
    if (err instanceof Error && err.name === 'CanceledError') return
    if (err instanceof DOMException && err.name === 'AbortError') return
  } finally {
    mentionLoading.value = false
  }
}

function scheduleLoadCandidates(query: string): void {
  if (debounceTimer !== undefined) {
    window.clearTimeout(debounceTimer)
  }
  debounceTimer = window.setTimeout(() => {
    void loadMentionCandidates(query)
  }, 100)
}

function handleInput(): void {
  const el = textareaRef.value
  if (!el) return
  const trigger = detectMentionTrigger(content.value, el.selectionStart ?? content.value.length)
  if (trigger) {
    mentionTrigger.value = trigger
    mentionOpen.value = true
    scheduleLoadCandidates(trigger.query)
  } else {
    mentionOpen.value = false
    mentionTrigger.value = null
  }
}

function insertAtSymbol(): void {
  const el = textareaRef.value
  if (!el) return
  const pos = el.selectionStart ?? content.value.length
  const prefix = content.value.slice(0, pos)
  const suffix = content.value.slice(pos)
  const spacer = prefix.length > 0 && !/\s$/.test(prefix) ? ' ' : ''
  content.value = `${prefix}${spacer}@${suffix}`
  const nextPos = pos + spacer.length + 1
  void nextTick(() => {
    el.focus()
    el.setSelectionRange(nextPos, nextPos)
    handleInput()
  })
}

function selectCandidate(candidate: MentionCandidateItem): void {
  const el = textareaRef.value
  const trigger = mentionTrigger.value
  const insertion = `@${candidate.name} `
  if (trigger) {
    const before = content.value.slice(0, trigger.startIndex)
    const after = content.value.slice(trigger.endIndex)
    content.value = `${before}${insertion}${after}`
    const nextPos = trigger.startIndex + insertion.length
    void nextTick(() => {
      el?.focus()
      el?.setSelectionRange(nextPos, nextPos)
    })
  } else {
    content.value = `${content.value}${content.value && !/\s$/.test(content.value) ? ' ' : ''}${insertion}`
    void nextTick(() => {
      el?.focus()
    })
  }

  const nextPicked = new Map(pickedCandidates.value)
  nextPicked.set(candidate.user_id, candidate)
  pickedCandidates.value = nextPicked

  if (!candidate.has_entity_access && candidate.can_be_granted_collaborator) {
    grantCollaboratorsChecked.value = true
  }

  mentionOpen.value = false
  mentionTrigger.value = null
}

function handleKeydown(event: KeyboardEvent): void {
  if (mentionOpen.value && flatCandidates.value.length > 0) {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      activeIndex.value = (activeIndex.value + 1) % flatCandidates.value.length
      return
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault()
      activeIndex.value =
        (activeIndex.value - 1 + flatCandidates.value.length) % flatCandidates.value.length
      return
    }
    if (event.key === 'Enter' || event.key === 'Tab') {
      const selected = flatCandidates.value[activeIndex.value]
      if (selected) {
        event.preventDefault()
        selectCandidate(selected)
        return
      }
    }
    if (event.key === 'Escape') {
      event.preventDefault()
      mentionOpen.value = false
      mentionTrigger.value = null
      return
    }
  }

  if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
    event.preventDefault()
    handleSubmit()
  }
}

function handleSelectAttachableTarget(target: AttachableTargetItem): void {
  selectedTargetKey.value = `${target.entity_type}:${target.entity_id}`
  if (props.mode === 'full') {
    void loadMentionCandidates('')
  }
}

function handleSubmit(): void {
  const trimmed = content.value.trim()
  if (!trimmed || props.submitting) return

  const mentionedIds = activeMentionedCandidates.value.map(c => c.user_id)
  const grantIds =
    canGrantCollaborator.value && grantCollaboratorsChecked.value
      ? unauthorizedMentioned.value.map(c => c.user_id)
      : []

  emit('submit', {
    entityType: currentTarget.value.entity_type,
    entityId: currentTarget.value.entity_id,
    content: trimmed,
    mentionedUserIds: mentionedIds,
    grantCollaboratorUserIds: grantIds,
  })
}

function reset(): void {
  content.value = ''
  pickedCandidates.value = new Map()
  grantCollaboratorsChecked.value = true
  mentionOpen.value = false
  mentionTrigger.value = null
}

function focus(): void {
  textareaRef.value?.focus()
}

defineExpose({ reset, focus })

watch(
  () => props.autofocus,
  shouldFocus => {
    if (shouldFocus) {
      void nextTick(() => textareaRef.value?.focus())
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  if (isDirty.value) emit('dirty-change', false)
  if (debounceTimer !== undefined) {
    window.clearTimeout(debounceTimer)
  }
  abortController?.abort()
})
function flatIndexOf(userId: number): number {
  return flatCandidates.value.findIndex(c => c.user_id === userId)
}
</script>

<template>
  <div class="relative flex flex-col gap-1.5" data-testid="discussion-composer">
    <!-- 3-tier @ mention picker anchored above composer -->
    <div
      v-if="mentionOpen"
      class="absolute inset-x-0 bottom-[calc(100%+6px)] z-[var(--z-overlay)] max-h-72 overflow-y-auto rounded-lg border border-border bg-popover p-1.5 shadow-2"
      role="listbox"
      aria-label="选择要 @ 的同事"
      data-testid="discussion-mention-picker"
    >
      <div
        v-if="mentionLoading && flatCandidates.length === 0"
        class="flex items-center justify-center gap-1.5 px-3 py-4 text-caption text-muted-foreground"
      >
        <Loader2 class="size-icon-xs animate-spin" aria-hidden="true" />
        <span>正在加载候选同事…</span>
      </div>

      <template v-else-if="mode === 'redacted'">
        <div
          v-if="flatCandidates.length === 0"
          class="flex items-center justify-center px-3 py-4 text-caption text-muted-foreground"
        >
          没有匹配的同事
        </div>
        <div v-else>
          <div class="px-2 py-1 text-caption font-medium text-muted-foreground">同串参与同事</div>
          <button
            v-for="candidate in flatCandidates"
            :key="candidate.user_id"
            type="button"
            role="option"
            :aria-selected="flatIndexOf(candidate.user_id) === activeIndex"
            class="flex w-full items-center gap-2 rounded-md border-0 px-2 py-1.5 text-left text-foreground transition-colors hover:bg-wash-hover"
            :class="flatIndexOf(candidate.user_id) === activeIndex ? 'bg-wash-hover' : 'bg-transparent'"
            :data-testid="`mention-candidate-${candidate.user_id}`"
            @mousedown.prevent="selectCandidate(candidate)"
          >
            <span
              class="tone-surface inline-flex size-6 shrink-0 items-center justify-center rounded-pill text-caption font-semibold"
              :data-tone="avatarToneForUser(candidate.user_id)"
            >
              {{ avatarInitialForName(candidate.name) }}
            </span>
            <span class="flex min-w-0 flex-1 items-baseline gap-1.5">
              <span class="whitespace-nowrap text-body font-medium text-foreground">
                {{ candidate.name }}
              </span>
              <span class="truncate text-caption text-muted-foreground">
                {{ candidate.role_subtitle }}
              </span>
            </span>
          </button>
        </div>
      </template>

      <template v-else-if="mentionResponse">
        <div
          v-if="flatCandidates.length === 0"
          class="flex items-center justify-center px-3 py-4 text-caption text-muted-foreground"
        >
          没有找到匹配的同团队同事
        </div>

        <div v-if="mentionResponse.customer_team.length > 0">
          <div class="px-2 py-1 text-caption font-medium text-muted-foreground">
            本客户协作团队（优先推荐）
          </div>
          <button
            v-for="candidate in mentionResponse.customer_team"
            :key="candidate.user_id"
            type="button"
            role="option"
            :aria-selected="flatIndexOf(candidate.user_id) === activeIndex"
            class="flex w-full items-center gap-2 rounded-md border-0 px-2 py-1.5 text-left text-foreground transition-colors hover:bg-wash-hover"
            :class="flatIndexOf(candidate.user_id) === activeIndex ? 'bg-wash-hover' : 'bg-transparent'"
            :data-testid="`mention-candidate-${candidate.user_id}`"
            @mousedown.prevent="selectCandidate(candidate)"
          >
            <span
              class="tone-surface inline-flex size-6 shrink-0 items-center justify-center rounded-pill text-caption font-semibold"
              :data-tone="avatarToneForUser(candidate.user_id)"
            >
              {{ avatarInitialForName(candidate.name) }}
            </span>
            <span class="flex min-w-0 flex-1 items-baseline gap-1.5">
              <span class="whitespace-nowrap text-body font-medium text-foreground">
                {{ candidate.name }}
              </span>
              <span class="truncate text-caption text-muted-foreground">
                {{ candidate.role_subtitle }}
              </span>
            </span>
            <span class="shrink-0 text-caption text-muted-foreground">
              {{ candidate.access_label }}
            </span>
          </button>
        </div>

        <div
          v-if="mentionResponse.authorized_team.length > 0"
          class="mt-1.5 border-t border-hairline pt-1.5 first:mt-0 first:border-t-0 first:pt-0"
        >
          <div class="px-2 py-1 text-caption font-medium text-muted-foreground">
            同团队有权查看本单据
          </div>
          <button
            v-for="candidate in mentionResponse.authorized_team"
            :key="candidate.user_id"
            type="button"
            role="option"
            :aria-selected="flatIndexOf(candidate.user_id) === activeIndex"
            class="flex w-full items-center gap-2 rounded-md border-0 px-2 py-1.5 text-left text-foreground transition-colors hover:bg-wash-hover"
            :class="flatIndexOf(candidate.user_id) === activeIndex ? 'bg-wash-hover' : 'bg-transparent'"
            :data-testid="`mention-candidate-${candidate.user_id}`"
            @mousedown.prevent="selectCandidate(candidate)"
          >
            <span
              class="tone-surface inline-flex size-6 shrink-0 items-center justify-center rounded-pill text-caption font-semibold"
              :data-tone="avatarToneForUser(candidate.user_id)"
            >
              {{ avatarInitialForName(candidate.name) }}
            </span>
            <span class="flex min-w-0 flex-1 items-baseline gap-1.5">
              <span class="whitespace-nowrap text-body font-medium text-foreground">
                {{ candidate.name }}
              </span>
              <span class="truncate text-caption text-muted-foreground">
                {{ candidate.role_subtitle }}
              </span>
            </span>
            <span class="shrink-0 text-caption text-muted-foreground">
              {{ candidate.access_label }}
            </span>
          </button>
        </div>

        <div
          v-if="mentionResponse.unauthorized_team.length > 0"
          class="mt-1.5 border-t border-hairline pt-1.5 first:mt-0 first:border-t-0 first:pt-0"
        >
          <div class="px-2 py-1 text-caption font-medium text-muted-foreground">
            无当前单据查看权（可一键加为客户协作成员或发脱敏提醒）
          </div>
          <button
            v-for="candidate in mentionResponse.unauthorized_team"
            :key="candidate.user_id"
            type="button"
            role="option"
            :aria-selected="flatIndexOf(candidate.user_id) === activeIndex"
            class="flex w-full items-center gap-2 rounded-md border-0 px-2 py-1.5 text-left text-foreground transition-colors hover:bg-wash-hover"
            :class="flatIndexOf(candidate.user_id) === activeIndex ? 'bg-wash-hover' : 'bg-transparent'"
            :data-testid="`mention-candidate-${candidate.user_id}`"
            @mousedown.prevent="selectCandidate(candidate)"
          >
            <span
              class="tone-surface inline-flex size-6 shrink-0 items-center justify-center rounded-pill text-caption font-semibold"
              :data-tone="avatarToneForUser(candidate.user_id)"
            >
              {{ avatarInitialForName(candidate.name) }}
            </span>
            <span class="flex min-w-0 flex-1 items-baseline gap-1.5">
              <span class="whitespace-nowrap text-body font-medium text-foreground">
                {{ candidate.name }}
              </span>
              <span class="truncate text-caption text-muted-foreground">
                {{ candidate.role_subtitle }}
              </span>
            </span>
            <Badge variant="status" data-tone="warning" class="shrink-0 font-medium">
              {{ candidate.access_label }}
            </Badge>
          </button>
        </div>
      </template>
    </div>

    <div
      class="flex flex-col gap-2 rounded-lg border border-border bg-card transition-colors focus-within:border-brand/50 focus-within:ring-2 focus-within:ring-brand/10"
      :class="compact ? 'px-2.5 py-2' : 'px-3 py-2.5'"
    >
      <textarea
        ref="textareaRef"
        v-model="content"
        :rows="compact ? 2 : 3"
        :placeholder="placeholder"
        :disabled="submitting"
        class="w-full resize-none border-0 bg-transparent p-0 text-body-strong text-foreground outline-none focus:outline-none focus-visible:outline-none focus-visible:ring-0 placeholder:text-muted-foreground sm:text-body"
        data-testid="discussion-composer-textarea"
        @input="handleInput"
        @keydown="handleKeydown"
        @click="handleInput"
      />

      <!-- Q5=A: Combined one-click collaborator grant confirmation bar -->
      <div
        v-if="unauthorizedMentioned.length > 0 && canGrantCollaborator"
        class="tone-surface flex items-start gap-2 rounded-md px-2.5 py-2"
        data-tone="brand"
        data-testid="discussion-grant-collaborator-banner"
      >
        <Checkbox
          :id="grantCheckboxId"
          :checked="grantCollaboratorsChecked"
          class="mt-0.5 shrink-0"
          data-testid="discussion-grant-collaborator-checkbox"
          @update:checked="grantCollaboratorsChecked = $event"
        />
        <label
          :for="grantCheckboxId"
          class="cursor-pointer text-caption"
        >
          同步将「{{ unauthorizedNamesText }}」加为{{ displayCustomerName }}客户协作成员（仅查看），对方将可查看客户、商机、旅程及只读合同；取消勾选则仅发脱敏提醒（不露金额与条款）。
        </label>
      </div>

      <div
        v-else-if="unauthorizedMentioned.length > 0 && mode === 'full'"
        class="tone-surface flex items-start gap-2 rounded-md px-2.5 py-2"
        data-tone="warning"
        data-testid="discussion-redacted-only-notice"
      >
        <span class="text-caption">
          「{{ unauthorizedNamesText }}」暂无当前单据查看权，发送后将自动向对方发送脱敏提醒（不露金额与条款）。
        </span>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 border-t border-hairline pt-1.5">
        <div class="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            class="px-control-xs text-muted-foreground"
            aria-label="提及同事"
            data-testid="discussion-mention-trigger-btn"
            @click="insertAtSymbol"
          >
            <AtSign class="size-icon-xs" aria-hidden="true" />
            <span>同事</span>
          </Button>

          <DropdownMenu v-if="props.attachableTargets.length > 1 && mode === 'full'">
            <DropdownMenuTrigger as-child>
              <button
                type="button"
                class="inline-flex max-w-60 items-center gap-1 rounded-sm border-0 bg-surface-inset px-2 py-1 text-caption text-foreground transition-colors hover:bg-wash-hover"
                data-testid="discussion-attach-target-trigger"
              >
                <span class="truncate">关联：{{ currentTarget.short_label }}</span>
                <ChevronDown class="size-icon-xs shrink-0" aria-hidden="true" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" side="top" class="min-w-menu">
              <DropdownMenuItem
                v-for="target in attachableTargets"
                :key="`${target.entity_type}:${target.entity_id}`"
                @select="handleSelectAttachableTarget(target)"
              >
                <span class="truncate">{{ target.label }}</span>
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>

          <span
            v-if="!compact && mode === 'full'"
            class="hidden text-caption text-muted-foreground sm:inline"
          >
            仅通知被 @ 同事
          </span>
        </div>

        <div class="flex shrink-0 items-center gap-1.5">
          <Button
            v-if="compact"
            type="button"
            variant="ghost"
            size="sm"
            :disabled="submitting"
            @click="emit('cancel')"
          >
            取消
          </Button>
          <Button
            type="button"
            size="sm"
            class="rounded-pill"
            :disabled="!canSubmit"
            data-testid="discussion-submit-btn"
            @click="handleSubmit"
          >
            <Loader2 v-if="submitting" class="size-icon-xs animate-spin" aria-hidden="true" />
            <Send v-else class="size-icon-xs" aria-hidden="true" />
            <span>{{ submitLabel }}</span>
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>
