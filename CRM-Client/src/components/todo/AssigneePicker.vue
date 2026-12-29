<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, ChevronDown, Search, ShieldAlert, User as UserIcon } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { InputField } from '@/components/crmwolf'
import {
  followUpTaskApi,
  type FollowUpTaskLinkedEntityType,
  type TodoAssigneeCandidate,
  type TodoAssigneeCandidatesResponse,
} from '@/api/followUpTask'
import { buildAuthorizedCandidatesTitle, buildMaskedCandidatesTitle } from './todoUtils'

interface Props {
  modelValue: string
  entityType: FollowUpTaskLinkedEntityType | string | null
  entityId: string | number | null
  disabled?: boolean
  compact?: boolean
  placeholder?: string
  prefixLabel?: string
}

const props = withDefaults(defineProps<Props>(), {
  disabled: false,
  compact: false,
  placeholder: '选择执行人',
  prefixLabel: '',
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
  loaded: [response: TodoAssigneeCandidatesResponse]
}>()

const open = ref(false)
const loading = ref(false)
const loadError = ref<string | null>(null)
const keyword = ref('')
const candidates = ref<TodoAssigneeCandidatesResponse | null>(null)

const candidateKey = computed(() => {
  if (props.entityType === null || props.entityType === '' || props.entityId === null || props.entityId === '') return ''
  return `${props.entityType}:${String(props.entityId)}`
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
    const response = await followUpTaskApi.listAssigneeCandidates(props.entityType, props.entityId)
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
  return [...candidates.value.authorized, ...candidates.value.masked]
})

const selectedCandidate = computed<TodoAssigneeCandidate | null>(() => {
  if (!props.modelValue) return null
  return allCandidates.value.find((item) => item.id === props.modelValue) ?? null
})

function matchesKeyword(item: TodoAssigneeCandidate, q: string): boolean {
  if (!q) return true
  const lower = q.toLowerCase()
  if (item.name.toLowerCase().includes(lower)) return true
  return item.role_names.some((role) => role.toLowerCase().includes(lower))
}

const filteredAuthorized = computed<TodoAssigneeCandidate[]>(() => {
  const q = keyword.value.trim()
  return (candidates.value?.authorized ?? []).filter((item) => matchesKeyword(item, q))
})

const filteredMasked = computed<TodoAssigneeCandidate[]>(() => {
  const q = keyword.value.trim()
  return (candidates.value?.masked ?? []).filter((item) => matchesKeyword(item, q))
})

const authorizedHeading = computed(() =>
  candidates.value ? buildAuthorizedCandidatesTitle(candidates.value) : '有权查看此单据（可直达原单据）',
)

const maskedHeading = computed(() =>
  candidates.value ? buildMaskedCandidatesTitle(candidates.value) : '无权查看此单据（指派后仅看任务与客户摘要）',
)

const triggerText = computed(() => {
  if (selectedCandidate.value) {
    const base = selectedCandidate.value.name
    return props.prefixLabel ? `${props.prefixLabel}${base}` : base
  }
  if (loading.value) return '加载同事…'
  return props.placeholder
})

function selectCandidate(item: TodoAssigneeCandidate): void {
  emit('update:modelValue', item.id)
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
        class="justify-between gap-space-2 font-normal"
        :class="[
          compact ? 'h-control-sm px-2.5 text-caption' : 'w-full',
          selectedCandidate && !selectedCandidate.can_view_entity
            ? 'border-tone-warning/40 bg-tone-warning/5'
            : selectedCandidate && compact
              ? 'border-brand/30 bg-brand/5 text-brand'
              : '',
        ]"
        data-testid="todo-assignee-picker-trigger"
      >
        <span class="flex min-w-0 items-center gap-1.5 truncate">
          <ShieldAlert
            v-if="selectedCandidate && !selectedCandidate.can_view_entity"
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
      class="w-popover-md p-0"
      data-testid="todo-assignee-picker-content"
    >
      <div class="border-b border-border p-2">
        <InputField
          v-model="keyword"
          placeholder="搜索同事姓名或角色…"
          class="mb-0"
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
          v-else-if="filteredAuthorized.length === 0 && filteredMasked.length === 0"
          class="px-3 py-6 text-center text-xs text-muted-foreground"
        >
          未找到匹配的团队同事
        </div>

        <template v-else>
          <div v-if="filteredAuthorized.length > 0" class="mb-1.5" data-testid="assignee-group-authorized">
            <div class="px-2.5 py-1.5 text-caption font-medium text-muted-foreground">
              {{ authorizedHeading }}
            </div>
            <button
              v-for="item in filteredAuthorized"
              :key="item.id"
              type="button"
              class="flex w-full items-center justify-between gap-2 rounded-md px-2.5 py-2 text-left text-sm transition-colors hover:bg-accent"
              :class="item.id === modelValue ? 'bg-brand/10 font-medium text-brand' : 'text-foreground'"
              :data-testid="`assignee-option-${item.id}`"
              @click="selectCandidate(item)"
            >
              <span class="min-w-0 truncate">
                {{ item.name }}
                <span v-if="item.is_owner" class="text-xs text-muted-foreground">· 负责人</span>
                <span v-else-if="item.primary_role_name" class="text-xs text-muted-foreground">· {{ item.primary_role_name }}</span>
              </span>
              <span class="flex shrink-0 items-center gap-2">
                <span v-if="item.is_owner && item.primary_role_name" class="text-xs text-muted-foreground">
                  {{ item.primary_role_name }}
                </span>
                <Check v-if="item.id === modelValue" class="size-4 text-brand" aria-hidden="true" />
              </span>
            </button>
          </div>

          <div
            v-if="filteredMasked.length > 0"
            class="border-t border-border/60 pt-1.5"
            data-testid="assignee-group-masked"
          >
            <div class="px-2.5 py-1.5 text-caption font-medium text-muted-foreground">
              {{ maskedHeading }}
            </div>
            <button
              v-for="item in filteredMasked"
              :key="item.id"
              type="button"
              class="flex w-full items-center justify-between gap-2 rounded-md px-2.5 py-2 text-left text-sm transition-colors hover:bg-accent"
              :class="item.id === modelValue ? 'bg-tone-warning/10 font-medium text-foreground' : 'text-foreground'"
              :data-testid="`assignee-option-${item.id}`"
              @click="selectCandidate(item)"
            >
              <span class="min-w-0 truncate">
                {{ item.name }}
                <span v-if="item.primary_role_name" class="text-xs text-muted-foreground">· {{ item.primary_role_name }}</span>
              </span>
              <span class="flex shrink-0 items-center gap-1.5">
                <span class="rounded-md bg-muted px-1.5 py-0.5 text-caption text-muted-foreground">
                  {{ item.access_tag || '脱敏摘要 · 不露金额' }}
                </span>
                <Check v-if="item.id === modelValue" class="size-4 text-tone-warning" aria-hidden="true" />
              </span>
            </button>
          </div>
        </template>
      </div>
    </PopoverContent>
  </Popover>
</template>
