<script setup lang="ts">
/**
 * OpportunityStageStepper - 商机采购阶段步骤器
 *
 * 基于 shadcn-vue Stepper 组件封装：
 * - 仅自定义主题色（使用 base.css 设计令牌）
 * - 保留 Stepper 原生动画和交互
 * - 官方样式：icon + 名称竖向分布，step之间有横线连接
 *
 * 功能：
 * - 显示采购阶段流程
 * - 点击阶段推进商机状态
 *
 * 规范依据：
 * - MASTER.md §3.5 组件封装原则
 * - UI/UX Pro Max §7: Animation duration 150-300ms
 */
import { ref, computed, onMounted } from 'vue'
import { toast } from 'vue-sonner'
import { handleApiError } from '@/utils/errorHandler'
import {
  Stepper,
  StepperItem,
  StepperIndicator,
  StepperTitle,
  StepperSeparator
} from '@/components/ui/stepper'
import { Card, CardContent } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { ProgressDots, StageSegments, type StageSegment } from '@/components/ui/detail-sheet'
import type { ProgressDotStep } from '@/components/ui/detail-sheet/progressDots'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { confirmDialog } from '@/utils/confirmDialog'
import procurementApi, {
  type OpportunityProcurementStageInfo
} from '@/api/procurement'

interface Props {
  opportunityId: string
  embedded?: boolean
  canAdvance?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  embedded: false,
  canAdvance: true
})
const emit = defineEmits<{
  advanced: []
  'stage-status-change': [{
    currentWinProbability: number
    isComplete: boolean
  }]
}>()

const isMobile = useMobileViewport()
const loading = ref(false)
const loadFailed = ref(false)
const allStages = ref<OpportunityProcurementStageInfo[]>([])

// 当前阶段索引（用于 Stepper 的 modelValue）
const currentStep = computed(() => {
  const current = allStages.value.find(stage => stage.is_current)
  if (!current) return 0
  return allStages.value.findIndex(s => s.id === current.id)
})

const nextAdvanceIndex = computed(() => {
  const current = allStages.value.find(stage => stage.is_current)
  if (!current) {
    const defaultStartIndex = allStages.value.findIndex(stage => stage.is_default_start)
    return defaultStartIndex >= 0 ? defaultStartIndex : 0
  }
  const currentIndex = allStages.value.findIndex(stage => stage.id === current.id)
  return currentIndex >= 0 && currentIndex < allStages.value.length - 1
    ? currentIndex + 1
    : -1
})

const canClickStage = (index: number): boolean => (
  props.canAdvance && !loading.value && index === nextAdvanceIndex.value
)

const emitStageStatus = (): void => {
  const current = allStages.value.find(stage => stage.is_current)
  const currentWinProbability = current?.win_probability ?? 0
  emit('stage-status-change', {
    currentWinProbability,
    isComplete: currentWinProbability >= 100
  })
}

// 获取采购阶段数据
const fetchStages = async (): Promise<void> => {
  loading.value = true
  loadFailed.value = false
  try {
    const data = await procurementApi.getOpportunityProcurementStages(props.opportunityId)
    allStages.value = data
    emitStageStatus()
  } catch (error) {
    loadFailed.value = true
    handleApiError(error, '获取采购阶段')
    emit('stage-status-change', {
      currentWinProbability: 0,
      isComplete: false
    })
  } finally {
    loading.value = false
  }
}

// 点击阶段推进
const handleStageClick = async (stage: OpportunityProcurementStageInfo, index: number): Promise<void> => {
  if (loading.value) return
  if (!canClickStage(index)) return

  const current = allStages.value.find(s => s.is_current)
  const isNewOpportunity = !current
  const confirmMessage = isNewOpportunity
    ? `确定将商机的起始阶段设置为「${stage.stage_name}」？赢率将从 0% 变为 ${stage.win_probability}%。`
    : `确定将商机推进到「${stage.stage_name}」？赢率将从 ${current?.win_probability}% 变为 ${stage.win_probability}%。`

  const confirmed = await confirmDialog(confirmMessage, isNewOpportunity ? '设置起始阶段' : '推进阶段')
  if (!confirmed) return

  loading.value = true
  try {
    await procurementApi.moveOpportunityStage(props.opportunityId, {
      stage_template_id: stage.id
    })
    toast.success(`阶段已推进至「${stage.stage_name}」`)
    await fetchStages()
    emit('advanced')
  } catch (error) {
    handleApiError(error, '推进阶段')
  } finally {
    loading.value = false
  }
}

onMounted(fetchStages)

/** v2 底栏「推进阶段」（黑胶囊）：有下一阶段才显示；点它 = 点步骤器里的下一阶段 */
// 不含 loading：推进请求进行中按钮保持挂载、只是禁用（底栏不跳）
const canAdvanceToNext = computed(() => (
  props.canAdvance && allStages.value.length > 0 && nextAdvanceIndex.value >= 0
))
const busy = computed(() => loading.value)
const advanceToNext = async (): Promise<void> => {
  const index = nextAdvanceIndex.value
  const stage = allStages.value[index]
  if (index < 0 || stage === undefined) return
  await handleStageClick(stage, index)
}

defineExpose({ advanceToNext, canAdvanceToNext, busy })

/** done = 已过的阶段；current = 当前阶段；todo = 还没到 */
const stateOf = (index: number): 'done' | 'current' | 'todo' => {
  if (index < currentStep.value) return 'done'
  return index === currentStep.value ? 'current' : 'todo'
}

const railSteps = computed<ProgressDotStep[]>(() => allStages.value.map((stage, index) => ({
  key: String(stage.id),
  label: stage.stage_name,
  state: stateOf(index),
  clickable: canClickStage(index),
})))

const segments = computed<StageSegment[]>(() => allStages.value.map((stage, index) => ({
  key: stage.id,
  label: stage.stage_name,
  percent: `${stage.win_probability}%`,
  state: stateOf(index),
  clickable: canClickStage(index),
})))

const handleStageSelect = (index: number): void => {
  const stage = allStages.value[index]
  if (stage === undefined) return
  void handleStageClick(stage, index)
}
</script>

<template>
  <!-- 电脑端抽屉：阶段色块条，下一段可点；推进请求进行中色块留在原地，只是暂时不可点 -->
  <template v-if="embedded && !isMobile">
    <StageSegments v-if="segments.length > 0" label="采购阶段进度" :steps="segments" @select="handleStageSelect" />
    <Skeleton v-else-if="loading" class="h-control w-full rounded-md" aria-label="采购阶段加载中" />
    <div v-else class="flex min-h-control items-center justify-between gap-space-3 text-control-sm text-muted-foreground" role="status">
      <span>{{ loadFailed ? '采购阶段加载失败' : '还没有采购阶段' }}</span>
      <Button v-if="loadFailed" type="button" variant="outline" size="sm" class="bg-card" aria-label="重试加载采购阶段" @click="fetchStages">重试</Button>
    </div>
  </template>

  <!-- 手机：沿用流程轨 ProgressDots；下一步可点（整步是按钮） -->
  <ProgressDots
    v-else-if="embedded && !loading && allStages.length > 0"
    class="px-2"
    label="采购阶段进度"
    :steps="railSteps"
    @select="handleStageSelect"
  />

  <component
    :is="Card"
    v-else-if="!embedded && !loading && allStages.length > 0"
    class="stage-card"
  >
    <CardContent :class="embedded ? 'p-0' : 'p-4'">
      <Stepper
        :model-value="currentStep + 1"
        class="flex w-full gap-2"
        orientation="horizontal"
      >
        <StepperItem
          v-for="(stage, index) in allStages"
          :key="stage.id"
          :step="index + 1"
          class="flex-1"
          :class="canClickStage(index) ? 'cursor-pointer' : 'cursor-default opacity-70'"
          @click="handleStageClick(stage, index)"
        >
          <!-- 官方样式：竖向分布 -->
          <div class="flex flex-col items-center gap-2">
            <!-- StepperIndicator：显示百分比 -->
            <StepperIndicator
              class="w-10 h-10 rounded-full flex items-center justify-center text-sm font-semibold data-[state=active]:bg-brand data-[state=completed]:bg-success data-[state=inactive]:bg-muted"
            >
              {{ stage.win_probability }}%
            </StepperIndicator>

            <!-- StepperTitle：显示步骤名称 -->
            <StepperTitle class="text-xs font-medium text-center text-foreground">
              {{ stage.stage_name }}
            </StepperTitle>
          </div>

          <!-- StepperSeparator：横线连接 -->
          <StepperSeparator
            v-if="index < allStages.length - 1"
            class="h-0.5 flex-1 mt-5 data-[state=active]:bg-brand data-[state=completed]:bg-success data-[state=inactive]:bg-muted"
          />
        </StepperItem>
      </Stepper>
    </CardContent>
  </component>
</template>

<style scoped lang="scss">

.stage-card {
  background: hsl(var(--card));
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-1);
}
</style>
