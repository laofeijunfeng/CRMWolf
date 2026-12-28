<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Check, Info, Loader2, Plus, X } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { dashboardApi } from '@/api/dashboard'
import type { DashboardSummaryResponse } from '@/schemas/dashboard'
import type { ChartDashboardSaveSpec } from '@/types/agentUi'
import { cloneWidgetConfig } from '@/utils/dashboardLayout'

interface Props {
  spec: ChartDashboardSaveSpec
  disabled?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  disabled: false,
})

const emit = defineEmits<{
  saved: [payload: { dashboardId: string; dashboardName: string }]
}>()

const router = useRouter()

const open = ref<boolean>(false)
const chartTitle = ref<string>(props.spec.default_title)
const boards = ref<DashboardSummaryResponse[]>([])
const boardsLoading = ref<boolean>(false)
const boardsError = ref<string | null>(null)
const selectedBoardId = ref<string | null>(null)
const creatingNewBoard = ref<boolean>(false)
const newBoardName = ref<string>('')
const submitting = ref<boolean>(false)
const saveError = ref<string | null>(null)

const editableBoards = computed<DashboardSummaryResponse[]>(() =>
  boards.value.filter(
    (b) => !b.is_system_preset && (b.effective_access === 'edit' || b.effective_access === 'manage'),
  ),
)

const canConfirm = computed<boolean>(() => {
  if (!props.spec.saveable || props.spec.config == null) return false
  if (chartTitle.value.trim() === '') return false
  if (creatingNewBoard.value) {
    return newBoardName.value.trim() !== ''
  }
  return selectedBoardId.value !== null && editableBoards.value.some((b) => b.public_id === selectedBoardId.value)
})

async function loadEditableBoards(): Promise<void> {
  boardsLoading.value = true
  boardsError.value = null
  try {
    const res = await dashboardApi.listDashboards({ skipErrorNotification: true })
    boards.value = res.items
    const editable = editableBoards.value
    if (editable.length === 0) {
      selectedBoardId.value = null
      creatingNewBoard.value = true
    } else {
      creatingNewBoard.value = false
      const stillValid = editable.some((b) => b.public_id === selectedBoardId.value)
      if (!stillValid) {
        selectedBoardId.value = editable[0]?.public_id ?? null
      }
    }
  } catch {
    boardsError.value = '加载看板列表失败，请重试'
  } finally {
    boardsLoading.value = false
  }
}

watch(open, (isOpen) => {
  if (!isOpen) return
  chartTitle.value = props.spec.default_title
  saveError.value = null
  newBoardName.value = ''
  if (props.spec.saveable) {
    void loadEditableBoards()
  }
})

function selectBoard(publicId: string): void {
  creatingNewBoard.value = false
  selectedBoardId.value = publicId
  saveError.value = null
}

function startCreatingBoard(): void {
  creatingNewBoard.value = true
  saveError.value = null
}

function navigateToBoard(boardId: string): void {
  const target = `/dashboards/${boardId}`
  if (router != null && typeof router.push === 'function') {
    void router.push(target)
  }
}

async function handleConfirmSave(): Promise<void> {
  if (submitting.value || !canConfirm.value) return
  const config = props.spec.config
  if (config == null) return

  submitting.value = true
  saveError.value = null
  try {
    let targetBoardId = selectedBoardId.value
    let targetBoardName =
      editableBoards.value.find((b) => b.public_id === targetBoardId)?.name ?? ''

    if (creatingNewBoard.value) {
      const created = await dashboardApi.createDashboard({
        name: newBoardName.value.trim(),
        pin: true,
      })
      targetBoardId = created.public_id
      targetBoardName = created.name
      boards.value = [created, ...boards.value]
      selectedBoardId.value = created.public_id
      creatingNewBoard.value = false
      newBoardName.value = ''
    }

    if (targetBoardId === null) {
      saveError.value = '请选择目标看板'
      return
    }

    const trimmedTitle = chartTitle.value.trim()
    await dashboardApi.createWidget(targetBoardId, {
      title: trimmedTitle,
      widget_kind: config.chart_type === 'kpi' ? 'kpi' : 'chart',
      chart_type: config.chart_type,
      config: cloneWidgetConfig(config),
    })

    open.value = false
    emit('saved', { dashboardId: targetBoardId, dashboardName: targetBoardName })
    const boardIdForToast = targetBoardId
    toast.success(`已保存到「${targetBoardName}」`, {
      action: {
        label: '查看看板',
        onClick: () => {
          navigateToBoard(boardIdForToast)
        },
      },
    })
  } catch {
    saveError.value = '保存失败，请检查权限或稍后重试'
    toast.error('保存到看板失败，请重试')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <Popover v-model:open="open">
    <PopoverTrigger as-child>
      <button
        v-if="spec.saveable"
        type="button"
        class="inline-flex h-control-sm shrink-0 items-center gap-1 rounded-pill bg-brand/10 px-space-3 text-caption font-medium text-brand transition-colors hover:bg-brand/15 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 disabled:pointer-events-none disabled:opacity-50"
        :disabled="disabled"
        data-testid="chart-save-to-board-trigger"
      >
        保存到看板
      </button>
      <button
        v-else
        type="button"
        class="inline-flex h-control-sm shrink-0 items-center gap-1 rounded-pill border border-hairline bg-muted/50 px-space-3 text-caption font-medium text-muted-foreground transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 disabled:pointer-events-none disabled:opacity-50"
        :disabled="disabled"
        data-testid="chart-save-disabled-trigger"
      >
        <Info class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span>暂不支持保存</span>
      </button>
    </PopoverTrigger>

    <!-- Saveable Popover (Design PNG 5, Q1=A, Q4=A) -->
    <PopoverContent
      v-if="spec.saveable"
      align="end"
      :side-offset="8"
      :collision-padding="16"
      class="w-popover-sm p-space-4"
      data-testid="chart-save-to-board-popover"
    >
      <div class="flex flex-col gap-space-3">
        <!-- Popover header -->
        <div class="flex items-center justify-between gap-space-2">
          <h4 class="m-0 text-body font-semibold text-foreground">保存到看板</h4>
          <button
            type="button"
            class="inline-flex h-6 w-6 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-wash-hover hover:text-foreground"
            aria-label="关闭保存到看板"
            @click="open = false"
          >
            <X class="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <!-- Editable chart title -->
        <Input
          v-model="chartTitle"
          maxlength="120"
          placeholder="输入图表标题"
          class="h-control-lg rounded-md text-body"
          data-testid="save-popover-title-input"
        />

        <!-- Editable boards list -->
        <div v-if="boardsLoading" class="flex flex-col gap-space-2">
          <Skeleton class="h-10 rounded-md" />
          <Skeleton class="h-10 rounded-md" />
        </div>

        <div
          v-else-if="boardsError !== null"
          class="flex items-center justify-between gap-space-2 rounded-md border border-hairline bg-surface-inset px-space-3 py-space-2 text-caption text-destructive"
        >
          <span>{{ boardsError }}</span>
          <button
            type="button"
            class="shrink-0 font-medium text-brand hover:underline"
            @click="loadEditableBoards"
          >
            重试
          </button>
        </div>

        <template v-else>
          <div
            v-if="editableBoards.length > 0"
            class="flex max-h-48 flex-col gap-space-1.5 overflow-y-auto"
            role="radiogroup"
            aria-label="选择目标看板"
          >
            <button
              v-for="board in editableBoards"
              :key="board.public_id"
              type="button"
              role="radio"
              :aria-checked="!creatingNewBoard && selectedBoardId === board.public_id"
              class="flex w-full items-center justify-between gap-space-2 rounded-md border px-space-3 py-2.5 text-left text-body transition-colors"
              :class="
                !creatingNewBoard && selectedBoardId === board.public_id
                  ? 'border-brand bg-brand/5 font-medium text-brand'
                  : 'border-hairline bg-card text-foreground hover:bg-wash-hover'
              "
              data-testid="save-popover-board-item"
              :data-board-id="board.public_id"
              @click="selectBoard(board.public_id)"
            >
              <span class="flex min-w-0 items-center gap-1.5">
                <Check
                  v-if="!creatingNewBoard && selectedBoardId === board.public_id"
                  class="h-3.5 w-3.5 shrink-0 text-brand"
                  aria-hidden="true"
                />
                <span class="truncate">{{ board.name }}</span>
              </span>
              <span class="shrink-0 text-caption tabular-nums text-muted-foreground">
                {{ board.widget_count }} 张
              </span>
            </button>
          </div>

          <!-- Inline "+ 新建个人看板" (Q1=A auto-expands when 0 editable boards; Q4=A single-step create & save) -->
          <div v-if="creatingNewBoard" class="flex flex-col gap-1.5">
            <Input
              v-model="newBoardName"
              maxlength="80"
              placeholder="输入新个人看板名称"
              class="h-control-lg rounded-md border-brand/60 text-body"
              data-testid="save-popover-new-board-input"
              @keydown.enter.prevent="handleConfirmSave"
            />
            <p class="m-0 text-caption text-muted-foreground">
              新建后仅自己可见，点击「确认保存」一步建板并存入图表
            </p>
          </div>

          <button
            v-else
            type="button"
            class="flex w-full items-center gap-1.5 rounded-md border border-dashed border-hairline px-space-3 py-2.5 text-left text-body font-medium text-brand transition-colors hover:border-brand/50 hover:bg-brand/5"
            data-testid="save-popover-new-board-btn"
            @click="startCreatingBoard"
          >
            <Plus class="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>新建个人看板</span>
          </button>
        </template>

        <!-- Save failure feedback (preserves title & selection) -->
        <p
          v-if="saveError !== null"
          class="m-0 text-caption text-destructive"
          role="alert"
          data-testid="save-popover-error"
        >
          {{ saveError }}
        </p>

        <!-- Popover footer buttons (Design PNG 5) -->
        <div class="flex items-center justify-end gap-space-2 pt-space-1">
          <Button
            type="button"
            variant="outline"
            size="sm"
            class="h-control rounded-pill px-space-4"
            :disabled="submitting"
            @click="open = false"
          >
            取消
          </Button>
          <Button
            type="button"
            size="sm"
            class="h-control rounded-pill px-space-4"
            :disabled="!canConfirm || submitting"
            data-testid="save-popover-confirm-btn"
            @click="handleConfirmSave"
          >
            <Loader2 v-if="submitting" class="mr-1 h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            <span>{{ submitting ? '保存中…' : '确认保存' }}</span>
          </Button>
        </div>
      </div>
    </PopoverContent>

    <!-- Unsaveable explanation popover -->
    <PopoverContent
      v-else
      align="end"
      :side-offset="8"
      :collision-padding="16"
      class="w-popover-sm p-space-3"
      data-testid="chart-save-disabled-popover"
    >
      <div class="flex flex-col gap-1.5">
        <div class="flex items-center justify-between gap-space-2">
          <span class="text-caption font-semibold text-foreground">暂不支持保存到看板</span>
          <button
            type="button"
            class="inline-flex h-5 w-5 items-center justify-center rounded-md text-muted-foreground hover:bg-wash-hover hover:text-foreground"
            aria-label="关闭说明"
            @click="open = false"
          >
            <X class="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
        <p class="m-0 text-caption text-muted-foreground" data-testid="chart-save-disabled-reason">
          {{ spec.disabled_reason ?? '该图表包含暂不支持实时重算的条件，暂无法保存为看板卡片。' }}
        </p>
      </div>
    </PopoverContent>
  </Popover>
</template>
