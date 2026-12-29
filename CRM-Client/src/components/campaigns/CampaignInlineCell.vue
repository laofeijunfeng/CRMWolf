<script setup lang="ts">
/**
 * CampaignInlineCell - 专题作战清单专属列行内即改单元格（CRM-320，对齐图 5）
 * 支持 SINGLE_SELECT（彩色选项弹层）、SHORT_TEXT（行内输入回车/失焦保存）、TEAM_MEMBER（团队活跃成员选择）。
 * 复用 CRM-318 全局单格编辑协调器，支持保存中防重、绿色 ✓ 回执、失败自动回滚与归档只读态。
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { Check, ChevronDown, Loader2, X } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import {
  createInlineEditCellId,
  extractInlineEditErrorMessage,
  useInlineEditCoordinator,
} from '@/composables/useInlineEdit'
import type {
  CampaignColumn,
  CampaignColumnValueDisplay,
  CampaignMemberBrief,
} from '@/schemas/campaignList'
import { campaignIndicatorBgClass, normalizeCampaignTone } from './campaignUtils'
interface Props {
  column: CampaignColumn
  value: string | null | undefined
  display?: CampaignColumnValueDisplay | null | undefined
  editable: boolean
  disabledReason?: string | undefined
  teamMembers?: readonly CampaignMemberBrief[] | undefined
  onSave: (nextValue: string | null) => Promise<void>
  testId?: string | undefined
}
const props = withDefaults(defineProps<Props>(), {
  display: null,
  disabledReason: '已归档清单为只读状态',
  teamMembers: () => [],
  testId: undefined,
})

const cellId = createInlineEditCellId('campaign-cell')
const isEditing = ref(false)
const isSaving = ref(false)
const popoverOpen = ref(false)
const showSavedReceipt = ref(false)
const draftText = ref('')
const memberSearch = ref('')
const textInputRef = ref<HTMLInputElement | null>(null)
let receiptTimer: ReturnType<typeof setTimeout> | null = null
let cancellingByEsc = false

function clearReceipt(): void {
  if (receiptTimer !== null) {
    clearTimeout(receiptTimer)
    receiptTimer = null
  }
}

function forceCancel(): void {
  isEditing.value = false
  popoverOpen.value = false
  memberSearch.value = ''
  coordinator.release()
}

const coordinator = useInlineEditCoordinator(cellId, forceCancel)

const currentLabel = computed(() => props.display?.label ?? props.value ?? '')
const currentTone = computed(() => normalizeCampaignTone(props.display?.tone))
const hasValue = computed(() => currentLabel.value.trim().length > 0)

const filteredMembers = computed(() => {
  const kw = memberSearch.value.trim().toLowerCase()
  if (!kw) return props.teamMembers
  return props.teamMembers.filter((m) => m.name.toLowerCase().includes(kw))
})

watch(popoverOpen, (open) => {
  if (!open && isEditing.value && props.column.field_type !== 'SHORT_TEXT' && !isSaving.value) {
    isEditing.value = false
    memberSearch.value = ''
    coordinator.release()
  }
})

function resolveCellSaveErrorMessage(error: unknown, fallback: string): string {
  if (error !== null && typeof error === 'object') {
    const response = (error as { response?: { data?: { detail?: unknown } } }).response
    const detail = response?.data?.detail
    if (typeof detail === 'string' && detail.trim().length > 0) {
      return detail.trim()
    }
  }
  return extractInlineEditErrorMessage(error, fallback)
}

async function commitValue(nextValue: string | null): Promise<void> {
  if (isSaving.value) return
  const currentNorm = (props.value ?? '').trim()
  const nextNorm = (nextValue ?? '').trim()
  if (currentNorm === nextNorm) {
    forceCancel()
    return
  }

  isSaving.value = true
  try {
    await props.onSave(nextNorm === '' ? null : nextNorm)
    forceCancel()
    showSavedReceipt.value = true
    clearReceipt()
    receiptTimer = setTimeout(() => {
      showSavedReceipt.value = false
      receiptTimer = null
    }, 1500)
  } catch (error) {
    toast.error(resolveCellSaveErrorMessage(error, `保存「${props.column.name}」失败，已回滚`))
    forceCancel()
  } finally {
    isSaving.value = false
  }
}
async function startTextEdit(): Promise<void> {
  if (!props.editable || isSaving.value) return
  clearReceipt()
  showSavedReceipt.value = false
  cancellingByEsc = false
  coordinator.claim()
  isEditing.value = true
  draftText.value = props.value ?? ''
  await nextTick()
  textInputRef.value?.focus()
  textInputRef.value?.select()
}

function handleTextKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    event.preventDefault()
    cancellingByEsc = true
    forceCancel()
  } else if (event.key === 'Enter') {
    event.preventDefault()
    void commitValue(draftText.value)
  }
}

function handleTextBlur(): void {
  if (cancellingByEsc) {
    cancellingByEsc = false
    return
  }
  if (isEditing.value && !isSaving.value) {
    void commitValue(draftText.value)
  }
}

function handlePopoverOpenChange(nextOpen: boolean): void {
  if (!props.editable || isSaving.value) {
    popoverOpen.value = false
    return
  }
  if (nextOpen) {
    clearReceipt()
    showSavedReceipt.value = false
    coordinator.claim()
    isEditing.value = true
    memberSearch.value = ''
    popoverOpen.value = true
  } else {
    popoverOpen.value = false
  }
}

onBeforeUnmount(() => {
  clearReceipt()
  coordinator.release()
})
</script>

<template>
  <div class="campaign-inline-cell min-w-0" :data-testid="testId" @click.stop>
    <!-- 1. 单选选项列 -->
    <template v-if="column.field_type === 'SINGLE_SELECT'">
      <Popover v-if="editable" :open="popoverOpen" @update:open="handlePopoverOpenChange">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="group inline-flex max-w-full rounded-pill text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
            :disabled="isSaving"
            :data-testid="testId ? `${testId}-trigger` : undefined"
          >
            <span
              class="inline-flex h-control-sm max-w-full items-center gap-space-1 rounded-pill border px-space-3 text-caption font-medium transition-colors"
              :class="
                popoverOpen
                  ? 'border-brand bg-card ring-2 ring-brand/20'
                  : hasValue
                    ? 'tone-surface border-transparent group-hover:border-brand/30'
                    : 'border-dashed border-border bg-muted/30 text-muted-foreground group-hover:border-brand/40 group-hover:text-foreground'
              "
              :data-tone="hasValue && !popoverOpen ? currentTone : undefined"
            >
              <Loader2 v-if="isSaving" class="size-3 shrink-0 animate-spin text-brand" aria-hidden="true" />
              <span
                v-else-if="hasValue && currentTone !== 'neutral'"
                class="size-1.5 shrink-0 rounded-full"
                :class="campaignIndicatorBgClass(currentTone)"
                aria-hidden="true"
              />
              <span class="truncate">{{ hasValue ? currentLabel : `选择${column.name}` }}</span>
              <Check
                v-if="showSavedReceipt"
                class="size-3 shrink-0 text-tone-success"
                aria-hidden="true"
              />
              <ChevronDown
                v-else
                class="size-3 shrink-0 text-muted-foreground opacity-60 transition-opacity group-hover:opacity-100"
                aria-hidden="true"
              />
            </span>
          </button>
        </PopoverTrigger>
        <PopoverContent align="start" class="w-popover-sm p-space-2">
          <div class="px-space-2 py-space-1 text-caption font-medium text-muted-foreground">
            修改「{{ column.name }}」（仅本清单）
          </div>
          <div class="mt-space-1 max-h-60 space-y-1 overflow-y-auto">
            <button
              v-for="opt in column.options"
              :key="opt.value"
              type="button"
              :disabled="isSaving"
              class="flex h-control-sm w-full items-center justify-between gap-space-2 rounded-lg px-space-2 text-left text-control-sm transition-colors disabled:pointer-events-none disabled:opacity-50"
              :class="
                value === opt.value
                  ? 'bg-brand/10 font-medium text-brand'
                  : 'text-foreground hover:bg-muted/60'
              "
              :data-testid="testId ? `${testId}-opt-${opt.value}` : undefined"
              @click="void commitValue(opt.value)"
            >
              <span class="flex min-w-0 items-center gap-space-2">
                <span
                  class="size-1.5 shrink-0 rounded-full"
                  :class="campaignIndicatorBgClass(opt.tone)"
                  aria-hidden="true"
                />
                <span class="truncate">{{ opt.label }}</span>
              </span>
              <Check v-if="value === opt.value" class="size-3.5 shrink-0 text-brand" aria-hidden="true" />
            </button>
            <button
              v-if="hasValue"
              type="button"
              :disabled="isSaving"
              class="flex h-control-sm w-full items-center gap-space-2 border-t border-hairline px-space-2 text-left text-caption text-muted-foreground transition-colors hover:bg-muted/60 hover:text-foreground disabled:pointer-events-none disabled:opacity-50"
              @click="void commitValue(null)"
            >
              <X class="size-3" aria-hidden="true" />
              清空选项
            </button>
          </div>
        </PopoverContent>
      </Popover>

      <TooltipProvider v-else>
        <Tooltip>
          <TooltipTrigger as-child>
            <span
              class="inline-flex max-w-full items-center gap-space-1 rounded-pill px-space-3 py-space-1 text-caption font-medium"
              :class="hasValue ? 'tone-surface' : 'text-muted-foreground'"
              :data-tone="hasValue ? currentTone : undefined"
            >
              <span
                v-if="hasValue && currentTone !== 'neutral'"
                class="size-1.5 shrink-0 rounded-full"
                :class="campaignIndicatorBgClass(currentTone)"
                aria-hidden="true"
              />
              <span class="truncate">{{ hasValue ? currentLabel : '—' }}</span>
            </span>
          </TooltipTrigger>
          <TooltipContent>{{ disabledReason }}</TooltipContent>
        </Tooltip>
      </TooltipProvider>
    </template>

    <!-- 2. 短文本列 -->
    <template v-else-if="column.field_type === 'SHORT_TEXT'">
      <div v-if="editable && isEditing" class="flex items-center gap-space-1">
        <input
          ref="textInputRef"
          v-model="draftText"
          type="text"
          maxlength="200"
          :placeholder="`填写${column.name}…`"
          class="h-control-sm w-full min-w-0 rounded-lg border border-brand bg-card px-space-2 text-caption text-foreground outline-none ring-2 ring-brand/20"
          :disabled="isSaving"
          :data-testid="testId ? `${testId}-input` : undefined"
          @keydown="handleTextKeydown"
          @blur="handleTextBlur"
        />
      </div>

      <button
        v-else-if="editable"
        type="button"
        class="group flex h-control-sm w-full min-w-0 items-center justify-between gap-space-1 rounded-lg border border-transparent px-space-2 text-left text-caption transition-colors hover:border-brand/30 hover:bg-brand/5"
        :data-testid="testId ? `${testId}-trigger` : undefined"
        @click="void startTextEdit()"
      >
        <span class="min-w-0 flex-1 truncate" :class="hasValue ? 'text-foreground' : 'text-muted-foreground'">
          {{ hasValue ? currentLabel : `填写${column.name}…` }}
        </span>
        <Loader2 v-if="isSaving" class="size-3 shrink-0 animate-spin text-brand" aria-hidden="true" />
        <Check v-else-if="showSavedReceipt" class="size-3 shrink-0 text-tone-success" aria-hidden="true" />
      </button>

      <span v-else class="block truncate px-space-1 text-caption" :class="hasValue ? 'text-foreground' : 'text-muted-foreground'">
        {{ hasValue ? currentLabel : '—' }}
      </span>
    </template>

    <!-- 3. 团队成员列 -->
    <template v-else>
      <Popover v-if="editable" :open="popoverOpen" @update:open="handlePopoverOpenChange">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="group inline-flex h-control-sm max-w-full items-center gap-space-1 rounded-lg border px-space-2 text-caption font-medium transition-colors"
            :class="
              popoverOpen
                ? 'border-brand bg-card ring-2 ring-brand/20'
                : hasValue
                  ? 'border-hairline bg-muted/40 text-foreground hover:border-brand/30'
                  : 'border-dashed border-border bg-muted/30 text-muted-foreground hover:border-brand/40 hover:text-foreground'
            "
            :disabled="isSaving"
            :data-testid="testId ? `${testId}-trigger` : undefined"
          >
            <Loader2 v-if="isSaving" class="size-3 shrink-0 animate-spin text-brand" aria-hidden="true" />
            <span class="truncate">{{ hasValue ? currentLabel : `指派${column.name}` }}</span>
            <Check v-if="showSavedReceipt" class="size-3 shrink-0 text-tone-success" aria-hidden="true" />
            <ChevronDown
              v-else
              class="size-3 shrink-0 text-muted-foreground opacity-60 transition-opacity group-hover:opacity-100"
              aria-hidden="true"
            />
          </button>
        </PopoverTrigger>
        <PopoverContent align="start" class="w-popover-sm p-space-2">
          <div class="px-space-2 py-space-1 text-caption font-medium text-muted-foreground">
            选择「{{ column.name }}」（仅当前团队活跃成员）
          </div>
          <input
            v-model="memberSearch"
            type="text"
            placeholder="搜索成员姓名…"
            class="mt-space-1 h-control-sm w-full rounded-lg border border-border bg-card px-space-2 text-caption text-foreground outline-none focus:border-brand"
          />
          <div class="mt-space-2 max-h-52 space-y-1 overflow-y-auto">
            <button
              v-for="member in filteredMembers"
              :key="member.id"
              type="button"
              :disabled="isSaving"
              class="flex h-control-sm w-full items-center justify-between gap-space-2 rounded-lg px-space-2 text-left text-control-sm transition-colors disabled:pointer-events-none disabled:opacity-50"
              :class="
                value === member.id
                  ? 'bg-brand/10 font-medium text-brand'
                  : 'text-foreground hover:bg-muted/60'
              "
              :data-testid="testId ? `${testId}-member-${member.id}` : undefined"
              @click="void commitValue(member.id)"
            >
              <span class="truncate">{{ member.name }}</span>
              <Check v-if="value === member.id" class="size-3.5 shrink-0 text-brand" aria-hidden="true" />
            </button>
            <div v-if="filteredMembers.length === 0" class="py-space-3 text-center text-caption text-muted-foreground">
              无匹配活跃成员
            </div>
            <button
              v-if="hasValue"
              type="button"
              :disabled="isSaving"
              class="flex h-control-sm w-full items-center gap-space-2 border-t border-hairline px-space-2 text-left text-caption text-muted-foreground transition-colors hover:bg-muted/60 hover:text-foreground disabled:pointer-events-none disabled:opacity-50"
              @click="void commitValue(null)"
            >
              <X class="size-3" aria-hidden="true" />
              清空指派
            </button>
          </div>
        </PopoverContent>
      </Popover>

      <span v-else class="inline-flex max-w-full items-center rounded-lg bg-muted/40 px-space-2 py-space-1 text-caption text-foreground">
        <span class="truncate">{{ hasValue ? currentLabel : '—' }}</span>
      </span>
    </template>
  </div>
</template>
