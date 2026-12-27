<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  ArrowLeft,
  Copy,
  LayoutGrid,
  MoreHorizontal,
  Pencil,
  Pin,
  Plus,
  Search,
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
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import DashboardShareDialog from './DashboardShareDialog.vue'
import type { DashboardSummaryResponse } from '@/schemas/dashboard'
import { useDashboardStore } from '@/stores/dashboard'
import { useUserStore } from '@/stores/user'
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

const TABS: { key: DirectoryTab; label: string }[] = [
  { key: 'all', label: '全部看板' },
  { key: 'pinned', label: '已置顶' },
  { key: 'mine', label: '我创建的' },
  { key: 'preset', label: '系统预置' },
]

// Dialogs
const createOpen = ref(false)
const createMode = ref<'blank' | 'template'>('blank')
const newBoardName = ref('')
const newBoardDesc = ref('')
const selectedPresetKey = ref<string>('executive')
const creating = ref(false)

const renameTarget = ref<DashboardSummaryResponse | null>(null)
const renameName = ref('')
const renaming = ref(false)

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
  newBoardDesc.value = ''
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
}

async function handleRenameSubmit(): Promise<void> {
  if (renameTarget.value === null || renaming.value) return
  const trimmed = renameName.value.trim()
  if (trimmed === '') return
  renaming.value = true
  try {
    await dashboardStore.updateDashboard(renameTarget.value.public_id, { name: trimmed })
    toast.success('看板名称已更新')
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
  <div class="flex flex-col gap-space-5" data-testid="dashboard-directory-view">
    <!-- 顶部目录工具栏（对齐图 6） -->
    <div class="flex flex-wrap items-center justify-between gap-space-3">
      <div class="flex min-w-0 flex-wrap items-center gap-space-2.5">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          class="h-control-sm rounded-pill px-space-2.5 text-caption text-muted-foreground hover:text-foreground"
          data-testid="directory-back-btn"
          @click="emit('back')"
        >
          <ArrowLeft class="mr-1 h-3.5 w-3.5" aria-hidden="true" />
          返回看板
        </Button>

        <nav
          class="inline-flex items-center gap-0.5 rounded-pill bg-[var(--surface-segmented)] p-1"
          aria-label="看板分类筛选"
        >
          <button
            v-for="tab in TABS"
            :key="tab.key"
            type="button"
            class="h-7 rounded-pill px-space-3 text-caption font-medium transition-all"
            :class="
              activeTab === tab.key
                ? 'bg-card text-foreground shadow-1'
                : 'text-muted-foreground hover:text-foreground'
            "
            :data-testid="`directory-tab-${tab.key}`"
            @click="activeTab = tab.key"
          >
            {{ tab.label }}
          </button>
        </nav>

        <div class="relative w-52">
          <Search
            class="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <Input
            v-model="searchQuery"
            placeholder="搜索看板名称..."
            class="h-control-sm rounded-pill bg-card pl-8 text-caption"
            data-testid="directory-search-input"
          />
        </div>
      </div>

      <div class="flex shrink-0 items-center gap-space-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          class="h-control-md rounded-pill bg-card px-space-4 text-caption font-medium"
          data-testid="directory-new-from-template-btn"
          @click="openCreateDialog('template')"
        >
          <Sparkles class="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
          从模板新建
        </Button>
        <Button
          type="button"
          size="sm"
          class="h-control-md rounded-pill px-space-4 text-caption font-medium"
          data-testid="directory-new-blank-btn"
          @click="openCreateDialog('blank')"
        >
          <Plus class="mr-1.5 h-4 w-4" aria-hidden="true" />
          新建看板
        </Button>
      </div>
    </div>

    <!-- 骨架屏 -->
    <div v-if="dashboardStore.listLoading && dashboardStore.allDashboards.length === 0" class="grid grid-cols-1 gap-space-4 md:grid-cols-2">
      <Skeleton v-for="i in 4" :key="i" class="h-48 rounded-xl" />
    </div>

    <!-- 空状态 -->
    <div
      v-else-if="filteredBoards.length === 0"
      class="flex flex-col items-center justify-center gap-space-3 rounded-xl border border-dashed border-hairline bg-card py-16 text-center"
    >
      <LayoutGrid class="h-8 w-8 text-muted-foreground/50" aria-hidden="true" />
      <p class="text-body font-medium text-foreground">暂无符合条件的看板</p>
      <p class="text-caption text-muted-foreground">你可以新建空白看板，或从系统预置模板快速复制改造</p>
      <div class="flex items-center gap-space-2 pt-space-1">
        <Button type="button" variant="outline" size="sm" class="rounded-pill" @click="openCreateDialog('template')">
          从模板新建
        </Button>
        <Button type="button" size="sm" class="rounded-pill" @click="openCreateDialog('blank')">
          新建看板
        </Button>
      </div>
    </div>

    <!-- 2 列看板卡片网格（对齐图 6） -->
    <div v-else class="grid grid-cols-1 gap-space-4 md:grid-cols-2">
      <article
        v-for="board in filteredBoards"
        :key="board.public_id"
        class="group flex cursor-pointer flex-col gap-space-3 rounded-xl border bg-card p-space-4 shadow-1 transition-all hover:shadow-2"
        :class="
          props.activeBoardId === board.public_id
            ? 'border-brand/60 ring-1 ring-brand/20'
            : 'border-hairline hover:border-brand/30'
        "
        :data-testid="`directory-board-card-${board.public_id}`"
        @click="emit('open-board', board.public_id)"
      >
        <!-- 卡片头部：名称 + 置顶状态 + 菜单 -->
        <div class="flex items-center justify-between gap-space-2">
          <div class="min-w-0">
            <h3 class="truncate text-body font-semibold text-foreground">{{ board.name }}</h3>
            <p v-if="board.description" class="truncate text-caption text-muted-foreground">
              {{ board.description }}
            </p>
          </div>

          <div class="flex shrink-0 items-center gap-space-1.5" @click.stop>
            <button
              type="button"
              class="inline-flex h-7 items-center gap-1 rounded-pill px-2.5 text-caption font-medium transition-colors"
              :class="
                board.is_pinned
                  ? 'bg-[var(--surface-tint-brand)] text-brand hover:bg-brand/15'
                  : 'text-muted-foreground hover:bg-[var(--surface-subtle)] hover:text-foreground'
              "
              :aria-pressed="board.is_pinned"
              :data-testid="`directory-pin-btn-${board.public_id}`"
              @click="handleTogglePin(board)"
            >
              <Pin class="h-3 w-3" aria-hidden="true" />
              {{ board.is_pinned ? '已置顶' : '置顶' }}
            </button>

            <DropdownMenu>
              <DropdownMenuTrigger as-child>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  class="h-7 w-7 rounded-lg text-muted-foreground hover:text-foreground"
                  :aria-label="`${board.name} 更多操作`"
                >
                  <MoreHorizontal class="h-4 w-4" aria-hidden="true" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" class="w-40">
                <DropdownMenuItem @select="handleCopyBoard(board)">
                  <Copy class="mr-2 h-3.5 w-3.5" aria-hidden="true" />
                  复制副本
                </DropdownMenuItem>
                <DropdownMenuItem v-if="board.effective_access === 'manage'" @select="shareTarget = board">
                  <Share2 class="mr-2 h-3.5 w-3.5" aria-hidden="true" />
                  共享设置
                </DropdownMenuItem>
                <DropdownMenuItem
                  v-if="(board.effective_access === 'edit' || board.effective_access === 'manage') && !board.is_system_preset"
                  @select="openRenameDialog(board)"
                >
                  <Pencil class="mr-2 h-3.5 w-3.5" aria-hidden="true" />
                  重命名
                </DropdownMenuItem>
                <template v-if="board.effective_access === 'manage' && !board.is_system_preset">
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    class="text-destructive focus:text-destructive"
                    @select="handleDeleteBoard(board)"
                  >
                    <Trash2 class="mr-2 h-3.5 w-3.5" aria-hidden="true" />
                    删除看板
                  </DropdownMenuItem>
                </template>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>

        <!-- 轻量视觉缩略图区 -->
        <div class="flex h-24 items-center justify-center rounded-lg bg-[var(--surface-subtle)] px-space-4">
          <!-- 柱状块预览（管理层总览） -->
          <div v-if="previewVariant(board) === 'bars'" class="flex h-14 w-full items-end gap-2">
            <span class="h-7 flex-1 rounded-md bg-[hsl(var(--brand-indicator))]" />
            <span class="h-10 flex-1 rounded-md bg-[hsl(var(--brand-indicator))]" />
            <span class="h-14 flex-1 rounded-md bg-[hsl(var(--status-info-indicator))]" />
            <span class="h-12 flex-1 rounded-md bg-[hsl(var(--brand-indicator))]" />
            <span class="h-10 flex-1 rounded-md bg-[hsl(var(--status-success-indicator))]" />
          </div>

          <!-- 横向漏斗条预览（销售过程） -->
          <div v-else-if="previewVariant(board) === 'horizontal'" class="flex w-full flex-col gap-2">
            <span class="h-2.5 w-11/12 rounded-pill bg-[hsl(var(--brand-indicator))]" />
            <span class="h-2.5 w-8/12 rounded-pill bg-[hsl(var(--status-warning-indicator))]" />
            <span class="h-2.5 w-5/12 rounded-pill bg-[hsl(var(--status-info-indicator))]" />
          </div>

          <!-- 动态视角预览（我的工作台） -->
          <div v-else-if="previewVariant(board) === 'dynamic'" class="flex w-full items-center justify-between">
            <span class="inline-flex items-center rounded-pill bg-card px-space-3 py-1 text-caption font-medium text-muted-foreground shadow-1">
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
              stroke="hsl(var(--status-success-indicator))"
              stroke-width="2.5"
              stroke-linecap="round"
              stroke-linejoin="round"
              points="16,42 74,34 128,36 178,24 224,14"
            />
          </svg>

          <!-- 自定义看板通用预览 -->
          <div v-else class="flex h-12 w-full items-end gap-2">
            <span class="h-6 flex-1 rounded-md bg-[hsl(var(--brand-indicator))]/80" />
            <span class="h-9 flex-1 rounded-md bg-[hsl(var(--brand-indicator))]" />
            <span class="h-7 flex-1 rounded-md bg-[hsl(var(--status-info-indicator))]/80" />
            <span class="h-11 flex-1 rounded-md bg-[hsl(var(--brand-indicator))]" />
          </div>
        </div>

        <!-- 卡片底栏：图表数、权限范围、来源标签 -->
        <div class="flex items-center justify-between text-caption text-muted-foreground">
          <span>{{ board.widget_count }} 张图表 · {{ scopeSummary(board) }}</span>
          <span>{{ board.is_system_preset ? '系统预置' : (board.owner_name || '自定义') }}</span>
        </div>
      </article>
    </div>

    <!-- 新建看板 / 从模板新建弹窗 -->
    <Dialog v-model:open="createOpen">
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
            <Label>选择预置模板</Label>
            <div class="grid grid-cols-2 gap-space-2">
              <button
                v-for="preset in presetBoards"
                :key="preset.public_id"
                type="button"
                class="flex flex-col items-start gap-0.5 rounded-lg border px-space-3 py-space-2.5 text-left transition-colors"
                :class="
                  selectedPresetKey === preset.preset_key
                    ? 'border-brand bg-[var(--surface-tint-brand)] text-brand'
                    : 'border-hairline bg-card text-foreground hover:bg-[var(--surface-subtle)]'
                "
                @click="handleSelectPresetForCopy(preset)"
              >
                <span class="text-caption font-semibold">{{ preset.name }}</span>
                <span class="text-caption text-muted-foreground">{{ preset.widget_count }} 张图表</span>
              </button>
            </div>
          </div>

          <div class="flex flex-col gap-space-1.5">
            <Label for="new-board-name">看板名称</Label>
            <Input
              id="new-board-name"
              v-model="newBoardName"
              placeholder="例如：华东大区 Q4 复盘看板"
              maxlength="80"
              data-testid="create-board-name-input"
            />
          </div>

          <div class="flex flex-col gap-space-1.5">
            <Label for="new-board-desc">简介（选填）</Label>
            <Input
              id="new-board-desc"
              v-model="newBoardDesc"
              placeholder="简要说明看板关注的核心业务视角"
              maxlength="160"
            />
          </div>

          <DialogFooter>
            <Button type="button" variant="outline" class="rounded-pill" @click="createOpen = false">
              取消
            </Button>
            <Button
              type="submit"
              class="rounded-pill"
              :disabled="newBoardName.trim() === '' || creating"
              data-testid="create-board-submit-btn"
            >
              {{ creating ? '创建中...' : '创建并进入' }}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>

    <!-- 重命名弹窗 -->
    <Dialog :open="renameTarget !== null" @update:open="(v) => { if (!v) renameTarget = null }">
      <DialogContent size="sm">
        <DialogHeader>
          <DialogTitle>重命名看板</DialogTitle>
          <DialogDescription>修改看板名称后，所有有权限查看的成员都会同步看到新名称。</DialogDescription>
        </DialogHeader>
        <form class="flex flex-col gap-space-4 py-space-1" @submit.prevent="handleRenameSubmit">
          <Input v-model="renameName" placeholder="输入新的看板名称" maxlength="80" />
          <DialogFooter>
            <Button type="button" variant="outline" class="rounded-pill" @click="renameTarget = null">
              取消
            </Button>
            <Button type="submit" class="rounded-pill" :disabled="renameName.trim() === '' || renaming">
              {{ renaming ? '保存中...' : '保存' }}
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
