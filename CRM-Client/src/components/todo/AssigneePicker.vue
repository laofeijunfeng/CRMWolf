<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, ChevronDown, Search, ShieldAlert, User as UserIcon } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { InputField } from '@/components/crmwolf'
import {
  followUpTaskApi,
  type FollowUpTaskBusinessType,
  type FollowUpTaskLinkedEntityType,
  type TodoAssigneeCandidate,
  type TodoAssigneeCandidatesResponse,
} from '@/api/followUpTask'
import { getTodoBusinessTypeLabel } from './todoUtils'

interface Props {
  modelValue: string
  entityType: FollowUpTaskLinkedEntityType | string | null
  entityId: string | number | null
  businessType?: FollowUpTaskBusinessType | string | null
  disabled?: boolean
  compact?: boolean
  placeholder?: string
  prefixLabel?: string
}

const props = withDefaults(defineProps<Props>(), {
  businessType: null,
  disabled: false,
  compact: false,
  placeholder: '选择执行人',
  prefixLabel: '',
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
  loaded: [response: TodoAssigneeCandidatesResponse]
  selectCandidate: [candidate: TodoAssigneeCandidate | null]
}>()

const open = ref(false)
const loading = ref(false)
const loadError = ref<string | null>(null)
const keyword = ref('')
const candidates = ref<TodoAssigneeCandidatesResponse | null>(null)

const candidateKey = computed(() => {
  if (props.entityType === null || props.entityType === '' || props.entityId === null || props.entityId === '') return ''
  return `${props.entityType}:${String(props.entityId)}:${props.businessType ?? ''}`
})

let requestSeq = 0

async function loadCandidates(): Promise<void> {
  if (props.entityType === null || props.entityType === '' || props.entityId === null || props.entityId === '') {
    candidates.value = null
    return
  }
  const currentSeq = ++requestSeq
  loading.value = true
  loadError.value = null
  try {
    const response = props.businessType !== null && props.businessType !== ''
      ? await followUpTaskApi.listAssigneeCandidates(props.entityType, props.entityId, props.businessType)
      : await followUpTaskApi.listAssigneeCandidates(props.entityType, props.entityId)
    if (currentSeq !== requestSeq) return
    candidates.value = response
    emit('loaded', response)
  } catch (error: unknown) {
    if (currentSeq !== requestSeq) return
    loadError.value = error instanceof Error ? error.message : '加载候选同事失败'
    candidates.value = null
  } finally {
    if (currentSeq === requestSeq) {
      loading.value = false
    }
  }
}

watch(candidateKey, () => {
  void loadCandidates()
}, { immediate: true })

watch(open, (isOpen) => {
  if (isOpen && !candidates.value && !loading.value && candidateKey.value !== '') {
    void loadCandidates()
  }
  if (!isOpen) {
    keyword.value = ''
  }
})

const allCandidates = computed<TodoAssigneeCandidate[]>(() => {
  if (!candidates.value) return []
  const seen: Record<string, true> = {}
  const merged: TodoAssigneeCandidate[] = []
  const sources = [
    ...(candidates.value.recommended ?? []),
    ...(candidates.value.authorized ?? []),
    ...(candidates.value.masked ?? []),
  ]
  for (const item of sources) {
    if (seen[item.id] === true) continue
    seen[item.id] = true
    merged.push(item)
  }
  return merged
})

const selectedCandidate = computed<TodoAssigneeCandidate | null>(() => {
  if (!props.modelValue) return null
  return allCandidates.value.find((item) => item.id === props.modelValue) ?? null
})

watch(
  selectedCandidate,
  (val) => {
    emit('selectCandidate', val)
  },
  { immediate: true },
)

function matchesKeyword(item: TodoAssigneeCandidate, q: string): boolean {
  if (!q) return true
  const lower = q.toLowerCase()
  if (item.name.toLowerCase().includes(lower)) return true
  if (item.primary_role_name !== null && item.primary_role_name !== undefined && item.primary_role_name.toLowerCase().includes(lower)) {
    return true
  }
  return item.role_names.some((role) => role.toLowerCase().includes(lower))
}

const filteredRecommended = computed<TodoAssigneeCandidate[]>(() => {
  const q = keyword.value.trim()
  return (candidates.value?.recommended ?? []).filter((item) => matchesKeyword(item, q))
})

const recommendedIdMap = computed<Record<string, true>>(() => {
  const map: Record<string, true> = {}
  for (const item of candidates.value?.recommended ?? []) {
    map[item.id] = true
  }
  return map
})

const filteredOtherMembers = computed<TodoAssigneeCandidate[]>(() => {
  const q = keyword.value.trim()
  const seen: Record<string, true> = { ...recommendedIdMap.value }
  const combined: TodoAssigneeCandidate[] = []
  const sources = [
    ...(candidates.value?.authorized ?? []),
    ...(candidates.value?.masked ?? []),
  ]
  for (const item of sources) {
    if (seen[item.id] === true) continue
    seen[item.id] = true
    if (matchesKeyword(item, q)) {
      combined.push(item)
    }
  }
  return combined
})

const recommendedHeading = computed(() =>
  `推荐角色 · ${getTodoBusinessTypeLabel(props.businessType)}（智能置顶）`,
)

const triggerText = computed(() => {
  if (selectedCandidate.value) {
    const base = selectedCandidate.value.name
    return props.prefixLabel ? `${props.prefixLabel}${base}` : base
  }
  if (loading.value) return '加载同事…'
  return props.placeholder
})

function candidateInitial(name: string): string {
  const trimmed = name.trim()
  return trimmed.length > 0 ? trimmed.charAt(0) : '同'
}

function accessBadgeLabel(item: TodoAssigneeCandidate): string {
  if (item.can_view_entity) return '有权查看'
  if (item.can_grant_collaborator) return '可一键授权'
  return '脱敏摘要'
}

function accessBadgeClass(item: TodoAssigneeCandidate): string {
  if (item.can_view_entity) return 'bg-muted text-muted-foreground'
  if (item.can_grant_collaborator) return 'bg-brand/10 text-brand'
  return 'bg-muted text-muted-foreground'
}

function selectCandidate(item: TodoAssigneeCandidate): void {
  emit('update:modelValue', item.id)
  emit('selectCandidate', item)
  open.value = false
}
</script>

<template>
  <Popover v-model:open="open">
    <PopoverTrigger as-child>
      <Button
        type="button"
        variant="outline"
        :size="compact ? 'sm' : 'default'"
        :disabled="disabled || candidateKey === ''"
        class="justify-between gap-space-2 font-normal max-md:min-h-[44px]"
        :class="[
          compact ? 'h-control-sm px-2.5 text-caption' : 'w-full',
          selectedCandidate && !selectedCandidate.can_view_entity && !selectedCandidate.can_grant_collaborator
            ? 'border-warning/40 bg-warning/5'
            : selectedCandidate && !selectedCandidate.can_view_entity && selectedCandidate.can_grant_collaborator
              ? 'border-brand/30 bg-brand/5'
              : selectedCandidate && compact
                ? 'border-brand/30 bg-brand/5 text-brand'
                : '',
        ]"
        data-testid="todo-assignee-picker-trigger"
      >
        <span class="flex min-w-0 items-center gap-1.5 truncate">
          <ShieldAlert
            v-if="selectedCandidate && !selectedCandidate.can_view_entity && !selectedCandidate.can_grant_collaborator"
            class="size-3.5 shrink-0 text-tone-warning"
            aria-hidden="true"
          />
          <UserIcon
            v-else-if="!compact"
            class="size-3.5 shrink-0 text-muted-foreground"
            aria-hidden="true"
          />
          <span class="truncate">{{ triggerText }}</span>
        </span>
        <ChevronDown class="size-3.5 shrink-0 opacity-60" aria-hidden="true" />
      </Button>
    </PopoverTrigger>

    <PopoverContent
      align="start"
      class="z-[1300] w-popover-md p-0"
      data-testid="todo-assignee-picker-content"
    >
      <div class="border-b border-border p-2">
        <InputField
          v-model="keyword"
          placeholder="搜索同事姓名或角色…"
          class="mb-0"
          control-class="max-md:text-body-strong"
        >
          <template #prefix>
            <Search class="size-3.5 text-muted-foreground" aria-hidden="true" />
          </template>
        </InputField>
      </div>

      <div class="max-h-72 overflow-y-auto p-1.5">
        <div v-if="loading" class="px-3 py-6 text-center text-xs text-muted-foreground">
          正在核对单据查看权限…
        </div>
        <div v-else-if="loadError" class="px-3 py-4 text-center text-xs text-tone-danger">
          {{ loadError }}
        </div>
        <div
          v-else-if="filteredRecommended.length === 0 && filteredOtherMembers.length === 0"
          class="px-3 py-6 text-center text-xs text-muted-foreground"
        >
          未找到匹配的团队同事
        </div>

        <template v-else>
          <div
            v-if="filteredRecommended.length > 0"
            class="mb-1.5"
            data-testid="assignee-group-recommended"
          >
            <div class="px-2.5 py-1.5 text-caption font-medium text-muted-foreground">
              {{ recommendedHeading }}
            </div>
            <button
              v-for="item in filteredRecommended"
              :key="item.id"
              type="button"
              class="flex w-full items-center justify-between gap-2 rounded-md px-2.5 py-2 text-left text-sm transition-colors hover:bg-accent max-md:min-h-[44px]"
              :class="item.id === modelValue ? 'bg-brand/10 font-medium text-foreground' : 'text-foreground'"
              :data-testid="`assignee-option-${item.id}`"
              @click="selectCandidate(item)"
            >
              <span class="flex min-w-0 items-center gap-2">
                <span
                  class="inline-flex size-6 shrink-0 items-center justify-center rounded-full bg-muted text-caption font-semibold text-foreground"
                  aria-hidden="true"
                >
                  {{ candidateInitial(item.name) }}
                </span>
                <span class="min-w-0 truncate">
                  <span class="font-medium">{{ item.name }}</span>
                  <span v-if="item.primary_role_name" class="text-xs text-muted-foreground">
                    · {{ item.primary_role_name }}
                  </span>
                  <span v-else-if="item.is_owner" class="text-xs text-muted-foreground">· 负责人</span>
                </span>
              </span>
              <span class="flex shrink-0 items-center gap-1.5">
                <span
                  class="rounded-pill px-2 py-0.5 text-caption font-medium"
                  :class="accessBadgeClass(item)"
                >
                  {{ accessBadgeLabel(item) }}
                </span>
                <Check v-if="item.id === modelValue" class="size-4 text-brand" aria-hidden="true" />
              </span>
            </button>
          </div>

          <div
            v-if="filteredOtherMembers.length > 0"
            :class="filteredRecommended.length > 0 ? 'border-t border-border/60 pt-1.5' : ''"
            data-testid="assignee-group-others"
          >
            <div class="px-2.5 py-1.5 text-caption font-medium text-muted-foreground">
              其他团队成员（均可指派）
            </div>
            <button
              v-for="item in filteredOtherMembers"
              :key="item.id"
              type="button"
              class="flex w-full items-center justify-between gap-2 rounded-md px-2.5 py-2 text-left text-sm transition-colors hover:bg-accent max-md:min-h-[44px]"
              :class="item.id === modelValue ? 'bg-brand/10 font-medium text-foreground' : 'text-foreground'"
              :data-testid="`assignee-option-${item.id}`"
              @click="selectCandidate(item)"
            >
              <span class="flex min-w-0 items-center gap-2">
                <span
                  class="inline-flex size-6 shrink-0 items-center justify-center rounded-full bg-muted text-caption font-semibold text-foreground"
                  aria-hidden="true"
                >
                  {{ candidateInitial(item.name) }}
                </span>
                <span class="min-w-0 truncate">
                  <span class="font-medium">{{ item.name }}</span>
                  <span v-if="item.primary_role_name" class="text-xs text-muted-foreground">
                    · {{ item.primary_role_name }}
                  </span>
                  <span v-else-if="item.is_owner" class="text-xs text-muted-foreground">· 负责人</span>
                </span>
              </span>
              <span class="flex shrink-0 items-center gap-1.5">
                <span
                  class="rounded-pill px-2 py-0.5 text-caption font-medium"
                  :class="accessBadgeClass(item)"
                >
                  {{ accessBadgeLabel(item) }}
                </span>
                <Check v-if="item.id === modelValue" class="size-4 text-brand" aria-hidden="true" />
              </span>
            </button>
          </div>
        </template>
      </div>
    </PopoverContent>
  </Popover>
</template>
