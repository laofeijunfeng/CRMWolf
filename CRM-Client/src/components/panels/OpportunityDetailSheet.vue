<script setup lang="ts">
/**
 * OpportunityDetailSheet.vue - 商机详情抽屉外壳组件
 *
 * 仅负责 Sheet 容器与外层导航动作，详情内容由
 * OpportunityDetailContent.vue 复用组件承载。
 * 传入 sourceApproval 时为审批下钻只读查看模式。
 * 抬头「所属旅程」是二级：电脑端开在右栏（商机留作左栏目录，路径 商机 › 旅程），
 * 手机沿用跳客户页的旅程页签。
 */
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { DetailSheetSurface, DetailSplitSheet } from '@/components/ui/detail-sheet'
import OpportunityDetailContent from '@/components/panels/OpportunityDetailContent.vue'
import ApprovalSourceHeader from '@/components/ApprovalSourceHeader.vue'
import ApprovalSourceFooter from '@/components/ApprovalSourceFooter.vue'
import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'
import type { ApprovalSourceContext } from '@/types/approvalSource'
import CollaborationNoteSplitPane from '@/components/notes/CollaborationNoteSplitPane.vue'
import CollaborationNoteHeaderBar from '@/components/notes/CollaborationNoteHeaderBar.vue'
import type { CollaborationNotePaneHeaderRef } from '@/components/notes/noteFormat'
import CollaborationNoteModal from '@/components/notes/CollaborationNoteModal.vue'
import type { CollaborationNoteResponse } from '@/api/collaborationNote'
import type { DealJourneyLink } from '@/types/dealJourneyLink'
import { dealJourneyRoute } from '@/utils/customerRoutes'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { useDetailSplitFocus, leafSplitShape, stackSplitShape, type SplitFocusHost } from '@/composables/useDetailSplitFocus'
import { reportRecentViewSilently } from '@/stores/globalSearch'

/** 内容组件暴露给宿主的两样：刷新与路径第一段用的名字 */
interface OpportunityContentExpose {
  refresh: () => Promise<boolean>
  syncDealNote?: (saved: CollaborationNoteResponse) => void
  title: string
}

interface Props {
  opportunityId: string | null
  visible: boolean
  elevated?: boolean
  embedded?: boolean
  /** 来源审批：设置后以只读方式查看，并提供返回审批详情入口 */
  sourceApproval?: ApprovalSourceContext | null
  /** 从内部讨论直达（@提醒或 URL discussionId）打开时定位并高亮目标讨论 */
  targetDiscussionId?: string | null
}

const props = withDefaults(defineProps<Props>(), {
  embedded: false,
  sourceApproval: null,
  targetDiscussionId: null,
})
const emit = defineEmits<{
  'update:visible': [value: boolean]
  'refresh': []
  'back': []
}>()

const router = useRouter()
const isMobile = useMobileViewport()
const isSourceMode = computed(() => props.sourceApproval !== null)
const opportunityDetailContentRef = ref<OpportunityContentExpose | null>(null)

async function guardFocusDirty(kind: 'close' | 'leave'): Promise<boolean> {
  if (focus.value?.kind === 'note' && notePaneRef.value !== null) {
    return await notePaneRef.value.guardDiscard(kind)
  }
  if (focus.value?.kind === 'journey' && hostRef.value?.guardClose) {
    return await hostRef.value.guardClose()
  }
  return true
}

async function handleVisibleChange(nextOpen: boolean): Promise<void> {
  if (!nextOpen && !(await guardFocusDirty('close'))) return
  emit('update:visible', nextOpen)
}

function closeSheet(): void {
  void handleVisibleChange(false)
}

async function refresh(): Promise<boolean> {
  return opportunityDetailContentRef.value?.refresh() ?? false
}

defineExpose({ refresh })

/** 右栏：所属旅程下钻栈，或大单协作笔记 */
type OpportunityFocus =
  | { kind: 'journey'; link: DealJourneyLink }
  | { kind: 'note'; initialNote: CollaborationNoteResponse | null }

const hostRef = ref<(SplitFocusHost & { guardClose?: () => Promise<boolean> }) | null>(null)
const notePaneRef = ref<CollaborationNotePaneHeaderRef | null>(null)
const noteModalOpen = ref(false)
const noteModalSnapshot = ref<CollaborationNoteResponse | null>(null)

/** 路径第一段 = 这条商机自己的名字（内容组件暴露 title），还没加载到就叫「商机」 */
const rootLabel = computed<string>(() => {
  const name = opportunityDetailContentRef.value?.title
  return name === undefined || name === '' ? '商机' : name
})

const { focus, splitMode, splitPath, splitDrilled, openFocus, closeFocus, handleBack, handleNavigate } =
  useDetailSplitFocus<OpportunityFocus>({
    disabled: () => props.embedded || props.sourceApproval !== null,
    shape: (current) => (
      current.kind === 'note'
        ? leafSplitShape(null, '大单协作笔记')
        : stackSplitShape(rootLabel.value, hostRef.value)
    ),
  })

async function handleGuardedBack(): Promise<void> {
  if (!(await guardFocusDirty('close'))) return
  await handleBack()
}

async function handleGuardedNavigate(index: number): Promise<void> {
  if (!(await guardFocusDirty('leave'))) return
  await handleNavigate(index)
}

function handleGuardedEscape(event: KeyboardEvent): void {
  if (splitMode.value === 'single') return
  event.preventDefault()
  void handleGuardedBack()
}

async function handleOpenNote(snapshot: CollaborationNoteResponse | null): Promise<void> {
  if (focus.value?.kind === 'note') return
  if (!(await guardFocusDirty('leave'))) return
  if (isMobile.value || props.embedded || isSourceMode.value) {
    noteModalSnapshot.value = snapshot
    noteModalOpen.value = true
    return
  }
  openFocus({ kind: 'note', initialNote: snapshot })
}

function handleNoteSaved(saved: CollaborationNoteResponse): void {
  if (focus.value?.kind === 'note') {
    focus.value = { kind: 'note', initialNote: saved }
  }
  opportunityDetailContentRef.value?.syncDealNote?.(saved)
}

/** 再从列表打开（或换了商机）时是一级单抽屉：上次的右栏不还原 */
watch(
  [(): boolean => props.visible, (): string | null => props.opportunityId],
  ([visible, opportunityId]): void => {
    noteModalOpen.value = false
    noteModalSnapshot.value = null
    if (visible) {
      focus.value = null
      if (opportunityId !== null && !props.embedded && props.sourceApproval === null) {
        reportRecentViewSilently('opportunity', opportunityId)
      }
    }
  },
  { immediate: true },
)

/** 抬头「所属旅程」：审批只读来源不跳；手机沿用跳客户页；电脑端开在右栏 */
async function handleViewJourney(link: DealJourneyLink): Promise<void> {
  if (props.sourceApproval !== null) return
  if (!(await guardFocusDirty('leave'))) return
  if (isMobile.value) {
    void router.push(dealJourneyRoute(link))
    closeSheet()
    return
  }
  openFocus({ kind: 'journey', link })
}

/** 右栏里动了商机之后：左栏这条商机与外层列表一起刷新 */
async function handleFocusRefresh(): Promise<void> {
  await refresh()
  emit('refresh')
}
</script>

<template>
  <DetailSheetSurface
    :open="visible"
    :embedded="embedded"
    title="商机详情"
    :split="splitMode === 'split'"
    v-bind="elevated ? { elevated: true } : {}"
    @update:open="handleVisibleChange"
    @escape-key-down="handleGuardedEscape"
  >
    <DetailSplitSheet
      :mode="splitMode"
      :path="splitPath"
      :drilled="splitDrilled"
      close-label="关闭商机详情"
      @back="handleGuardedBack"
      @navigate="handleGuardedNavigate"
      @close="closeSheet"
    >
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
          subject-label="商机详情"
          @back="emit('back')"
        />
        <OpportunityDetailContent v-bind="elevated ? { elevated: true } : {}"
          v-if="opportunityId !== null"
          ref="opportunityDetailContentRef"
          :class="{ 'flex-1 min-h-0': isSourceMode }"
          :opportunity-id="opportunityId"
          :embedded="isSourceMode"
          :show-breadcrumb="!isSourceMode"
          :readonly="isSourceMode"
          :hide-footer="splitMode !== 'single'"
          :target-discussion-id="targetDiscussionId"
          :note-active-in-split="splitMode !== 'single' && focus?.kind === 'note'"
          @close="closeSheet"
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
          @note-saved="handleNoteSaved"
        />
        <CollaborationNoteSplitPane
          v-else-if="focus?.kind === 'note' && opportunityId !== null"
          ref="notePaneRef"
          :key="`opp-note-${opportunityId}`"
          entity-type="OPPORTUNITY"
          :entity-id="opportunityId"
          :initial-note="focus.initialNote"
          :force-readonly="isSourceMode"
          :elevated="elevated"
          @saved="handleNoteSaved"
          @close="handleBack"
        />
      </template>
    </DetailSplitSheet>
  </DetailSheetSurface>

  <CollaborationNoteModal
    v-if="opportunityId !== null"
    :open="noteModalOpen"
    entity-type="OPPORTUNITY"
    :entity-id="opportunityId"
    :initial-note="noteModalSnapshot"
    :force-readonly="isSourceMode"
    :elevated="true"
    @update:open="noteModalOpen = $event"
    @saved="handleNoteSaved"
  />
</template>
