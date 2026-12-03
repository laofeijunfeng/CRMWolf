<script setup lang="ts">
/**
 * DatePicker - 日期选择器组件
 * 基于 shadcn-vue DatePicker，应用 V2 设计规范
 *
 * 官方文档：https://www.shadcn-vue.com/docs/components/date-picker
 */
import { ref, watch, computed } from 'vue'
import { CalendarIcon } from 'lucide-vue-next'
import { getLocalTimeZone, today, type DateValue } from '@internationalized/date'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Button } from '@/components/ui/button'
import Calendar from '@/components/ui/calendar/Calendar.vue'
import { cn } from '@/lib/utils'

interface Props {
  /** 选中日期（原生 Date） */
  modelValue?: Date | null
  /** 触发按钮 id */
  id?: string | undefined
  /** 占位文字 */
  placeholder?: string
  /** 禁用状态 */
  disabled?: boolean
  /** 错误状态 */
  ariaInvalid?: boolean | undefined
  /** 描述元素 id */
  ariaDescribedby?: string | undefined
  ariaRequired?: boolean | undefined
  /** 自定义类名 */
  class?: string
}

const props = withDefaults(defineProps<Props>(), {
  modelValue: null,
  id: undefined,
  placeholder: '选择日期',
  disabled: false,
  ariaInvalid: undefined,
  ariaDescribedby: undefined,
  ariaRequired: undefined,
})

const emit = defineEmits<{
  'update:modelValue': [value: Date | null]
}>()

// Popover 状态
const open = ref(false)

// 内部日期值（DateValue 类型）
const dateValue = ref<DateValue | undefined>(undefined)

// 日历当前浏览年月。需要由 DatePicker 持有，避免 Calendar/Popover 重建后回到今天。
const calendarPlaceholder = ref<DateValue | undefined>(today(getLocalTimeZone()))

function toDateValue(date: Date): DateValue {
  return today(getLocalTimeZone()).set({
    year: date.getFullYear(),
    month: date.getMonth() + 1,
    day: date.getDate()
  })
}

type DateLike = Pick<DateValue, 'year' | 'month' | 'day'>

function isSameDateValue(left?: DateLike, right?: DateLike): boolean {
  return left?.year === right?.year
    && left?.month === right?.month
    && left?.day === right?.day
}

// 监听外部 modelValue 变化，同步到内部
watch(
  () => props.modelValue,
  (newVal) => {
    if (newVal) {
      const nextValue = toDateValue(newVal)
      if (isSameDateValue(dateValue.value, nextValue)) {
        return
      }
      dateValue.value = nextValue
      calendarPlaceholder.value = nextValue
    } else {
      dateValue.value = undefined
    }
  },
  { immediate: true }
)

// 格式化显示日期
const formattedDate = computed(() => {
  if (!dateValue.value) return ''
  return dateValue.value.toDate(getLocalTimeZone()).toLocaleDateString('zh-CN')
})

function handleCalendarInteractOutside(event: Event): void {
  const originalEvent = (event as CustomEvent<{ originalEvent?: Event }>).detail?.originalEvent
  const target = (originalEvent?.target ?? event.target) as HTMLElement | null

  if (target?.closest('[data-date-picker-select-content]')) {
    event.preventDefault()
  }
}

// 处理日期选择
const handleSelect = (value: DateValue | undefined): void => {
  dateValue.value = value
  if (value) {
    calendarPlaceholder.value = value
    const date = value.toDate(getLocalTimeZone())
    emit('update:modelValue', date)
    open.value = false // 选择后关闭
  } else {
    emit('update:modelValue', null)
  }
}
</script>

<template>
  <Popover v-model:open="open">
    <PopoverTrigger as-child>
      <Button
        :id="id"
        variant="outline"
        :disabled="disabled"
        :aria-invalid="ariaInvalid"
        :aria-describedby="ariaDescribedby"
        :aria-required="ariaRequired"
        :class="cn(
          'h-control min-h-control w-full justify-start rounded-md border border-input bg-card px-control text-body text-foreground transition-colors hover:border-ring-input disabled:cursor-not-allowed disabled:bg-muted disabled:text-muted-foreground disabled:opacity-disabled aria-[invalid=true]:border-destructive aria-[invalid=true]:focus-visible:border-destructive aria-[invalid=true]:focus-visible:ring-destructive/15 focus-visible:outline-none focus-visible:border-brand focus-visible:ring-2 focus-visible:ring-brand/15 focus-visible:ring-offset-0 text-left font-normal hover:bg-card',
          'max-[767px]:h-touch-target max-[767px]:min-h-touch-target',
          !dateValue && 'text-muted-foreground',
          props.class
        )"
      >
        <CalendarIcon class="mr-2 h-4 w-4 text-muted-foreground" />
        <span :class="dateValue ? 'text-foreground' : 'text-muted-foreground'">
          {{ dateValue ? formattedDate : placeholder }}
        </span>
      </Button>
    </PopoverTrigger>
    <PopoverContent
      class="w-auto p-0"
      align="start"
      @interact-outside="handleCalendarInteractOutside"
    >
      <Calendar
        :model-value="dateValue as any"
        :placeholder="calendarPlaceholder as any"
        locale="zh-CN"
        initial-focus
        @update:model-value="handleSelect"
        @update:placeholder="calendarPlaceholder = $event as DateValue | undefined"
      />
    </PopoverContent>
  </Popover>
</template>
