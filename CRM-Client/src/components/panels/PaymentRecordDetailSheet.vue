<script setup lang="ts">
/**
 * PaymentRecordDetailSheet.vue - 回款记录详情抽屉外壳组件
 *
 * 抬头「所属旅程」是二级：电脑端开在右栏（记录留作左栏目录，路径 回款记录 › 旅程），
 * 手机沿用跳客户页的旅程页签；审批只读来源不跳。
 */
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { DetailSheetSurface, DetailSplitSheet } from '@/components/ui/detail-sheet'
import AskAssistantButton from '@/components/agent/AskAssistantButton.vue'
import PaymentRecordDetailContent from '@/components/panels/PaymentRecordDetailContent.vue'
import ApprovalSourceHeader from '@/components/ApprovalSourceHeader.vue'
import ApprovalSourceFooter from '@/components/ApprovalSourceFooter.vue'
import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'
import type { ApprovalSourceContext } from '@/types/approvalSource'
import type { DealJourneyLink } from '@/types/dealJourneyLink'
import { dealJourneyRoute } from '@/utils/customerRoutes'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { useDetailSplitFocus, stackSplitShape, type SplitFocusHost } from '@/composables/useDetailSplitFocus'
import type {
  ApprovalInfo,
  ApprovalInfoLite,
  PaymentRecordInfo
} from '@/api/payment'

type PaymentRecordDetailInfo = PaymentRecordInfo & {
  record_number?: string
  creator_id?: string
  payment_plan_id?: number
  contract_name?: string
  stage_name?: string
  updated_time?: string | null
}

type ApprovalInfoInput = ApprovalInfo | ApprovalInfoLite

/** 内容组件暴露给宿主的两样：刷新与路径第一段用的名字 */
interface RecordContentExpose {
  refresh: () => Promise<void>
  title: string
}

interface Props {
  recordId: number | null
  visible: boolean
  record?: PaymentRecordDetailInfo | null
  stageName?: string
  approval?: ApprovalInfoInput | null
  elevated?: boolean
  embedded?: boolean
  /** 从审批详情下钻时的来源审批；设置后进入只读查看模式。 */
  sourceApproval?: ApprovalSourceContext | null
}

const props = withDefaults(defineProps<Props>(), {
  record: null,
  stageName: '',
  approval: null,
  embedded: false,
  sourceApproval: null
})

const emit = defineEmits<{
  'update:visible': [value: boolean]
  refresh: []
  edit: []
  resubmit: []
  back: []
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

const recordContentRef = ref<RecordContentExpose | null>(null)

async function refresh(): Promise<void> {
  await recordContentRef.value?.refresh()
}

defineExpose({ refresh })

/** 右栏只有一种：所属旅程（旅程 › 记录的下钻栈） */
interface RecordFocus {
  kind: 'journey'
  link: DealJourneyLink
}

const hostRef = ref<SplitFocusHost | null>(null)
/** 路径第一段 = 这条记录自己的期次名（内容组件暴露 title），还没加载到就叫「回款记录」 */
const rootLabel = computed<string>(() => {
  const name = recordContentRef.value?.title
  return name === undefined || name === '' ? '回款记录' : name
})

const { focus, splitMode, splitPath, splitDrilled, openFocus, closeFocus, handleBack, handleNavigate, handleEscape } =
  useDetailSplitFocus<RecordFocus>({
    disabled: () => props.embedded || props.sourceApproval !== null,
    shape: () => stackSplitShape(rootLabel.value, hostRef.value),
  })

/** 再从列表打开（或换了记录）时是一级单抽屉：上次的右栏不还原 */
watch([(): boolean => props.visible, (): number | null => props.recordId], ([visible]): void => {
  if (visible) focus.value = null
})

/** 抬头「所属旅程」：审批只读模式不跳；手机关掉记录去客户页的旅程页签；电脑端开在右栏 */
const handleViewJourney = (link: DealJourneyLink): void => {
  if (props.sourceApproval !== null) return
  if (isMobile.value) {
    void router.push(dealJourneyRoute(link))
    closeSheet()
    return
  }
  openFocus({ kind: 'journey', link })
}

/** 右栏里动了记录之后：左栏这条记录与外层列表一起刷新 */
async function handleFocusRefresh(): Promise<void> {
  await refresh()
  emit('refresh')
}
</script>

<template>
  <DetailSheetSurface
    v-model:open="visibleModel"
    :embedded="embedded"
    :split="splitMode === 'split'"
    v-bind="elevated ? { elevated: true } : {}"
    @escape-key-down="handleEscape"
  >
    <DetailSplitSheet
      :mode="splitMode"
      :hide-bar="embedded"
      :path="splitPath"
      :drilled="splitDrilled"
      close-label="关闭回款记录详情"
      @back="handleBack"
      @navigate="handleNavigate"
      @close="closeSheet"
    >
      <template v-if="hostRef?.canAskAssistant" #focus-extra>
        <AskAssistantButton @click="hostRef?.askAssistant?.()" />
      </template>
      <template #directory>
        <ApprovalSourceHeader
          v-if="sourceApproval"
          :source="sourceApproval"
          subject-label="回款详情"
          @back="emit('back')"
        />
        <PaymentRecordDetailContent v-bind="elevated ? { elevated: true } : {}"
          ref="recordContentRef"
          :class="sourceApproval ? 'flex-1 min-h-0' : undefined"
          :record-id="recordId"
          :visible="visible"
          :record="record ?? null"
          :stage-name="stageName ?? ''"
          :approval="approval ?? null"
          :readonly="!!sourceApproval"
          :hide-footer="splitMode !== 'single'"
          @update:visible="emit('update:visible', $event)"
          @refresh="emit('refresh')"
          @edit="emit('edit')"
          @resubmit="emit('resubmit')"
          @view-journey="handleViewJourney"
          @close="closeSheet"
        />
        <ApprovalSourceFooter v-if="sourceApproval" @back="emit('back')" />
      </template>

      <template #focus>
        <DealJourneyDetailHost
          v-if="focus?.kind === 'journey'"
          ref="hostRef"
          v-bind="elevated ? { elevated: true } : {}"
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
      </template>
    </DetailSplitSheet>
  </DetailSheetSurface>
</template>

<style scoped lang="scss">

// The detail content owns the visual implementation; this wrapper only provides the Sheet boundary.
</style>
