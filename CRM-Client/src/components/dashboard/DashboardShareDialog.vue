<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Plus, Trash2, Users } from 'lucide-vue-next'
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
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import type {
  DashboardMemberOption,
  DashboardShareAccessLevel,
  DashboardShareMemberItem,
  DashboardSharesResponse,
  DashboardTeamAccessLevel,
} from '@/schemas/dashboard'
import { useDashboardStore } from '@/stores/dashboard'
import { toast } from 'vue-sonner'

interface Props {
  open: boolean
  dashboardId: string | null
  dashboardName: string
}

const props = defineProps<Props>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  saved: []
}>()

const dashboardStore = useDashboardStore()

interface DraftMemberRow {
  user_id: number
  name: string
  role_label: string
  access_level: DashboardShareAccessLevel
}

const loading = ref(false)
const saving = ref(false)
const shareData = ref<DashboardSharesResponse | null>(null)
const draftTeamAccess = ref<DashboardTeamAccessLevel>('none')
const draftMembers = ref<DraftMemberRow[]>([])
const addingMemberOpen = ref(false)
const selectedNewUserId = ref<string>('')

const openModel = computed<boolean>({
  get: () => props.open,
  set: (v) => emit('update:open', v),
})

const ownerRow = computed<DashboardShareMemberItem | null>(
  () => shareData.value?.members.find((m) => m.is_owner) ?? null,
)

const memberById = computed<Map<string, DashboardMemberOption>>(() => {
  const m = new Map<string, DashboardMemberOption>()
  for (const item of dashboardStore.metadata?.members ?? []) {
    m.set(item.id, item)
  }
  return m
})

const availableMembersToAdd = computed<DashboardMemberOption[]>(() => {
  const existing = new Set<string>(draftMembers.value.map((r) => String(r.user_id)))
  if (ownerRow.value !== null) {
    existing.add(String(ownerRow.value.user_id))
  }
  return (dashboardStore.metadata?.members ?? []).filter((m) => !existing.has(m.id))
})

const TEAM_ACCESS_OPTIONS: { value: DashboardTeamAccessLevel; label: string }[] = [
  { value: 'none', label: '不向全员共享' },
  { value: 'view', label: '只读查看' },
  { value: 'edit', label: '可编辑' },
]

const MEMBER_ACCESS_OPTIONS: { value: DashboardShareAccessLevel; label: string }[] = [
  { value: 'view', label: '只读查看' },
  { value: 'edit', label: '可编辑' },
  { value: 'manage', label: '完全管理' },
]

async function loadShareSettings(): Promise<void> {
  if (!props.open || props.dashboardId === null || props.dashboardId === '') return
  loading.value = true
  addingMemberOpen.value = false
  selectedNewUserId.value = ''
  try {
    if (dashboardStore.metadata === null) {
      await dashboardStore.loadMetadata()
    }
    const res = await dashboardStore.loadShares(props.dashboardId)
    shareData.value = res
    draftTeamAccess.value = res.team_access
    draftMembers.value = res.members
      .filter((m) => !m.is_owner)
      .map((m) => ({
        user_id: m.user_id,
        name: m.name,
        role_label: m.role_names[0] ?? '团队成员',
        access_level: m.access_level,
      }))
  } catch {
    toast.error('加载共享设置失败')
    openModel.value = false
  } finally {
    loading.value = false
  }
}

watch(
  [(): boolean => props.open, (): string | null => props.dashboardId],
  ([isOpen]) => {
    if (isOpen) {
      void loadShareSettings()
    }
  },
  { immediate: true },
)

function handleAddMember(): void {
  const target = memberById.value.get(selectedNewUserId.value)
  if (target === undefined) return
  const uid = Number(target.id)
  if (!Number.isFinite(uid) || uid <= 0) return
  draftMembers.value = [
    ...draftMembers.value,
    {
      user_id: uid,
      name: target.name,
      role_label: target.role_names[0] ?? '团队成员',
      access_level: 'view',
    },
  ]
  selectedNewUserId.value = ''
  addingMemberOpen.value = false
}

function handleRemoveMember(userId: number): void {
  draftMembers.value = draftMembers.value.filter((m) => m.user_id !== userId)
}

async function handleSave(): Promise<void> {
  if (props.dashboardId === null || shareData.value === null || saving.value) return
  saving.value = true
  try {
    await dashboardStore.updateShares(props.dashboardId, {
      ...(shareData.value.can_manage_team_access ? { team_access: draftTeamAccess.value } : {}),
      members: draftMembers.value.map((m) => ({
        user_id: m.user_id,
        access_level: m.access_level,
      })),
    })
    toast.success('共享权限已更新')
    emit('saved')
    openModel.value = false
  } catch {
    toast.error('保存共享权限失败，请重试')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Dialog v-model:open="openModel">
    <DialogContent size="md">
      <DialogHeader data-testid="dashboard-share-dialog">
        <div class="flex items-center justify-between gap-space-2 pr-space-6">
          <DialogTitle class="truncate">共享「{{ dashboardName }}」</DialogTitle>
          <Button
            v-if="!loading && shareData?.can_manage_shares && availableMembersToAdd.length > 0"
            type="button"
            variant="ghost"
            size="sm"
            class="h-7 rounded-pill px-2.5 text-caption font-medium text-brand"
            data-testid="share-add-member-toggle"
            @click="addingMemberOpen = !addingMemberOpen"
          >
            <Plus class="mr-1 h-3.5 w-3.5" aria-hidden="true" />
            添加同事
          </Button>
        </div>
        <DialogDescription class="sr-only">
          管理当前数据看板的共享权限
        </DialogDescription>
      </DialogHeader>
      <div v-if="loading" class="flex flex-col gap-space-2.5 py-space-2">
        <Skeleton class="h-14 w-full rounded-xl" />
        <Skeleton class="h-14 w-full rounded-xl" />
        <Skeleton class="h-14 w-full rounded-xl" />
      </div>

      <div v-else-if="shareData !== null" class="flex flex-col gap-space-2.5 py-space-1">
        <!-- 添加同事选择器 -->
        <div
          v-if="addingMemberOpen && availableMembersToAdd.length > 0"
          class="flex items-center gap-space-2 rounded-xl border border-brand/30 bg-[var(--surface-tint-brand)] px-space-3 py-space-2.5"
        >
          <Select v-model="selectedNewUserId">
            <SelectTrigger class="h-control-sm flex-1 bg-card text-caption" data-testid="share-member-select">
              <SelectValue placeholder="选择要共享的团队成员" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem
                v-for="member in availableMembersToAdd"
                :key="member.id"
                :value="member.id"
              >
                {{ member.name }}
              </SelectItem>
            </SelectContent>
          </Select>
          <Button
            type="button"
            size="sm"
            class="h-control-sm rounded-pill px-space-3 text-caption"
            :disabled="selectedNewUserId === ''"
            data-testid="share-confirm-add-member-btn"
            @click="handleAddMember"
          >
            添加
          </Button>
        </div>

        <!-- 团队全员默认权限行（仅管理员可见：团队所有者 / 销售总监，Q1=A） -->
        <!-- 系统预置看板全员只读展示 -->
        <div
          v-if="shareData.is_system_preset"
          class="flex items-center justify-between gap-space-3 rounded-xl bg-[var(--surface-subtle)] px-space-3.5 py-space-3"
          data-testid="share-preset-readonly-row"
        >
          <div class="flex min-w-0 items-center gap-space-3">
            <span class="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-pill bg-card text-caption font-semibold text-foreground shadow-1">
              <Users class="h-4 w-4 text-muted-foreground" aria-hidden="true" />
            </span>
            <div class="min-w-0">
              <p class="truncate text-body font-medium text-foreground">{{ shareData.team_name }}</p>
              <p class="text-caption text-muted-foreground">系统预置看板</p>
            </div>
          </div>
          <span class="inline-flex h-control-sm items-center rounded-lg border border-hairline bg-card px-space-3 text-caption font-medium text-muted-foreground">
            全员只读
          </span>
        </div>

        <!-- 团队全员默认权限行（仅管理员可见：团队所有者 / 销售总监，Q1=A） -->
        <div
          v-else-if="shareData.can_manage_team_access"
          class="flex items-center justify-between gap-space-3 rounded-xl bg-[var(--surface-subtle)] px-space-3.5 py-space-3"
          data-testid="share-team-access-row"
        >
          <div class="flex min-w-0 items-center gap-space-3">
            <span class="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-pill bg-card text-caption font-semibold text-foreground shadow-1">
              <Users class="h-4 w-4 text-muted-foreground" aria-hidden="true" />
            </span>
            <div class="min-w-0">
              <p class="truncate text-body font-medium text-foreground">{{ shareData.team_name }}</p>
              <p class="text-caption text-muted-foreground">全员默认权限</p>
            </div>
          </div>
          <Select
            :model-value="draftTeamAccess"
            :disabled="!shareData.can_manage_shares"
            @update:model-value="(v) => { draftTeamAccess = String(v) as DashboardTeamAccessLevel }"
          >
            <SelectTrigger class="h-control-sm w-32 rounded-lg bg-card text-caption" data-testid="share-team-access-select">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem v-for="opt in TEAM_ACCESS_OPTIONS" :key="opt.value" :value="opt.value">
                {{ opt.label }}
              </SelectItem>
            </SelectContent>
          </Select>
        </div>
        <!-- 创建人行（锁定完全管理） -->
        <div
          v-if="ownerRow !== null"
          class="flex items-center justify-between gap-space-3 rounded-xl bg-[var(--surface-subtle)] px-space-3.5 py-space-3"
        >
          <div class="flex min-w-0 items-center gap-space-3">
            <span class="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-pill bg-primary text-caption font-semibold text-primary-foreground">
              {{ ownerRow.name.slice(0, 1) || '管' }}
            </span>
            <div class="min-w-0">
              <p class="truncate text-body font-medium text-foreground">{{ ownerRow.name }}</p>
              <p class="text-caption text-muted-foreground">{{ ownerRow.role_names[0] || '创建人' }}</p>
            </div>
          </div>
          <span class="inline-flex h-control-sm items-center rounded-lg border border-hairline bg-card px-space-3 text-caption font-medium text-muted-foreground">
            完全管理
          </span>
        </div>

        <!-- 已共享成员列表 -->
        <div
          v-for="row in draftMembers"
          :key="row.user_id"
          class="flex items-center justify-between gap-space-3 rounded-xl bg-[var(--surface-subtle)] px-space-3.5 py-space-3"
        >
          <div class="flex min-w-0 items-center gap-space-3">
            <span class="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-pill bg-[var(--surface-tint-brand)] text-caption font-semibold text-brand">
              {{ row.name.slice(0, 1) || '成' }}
            </span>
            <div class="min-w-0">
              <p class="truncate text-body font-medium text-foreground">{{ row.name }}</p>
              <p class="text-caption text-muted-foreground">{{ row.role_label }}</p>
            </div>
          </div>
          <div class="flex shrink-0 items-center gap-space-1.5">
            <Select
              v-if="shareData.can_manage_shares"
              :model-value="row.access_level"
              @update:model-value="(v) => { row.access_level = String(v) as DashboardShareAccessLevel }"
            >
              <SelectTrigger class="h-control-sm w-28 rounded-lg bg-card text-caption">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem v-for="opt in MEMBER_ACCESS_OPTIONS" :key="opt.value" :value="opt.value">
                  {{ opt.label }}
                </SelectItem>
              </SelectContent>
            </Select>
            <span
              v-else
              class="inline-flex h-control-sm items-center rounded-lg border border-hairline bg-card px-space-3 text-caption font-medium text-muted-foreground"
            >
              {{ MEMBER_ACCESS_OPTIONS.find((o) => o.value === row.access_level)?.label ?? '只读查看' }}
            </span>
            <Button
              v-if="shareData.can_manage_shares"
              type="button"
              variant="ghost"
              size="icon"
              class="h-control-sm w-control-sm rounded-lg text-muted-foreground hover:text-destructive"
              :aria-label="`移除 ${row.name} 的共享权限`"
              @click="handleRemoveMember(row.user_id)"
            >
              <Trash2 class="h-3.5 w-3.5" aria-hidden="true" />
            </Button>
          </div>
        </div>

        <p
          v-if="!shareData.is_system_preset && draftMembers.length === 0 && !shareData.can_manage_team_access"
          class="py-space-4 text-center text-caption text-muted-foreground"
        >
          {{ shareData.can_manage_shares ? '暂未指定共享同事，点击右上角「+ 添加同事」开始共享' : '当前为只读查看共享名单' }}
        </p>
      </div>

      <DialogFooter>
        <Button type="button" variant="outline" class="rounded-pill" @click="openModel = false">
          {{ shareData?.can_manage_shares ? '取消' : '关闭' }}
        </Button>
        <Button
          v-if="shareData?.can_manage_shares"
          type="button"
          class="rounded-pill"
          :disabled="loading || saving"
          data-testid="share-save-btn"
          @click="handleSave"
        >
          {{ saving ? '保存中...' : '保存设置' }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
