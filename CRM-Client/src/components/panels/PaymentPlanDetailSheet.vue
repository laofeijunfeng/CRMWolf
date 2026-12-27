<script setup lang="ts">
/**
 * PaymentPlanDetailSheet.vue - 回款计划详情抽屉外壳（v2 并排宿主）
 *
 * 计划是一级，留作左栏目录；电脑端点回款记录行 / 查看审批 / 抬头「所属旅程」是二级，开在右栏
 * （路径 计划 › 回款记录 #id 是叶子；计划 › 旅程 › … 由旅程宿主下钻，最多三段）。
 * 手机沿用旧路径：行点击 / 查看审批交给页面原地替换下钻，旅程跳客户页。
 */
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { DetailSheetSurface, DetailSplitSheet } from '@/components/ui/detail-sheet'
import PaymentPlanDetailContent from '@/components/panels/PaymentPlanDetailContent.vue'
import PaymentRecordDetailContent from '@/components/panels/PaymentRecordDetailContent.vue'
import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'
import type { DealJourneyLink } from '@/types/dealJourneyLink'
import { dealJourneyRoute } from '@/utils/customerRoutes'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { useDetailSplitFocus, leafSplitShape, stackSplitShape, type SplitFocusHost } from '@/composables/useDetailSplitFocus'
import type { PaymentPlanResponse, PaymentRecordInfo } from '@/api/payment'

/** 计划正文暴露给宿主的三样：刷新、路径第一段用的名字、右栏记录要改 / 重新提交时复用它的编辑弹窗 */
interface PlanContentExpose {
  refresh: () => Promise<boolean>
  title: string
  editRecord: (record: PaymentRecordInfo, resubmit: boolean) => void
}

interface RecordContentExpose {
  refresh: () => Promise<void>
}

interface Props {
  planId: number | null
  visible: boolean
  elevated?: boolean
}

const props = defineProps<Props>()

const emit = defineEmits<{
  'update:visible': [value: boolean]
  refresh: []
  'record-click': [record: PaymentRecordInfo]
  'view-approval': [record: PaymentRecordInfo]
  'view-customer': [customerId: string, plan: PaymentPlanResponse]
  'view-contract': [contractId: number, plan: PaymentPlanResponse]
}>()

const visibleModel = computed<boolean>({
  get: () => props.visible,
  set: (value: boolean) => emit('update:visible', value)
})

const closeSheet = (): void => {
  emit('update:visible', false)
}

const router = useRouter()
const isMobile = useMobileViewport()

const planContentRef = ref<PlanContentExpose | null>(null)
const recordContentRef = ref<RecordContentExpose | null>(null)

/** 右栏两种：所属旅程（旅程 › 记录的下钻栈）或一条回款记录（叶子） */
interface PlanJourneyFocus {
  kind: 'journey'
  link: DealJourneyLink
}

interface PlanRecordFocus {
  kind: 'record'
  record: PaymentRecordInfo
}

type PlanFocus = PlanJourneyFocus | PlanRecordFocus

const hostRef = ref<SplitFocusHost | null>(null)
/** 路径第一段 = 这份计划自己的名字（内容组件暴露 title：期次 › 编号），还没加载到就叫「回款计划」 */
const rootLabel = computed<string>(() => {
  const name = planContentRef.value?.title
  return name === undefined || name === '' ? '回款计划' : name
})

const { focus, splitMode, splitPath, splitDrilled, openFocus, closeFocus, handleBack, handleNavigate, handleEscape } =
  useDetailSplitFocus<PlanFocus>({
    shape: (current) => (current.kind === 'journey'
      ? stackSplitShape(rootLabel.value, hostRef.value)
      : leafSplitShape(rootLabel.value, `回款记录 #${current.record.id}`)),
  })

/** 再从列表打开（或换了计划）时是一级单抽屉：上次的右栏不还原 */
watch([(): boolean => props.visible, (): number | null => props.planId], ([visible]): void => {
  if (visible) focus.value = null
})

const handleViewCustomer = (
  customerId: string,
  plan: PaymentPlanResponse
): void => {
  emit('view-customer', customerId, plan)
}

const handleViewContract = (
  contractId: number,
  plan: PaymentPlanResponse
): void => {
  emit('view-contract', contractId, plan)
}

/** 回款记录行 / 查看审批：手机沿用交给页面原地替换；电脑端开在右栏 */
const handleRecordClick = (record: PaymentRecordInfo): void => {
  if (isMobile.value) {
    emit('record-click', record)
    return
  }
  openFocus({ kind: 'record', record })
}

const handleViewApproval = (record: PaymentRecordInfo): void => {
  if (isMobile.value) {
    emit('view-approval', record)
    return
  }
  openFocus({ kind: 'record', record })
}

/** 抬头「所属旅程」（计划或右栏记录的）：手机关掉计划去客户页的旅程页签；电脑端开在右栏 */
const handleViewJourney = (link: DealJourneyLink): void => {
  if (isMobile.value) {
    void router.push(dealJourneyRoute(link))
    closeSheet()
    return
  }
  openFocus({ kind: 'journey', link })
}

/** 左栏计划动了（登记 / 改记录 / 提交审批）：告诉页面刷新，右栏那条记录也重新加载 */
const handlePlanRefresh = (): void => {
  emit('refresh')
  void recordContentRef.value?.refresh()
}

/** 右栏里动了记录 / 旅程之后：左栏这份计划与外层列表一起刷新 */
async function handleFocusRefresh(): Promise<void> {
  await planContentRef.value?.refresh()
  emit('refresh')
}
</script>

<template>
  <DetailSheetSurface
    v-model:open="visibleModel"
    :split="splitMode === 'split'"
    v-bind="elevated ? { elevated: true } : {}"
    @escape-key-down="handleEscape"
  >
    <DetailSplitSheet
      :mode="splitMode"
      :path="splitPath"
      :drilled="splitDrilled"
      close-label="关闭回款计划详情"
      @back="handleBack"
      @navigate="handleNavigate"
      @close="closeSheet"
    >
      <template #directory>
        <PaymentPlanDetailContent
          ref="planContentRef"
          :plan-id="planId"
          :visible="visible"
          :hide-footer="splitMode !== 'single'"
          @update:visible="emit('update:visible', $event)"
          @refresh="handlePlanRefresh"
          @record-click="handleRecordClick"
          @view-approval="handleViewApproval"
          @view-customer="handleViewCustomer"
          @view-contract="handleViewContract"
          @view-journey="handleViewJourney"
          @close="closeSheet"
        />
      </template>

      <template #focus>
        <DealJourneyDetailHost
          v-if="focus?.kind === 'journey'"
          ref="hostRef"
          hide-header
          embedded
          :max-depth="2"
          :customer-id="focus.link.customerId"
          :customer-name="focus.link.customerName"
          :journey-id="focus.link.journeyPublicId"
          :journey-name="focus.link.journeyName"
          @close="closeFocus"
          @refresh="handleFocusRefresh"
        />
        <PaymentRecordDetailContent
          v-else-if="focus?.kind === 'record'"
          ref="recordContentRef"
          embedded
          hide-journey-link
          :record-id="focus.record.id"
          :record="focus.record"
          :approval="focus.record.approval ?? null"
          @close="closeFocus"
          @edit="planContentRef?.editRecord?.(focus.record, false)"
          @resubmit="planContentRef?.editRecord?.(focus.record, true)"
          @refresh="handleFocusRefresh"
        />
      </template>
    </DetailSplitSheet>
  </DetailSheetSurface>
</template>

<style scoped lang="scss">

// The detail content owns the visual implementation; this wrapper only provides the Sheet boundary.
</style>
