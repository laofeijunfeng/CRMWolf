<script setup lang="ts">
/**
 * DealJourneyDetailSheet.vue - 从业务旅程管理页打开的旅程抽屉
 *
 * 一级打开 › 二级并排 › 三级下钻（层级相对入口）：从这一页打开，旅程就是一级——电脑端单抽屉 75%；
 * 在它里面点一条记录是二级，旅程留在左栏做目录、记录开在右栏（≥1280 并排，768–1279 原地替换），
 * 抬头路径 旅程 › 记录名；在记录里再点（回款计划 → 回款记录）才是三级下钻：右栏换成下一件，路径多一段。
 * 入口行原地展开 / 一份直开与客户页并排同一套；抬头「所属客户 ›」去客户详情。
 * 手机端（< 768px）沿用原来的 5 层下钻栈，不变。
 */
import { computed, ref, watch } from 'vue'
import { DetailSheetContent, DetailSheet, DetailSheetTitle } from '@/components/ui/detail-sheet'
import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { DetailContextNode } from '@/types/detailContext'
import { reportRecentViewSilently } from '@/stores/globalSearch'

/** 宿主暴露给外壳的三样：节点栈、逐级退、并排模式 */
interface HostExpose {
  nodes: DetailContextNode[]
  back: () => Promise<void>
  splitMode: 'single' | 'split' | 'replace'
  guardClose?: () => Promise<boolean>
}

interface Props {
  customerId: string | null
  customerName?: string | undefined
  journeyId: string | null
  journeyName?: string | undefined
  targetTab?: 'overview' | 'timeline' | null | undefined
  targetDiscussionId?: string | null | undefined
  visible: boolean
  elevated?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  customerName: '',
  journeyName: '',
  targetTab: null,
  targetDiscussionId: null,
})
const emit = defineEmits<{
  'update:visible': [value: boolean]
  refresh: []
  /** 回款计划里的客户链接（抬头「所属客户」已去掉，只剩这一条） */
  'view-customer': [customerId: string]
}>()

async function handleVisibleChange(nextOpen: boolean): Promise<void> {
  if (!nextOpen && hostRef.value?.guardClose) {
    const allowed = await hostRef.value.guardClose()
    if (!allowed) return
  }
  emit('update:visible', nextOpen)
}

function closeSheet(): void {
  emit('update:visible', false)
}

const isMobile = useMobileViewport()
const hostRef = ref<HostExpose | null>(null)
/** 外壳跟着宿主的并排模式变宽；单栏栈（手机）永远是 single */
const isSplit = computed<boolean>(() => hostRef.value?.splitMode === 'split')

/** Esc：电脑端开着右栏就先退一级（宿主逐级退），不让抽屉整个关掉；手机沿用原样 */
function handleEscapeKeyDown(event: KeyboardEvent): void {
  if (isMobile.value || (hostRef.value?.nodes.length ?? 0) <= 1) return
  event.preventDefault()
  void hostRef.value?.back()
}

watch(
  [(): boolean => props.visible, (): string | null => props.journeyId],
  ([visible, journeyId]): void => {
    if (visible && journeyId !== null) {
      reportRecentViewSilently('deal_journey', journeyId)
    }
  },
  { immediate: true },
)
</script>

<template>
  <DetailSheet v-if="visible" :open="visible" @update:open="handleVisibleChange">
    <DetailSheetContent v-bind="elevated ? { elevated: true } : {}" :split="isSplit" @escape-key-down="handleEscapeKeyDown">
      <DetailSheetTitle class="sr-only">{{ journeyName || '业务旅程详情' }}</DetailSheetTitle>
      <DealJourneyDetailHost v-bind="elevated ? { elevated: true } : {}"
        v-if="customerId !== null && journeyId !== null"
        ref="hostRef"
        :customer-id="customerId"
        :customer-name="customerName"
        :journey-id="journeyId"
        :journey-name="journeyName ?? ''"
        :target-tab="targetTab ?? null"
        :target-discussion-id="targetDiscussionId ?? null"
        :layout="isMobile ? 'stack' : 'split'"
        :max-depth="isMobile ? 5 : 3"
        @close="closeSheet"
        @refresh="emit('refresh')"
        @view-customer="emit('view-customer', $event)"
      />
    </DetailSheetContent>
  </DetailSheet>
</template>
