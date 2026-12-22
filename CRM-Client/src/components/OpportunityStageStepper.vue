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

const loading = ref(false)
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
  try {
    const data = await procurementApi.getOpportunityProcurementStages(props.opportunityId)
    allStages.value = data
    emitStageStatus()
  } catch (error) {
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

const handleStageKeydown = (event: KeyboardEvent, stage: OpportunityProcurementStageInfo, index: number): void => {
  if (event.key !== 'Enter' && event.key !== ' ') return
  event.preventDefault()
  void handleStageClick(stage, index)
}
</script>

<template>
  <!-- 嵌入纸面抽屉（v2 图 72 / 77）：一根细轨——10px 节点 + 12px 阶段名，已过的是黑色，当前是品牌色，没到的是空心 -->
  <ol v-if="embedded && !loading && allStages.length > 0" class="stage-rail" aria-label="采购阶段进度">
    <template v-for="(stage, index) in allStages" :key="stage.id">
      <li
        class="stage-rail__step"
        :class="[`stage-rail__step--${stateOf(index)}`, { 'is-clickable': canClickStage(index) }]"
        :aria-current="stateOf(index) === 'current' ? 'step' : undefined"
        :tabindex="canClickStage(index) ? 0 : undefined"
        :aria-label="`${stage.stage_name}${stateOf(index) === 'current' ? '（当前）' : ''}${canClickStage(index) ? '，点击推进到这一阶段' : ''}`"
        @click="handleStageClick(stage, index)"
        @keydown="handleStageKeydown($event, stage, index)"
      >
        <span class="stage-rail__dot" aria-hidden="true" />
        <span class="stage-rail__label">{{ stage.stage_name }}</span>
      </li>
      <li v-if="index < allStages.length - 1" class="stage-rail__link" :class="{ 'is-done': index < currentStep }" aria-hidden="true" />
    </template>
  </ol>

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

.stage-rail {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  // 上下对称：圆点和阶段名在细轨里居中
  padding: 4px 8px;
  list-style: none;
}

.stage-rail__step {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 8px;
  min-width: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);

  &.is-clickable {
    cursor: pointer;

    &:hover .stage-rail__label {
      color: hsl(var(--foreground));
    }

    &:focus-visible {
      outline: 2px solid hsl(var(--ring));
      outline-offset: 2px;
      border-radius: var(--radius-sm);
    }
  }
}

.stage-rail__dot {
  flex: none;
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: hsl(var(--card));
  border: 1px solid hsl(var(--muted-foreground));
}

.stage-rail__label {
  white-space: nowrap;
}

.stage-rail__step--done .stage-rail__dot {
  background: hsl(var(--foreground));
  border-color: hsl(var(--foreground));
}

.stage-rail__step--current .stage-rail__dot {
  background: hsl(var(--brand));
  border-color: hsl(var(--brand));
  box-shadow: 0 0 0 3px hsl(var(--brand) / 0.18);
}

.stage-rail__step--current .stage-rail__label {
  color: hsl(var(--foreground));
  font-weight: 600;
}

.stage-rail__link {
  flex: 1 1 0;
  min-width: 16px;
  height: 2px;
  background: hsl(var(--border));
}

.stage-rail__link.is-done {
  background: hsl(var(--foreground));
}

</style>
