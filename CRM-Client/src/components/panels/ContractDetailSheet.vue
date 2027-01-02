<script setup lang="ts">
/**
 * ContractDetailSheet.vue - 合同详情抽屉外壳组件
 *
 * 仅负责 Sheet 容器与外层显隐，详情内容由
 * ContractDetailContent.vue 复用组件承载。
 * 传入 sourceApproval 时为审批下钻只读模式：顶部来源提示 + 底部返回审批详情。
 * 抬头「所属旅程」是二级：电脑端开在右栏（合同留作左栏目录，路径 合同 › 旅程），
 * 手机沿用跳客户页的旅程页签。
 */
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { DetailSheetSurface, DetailSplitSheet } from '@/components/ui/detail-sheet'
import AskAssistantButton from '@/components/agent/AskAssistantButton.vue'
import ContractDetailContent from '@/components/panels/ContractDetailContent.vue'
import ApprovalSourceHeader from '@/components/ApprovalSourceHeader.vue'
import ApprovalSourceFooter from '@/components/ApprovalSourceFooter.vue'
import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'
import type { ApprovalSourceContext } from '@/types/approvalSource'
import type { DealJourneyLink } from '@/types/dealJourneyLink'
import { dealJourneyRoute } from '@/utils/customerRoutes'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { useDetailSplitFocus, stackSplitShape, type SplitFocusHost } from '@/composables/useDetailSplitFocus'
import { reportRecentViewSilently } from '@/stores/globalSearch'

/** 内容组件暴露给宿主的：刷新、路径第一段用的名字、关闭行行尾的「问助手」 */
interface ContractContentExpose {
  refresh: () => Promise<boolean>
  title: string
  askAssistant: () => void
  canAskAssistant: boolean
}

interface Props {
  contractId: number | null
  visible: boolean
  canApprove?: boolean
  elevated?: boolean
  embedded?: boolean
  sourceApproval?: ApprovalSourceContext | null
}

const props = withDefaults(defineProps<Props>(), {
  canApprove: false,
  embedded: false,
  sourceApproval: null,
})

const emit = defineEmits<{
  'update:visible': [value: boolean]
  'approve': [contractId: number]
  'reject': [contractId: number]
  'refresh': []
  'back': []
}>()

const visibleModel = computed({
  get: () => props.visible,
  set: (value: boolean) => emit('update:visible', value)
})

const canApproveValue = computed<boolean>(() => props.canApprove ?? false)
const contractDetailContentRef = ref<ContractContentExpose | null>(null)

async function refresh(): Promise<boolean> {
  return contractDetailContentRef.value?.refresh() ?? false
}

defineExpose({ refresh })

function closeSheet(): void {
  emit('update:visible', false)
}

const router = useRouter()
const isMobile = useMobileViewport()

/** 右栏：所属旅程下钻栈 */
interface ContractFocus { kind: 'journey'; link: DealJourneyLink }

const hostRef = ref<SplitFocusHost | null>(null)

/** 路径第一段 = 这份合同自己的名字（内容组件暴露 title），还没加载到就叫「合同」 */
const rootLabel = computed<string>(() => {
  const name = contractDetailContentRef.value?.title
  return name === undefined || name === '' ? '合同' : name
})

const { focus, splitMode, splitPath, splitDrilled, openFocus, closeFocus, handleBack, handleNavigate, handleEscape } =
  useDetailSplitFocus<ContractFocus>({
    disabled: () => props.embedded || props.sourceApproval !== null,
    shape: () => stackSplitShape(rootLabel.value, hostRef.value),
  })

/** 再从列表打开（或换了合同）时是一级单抽屉：上次的右栏不还原 */
watch(
  [(): boolean => props.visible, (): number | null => props.contractId],
  ([visible, contractId]): void => {
    if (visible) {
      focus.value = null
      if (contractId !== null && !props.embedded && props.sourceApproval === null) {
        reportRecentViewSilently('contract', contractId)
      }
    }
  },
  { immediate: true },
)

/** 抬头「所属旅程」：审批只读来源不跳；手机沿用跳客户页；电脑端开在右栏 */
function handleViewJourney(link: DealJourneyLink): void {
  if (props.sourceApproval !== null) return
  if (isMobile.value) {
    void router.push(dealJourneyRoute(link))
    closeSheet()
    return
  }
  openFocus({ kind: 'journey', link })
}

/** 右栏里动了合同 / 回款之后：左栏这份合同与外层列表一起刷新 */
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
      close-label="关闭合同详情"
      @back="handleBack"
      @navigate="handleNavigate"
      @close="closeSheet"
    >
      <!-- 抽屉级动作放关闭行行尾（只读的来源单据没有） -->
      <template v-if="contractDetailContentRef?.canAskAssistant" #bar-extra>
        <AskAssistantButton @click="contractDetailContentRef?.askAssistant()" />
      </template>
      <template v-if="hostRef?.canAskAssistant" #focus-extra>
        <AskAssistantButton @click="hostRef?.askAssistant?.()" />
      </template>
      <template #directory>
        <ApprovalSourceHeader
          v-if="sourceApproval"
          :source="sourceApproval"
          subject-label="合同详情"
          @back="emit('back')"
        />
        <ContractDetailContent v-bind="elevated ? { elevated: true } : {}"
          v-if="contractId !== null"
          ref="contractDetailContentRef"
          :contract-id="contractId"
          :can-approve="canApproveValue"
          :readonly="!!sourceApproval"
          :embedded="!!sourceApproval"
          :show-breadcrumb="!sourceApproval"
          :hide-footer="splitMode !== 'single'"
          @close="closeSheet"
          @approve="emit('approve', $event)"
          @reject="emit('reject', $event)"
          @refresh="emit('refresh')"
          @view-journey="handleViewJourney"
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
