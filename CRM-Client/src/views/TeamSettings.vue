<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import { toast } from 'vue-sonner'
import { Copy } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import InputField from '@/components/crmwolf/InputField.vue'
import { Skeleton } from '@/components/ui/skeleton'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import RefreshProgressBar from '@/components/crmwolf/RefreshProgressBar.vue'
import { teamApi, type TeamResponse } from '@/api/team'
import { handleApiError } from '@/utils/errorHandler'
import { copyToClipboard } from '@/utils/clipboard'
import { confirmDialog } from '@/utils/confirmDialog'
import { useTeamStore } from '@/stores/team'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { useRouteLeaveGuard } from '@/composables/useRouteLeaveGuard'
import { getSettingsNavigationItem } from '@/settingsNavigation'
import { usePageTitle } from '@/composables/usePageTitle'
import { useHeaderStore } from '@/stores/header'

import SettingsContent from '@/views/settings/SettingsContent.vue'

usePageTitle()

const teamStore = useTeamStore()
const headerStore = useHeaderStore()
const userStore = useUserStore()

const permissionStore = usePermissionStore()
const { isOwner, permissionsUnavailable, permissionsPending, canAccess } = useSettingsAccess()
const teamSettings = getSettingsNavigationItem('team')

const team = ref<TeamResponse | null>(null)
const loading = ref(true)
const saving = ref(false)
const regenerating = ref(false)
const loadError = ref(false)
const teamName = ref('')
const ownerName = ref<string | null>(null)

const hasAccess = computed(() => teamSettings !== undefined && canAccess(teamSettings))
const canUpdateTeam = computed(() => isOwner.value || permissionStore.hasAnyPermission(['team:settings:update', 'team:manage']))
const canManageInvite = computed(() => isOwner.value || permissionStore.hasAnyPermission(['team:invite:manage', 'team:manage']))
const retryingPermissions = computed(() => permissionStore.loadState === 'loading')
const ownerDisplayText = computed(() => {
  if (isOwner.value) return '当前用户（团队所有者）'
  if (ownerName.value !== null && ownerName.value.trim().length > 0) return ownerName.value.trim()
  const currentUser = userStore.userInfo
  if (currentUser !== null && String(currentUser.id) === String(team.value?.owner_id ?? '')) {
    return currentUser.name.trim() || '团队所有者'
  }
  return '团队所有者'
})

useRouteLeaveGuard({
  isDirty: (): boolean => teamName.value.trim() !== (team.value?.name ?? ''),
  isSubmitting: (): boolean => saving.value,
})

const retryPermissions = async (): Promise<void> => {
  await teamStore.retryPermissionSync()
}

const inviteLink = computed(() => {
  const code = team.value?.code
  return code === undefined || code.length === 0 ? '' : `${window.location.origin}/invite/${code}`
})

const loadTeam = async (): Promise<void> => {
  const currentTeamId = teamStore.currentTeam?.id
  if (currentTeamId === undefined || !hasAccess.value) {
    loading.value = false
    return
  }

  loading.value = true
  loadError.value = false
  try {
    team.value = await teamApi.getTeamDetail(currentTeamId)
    teamName.value = team.value.name
    ownerName.value = null
    if (!isOwner.value && typeof teamApi.getTeamMembers === 'function') {
      try {
        const members = await teamApi.getTeamMembers(currentTeamId)
        const matchedOwner = members.find((member) => String(member.id) === String(team.value?.owner_id ?? ''))
        const matchedOwnerName = matchedOwner?.name?.trim() ?? ''
        ownerName.value = matchedOwnerName.length > 0 ? matchedOwnerName : null
      } catch {
        ownerName.value = null
      }
    }
  } catch (error: unknown) {
    loadError.value = true
    handleApiError(error, '获取团队信息')
  } finally {
    loading.value = false
  }
}

const saveTeamName = async (): Promise<void> => {
  const currentTeamId = team.value?.id
  const nextName = teamName.value.trim()
  if (currentTeamId === undefined || nextName.length === 0 || !canUpdateTeam.value) return

  saving.value = true
  try {
    const updated = await teamApi.updateTeam(currentTeamId, { name: nextName })
    team.value = updated
    teamStore.currentTeam = updated
    teamName.value = updated.name
    toast.success('团队信息已保存')
  } catch (error: unknown) {
    handleApiError(error, '保存团队信息')
  } finally {
    saving.value = false
  }
}

const regenerateInviteCode = async (): Promise<void> => {
  const currentTeamId = team.value?.id
  if (currentTeamId === undefined || !canManageInvite.value) return

  const confirmed = await confirmDialog('确定要重置邀请码吗？重置后旧邀请码将失效。', '重置邀请码')
  if (!confirmed) return

  regenerating.value = true
  try {
    const response = await teamApi.regenerateInviteCode(currentTeamId)
    if (team.value !== null) team.value = { ...team.value, code: response.code }
    if (teamStore.currentTeam !== null) teamStore.currentTeam = { ...teamStore.currentTeam, code: response.code }
    toast.success('邀请码已重置，旧邀请码已失效')
  } catch (error: unknown) {
    handleApiError(error, '重置邀请码')
  } finally {
    regenerating.value = false
  }
}

const copyInviteLink = async (): Promise<void> => {
  if (inviteLink.value.length === 0) return
  await copyToClipboard(inviteLink.value, '邀请链接')
}

onMounted(() => {
  headerStore.clear()
})

watch(hasAccess, (ok) => {
  if (ok) void loadTeam()
}, { immediate: true })

</script>

<template>
  <SettingsContent ariaLabel="团队信息与安全">
    <ErrorState
      v-if="permissionsUnavailable"
      variant="error"
      title="权限信息暂不可用"
      description="暂时无法确认你的团队设置权限。请重试权限同步，避免在权限不明确时继续操作。"
    >
      <template #action>
        <Button :loading="retryingPermissions" @click="retryPermissions">
          重试权限同步
        </Button>
      </template>
    </ErrorState>
    <div v-else-if="permissionsPending" class="flex flex-col gap-4" role="status" aria-busy="true" aria-label="正在同步权限">
      <Card v-for="index in 3" :key="index">
        <CardHeader><Skeleton class="h-6 w-36" /></CardHeader>
        <CardContent class="space-y-3"><Skeleton class="h-10 w-full" /></CardContent>
      </Card>
    </div>
    <ErrorState
      v-else-if="!hasAccess"
      variant="forbidden"
      title="暂无访问权限"
      description="你没有访问团队设置的权限，请联系团队所有者或管理员。"
    />
    <template v-else>
      <RefreshProgressBar :active="loading && team !== null" label="正在刷新团队信息…" />
      <div v-if="loading && team === null" class="flex flex-col gap-4" aria-label="正在加载团队信息">
        <Card v-for="index in 3" :key="index">
          <CardHeader><Skeleton class="h-6 w-36" /></CardHeader>
          <CardContent class="space-y-3"><Skeleton class="h-10 w-full" /></CardContent>
        </Card>
      </div>
      <ErrorState
        v-else-if="loadError && team === null"
        variant="error"
        title="团队信息加载失败"
        description="请检查网络后重试。"
      >
        <template #action><Button variant="outline" @click="loadTeam">重试</Button></template>
      </ErrorState>
      <template v-else-if="team !== null">
        <Card>
          <CardHeader>
            <CardTitle>团队信息</CardTitle>
            <CardDescription class="sm:hidden">名称会显示在工作区和成员入口中。</CardDescription>
          </CardHeader>
          <CardContent>
            <div class="settings-form-grid">
              <InputField id="team-name" label="团队名称" v-model="teamName" :disabled="!canUpdateTeam || saving" maxlength="100" />
              <InputField id="team-created" label="创建时间" :model-value="team.created_at" disabled />
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>邀请</CardTitle>
            <CardDescription class="sm:hidden">把链接发给同事即可加入当前团队。</CardDescription>
          </CardHeader>
          <CardContent class="space-y-4">
            <div class="settings-form-grid">
              <InputField id="team-code" label="当前邀请码" :model-value="team.code" readonly />
              <InputField id="team-invite-link" label="邀请链接" :model-value="inviteLink" readonly>
                <template #label-action>
                  <Tooltip>
                    <TooltipTrigger as-child>
                      <span class="inline-flex" :tabindex="inviteLink.length === 0 ? 0 : undefined">
                        <Button variant="ghost" size="icon-sm" aria-label="复制邀请链接" :disabled="inviteLink.length === 0" @click="copyInviteLink">
                          <Copy aria-hidden="true" />
                        </Button>
                      </span>
                    </TooltipTrigger>
                    <TooltipContent>复制邀请链接</TooltipContent>
                  </Tooltip>
                </template>
              </InputField>
            </div>
            <div class="flex flex-wrap gap-2">
              <Button variant="outline" :disabled="!canManageInvite || regenerating" @click="regenerateInviteCode">重置邀请码</Button>
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>所有者</CardTitle>
            <CardDescription class="sm:hidden">所有权转移需要二次确认。</CardDescription>
          </CardHeader>
          <CardContent>
            <p class="text-sm">{{ ownerDisplayText }}</p>
          </CardContent>
        </Card>
        <div class="settings-form-actions">
          <Button :disabled="!canUpdateTeam || saving || teamName.trim().length === 0" @click="saveTeamName">
            保存团队信息
          </Button>
        </div>
      </template>
    </template>
  </SettingsContent>
</template>
