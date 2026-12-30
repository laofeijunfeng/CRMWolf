<script setup lang="ts">
/**
 * InlineEditCell - 桌面端列表安全白名单行内即改单元格（CRM-318）
 * 支持 currency / number / text / date / select / industry 六类输入控件，
 * 具备全局单活跃格协调、Enter/Blur 提交、Esc 取消、保存中防重、绿色 ✓ 短暂回执、
 * 失败/版本冲突自动回滚以及受保护锁定态 ui/tooltip 说明。
 */
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { Check, ChevronDown, Loader2, Lock, Pencil, Search, X } from 'lucide-vue-next'
import { getLocalTimeZone, parseDate, today, type DateValue } from '@internationalized/date'
import { toast } from 'vue-sonner'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import Calendar from '@/components/ui/calendar/Calendar.vue'
import type { CustomerIndustryHierarchy } from '@/schemas/customer'
import PersonAvatar from './PersonAvatar.vue'
import {
  createInlineEditCellId,
  extractInlineEditErrorMessage,
  useInlineEditCoordinator,
  type InlineEditOption,
  type InlineEditType,
} from '@/composables/useInlineEdit'
export type { InlineEditOption, InlineEditType }

interface Props {
  type: InlineEditType
  modelValue: string | number | null | undefined
  /** 仅当 editable=true 时允许点击进入行内即改 */
  editable: boolean
  /** 不可编辑时的明确原因（通过 ui/tooltip 展示） */
  disabledReason?: string | undefined
  /** 强受保护态（如审批中/终态锁定），显示小锁图标与边框 */
  locked?: boolean
  /** 单元格字段名，用于无障碍标签 */
  fieldLabel: string
  /** 校验失败或提交的保存回调；抛错时自动回滚 */
  onSave: (nextValue: string | number) => Promise<void>
  /** select 模式选项列表 */
  options?: readonly InlineEditOption[]
  /** select / industry 懒加载触发器（打开弹层前调用） */
  onPrepare?: (() => Promise<void> | void) | undefined
  /** industry 两级行业层级数据 */
  industryHierarchy?: CustomerIndustryHierarchy | null
  /** 行业停用保底展示名称 */
  retainedIndustryLabel?: string
  /** 货币/文本占位符 */
  placeholder?: string
  /** 文本是否必填（如所在城市） */
  required?: boolean
  /** 必填为空时的校验提示 */
  emptyErrorMessage?: string
  /** 数值非法时的校验提示 */
  invalidNumberMessage?: string
  /** 右对齐（金额/数字列） */
  align?: 'left' | 'center' | 'right'
  /** 测试定位标识 */
  testId?: string | undefined
  /** 文本最大长度 */
  maxlength?: number | undefined
  /** select 弹层是否允许清空当前值（提交空字符串） */
  clearable?: boolean
  /** select 弹层清空按钮文案 */
  clearLabel?: string
  /** select 弹层是否显示搜索框 */
  searchable?: boolean
  /** select 弹层搜索框占位文案 */
  searchPlaceholder?: string
  /** select 弹层搜索无结果文案 */
  emptySearchText?: string
  /** select 选项 data-testid 前缀（默认 option） */
  optionTestIdPrefix?: string
  /** 可选自定义保存错误信息解析器 */
  resolveErrorMessage?: ((error: unknown) => string) | undefined
}
const props = withDefaults(defineProps<Props>(), {
  disabledReason: '',
  locked: false,
  options: () => [],
  onPrepare: undefined,
  industryHierarchy: null,
  retainedIndustryLabel: '',
  placeholder: '',
  required: true,
  emptyErrorMessage: '该字段不能为空',
  invalidNumberMessage: '请输入大于 0 的有效数值',
  align: 'left',
  testId: undefined,
  maxlength: undefined,
  clearable: false,
  clearLabel: '清空',
  searchable: false,
  searchPlaceholder: '搜索…',
  emptySearchText: '无匹配项',
  optionTestIdPrefix: 'option',
  resolveErrorMessage: undefined,
})
const cellId = createInlineEditCellId('crm-inline')
const isEditing = ref(false)
const isSaving = ref(false)
const showSavedReceipt = ref(false)
const draftText = ref('')
const validationError = ref('')
const popoverOpen = ref(false)
const industrySearch = ref('')
const preparing = ref(false)
const selectSearch = ref('')
const inputRef = ref<HTMLInputElement | null>(null)
const calendarPlaceholder = shallowRef<DateValue | undefined>(today(getLocalTimeZone()))

let receiptTimer: ReturnType<typeof setTimeout> | null = null
let cancellingByEsc = false

function clearReceiptTimer(): void {
  if (receiptTimer !== null) {
    clearTimeout(receiptTimer)
    receiptTimer = null
  }
}

function forceCancel(): void {
  isEditing.value = false
  popoverOpen.value = false
  validationError.value = ''
  industrySearch.value = ''
  coordinator.release()
  selectSearch.value = ''
}

const coordinator = useInlineEditCoordinator(cellId, forceCancel)

const isTextLike = computed(() => props.type === 'currency' || props.type === 'number' || props.type === 'text')
const normalizedOptions = computed<readonly InlineEditOption[]>(() => props.options ?? [])

const filteredSelectOptions = computed<readonly InlineEditOption[]>(() => {
  if (!props.searchable) return normalizedOptions.value
  const kw = selectSearch.value.trim().toLowerCase()
  if (kw === '') return normalizedOptions.value
  return normalizedOptions.value.filter((opt) => opt.label.toLowerCase().includes(kw))
})
const hasNonEmptyModelValue = computed(() => String(props.modelValue ?? '').trim() !== '')
const selectedDateValue = computed<DateValue | undefined>(() => {
  if (props.type !== 'date') return undefined
  const raw = typeof props.modelValue === 'string' ? props.modelValue.slice(0, 10) : ''
  if (!/^\d{4}-\d{2}-\d{2}$/.test(raw)) return undefined
  try {
    return parseDate(raw)
  } catch {
    return undefined
  }
})

const filteredIndustryGroups = computed(() => {
  const hierarchy = props.industryHierarchy
  if (!hierarchy) return []
  const keyword = industrySearch.value.trim().toLowerCase()
  const groups: {
    code: string
    name: string
    children: { code: string; name: string }[]
  }[] = []
  for (const [primaryCode, group] of Object.entries(hierarchy)) {
    const children = group.children.filter((child) => {
      if (!keyword) return true
      return (
        child.name.toLowerCase().includes(keyword)
        || group.name.toLowerCase().includes(keyword)
        || child.code.toLowerCase().includes(keyword)
      )
    })
    if (children.length > 0) {
      groups.push({ code: primaryCode, name: group.name, children })
    }
  }
  return groups
})

const hasRetainedDisabledIndustry = computed(() => {
  if (props.type !== 'industry' || !props.industryHierarchy) return false
  const current = typeof props.modelValue === 'string' ? props.modelValue.trim() : ''
  if (!current) return false
  for (const group of Object.values(props.industryHierarchy)) {
    if (group.children.some((item) => item.code === current)) {
      return false
    }
  }
  return true
})

watch(popoverOpen, (open) => {
  if (!open && isEditing.value && !isTextLike.value && !isSaving.value) {
    isEditing.value = false
    industrySearch.value = ''
    selectSearch.value = ''
    coordinator.release()
  }
})

async function enterEditMode(): Promise<void> {
  if (!props.editable || isSaving.value) return
  if (isEditing.value) return

  clearReceiptTimer()
  showSavedReceipt.value = false
  validationError.value = ''
  cancellingByEsc = false
  coordinator.claim()
  isEditing.value = true

  if (props.onPrepare) {
    preparing.value = true
    try {
      await props.onPrepare()
    } catch (error) {
      toast.error(extractInlineEditErrorMessage(error, '加载选项失败，请重试'))
      forceCancel()
      return
    } finally {
      preparing.value = false
    }
    if (!isEditing.value || !coordinator.isActive()) return
  }

  if (isTextLike.value) {
    draftText.value = props.modelValue === null || props.modelValue === undefined ? '' : String(props.modelValue)
    await nextTick()
    if (!isEditing.value || !coordinator.isActive()) return
    inputRef.value?.focus()
    inputRef.value?.select()
    return
  }

  if (props.type === 'date') {
    calendarPlaceholder.value = selectedDateValue.value ?? today(getLocalTimeZone())
  }
  industrySearch.value = ''
  selectSearch.value = ''
  popoverOpen.value = true
}
function cancelEdit(): void {
  cancellingByEsc = true
  forceCancel()
}

function parseDraftValue(): { ok: true; value: string | number; unchanged: boolean } | { ok: false; error: string } {
  const raw = draftText.value.trim()
  if (props.type === 'currency') {
    const cleaned = raw.replace(/[,¥￥\s]/g, '')
    if (cleaned === '') {
      return { ok: false, error: props.invalidNumberMessage }
    }
    const parsed = Number(cleaned)
    if (!Number.isFinite(parsed) || parsed <= 0) {
      return { ok: false, error: props.invalidNumberMessage }
    }
    const rounded = Math.round(parsed * 100) / 100
    const prev = props.modelValue === null || props.modelValue === undefined ? NaN : Number(props.modelValue)
    return { ok: true, value: rounded, unchanged: Number.isFinite(prev) && Math.abs(prev - rounded) < 1e-6 }
  }

  if (props.type === 'number') {
    const cleaned = raw.replace(/[,\s]/g, '')
    if (!/^\d+$/.test(cleaned)) {
      return { ok: false, error: props.invalidNumberMessage }
    }
    const parsed = Number.parseInt(cleaned, 10)
    if (!Number.isSafeInteger(parsed) || parsed <= 0) {
      return { ok: false, error: props.invalidNumberMessage }
    }
    const prev = props.modelValue === null || props.modelValue === undefined ? NaN : Number(props.modelValue)
    return { ok: true, value: parsed, unchanged: prev === parsed }
  }

  if (props.required && raw === '') {
    return { ok: false, error: props.emptyErrorMessage }
  }
  const prev = typeof props.modelValue === 'string' ? props.modelValue.trim() : ''
  return { ok: true, value: raw, unchanged: raw === prev }
}

async function commitValue(nextValue: string | number): Promise<void> {
  if (isSaving.value) return
  isSaving.value = true
  popoverOpen.value = false
  validationError.value = ''
  try {
    await props.onSave(nextValue)
    isEditing.value = false
    coordinator.release()
    showSavedReceipt.value = true
    clearReceiptTimer()
    receiptTimer = setTimeout(() => {
      showSavedReceipt.value = false
      receiptTimer = null
    }, 2200)
  } catch (error) {
    toast.error(props.resolveErrorMessage ? props.resolveErrorMessage(error) : extractInlineEditErrorMessage(error))
    isEditing.value = false
    coordinator.release()
  } finally {
    isSaving.value = false
  }
}

async function handleTextSubmit(source: 'enter' | 'blur'): Promise<void> {
  if (cancellingByEsc) {
    cancellingByEsc = false
    return
  }
  if (!isEditing.value || isSaving.value) return

  const parsed = parseDraftValue()
  if (!parsed.ok) {
    validationError.value = parsed.error
    toast.error(parsed.error)
    if (source === 'blur') {
      // 失焦时自动还原，不让表格停在非法输入态
      forceCancel()
    }
    return
  }

  if (parsed.unchanged) {
    forceCancel()
    return
  }
  await commitValue(parsed.value)
}

function handleInputKeydown(event: KeyboardEvent): void {
  if (event.isComposing || event.keyCode === 229) return
  if (event.key === 'Enter') {
    event.preventDefault()
    event.stopPropagation()
    void handleTextSubmit('enter')
    return
  }
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopPropagation()
    cancelEdit()
  }
}

async function handleSelectOption(option: InlineEditOption): Promise<void> {
  if (option.disabled === true || isSaving.value) return
  if (String(option.value) === String(props.modelValue ?? '')) {
    forceCancel()
    return
  }
  await commitValue(option.value)
}

async function handleClearSelect(): Promise<void> {
  if (!props.clearable || isSaving.value) return
  if (!hasNonEmptyModelValue.value) {
    forceCancel()
    return
  }
  await commitValue('')
}

async function handleSelectDate(value: DateValue | undefined): Promise<void> {
  if (!value || isSaving.value) return
  const formatted = `${value.year}-${String(value.month).padStart(2, '0')}-${String(value.day).padStart(2, '0')}`
  const prev = typeof props.modelValue === 'string' ? props.modelValue.slice(0, 10) : ''
  if (formatted === prev) {
    forceCancel()
    return
  }
  await commitValue(formatted)
}

async function handleSelectIndustry(code: string): Promise<void> {
  if (isSaving.value) return
  const prev = typeof props.modelValue === 'string' ? props.modelValue.trim() : ''
  if (code === prev) {
    forceCancel()
    return
  }
  await commitValue(code)
}

function handlePopoverEscape(): void {
  cancelEdit()
}

onBeforeUnmount(() => {
  clearReceiptTimer()
  coordinator.release()
})
</script>

<template>
  <div
    class="inline-edit-cell relative flex min-w-0 items-center"
    :class="[
      align === 'right'
        ? (editable && !(isEditing && isTextLike) ? '-mr-1.5 justify-end' : 'justify-end')
        : align === 'center'
          ? 'justify-center'
          : (editable && !(isEditing && isTextLike) ? '-ml-1.5' : ''),
      {
        'is-editable': editable && !isEditing,
        'is-editing': isEditing,
        'is-saving': isSaving,
        'is-saved': showSavedReceipt,
        'is-locked': !editable && locked,
      },
    ]"
    data-inline-edit-cell="true"
    :data-testid="testId"
    @click.stop
  >
    <!-- 1. 只读受保护态（带 ui/tooltip 说明原因） -->
    <template v-if="!editable">
      <TooltipProvider v-if="disabledReason" :delay-duration="150">
        <Tooltip>
          <TooltipTrigger as-child>
            <span
              class="inline-flex min-w-0 max-w-full items-center gap-space-1 rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring/45"
              :class="{
                'inline-edit-readonly--locked cursor-not-allowed border border-hairline bg-muted/70 px-space-2 py-0.5 text-muted-foreground': locked,
              }"
              tabindex="0"
              :aria-label="`${fieldLabel}只读：${disabledReason}`"
              :data-testid="testId ? `${testId}-readonly` : undefined"
            >
              <Lock v-if="locked" class="h-3 w-3 shrink-0 text-muted-foreground" aria-hidden="true" />
              <span :class="type === 'text' || type === 'industry' ? 'block min-w-0 max-w-full truncate' : 'inline-flex min-w-0 max-w-full items-center overflow-hidden'"><slot /></span>
            </span>
          </TooltipTrigger>
          <TooltipContent side="top" class="inline-flex items-center gap-1.5">
            <Lock v-if="locked" class="h-3 w-3 shrink-0" aria-hidden="true" />
            <span>{{ disabledReason }}</span>
          </TooltipContent>
        </Tooltip>
      </TooltipProvider>
      <span v-else class="inline-flex min-w-0 max-w-full items-center gap-space-1 rounded-sm">
        <span :class="type === 'text' || type === 'industry' ? 'block min-w-0 max-w-full truncate' : 'inline-flex min-w-0 max-w-full items-center overflow-hidden'"><slot /></span>
      </span>
    </template>
    <!-- 2. 可编辑且当前在文本/数字/货币输入态 -->
    <template v-else-if="isEditing && isTextLike">
      <div class="relative inline-flex w-full min-w-[108px] items-center">
        <div
          class="inline-flex h-control w-full items-center gap-space-1 rounded-md border bg-card px-space-2 ring-2"
          :class="
            validationError !== ''
              ? 'border-danger ring-danger/15'
              : 'border-brand ring-brand/15'
          "
        >
          <span v-if="type === 'currency'" class="shrink-0 text-control-sm font-semibold text-muted-foreground" aria-hidden="true">¥</span>
          <input
            ref="inputRef"
            v-model="draftText"
            type="text"
            :inputmode="type === 'currency' ? 'decimal' : type === 'number' ? 'numeric' : 'text'"
            class="w-full min-w-0 border-0 bg-transparent p-0 text-body font-semibold text-foreground shadow-none outline-none ring-0 focus:border-0 focus:outline-none focus:ring-0 focus-visible:outline-none focus-visible:ring-0"
            :class="{ 'text-right tabular-nums': type === 'currency' || type === 'number' }"
            :placeholder="placeholder"
            :maxlength="maxlength"
            :aria-label="`编辑${fieldLabel}`"
            :aria-invalid="validationError !== ''"
            :disabled="isSaving"
            :data-testid="testId ? `${testId}-input` : undefined"
            @keydown="handleInputKeydown"
            @blur="handleTextSubmit('blur')"
          >
          <Loader2 v-if="isSaving" class="h-3.5 w-3.5 shrink-0 animate-spin text-brand" aria-hidden="true" />
        </div>
      </div>
    </template>

    <!-- 3. 可编辑且为弹层选择类（date / select / industry） -->
    <template v-else-if="!isTextLike">
      <Popover v-model:open="popoverOpen">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="group -my-0.5 inline-flex min-h-[var(--control-h-sm)] min-w-0 max-w-full cursor-pointer items-center rounded-sm border border-transparent bg-transparent px-1.5 py-0.5 text-left text-inherit transition-colors hover:enabled:border-brand/30 hover:enabled:bg-brand/5 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring/45"
            :class="[
              align === 'right' ? 'justify-end' : '',
              {
                '!border-brand !bg-brand/10 !text-brand': isEditing && popoverOpen,
                '!border-success/30 !bg-success/10 !text-tone-success': showSavedReceipt,
              },
            ]"
            :disabled="isSaving"
            :aria-label="`编辑${fieldLabel}`"
            :data-testid="testId ? `${testId}-trigger` : undefined"
            @click.stop="enterEditMode"
          >
            <Pencil
              v-if="align === 'right' && !isEditing && !showSavedReceipt && !isSaving"
              class="h-3 w-0 shrink-0 overflow-hidden text-brand opacity-0 transition-[width,opacity,margin] group-hover:mr-1 group-hover:w-3 group-hover:opacity-75 group-focus-visible:mr-1 group-focus-visible:w-3 group-focus-visible:opacity-75"
              aria-hidden="true"
            />
            <Loader2 v-if="isSaving" class="mr-1 h-3.5 w-3.5 shrink-0 animate-spin text-brand" aria-hidden="true" />
            <Check v-else-if="showSavedReceipt" class="mr-1 h-3.5 w-3.5 shrink-0 text-tone-success" aria-hidden="true" />
            <span :class="type === 'industry' ? 'block min-w-0 max-w-full truncate' : 'inline-flex min-w-0 max-w-full items-center overflow-hidden'"><slot /></span>
            <ChevronDown
              v-if="isEditing && popoverOpen"
              class="ml-1 h-3.5 w-3.5 shrink-0 text-brand"
              aria-hidden="true"
            />
            <Pencil
              v-else-if="align !== 'right' && !showSavedReceipt && !isSaving"
              class="h-3 w-0 shrink-0 overflow-hidden text-brand opacity-0 transition-[width,opacity,margin] group-hover:ml-1 group-hover:w-3 group-hover:opacity-75 group-focus-visible:ml-1 group-focus-visible:w-3 group-focus-visible:opacity-75"
              aria-hidden="true"
            />
          </button>
        </PopoverTrigger>

        <PopoverContent
          v-if="popoverOpen"
          side="bottom"
          :align="align === 'right' ? 'end' : 'start'"
          :side-offset="6"
          class="rounded-lg border border-hairline bg-popover shadow-3"
          :class="
            type === 'date'
              ? 'w-auto p-0'
              : type === 'industry'
                ? 'w-popover-sm p-space-2'
                : 'min-w-menu w-[210px] p-space-1'
          "
          @escape-key-down="handlePopoverEscape"
          @click.stop
        >
          <!-- Date Picker -->
          <div v-if="type === 'date'">
            <Calendar
              :model-value="selectedDateValue"
              :placeholder="calendarPlaceholder"
              locale="zh-CN"
              @update:placeholder="calendarPlaceholder = $event"
              @update:model-value="handleSelectDate"
            />
          </div>

          <!-- Select Menu -->
          <div v-else-if="type === 'select'" class="flex flex-col gap-space-1">
            <div
              v-if="searchable"
              class="flex h-control items-center gap-space-2 rounded-md border border-input bg-card px-space-2"
            >
              <Search class="size-icon-xs shrink-0 text-muted-foreground" aria-hidden="true" />
              <input
                v-model="selectSearch"
                type="text"
                class="w-full min-w-0 border-0 bg-transparent p-0 text-control-sm text-foreground outline-none ring-0 focus:outline-none focus:ring-0"
                :placeholder="searchPlaceholder"
                :aria-label="searchPlaceholder"
                :data-testid="testId ? `${testId}-search` : undefined"
                @keydown.esc.stop="cancelEdit"
              >
            </div>
            <div class="flex max-h-[260px] flex-col gap-0.5 overflow-y-auto" role="listbox" :aria-label="fieldLabel">
              <div v-if="preparing" class="flex items-center justify-center gap-space-2 px-space-2 py-space-3 text-caption text-muted-foreground">
                <Loader2 class="h-3.5 w-3.5 shrink-0 animate-spin text-brand" aria-hidden="true" />
                <span>加载选项中…</span>
              </div>
              <div v-else-if="filteredSelectOptions.length === 0" class="flex items-center justify-center gap-space-2 px-space-2 py-space-3 text-caption text-muted-foreground">
                {{ searchable && selectSearch.trim() !== '' ? emptySearchText : '暂无可选项' }}
              </div>
              <button
                v-for="opt in filteredSelectOptions"
                v-else
                :key="String(opt.value)"
                type="button"
                role="option"
                :aria-selected="String(opt.value) === String(modelValue ?? '')"
                :disabled="opt.disabled || isSaving"
                class="flex min-h-control w-full cursor-pointer items-center justify-between gap-space-2 rounded-sm border-0 bg-transparent px-space-2 py-space-1 text-left text-control-sm text-foreground transition-colors hover:enabled:bg-wash-hover"
                :class="{
                  '!bg-brand/10 font-semibold !text-brand': String(opt.value) === String(modelValue ?? ''),
                  'cursor-not-allowed !text-muted-foreground': opt.inactive,
                }"
                :data-testid="testId ? `${testId}-${optionTestIdPrefix}-${opt.value}` : undefined"
                @click.stop="handleSelectOption(opt)"
              >
                <span class="inline-flex min-w-0 items-center gap-space-2 truncate">
                  <PersonAvatar
                    v-if="opt.avatarSeed !== undefined || opt.avatarUrl !== undefined"
                    :name="opt.label"
                    :avatar-url="opt.avatarUrl"
                    :seed="opt.avatarSeed ?? opt.label"
                    size="xs"
                    tone="auto"
                  />
                  <template v-else>
                    <span
                      v-if="opt.indicatorClass"
                      class="size-1.5 shrink-0 rounded-full"
                      :class="opt.indicatorClass"
                      aria-hidden="true"
                    />
                    <span class="truncate">{{ opt.label }}</span>
                  </template>
                  <span v-if="opt.inactive" class="rounded-pill bg-muted px-1.5 py-0.5 text-caption font-medium text-muted-foreground">已停用</span>
                </span>
                <Check
                  v-if="String(opt.value) === String(modelValue ?? '')"
                  class="size-icon-xs shrink-0 text-brand"
                  aria-hidden="true"
                />
              </button>
            </div>
            <button
              v-if="clearable && hasNonEmptyModelValue"
              type="button"
              :disabled="isSaving"
              class="flex h-control-sm w-full cursor-pointer items-center gap-space-2 border-t border-hairline bg-transparent px-space-2 pt-space-1 text-left text-caption text-muted-foreground transition-colors hover:enabled:bg-wash-hover hover:enabled:text-foreground disabled:pointer-events-none disabled:opacity-50"
              :data-testid="testId ? `${testId}-clear` : undefined"
              @click.stop="handleClearSelect"
            >
              <X class="size-3 shrink-0" aria-hidden="true" />
              <span>{{ clearLabel }}</span>
            </button>
          </div>

          <!-- Two-Level Industry Picker -->
          <div v-else-if="type === 'industry'" class="flex flex-col gap-space-2">
            <div class="flex h-control items-center gap-space-2 rounded-md border border-input bg-card px-space-2">
              <Search class="size-icon-xs shrink-0 text-muted-foreground" aria-hidden="true" />
              <input
                v-model="industrySearch"
                type="text"
                class="w-full min-w-0 border-0 bg-transparent p-0 text-control-sm text-foreground outline-none ring-0 focus:outline-none focus:ring-0"
                placeholder="搜索行业…"
                aria-label="搜索行业"
                :data-testid="testId ? `${testId}-industry-search` : undefined"
                @keydown.esc.stop="cancelEdit"
              >
            </div>
            <div v-if="preparing" class="flex items-center justify-center gap-space-2 px-space-2 py-space-3 text-caption text-muted-foreground">
              <Loader2 class="h-3.5 w-3.5 shrink-0 animate-spin text-brand" aria-hidden="true" />
              <span>加载行业目录…</span>
            </div>
            <div v-else class="flex max-h-[260px] flex-col gap-space-2 overflow-y-auto" role="listbox" aria-label="所属行业">
              <div v-if="hasRetainedDisabledIndustry" class="flex flex-col gap-0.5">
                <div class="px-space-2 py-space-1 text-caption font-semibold text-muted-foreground">当前行业（已停用）</div>
                <div
                  class="flex min-h-control w-full cursor-not-allowed items-center justify-between gap-space-2 rounded-sm bg-brand/10 px-space-2 py-space-1 text-left text-control-sm font-semibold text-muted-foreground"
                  aria-disabled="true"
                >
                  <span class="inline-flex min-w-0 items-center gap-space-1 truncate">
                    {{ retainedIndustryLabel || modelValue }}
                    <span class="rounded-pill bg-muted px-1.5 py-0.5 text-caption font-medium text-muted-foreground">已停用</span>
                  </span>
                  <Check class="size-icon-xs shrink-0 text-brand" aria-hidden="true" />
                </div>
              </div>
              <div
                v-for="group in filteredIndustryGroups"
                :key="group.code"
                class="flex flex-col gap-0.5"
              >
                <div class="px-space-2 py-space-1 text-caption font-semibold text-muted-foreground">{{ group.name }}</div>
                <button
                  v-for="child in group.children"
                  :key="child.code"
                  type="button"
                  role="option"
                  :aria-selected="child.code === String(modelValue ?? '')"
                  :disabled="isSaving"
                  class="flex min-h-control w-full cursor-pointer items-center justify-between gap-space-2 rounded-sm border-0 bg-transparent px-space-2 py-space-1 text-left text-control-sm text-foreground transition-colors hover:enabled:bg-wash-hover"
                  :class="{ '!bg-brand/10 font-semibold !text-brand': child.code === String(modelValue ?? '') }"
                  :data-testid="testId ? `${testId}-option-${child.code}` : undefined"
                  @click.stop="handleSelectIndustry(child.code)"
                >
                  <span class="inline-flex min-w-0 items-center gap-space-1 truncate">{{ child.name }}</span>
                  <Check
                    v-if="child.code === String(modelValue ?? '')"
                    class="size-icon-xs shrink-0 text-brand"
                    aria-hidden="true"
                  />
                </button>
              </div>
              <div v-if="filteredIndustryGroups.length === 0" class="flex items-center justify-center gap-space-2 px-space-2 py-space-3 text-caption text-muted-foreground">
                未匹配到行业
              </div>
            </div>
          </div>
        </PopoverContent>
      </Popover>
    </template>

    <!-- 4. 文本/数字/货币的展示触发态 -->
    <template v-else>
      <button
        type="button"
        class="group -my-0.5 inline-flex min-h-[var(--control-h-sm)] min-w-0 max-w-full cursor-pointer items-center rounded-sm border border-transparent bg-transparent px-1.5 py-0.5 text-left text-inherit transition-colors hover:enabled:border-brand/30 hover:enabled:bg-brand/5 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring/45"
        :class="[
          align === 'right' ? 'justify-end' : '',
          { '!border-success/30 !bg-success/10 !text-tone-success': showSavedReceipt },
        ]"
        :disabled="isSaving"
        :aria-label="`编辑${fieldLabel}`"
        :data-testid="testId ? `${testId}-trigger` : undefined"
        @click.stop="enterEditMode"
      >
        <Pencil
          v-if="align === 'right' && !showSavedReceipt && !isSaving"
          class="h-3 w-0 shrink-0 overflow-hidden text-brand opacity-0 transition-[width,opacity,margin] group-hover:mr-1 group-hover:w-3 group-hover:opacity-75 group-focus-visible:mr-1 group-focus-visible:w-3 group-focus-visible:opacity-75"
          aria-hidden="true"
        />
        <Loader2 v-if="isSaving" class="mr-1 h-3.5 w-3.5 shrink-0 animate-spin text-brand" aria-hidden="true" />
        <Check v-else-if="showSavedReceipt" class="mr-1 h-3.5 w-3.5 shrink-0 text-tone-success" aria-hidden="true" />
        <span :class="type === 'text' ? 'block min-w-0 max-w-full truncate' : 'inline-flex min-w-0 max-w-full items-center overflow-hidden'"><slot /></span>
        <Pencil
          v-if="align !== 'right' && !showSavedReceipt && !isSaving"
          class="h-3 w-0 shrink-0 overflow-hidden text-brand opacity-0 transition-[width,opacity,margin] group-hover:ml-1 group-hover:w-3 group-hover:opacity-75 group-focus-visible:ml-1 group-focus-visible:w-3 group-focus-visible:opacity-75"
          aria-hidden="true"
        />
      </button>
    </template>
  </div>
</template>
