<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Check, Plus, Trash2, Users } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { PersonAvatar } from '@/components/crmwolf'
import type {
  DashboardMemberOption,
  DashboardShareAccessLevel,
  DashboardShareMemberItem,
  DashboardSharesResponse,
  DashboardTeamAccessLevel,
} from '@/schemas/dashboard'
import { useDashboardStore } from '@/stores/dashboard'
import { useDialogCloseGuard } from '@/composables/useDialogCloseGuard'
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

const SKELETON_DELAY_MS = 280
const loading = ref(false)
const showLoadingSkeleton = ref(false)
let skeletonTimer: ReturnType<typeof setTimeout> | null = null

const saving = ref(false)
const shareData = ref<DashboardSharesResponse | null>(null)
const draftTeamAccess = ref<DashboardTeamAccessLevel>('none')
const draftMembers = ref<DraftMemberRow[]>([])
const addingMemberOpen = ref(false)
const memberSearch = ref('')
const selectedNewUserId = ref<string>('')

watch(
  loading,
  (isLoading) => {
    if (skeletonTimer !== null) {
      clearTimeout(skeletonTimer)
      skeletonTimer = null
    }
    if (!isLoading) {
      showLoadingSkeleton.value = false
      return
    }
    skeletonTimer = setTimeout(() => {
      skeletonTimer = null
      if (loading.value) {
        showLoadingSkeleton.value = true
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

const isDirty = computed<boolean>(() => {
  if (loading.value) return false
  const initial = shareData.value
  if (initial === null || !initial.can_manage_shares) return false
  if (initial.can_manage_team_access && draftTeamAccess.value !== initial.team_access) {
    return true
  }
  const initialMembers = initial.members
    .filter((m) => !m.is_owner)
    .map((m) => `${m.user_id}:${m.access_level}`)
    .sort()
  const currentMembers = draftMembers.value
    .map((m) => `${m.user_id}:${m.access_level}`)
    .sort()
  if (initialMembers.length !== currentMembers.length) return true
  return initialMembers.some((entry, idx) => entry !== currentMembers[idx])
})

const closeGuard = useDialogCloseGuard({
  isDirty,
  submitting: saving,
  emitOpen: (nextOpen) => {
    emit('update:open', nextOpen)
  },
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

const filteredAvailableMembers = computed<DashboardMemberOption[]>(() => {
  const kw = memberSearch.value.trim().toLowerCase()
  if (kw === '') return availableMembersToAdd.value
  return availableMembersToAdd.value.filter(
    (m) =>
      m.name.toLowerCase().includes(kw) ||
      (m.email !== null && m.email !== undefined && m.email.toLowerCase().includes(kw)) ||
      m.role_names.some((r) => r.toLowerCase().includes(kw)),
  )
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

const suppressNextOpenReload = ref<boolean>(false)

async function loadShareSettings(): Promise<void> {
  if (!props.open || props.dashboardId === null || props.dashboardId === '') return
  loading.value = true
  shareData.value = null
  draftMembers.value = []
  addingMemberOpen.value = false
  memberSearch.value = ''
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
    closeGuard.approveClose()
    emit('update:open', false)
  } finally {
    loading.value = false
  }
}

watch(
  [(): boolean => props.open, (): string | null => props.dashboardId],
  ([isOpen, nextId], [wasOpen, prevId]) => {
    if (isOpen) {
      if (suppressNextOpenReload.value && nextId === prevId) {
        suppressNextOpenReload.value = false
        return
      }
      suppressNextOpenReload.value = false
      closeGuard.reset()
      void loadShareSettings()
    } else if (wasOpen === true) {
      const intercepted = closeGuard.handleParentClose()
      if (intercepted) {
        suppressNextOpenReload.value = true
      } else {
        shareData.value = null
        draftMembers.value = []
      }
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
  memberSearch.value = ''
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
    closeGuard.approveClose()
    emit('update:open', false)
  } catch {
    toast.error('保存共享权限失败，请重试')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Dialog :open="open" @update:open="closeGuard.handleOpenChange">
    <DialogContent size="md">
      <DialogHeader data-testid="dashboard-share-dialog">
        <div class="flex items-center justify-between gap-space-2 pr-space-6">
          <DialogTitle class="truncate">共享「{{ dashboardName }}」</DialogTitle>
          <Button
            v-if="!loading && shareData?.can_manage_shares && availableMembersToAdd.length > 0"
            type="button"
            variant="ghost"
            size="sm"
            class="h-control-sm px-space-2 text-caption font-medium text-brand"
            data-testid="share-add-member-toggle"
            @click="addingMemberOpen = !addingMemberOpen"
          >
            <Plus class="size-icon-sm" aria-hidden="true" />
            添加同事
          </Button>
        </div>
        <DialogDescription class="sr-only">
          管理当前数据看板的共享权限
        </DialogDescription>
      </DialogHeader>

      <div v-if="showLoadingSkeleton" class="flex flex-col gap-space-3 py-space-2">
        <Skeleton class="h-14 w-full rounded-xl" />
        <Skeleton class="h-14 w-full rounded-xl" />
        <Skeleton class="h-14 w-full rounded-xl" />
      </div>

      <div v-else-if="!loading && shareData !== null" class="flex flex-col gap-space-3 py-space-1">
        <!-- 添加同事可搜索选择器 -->
        <div
          v-if="addingMemberOpen && availableMembersToAdd.length > 0"
          class="tone-surface flex flex-col gap-space-2 rounded-xl border border-brand/30 p-space-3"
          data-tone="brand"
        >
          <div class="flex items-center gap-space-2">
            <Input
              v-model="memberSearch"
              placeholder="搜索团队成员姓名或邮箱…"
              aria-label="搜索团队成员"
              class="h-control-sm flex-1 bg-card text-caption"
              data-testid="share-member-select"
            />
            <Button
              type="button"
              size="sm"
              class="h-control-sm px-space-3 text-caption"
              :disabled="selectedNewUserId === ''"
              data-testid="share-confirm-add-member-btn"
              @click="handleAddMember"
            >
              添加
            </Button>
          </div>
          <div
            class="flex max-h-36 flex-col gap-space-1 overflow-y-auto rounded-lg bg-card p-space-1"
            role="listbox"
            aria-label="可选团队成员"
          >
            <button
              v-for="member in filteredAvailableMembers"
              :key="member.id"
              type="button"
              role="option"
              :aria-selected="selectedNewUserId === member.id"
              class="flex w-full items-center justify-between gap-space-2 rounded-md px-space-2 py-space-2 text-left text-caption transition-colors"
              :class="
                selectedNewUserId === member.id
                  ? 'tone-surface font-medium text-tone-brand'
                  : 'text-foreground hover:bg-wash-hover'
              "
              :data-tone="selectedNewUserId === member.id ? 'brand' : undefined"
              @click="selectedNewUserId = member.id"
            >
              <span class="flex min-w-0 items-center gap-space-2">
                <PersonAvatar size="xs" :name="member.name" :seed="member.id" :show-name="false" />
                <span class="truncate">{{ member.name }}</span>
                <span v-if="member.role_names[0]" class="truncate text-muted-foreground">
                  · {{ member.role_names[0] }}
                </span>
              </span>
              <Check
                v-if="selectedNewUserId === member.id"
                class="size-icon-xs shrink-0"
                aria-hidden="true"
              />
            </button>
            <p
              v-if="filteredAvailableMembers.length === 0"
              class="m-0 py-space-2 text-center text-caption text-muted-foreground"
            >
              暂无匹配成员
            </p>
          </div>
        </div>

        <!-- 系统预置看板全员只读展示 -->
        <div
          v-if="shareData.is_system_preset"
          class="flex items-center justify-between gap-space-3 rounded-xl bg-surface-inset px-space-4 py-space-3"
          data-testid="share-preset-readonly-row"
        >
          <div class="flex min-w-0 items-center gap-space-3">
            <span class="inline-flex size-control-lg shrink-0 items-center justify-center rounded-pill bg-card text-caption font-semibold text-foreground shadow-1">
              <Users class="size-icon-sm text-muted-foreground" aria-hidden="true" />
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
          class="flex items-center justify-between gap-space-3 rounded-xl bg-surface-inset px-space-4 py-space-3"
          data-testid="share-team-access-row"
        >
          <div class="flex min-w-0 items-center gap-space-3">
            <span class="inline-flex size-control-lg shrink-0 items-center justify-center rounded-pill bg-card text-caption font-semibold text-foreground shadow-1">
              <Users class="size-icon-sm text-muted-foreground" aria-hidden="true" />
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
          class="flex items-center justify-between gap-space-3 rounded-xl bg-surface-inset px-space-4 py-space-3"
        >
          <div class="flex min-w-0 items-center gap-space-3">
            <PersonAvatar
              size="sm"
              :name="ownerRow.name"
              :seed="ownerRow.user_id"
              :show-name="false"
            />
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
          class="flex items-center justify-between gap-space-3 rounded-xl bg-surface-inset px-space-4 py-space-3"
        >
          <div class="flex min-w-0 items-center gap-space-3">
            <PersonAvatar
              size="sm"
              :name="row.name"
              :seed="row.user_id"
              tone="auto"
              :show-name="false"
            />
            <div class="min-w-0">
              <p class="truncate text-body font-medium text-foreground">{{ row.name }}</p>
              <p class="text-caption text-muted-foreground">{{ row.role_label }}</p>
            </div>
          </div>
          <div class="flex shrink-0 items-center gap-space-2">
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
              size="icon-sm"
              class="text-muted-foreground hover:text-tone-danger"
              :aria-label="`移除 ${row.name} 的共享权限`"
              @click="handleRemoveMember(row.user_id)"
            >
              <Trash2 class="size-icon-sm" aria-hidden="true" />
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
        <Button type="button" variant="outline" @click="closeGuard.requestClose()">
          {{ shareData?.can_manage_shares ? '取消' : '关闭' }}
        </Button>
        <Button
          v-if="shareData?.can_manage_shares"
          type="button"
          :loading="saving"
          :disabled="loading"
          data-testid="share-save-btn"
          @click="handleSave"
        >
          保存设置
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
