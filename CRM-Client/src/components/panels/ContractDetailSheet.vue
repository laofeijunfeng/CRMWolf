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
import CollaborationNoteSplitPane from '@/components/notes/CollaborationNoteSplitPane.vue'
import CollaborationNoteHeaderBar from '@/components/notes/CollaborationNoteHeaderBar.vue'
import type { CollaborationNotePaneHeaderRef } from '@/components/notes/noteFormat'
import CollaborationNoteModal from '@/components/notes/CollaborationNoteModal.vue'
import type { CollaborationNoteResponse } from '@/api/collaborationNote'
import type { ApprovalSourceContext } from '@/types/approvalSource'
import type { DealJourneyLink } from '@/types/dealJourneyLink'
import { dealJourneyRoute } from '@/utils/customerRoutes'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { useDetailSplitFocus, leafSplitShape, stackSplitShape, type SplitFocusHost } from '@/composables/useDetailSplitFocus'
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
  targetDiscussionId?: string | null
}

const props = withDefaults(defineProps<Props>(), {
  canApprove: false,
  embedded: false,
  sourceApproval: null,
  targetDiscussionId: null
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

/** 右栏：所属旅程下钻栈，或所属旅程大单协作笔记（严格只读） */
type ContractFocus =
  | { kind: 'journey'; link: DealJourneyLink }
  | { kind: 'note'; initialNote: CollaborationNoteResponse | null }

const hostRef = ref<SplitFocusHost | null>(null)
const notePaneRef = ref<CollaborationNotePaneHeaderRef | null>(null)
const noteModalOpen = ref(false)
const noteModalSnapshot = ref<CollaborationNoteResponse | null>(null)

/** 路径第一段 = 这份合同自己的名字（内容组件暴露 title），还没加载到就叫「合同」 */
const rootLabel = computed<string>(() => {
  const name = contractDetailContentRef.value?.title
  return name === undefined || name === '' ? '合同' : name
})

const { focus, splitMode, splitPath, splitDrilled, openFocus, closeFocus, handleBack, handleNavigate, handleEscape } =
  useDetailSplitFocus<ContractFocus>({
    disabled: () => props.embedded || props.sourceApproval !== null,
    shape: (current) => (
      current.kind === 'note'
        ? leafSplitShape(null, '大单协作笔记')
        : stackSplitShape(rootLabel.value, hostRef.value)
    ),
  })

function handleOpenNote(snapshot: CollaborationNoteResponse | null): void {
  if (isMobile.value || props.embedded || props.sourceApproval !== null) {
    noteModalSnapshot.value = snapshot
    noteModalOpen.value = true
    return
  }
  openFocus({ kind: 'note', initialNote: snapshot })
}
/** 再从列表打开（或换了合同）时是一级单抽屉：上次的右栏不还原 */
watch(
  [(): boolean => props.visible, (): number | null => props.contractId],
  ([visible, contractId]): void => {
    noteModalOpen.value = false
    noteModalSnapshot.value = null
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
      <template v-if="focus?.kind === 'note'" #focus-title>
        <CollaborationNoteHeaderBar part="title" :pane="notePaneRef" />
      </template>
      <template v-if="focus?.kind === 'note'" #focus-extra>
        <CollaborationNoteHeaderBar part="actions" :pane="notePaneRef" />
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
          :target-discussion-id="targetDiscussionId"
          :note-active-in-split="splitMode !== 'single' && focus?.kind === 'note'"
          @close="closeSheet"
          @approve="emit('approve', $event)"
          @reject="emit('reject', $event)"
          @refresh="emit('refresh')"
          @view-journey="handleViewJourney"
          @open-note="handleOpenNote"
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
          @note-saved="handleFocusRefresh"
        />
        <CollaborationNoteSplitPane
          v-else-if="focus?.kind === 'note' && contractId !== null"
          ref="notePaneRef"
          :key="`contract-note-${contractId}`"
          entity-type="CONTRACT"
          :entity-id="String(contractId)"
          :initial-note="focus.initialNote"
          force-readonly
          :elevated="elevated"
          @close="closeFocus"
        />
      </template>
    </DetailSplitSheet>
  </DetailSheetSurface>

  <CollaborationNoteModal
    v-if="contractId !== null"
    :open="noteModalOpen"
    entity-type="CONTRACT"
    :entity-id="String(contractId)"
    :initial-note="noteModalSnapshot"
    force-readonly
    :elevated="true"
    @update:open="noteModalOpen = $event"
  />
</template>
