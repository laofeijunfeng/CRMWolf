<script lang="ts">
import { teamApi, type RoleSimpleResponse, type TeamMemberResponse } from '@/api/team'

interface TeamDirectory { members: TeamMemberResponse[]; roles: RoleSimpleResponse[] }

// 同一流程编辑器里每个节点一个选择器：并发挂载时共用同一次成员/角色请求，请求结束即释放。
// 角色名录单独请求：没有成员的角色也要显示名称，不能只从成员角色里推出来。
const inflightDirectory = new Map<number, Promise<TeamDirectory>>()
const fetchDirectory = (teamId: number): Promise<TeamDirectory> => {
  const pending = inflightDirectory.get(teamId)
  if (pending) return pending
  const request = Promise.all([teamApi.getTeamMembers(teamId), teamApi.getTeamRoles(teamId)])
    .then(([members, roles]) => ({ members, roles }))
    .finally(() => inflightDirectory.delete(teamId))
  inflightDirectory.set(teamId, request)
  return request
}
</script>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronRight } from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import type { ApprovalNodeAssignees, ApprovalUserSelection } from '@/api/approvalFlow'
import { useTeamStore } from '@/stores/team'
import { handleApiError } from '@/utils/errorHandler'

const props = withDefaults(defineProps<{
  modelValue: ApprovalNodeAssignees
  id?: string | undefined
  disabled?: boolean
  placeholder?: string
}>(), { id: undefined, disabled: false, placeholder: '选择角色或人员' })

const emit = defineEmits<{ 'update:modelValue': [value: ApprovalNodeAssignees] }>()
const teamStore = useTeamStore()

const open = ref(false)
const members = ref<TeamMemberResponse[]>([])
const teamRoles = ref<RoleSimpleResponse[]>([])
const activeRole = ref<number | null>(null)
const loadingRoles = ref(false)

const directory = computed(() => {
  // 以团队全部角色为准（含自定义角色、暂无成员的角色），再把成员挂到各自角色下。
  const entries = new Map<number, { role: RoleSimpleResponse; users: TeamMemberResponse[] }>(
    teamRoles.value.map(role => [role.id, { role, users: [] }]),
  )
  for (const user of members.value) {
    for (const role of user.roles) {
      const entry = entries.get(role.id)
      if (entry) entry.users.push(user)
      else entries.set(role.id, { role, users: [user] })
    }
  }
  return entries
})
const roles = computed(() => [...directory.value.values()].map(entry => entry.role))
const activeRoleId = computed(() => activeRole.value ?? roles.value[0]?.id ?? null)
const activeRoleUsers = computed(() => (activeRoleId.value !== null ? directory.value.get(activeRoleId.value)?.users ?? [] : []))
const selectedCount = computed(() => props.modelValue.roles.length + props.modelValue.users.length)
const roleLabel = (roleId: number): string => teamRoles.value.find(role => role.id === roleId)?.name ?? `角色 #${roleId}`
const userLabel = (user: ApprovalUserSelection): string => members.value.find(item => item.id === user.user_id)?.name ?? `成员 #${user.user_id}`
const roleSelected = (roleId: number): boolean => props.modelValue.roles.includes(roleId)
const selectedUser = (roleId: number, userId: number): boolean => props.modelValue.users.some(user => user.role_id === roleId && user.user_id === userId)
const roleUserCount = (roleId: number): number => props.modelValue.users.filter(user => user.role_id === roleId).length
const roleHasMembers = (roleId: number): boolean => (directory.value.get(roleId)?.users.length ?? 0) > 0

const update = (next: ApprovalNodeAssignees): void => emit('update:modelValue', { roles: [...new Set(next.roles)], users: next.users.filter((user, index, list) => list.findIndex(item => item.role_id === user.role_id && item.user_id === user.user_id) === index) })
const toggleRole = (roleId: number, checked: boolean): void => {
  const nextRoles = checked ? [...props.modelValue.roles, roleId] : props.modelValue.roles.filter(item => item !== roleId)
  update({ roles: nextRoles, users: props.modelValue.users })
}
const toggleUser = (roleId: number, userId: number, checked: boolean): void => {
  const users = checked
    ? [...props.modelValue.users, { role_id: roleId, user_id: userId }]
    : props.modelValue.users.filter(user => !(user.role_id === roleId && user.user_id === userId))
  update({ roles: props.modelValue.roles, users })
}

// 触发器要直接显示角色/成员名称，所以挂载即加载成员，不等弹层打开。
watch((): number | undefined => teamStore.currentTeam?.id, async (teamId, _, onCleanup): Promise<void> => {
  members.value = []
  teamRoles.value = []
  activeRole.value = null
  if (teamId === undefined) return
  let cancelled = false
  onCleanup(() => { cancelled = true })
  loadingRoles.value = true
  try {
    const result = await fetchDirectory(teamId)
    if (!cancelled) {
      members.value = result.members
      teamRoles.value = result.roles
    }
  } catch (error: unknown) {
    if (!cancelled) handleApiError(error, '获取审批人员')
  } finally {
    if (!cancelled) loadingRoles.value = false
  }
}, { immediate: true })
</script>

<template>
  <Popover v-model:open="open">
    <PopoverTrigger as-child>
      <Button :id="id" type="button" variant="outline" class="approval-approver-picker" :disabled="disabled">
        <span v-if="selectedCount === 0" class="text-muted-foreground">{{ placeholder }}</span>
        <span v-else class="approval-approver-picker__chips">
          <Badge v-for="roleId in props.modelValue.roles" :key="`role-${roleId}`" variant="secondary">{{ roleLabel(roleId) }}（全部）</Badge>
          <Badge v-for="user in props.modelValue.users" :key="`user-${user.role_id}-${user.user_id}`" variant="outline">{{ userLabel(user) }}</Badge>
        </span>
      </Button>
    </PopoverTrigger>
    <PopoverContent align="start" class="w-[32rem] max-w-[calc(100vw-2rem)] p-0">
      <div v-if="loadingRoles" class="approval-approver-picker__loading" role="status" aria-busy="true" aria-label="正在加载审批角色与成员">
        <Skeleton v-for="index in 4" :key="index" class="h-7 w-full" />
      </div>
      <div v-else-if="roles.length === 0" class="p-3 text-sm text-muted-foreground">当前团队暂无可选角色</div>
      <div v-else class="approval-approver-picker__panes">
        <div class="approval-approver-picker__pane" role="group" aria-label="角色">
          <div class="approval-approver-picker__pane-title">角色</div>
          <div
            v-for="role in roles"
            :key="role.id"
            :class="['approval-approver-picker__role-row', { 'is-active': role.id === activeRoleId }]"
          >
            <Checkbox
              :checked="roleSelected(role.id)"
              :disabled="!roleHasMembers(role.id) && !roleSelected(role.id)"
              :aria-label="`选择角色${role.name}（全部）`"
              @update:checked="toggleRole(role.id, $event)"
            />
            <button
              type="button"
              class="approval-approver-picker__role-open"
              :aria-pressed="role.id === activeRoleId"
              :aria-label="`${role.name} · 选具体人员`"
              @click="activeRole = role.id"
            >
              <span class="truncate">{{ role.name }}</span>
              <span v-if="!roleHasMembers(role.id)" class="text-xs text-muted-foreground">暂无成员</span>
              <span v-else-if="roleUserCount(role.id) > 0" class="text-xs text-muted-foreground">{{ roleUserCount(role.id) }}</span>
              <ChevronRight class="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            </button>
          </div>
        </div>
        <div v-if="activeRoleId !== null" class="approval-approver-picker__pane" role="group" :aria-label="`${roleLabel(activeRoleId)} · 选具体人员`">
          <div class="approval-approver-picker__pane-title">{{ roleLabel(activeRoleId) }} · 选具体人员</div>
          <p v-if="roleSelected(activeRoleId)" class="text-xs text-muted-foreground">已选整个角色，角色内全部成员都会收到</p>
          <label v-for="user in activeRoleUsers" :key="user.id" class="approval-approver-picker__member">
            <Checkbox
              :checked="roleSelected(activeRoleId) || selectedUser(activeRoleId, user.id)"
              :disabled="roleSelected(activeRoleId)"
              :aria-label="`选择成员${user.name}`"
              @update:checked="toggleUser(activeRoleId, user.id, $event)"
            />
            <span class="truncate">{{ user.name }}</span>
          </label>
          <p v-if="activeRoleUsers.length === 0" class="px-2 py-1 text-xs text-muted-foreground">暂无成员</p>
        </div>
      </div>
    </PopoverContent>
  </Popover>
</template>

<style scoped lang="scss">
.approval-approver-picker { width: 100%; height: auto; justify-content: flex-start; min-height: var(--control-h-md); padding-top: .25rem; padding-bottom: .25rem; white-space: normal; text-align: left; }
.approval-approver-picker__chips { display: flex; flex-wrap: wrap; gap: .25rem; }
.approval-approver-picker__loading { display: flex; flex-direction: column; gap: .5rem; padding: .75rem; }
.approval-approver-picker__panes { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); max-height: min(22rem, 60vh); }
.approval-approver-picker__pane { display: flex; flex-direction: column; gap: .125rem; min-height: 0; overflow-y: auto; padding: .5rem; }
.approval-approver-picker__pane + .approval-approver-picker__pane { border-left: 1px solid hsl(var(--border)); }
.approval-approver-picker__pane-title { padding: .25rem .5rem; color: hsl(var(--muted-foreground)); font-size: var(--font-size-caption); font-weight: 600; }
.approval-approver-picker__role-row { display: flex; align-items: center; gap: .25rem; min-height: var(--touch-target); padding-left: .5rem; border-radius: var(--radius-sm); }
.approval-approver-picker__role-row.is-active { background: var(--wash-hover); }
.approval-approver-picker__role-open { display: flex; flex: 1; min-width: 0; align-items: center; gap: .5rem; min-height: var(--touch-target); padding-right: .25rem; text-align: left; }
.approval-approver-picker__role-open > .truncate { flex: 1; }
.approval-approver-picker__member { display: flex; gap: .5rem; align-items: center; min-height: var(--touch-target); padding: .25rem .5rem; border-radius: var(--radius-sm); }
.approval-approver-picker__member:hover { background: var(--wash-hover); }
</style>
