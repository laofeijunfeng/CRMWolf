<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  ArrowLeft,
  Copy,
  Inbox,
  MoreHorizontal,
  Pencil,
  Pin,
  Plus,
  SearchX,
  Share2,
  Sparkles,
  Trash2,
} from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import { Skeleton } from '@/components/ui/skeleton'
import {
  DataTableSearch,
  ErrorState,
  InputField,
  PersonAvatar,
  TableToolbarButton,
  TopBarTabs,
} from '@/components/crmwolf'
import DashboardShareDialog from './DashboardShareDialog.vue'
import type { DashboardSummaryResponse } from '@/schemas/dashboard'
import type { TabItem } from '@/stores/header'
import { useDashboardStore } from '@/stores/dashboard'
import { useUserStore } from '@/stores/user'
import { useDialogCloseGuard } from '@/composables/useDialogCloseGuard'
import { confirmDelete } from '@/utils/confirmDialog'
import { toast } from 'vue-sonner'

interface Props {
  activeBoardId?: string | null
}

const props = withDefaults(defineProps<Props>(), {
  activeBoardId: null,
})

const emit = defineEmits<{
  'open-board': [publicId: string]
  back: []
}>()

const dashboardStore = useDashboardStore()
const userStore = useUserStore()

type DirectoryTab = 'all' | 'pinned' | 'mine' | 'preset'

const activeTab = ref<DirectoryTab>('all')
const searchQuery = ref<string>('')
const listError = ref<string | null>(null)

const DIRECTORY_TABS: TabItem[] = [
  { key: 'all', label: '全部看板', viewKind: 'built-in' },
  { key: 'pinned', label: '已置顶', viewKind: 'built-in' },
  { key: 'mine', label: '我创建的', viewKind: 'built-in' },
  { key: 'preset', label: '系统预置', viewKind: 'built-in' },
]

// 280ms delayed skeleton to avoid fast-fetch flash
const SKELETON_DELAY_MS = 280
const showListSkeleton = ref(false)
let skeletonTimer: ReturnType<typeof setTimeout> | null = null

const isInitialListLoading = computed<boolean>(
  () => dashboardStore.listLoading && dashboardStore.allDashboards.length === 0,
)

watch(
  isInitialListLoading,
  (loading) => {
    if (skeletonTimer !== null) {
      clearTimeout(skeletonTimer)
      skeletonTimer = null
    }
    if (!loading) {
      showListSkeleton.value = false
      return
    }
    skeletonTimer = setTimeout(() => {
      skeletonTimer = null
      if (isInitialListLoading.value) {
        showListSkeleton.value = true
      }
    }, SKELETON_DELAY_MS)
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  if (skeletonTimer !== null) {
    clearTimeout(skeletonTimer)
    skeletonTimer = null
  }
})

async function loadDirectoryBoards(): Promise<void> {
  listError.value = null
  try {
    await dashboardStore.loadDashboards()
  } catch (err) {
    listError.value = err instanceof Error ? err.message : '加载看板列表失败，请重试'
  }
}

onMounted(() => {
  if (dashboardStore.allDashboards.length === 0 && !dashboardStore.listLoading) {
    void loadDirectoryBoards()
  }
})

// Create dialog + unsaved close guard
const createOpen = ref(false)
const createMode = ref<'blank' | 'template'>('blank')
const newBoardName = ref('')
const initialCreateName = ref('')
const newBoardDesc = ref('')
const selectedPresetKey = ref<string>('executive')
const creating = ref(false)

const isCreateDirty = computed<boolean>(
  () =>
    createOpen.value &&
    (newBoardName.value.trim() !== initialCreateName.value.trim() || newBoardDesc.value.trim() !== ''),
)

const createDialogGuard = useDialogCloseGuard({
  isDirty: isCreateDirty,
  submitting: creating,
  emitOpen: (nextOpen) => {
    createOpen.value = nextOpen
  },
})

// Rename dialog + unsaved close guard
const renameTarget = ref<DashboardSummaryResponse | null>(null)
const renameName = ref('')
const renaming = ref(false)

const isRenameDirty = computed<boolean>(
  () =>
    renameTarget.value !== null &&
    renameName.value.trim() !== renameTarget.value.name.trim(),
)

const renameDialogGuard = useDialogCloseGuard({
  isDirty: isRenameDirty,
  submitting: renaming,
  emitOpen: (nextOpen) => {
    if (!nextOpen) {
      renameTarget.value = null
    }
  },
})

const shareTarget = ref<DashboardSummaryResponse | null>(null)
const shareOpen = computed<boolean>({
  get: () => shareTarget.value !== null,
  set: (v) => {
    if (!v) shareTarget.value = null
  },
})

const currentUserId = computed<number | null>(() => userStore.userInfo?.id ?? null)

const presetBoards = computed<DashboardSummaryResponse[]>(() =>
  dashboardStore.allDashboards.filter((b) => b.is_system_preset),
)

const hasSearchKeyword = computed<boolean>(() => searchQuery.value.trim() !== '')

const filteredBoards = computed<DashboardSummaryResponse[]>(() => {
  const q = searchQuery.value.trim().toLowerCase()
  return dashboardStore.allDashboards.filter((board) => {
    if (activeTab.value === 'pinned' && !board.is_pinned) return false
    if (activeTab.value === 'preset' && !board.is_system_preset) return false
    if (
      activeTab.value === 'mine' &&
      (board.is_system_preset || (!board.is_owner && board.owner_id !== currentUserId.value))
    ) {
      return false
    }
    if (q !== '') {
      const hay = `${board.name} ${board.description ?? ''} ${board.owner_name}`.toLowerCase()
      if (!hay.includes(q)) return false
    }
    return true
  })
})

function scopeSummary(board: DashboardSummaryResponse): string {
  if (board.is_system_preset) return '团队只读'
  if (board.share_summary !== '') return board.share_summary
  if (board.team_access === 'edit') return '团队可编辑'
  if (board.team_access === 'view') return '团队只读'
  if (board.effective_access === 'manage' && board.is_owner) {
    return '仅本人 / 指定成员'
  }
  return board.effective_access === 'edit' ? '共享可编辑' : '共享只读'
}

function previewVariant(board: DashboardSummaryResponse): 'bars' | 'horizontal' | 'dynamic' | 'line' | 'mixed' {
  if (board.preset_key === 'executive') return 'bars'
  if (board.preset_key === 'sales_process') return 'horizontal'
  if (board.preset_key === 'my_workspace') return 'dynamic'
  if (board.preset_key === 'finance') return 'line'
  return 'mixed'
}

function openCreateDialog(mode: 'blank' | 'template'): void {
  createMode.value = mode
  if (mode === 'template') {
    const firstPreset = presetBoards.value[0]
    selectedPresetKey.value = firstPreset?.preset_key ?? 'executive'
    newBoardName.value = firstPreset !== undefined ? `${firstPreset.name}（副本）` : '自定义看板'
  } else {
    newBoardName.value = ''
  }
  initialCreateName.value = newBoardName.value
  newBoardDesc.value = ''
  createDialogGuard.reset()
  createOpen.value = true
}

function handleSelectPresetForCopy(preset: DashboardSummaryResponse): void {
  if (preset.preset_key === null) return
  selectedPresetKey.value = preset.preset_key
  newBoardName.value = `${preset.name}（副本）`
}

async function handleCreateSubmit(): Promise<void> {
  const name = newBoardName.value.trim()
  if (name === '' || creating.value) return
  creating.value = true
  try {
    const created = await dashboardStore.createDashboard({
      name,
      description: newBoardDesc.value.trim() || null,
      source_preset_key: createMode.value === 'template' ? selectedPresetKey.value : null,
      pin: true,
    })
    createDialogGuard.approveClose()
    createOpen.value = false
    toast.success(`已创建看板「${created.name}」`)
    emit('open-board', created.public_id)
  } catch {
    toast.error('创建看板失败，请重试')
  } finally {
    creating.value = false
  }
}

async function handleTogglePin(board: DashboardSummaryResponse): Promise<void> {
  try {
    await dashboardStore.togglePin(board.public_id, !board.is_pinned)
    toast.success(board.is_pinned ? '已取消置顶' : '已置顶到顶部栏')
  } catch {
    toast.error('更新置顶状态失败')
  }
}

async function handleCopyBoard(board: DashboardSummaryResponse): Promise<void> {
  try {
    const created = await dashboardStore.createDashboard({
      name: `${board.name}（副本）`,
      source_dashboard_id: board.public_id,
      pin: true,
    })
    toast.success(`已复制为「${created.name}」`)
    emit('open-board', created.public_id)
  } catch {
    toast.error('复制看板失败')
  }
}

function openRenameDialog(board: DashboardSummaryResponse): void {
  renameTarget.value = board
  renameName.value = board.name
  renameDialogGuard.reset()
}

async function handleRenameSubmit(): Promise<void> {
  if (renameTarget.value === null || renaming.value) return
  const trimmed = renameName.value.trim()
  if (trimmed === '') return
  renaming.value = true
  try {
    await dashboardStore.updateDashboard(renameTarget.value.public_id, { name: trimmed })
    toast.success('看板名称已更新')
    renameDialogGuard.approveClose()
    renameTarget.value = null
  } catch {
    toast.error('重命名失败')
  } finally {
    renaming.value = false
  }
}

async function handleDeleteBoard(board: DashboardSummaryResponse): Promise<void> {
  const confirmed = await confirmDelete(`看板「${board.name}」`)
  if (!confirmed) return
  try {
    await dashboardStore.deleteDashboard(board.public_id)
    toast.success('已删除看板')
  } catch {
    toast.error('删除看板失败')
  }
}
</script>

<template>
  <div class="flex flex-col gap-space-4" data-testid="dashboard-directory-view">
    <!-- 顶部目录工具栏 -->
    <div class="flex min-h-control flex-wrap items-center justify-between gap-space-4">
      <div class="flex min-w-0 flex-1 items-center gap-space-2">
        <TableToolbarButton
          icon-only
          tooltip="返回看板"
          aria-label="返回看板"
          data-testid="directory-back-btn"
          @click="emit('back')"
        >
          <ArrowLeft class="size-icon-sm" aria-hidden="true" />
        </TableToolbarButton>

        <TopBarTabs
          :tabs="DIRECTORY_TABS"
          :active-tab="activeTab"
          :show-custom-menu="false"
          :can-add-view="false"
          class="min-w-0"
          @change="(key) => { activeTab = key as DirectoryTab }"
        />
      </div>

      <div class="flex shrink-0 items-center gap-control">
        <DataTableSearch
          v-model="searchQuery"
          placeholder="搜索看板名称…"
          data-testid="directory-search-input"
          @search="(val) => { searchQuery = val }"
          @clear="() => { searchQuery = '' }"
        />

        <TableToolbarButton
          icon-only
          tooltip="从模板新建"
          aria-label="从模板新建"
          data-testid="directory-new-from-template-btn"
          @click="openCreateDialog('template')"
        >
          <Sparkles class="size-icon-sm" aria-hidden="true" />
        </TableToolbarButton>

        <span class="directory-toolbar-divider" aria-hidden="true" />

        <Button
          type="button"
          size="sm"
          class="h-8 gap-space-1 px-space-4 text-caption font-medium shadow-1"
          data-testid="directory-new-blank-btn"
          @click="openCreateDialog('blank')"
        >
          <Plus class="size-icon-sm" aria-hidden="true" />
          新建看板
        </Button>
      </div>
    </div>

    <!-- 骨架屏（280ms 延迟防闪） -->
    <div v-if="showListSkeleton" class="grid grid-cols-1 gap-space-4 md:grid-cols-2">
      <Skeleton v-for="i in 4" :key="i" class="h-48 rounded-xl" />
    </div>

    <!-- 错误状态 -->
    <ErrorState
      v-else-if="listError !== null && dashboardStore.allDashboards.length === 0"
      title="加载看板目录失败"
      :description="listError"
    >
      <template #action>
        <Button type="button" size="sm" @click="loadDirectoryBoards">
          重新加载
        </Button>
      </template>
    </ErrorState>

    <!-- 空状态 -->
    <Empty
      v-else-if="!isInitialListLoading && filteredBoards.length === 0"
      variant="dashed"
      class="rounded-xl border-hairline bg-card py-16"
    >
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <SearchX v-if="hasSearchKeyword" aria-hidden="true" />
          <Inbox v-else aria-hidden="true" />
        </EmptyMedia>
        <EmptyTitle>
          {{ hasSearchKeyword ? '未找到匹配的看板' : '暂无符合条件的看板' }}
        </EmptyTitle>
        <EmptyDescription>
          {{
            hasSearchKeyword
              ? '尝试调整搜索关键词，或清空搜索条件查看全部看板。'
              : '你可以新建空白看板，或从系统预置模板快速复制改造。'
          }}
        </EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        <div class="flex items-center gap-space-2">
          <Button
            v-if="hasSearchKeyword"
            type="button"
            variant="outline"
            size="sm"
            @click="searchQuery = ''"
          >
            清空搜索
          </Button>
          <template v-else>
            <Button type="button" variant="outline" size="sm" @click="openCreateDialog('template')">
              从模板新建
            </Button>
            <Button type="button" size="sm" @click="openCreateDialog('blank')">
              新建看板
            </Button>
          </template>
        </div>
      </EmptyContent>
    </Empty>

    <!-- 2 列看板卡片网格 -->
    <div v-else-if="filteredBoards.length > 0" class="grid grid-cols-1 gap-space-4 md:grid-cols-2">
      <article
        v-for="board in filteredBoards"
        :key="board.public_id"
        class="group relative flex flex-col gap-space-3 rounded-xl border bg-card p-space-4 shadow-1 transition-[box-shadow,border-color] hover:shadow-2"
        :class="
          props.activeBoardId === board.public_id
            ? 'border-brand/60 ring-1 ring-brand/20'
            : 'border-hairline hover:border-brand/30'
        "
        :data-testid="`directory-board-card-${board.public_id}`"
      >
        <!-- 卡片头部：名称 + 置顶状态 + 菜单 -->
        <div class="flex items-center justify-between gap-space-2">
          <div class="min-w-0">
            <h3 class="m-0 min-w-0">
              <button
                type="button"
                class="block w-full truncate text-left text-body font-semibold text-foreground after:absolute after:inset-0 after:rounded-xl"
                @click="emit('open-board', board.public_id)"
              >
                {{ board.name }}
              </button>
            </h3>
            <p v-if="board.description" class="truncate text-caption text-muted-foreground">
              {{ board.description }}
            </p>
          </div>

          <div class="relative z-10 flex shrink-0 items-center gap-space-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              class="h-control-sm px-space-2 text-caption font-medium"
              :class="
                board.is_pinned
                  ? 'tone-surface text-tone-brand'
                  : 'text-muted-foreground hover:bg-wash-hover hover:text-foreground'
              "
              :data-tone="board.is_pinned ? 'brand' : undefined"
              :aria-pressed="board.is_pinned"
              :data-testid="`directory-pin-btn-${board.public_id}`"
              @click="handleTogglePin(board)"
            >
              <Pin class="size-icon-sm" aria-hidden="true" />
              {{ board.is_pinned ? '已置顶' : '置顶' }}
            </Button>

            <DropdownMenu>
              <DropdownMenuTrigger as-child>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  class="text-muted-foreground hover:text-foreground"
                  :aria-label="`${board.name} 更多操作`"
                >
                  <MoreHorizontal class="size-icon-sm" aria-hidden="true" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" class="min-w-menu">
                <DropdownMenuItem @select="handleCopyBoard(board)">
                  <Copy class="size-icon-sm" aria-hidden="true" />
                  复制副本
                </DropdownMenuItem>
                <DropdownMenuItem v-if="board.effective_access === 'manage'" @select="shareTarget = board">
                  <Share2 class="size-icon-sm" aria-hidden="true" />
                  共享设置
                </DropdownMenuItem>
                <DropdownMenuItem
                  v-if="(board.effective_access === 'edit' || board.effective_access === 'manage') && !board.is_system_preset"
                  @select="openRenameDialog(board)"
                >
                  <Pencil class="size-icon-sm" aria-hidden="true" />
                  重命名
                </DropdownMenuItem>
                <template v-if="board.effective_access === 'manage' && !board.is_system_preset">
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    class="text-tone-danger focus:text-tone-danger"
                    @select="handleDeleteBoard(board)"
                  >
                    <Trash2 class="size-icon-sm" aria-hidden="true" />
                    删除看板
                  </DropdownMenuItem>
                </template>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>

        <!-- 轻量视觉缩略图区 -->
        <div class="flex h-24 items-center justify-center rounded-lg bg-surface-inset px-space-4">
          <!-- 柱状块预览（管理层总览） -->
          <div v-if="previewVariant(board) === 'bars'" class="flex h-14 w-full items-end gap-space-2">
            <span class="h-7 flex-1 rounded-md bg-[hsl(var(--chart-1))]" />
            <span class="h-10 flex-1 rounded-md bg-[hsl(var(--chart-1))]" />
            <span class="h-14 flex-1 rounded-md bg-[hsl(var(--chart-2))]" />
            <span class="h-12 flex-1 rounded-md bg-[hsl(var(--chart-1))]" />
            <span class="h-10 flex-1 rounded-md bg-[hsl(var(--chart-3))]" />
          </div>

          <!-- 横向漏斗条预览（销售过程） -->
          <div v-else-if="previewVariant(board) === 'horizontal'" class="flex w-full flex-col gap-space-2">
            <span class="h-2.5 w-11/12 rounded-pill bg-[hsl(var(--chart-1))]" />
            <span class="h-2.5 w-8/12 rounded-pill bg-[hsl(var(--chart-4))]" />
            <span class="h-2.5 w-5/12 rounded-pill bg-[hsl(var(--chart-2))]" />
          </div>

          <!-- 动态视角预览（我的工作台） -->
          <div v-else-if="previewVariant(board) === 'dynamic'" class="flex w-full items-center justify-between">
            <span class="inline-flex items-center rounded-pill bg-card px-space-3 py-space-1 text-caption font-medium text-muted-foreground shadow-1">
              动态：当前登录人
            </span>
            <span class="text-title font-semibold tabular-nums text-foreground">
              {{ board.widget_count }} 指标
            </span>
          </div>

          <!-- 折线走势预览（财务回款） -->
          <svg
            v-else-if="previewVariant(board) === 'line'"
            viewBox="0 0 240 56"
            class="h-14 w-full"
            aria-hidden="true"
          >
            <polyline
              fill="none"
              stroke="hsl(var(--chart-3))"
              stroke-width="2.5"
              stroke-linecap="round"
              stroke-linejoin="round"
              points="16,42 74,34 128,36 178,24 224,14"
            />
          </svg>

          <!-- 自定义看板通用预览 -->
          <div v-else class="flex h-12 w-full items-end gap-space-2">
            <span class="h-6 flex-1 rounded-md bg-[hsl(var(--chart-1))]/80" />
            <span class="h-9 flex-1 rounded-md bg-[hsl(var(--chart-1))]" />
            <span class="h-7 flex-1 rounded-md bg-[hsl(var(--chart-2))]/80" />
            <span class="h-11 flex-1 rounded-md bg-[hsl(var(--chart-1))]" />
          </div>
        </div>

        <!-- 卡片底栏：图表数、权限范围、来源标签 -->
        <div class="flex items-center justify-between gap-space-2 text-caption text-muted-foreground">
          <span class="tabular-nums">{{ board.widget_count }} 张图表 · {{ scopeSummary(board) }}</span>
          <span v-if="board.is_system_preset">系统预置</span>
          <PersonAvatar
            v-else-if="board.owner_name"
            size="xs"
            :name="board.owner_name"
            :seed="board.owner_id"
          />
          <span v-else>自定义</span>
        </div>
      </article>
    </div>

    <!-- 新建看板 / 从模板新建弹窗 -->
    <Dialog :open="createOpen" @update:open="createDialogGuard.handleOpenChange">
      <DialogContent size="md" data-testid="directory-create-dialog">
        <DialogHeader>
          <DialogTitle>{{ createMode === 'template' ? '从预置模板新建看板' : '新建空白看板' }}</DialogTitle>
          <DialogDescription>
            {{
              createMode === 'template'
                ? '选择一个系统预置看板作为起点，复制后即可自由增删图表、调整布局与共享给团队。'
                : '创建一个专属空白画布，稍后可从模板库一键添加图表或自由配置。'
            }}
          </DialogDescription>
        </DialogHeader>

        <form class="flex flex-col gap-space-4 py-space-1" @submit.prevent="handleCreateSubmit">
          <div v-if="createMode === 'template' && presetBoards.length > 0" class="flex flex-col gap-space-2">
            <span class="text-caption font-medium text-foreground">选择预置模板</span>
            <div class="grid grid-cols-2 gap-space-2">
              <button
                v-for="preset in presetBoards"
                :key="preset.public_id"
                type="button"
                class="flex flex-col items-start gap-space-1 rounded-lg border px-space-3 py-space-2 text-left transition-colors"
                :class="
                  selectedPresetKey === preset.preset_key
                    ? 'tone-surface border-brand/30 text-tone-brand'
                    : 'border-hairline bg-card text-foreground hover:bg-wash-hover'
                "
                :data-tone="selectedPresetKey === preset.preset_key ? 'brand' : undefined"
                @click="handleSelectPresetForCopy(preset)"
              >
                <span class="text-caption font-semibold">{{ preset.name }}</span>
                <span class="text-caption tabular-nums text-muted-foreground">{{ preset.widget_count }} 张图表</span>
              </button>
            </div>
          </div>

          <InputField
            id="new-board-name"
            label="看板名称"
            :model-value="newBoardName"
            placeholder="例如：华东大区 Q4 复盘看板"
            maxlength="80"
            required
            data-testid="create-board-name-input"
            @update:model-value="(val) => { newBoardName = String(val) }"
          />

          <InputField
            id="new-board-desc"
            label="简介（选填）"
            :model-value="newBoardDesc"
            placeholder="简要说明看板关注的核心业务视角"
            maxlength="160"
            @update:model-value="(val) => { newBoardDesc = String(val) }"
          />

          <DialogFooter>
            <Button type="button" variant="outline" @click="createDialogGuard.requestClose()">
              取消
            </Button>
            <Button
              type="submit"
              :loading="creating"
              :disabled="newBoardName.trim() === ''"
              data-testid="create-board-submit-btn"
            >
              创建并进入
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>

    <!-- 重命名弹窗 -->
    <Dialog :open="renameTarget !== null" @update:open="renameDialogGuard.handleOpenChange">
      <DialogContent size="sm">
        <DialogHeader>
          <DialogTitle>重命名看板</DialogTitle>
          <DialogDescription>修改看板名称后，所有有权限查看的成员都会同步看到新名称。</DialogDescription>
        </DialogHeader>
        <form class="flex flex-col gap-space-4 py-space-1" @submit.prevent="handleRenameSubmit">
          <InputField
            id="rename-board-name"
            label="看板名称"
            :model-value="renameName"
            placeholder="输入新的看板名称"
            maxlength="80"
            required
            @update:model-value="(val) => { renameName = String(val) }"
          />
          <DialogFooter>
            <Button type="button" variant="outline" @click="renameDialogGuard.requestClose()">
              取消
            </Button>
            <Button
              type="submit"
              :loading="renaming"
              :disabled="renameName.trim() === ''"
            >
              保存
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>

    <!-- 共享设置弹窗 -->
    <DashboardShareDialog
      v-model:open="shareOpen"
      :dashboard-id="shareTarget?.public_id ?? null"
      :dashboard-name="shareTarget?.name ?? ''"
    />
  </div>
</template>

<style scoped>
.directory-toolbar-divider {
  width: 1px;
  height: 18px;
  margin: 0 4px;
  background: hsl(var(--border));
  flex-shrink: 0;
}
</style>
