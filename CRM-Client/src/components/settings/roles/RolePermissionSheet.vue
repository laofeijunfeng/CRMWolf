<script setup lang="ts">
/**
 * 角色权限抽屉：权限 / 成员 / 预览。权限以码集合为草稿，界面只展示业务名称与说明。
 */
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import { Check, Copy, Info, RotateCcw, X } from 'lucide-vue-next'
import { DataViewStatePanel, InputField, SegmentedChoiceControl, StatusBadge } from '@/components/crmwolf'
import {
  DetailSheetDescription,
  DetailSheetFooter,
  DetailSheetHeader,
  DetailSheetSurface,
  DetailSheetTitle,
} from '@/components/ui/detail-sheet'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import roleApi from '@/api/role'
import type { PermissionResponse, RoleResponse, RoleUserResponse, RoleWithPermissions } from '@/api/role'
import permissionApi from '@/api/permissions'
import { confirmDiscardChanges } from '@/utils/confirmDialog'
import { handleApiError } from '@/utils/errorHandler'
import type { PermissionCatalogItem } from '@/schemas/role'
import {
  buildPermissionModules,
  buildPermissionPreview,
  countChanges,
  matchesPermissionQuery,
  missingRequirements,
  moduleSummary,
  readScope,
  toggleSwitch,
  writeScope,
  type PermissionModule,
  type ScopeControl,
  type ScopeLevel,
} from './rolePermissionDraft'

const props = defineProps<{
  open: boolean
  roleId: number | null
  canEditPermissions: boolean
  canManageRoles: boolean
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  copy: [role: RoleResponse]
  changed: []
}>()

const router = useRouter()

const TABS = [
  { key: 'permissions', label: '权限' },
  { key: 'members', label: '成员' },
  { key: 'preview', label: '预览' },
]

const MEMBER_STATUS_MAP: Readonly<Record<string, { status: 'active' | 'inactive' | 'danger', label: string }>> = {
  active: { status: 'active', label: '正常' },
  inactive: { status: 'inactive', label: '未激活' },
  suspended: { status: 'danger', label: '已停用' },
}

const resolveMemberStatus = (status: string): { status: 'active' | 'inactive' | 'danger', label: string } =>
  MEMBER_STATUS_MAP[status] ?? { status: 'inactive', label: '未知' }

const scopeValueClass = (value: string): string => {
  if (value === '无' || value === '不可见') return 'text-tone-danger'
  if (value === '自己的' || value === '仅自己' || value === '仅本人') return 'text-muted-foreground'
  return 'font-medium text-tone-success'
}

const activeTab = ref('permissions')
const query = ref('')
const activeModuleKey = ref('')
const bannerExpanded = ref(false)
const permissionListRef = ref<HTMLElement | null>(null)

const role = ref<RoleWithPermissions | null>(null)
const modules = ref<PermissionModule[]>([])
const catalogIdByCode = ref(new Map<string, number>())
const savedIdByCode = ref(new Map<string, number>())
const saved = ref<ReadonlySet<string>>(new Set())
const draft = ref<ReadonlySet<string>>(new Set())
const pending = ref<PermissionResponse[]>([])
type SheetViewState = 'loading' | 'error' | 'empty' | 'ready'

const permissionState = ref<SheetViewState>('loading')

const members = ref<RoleUserResponse[]>([])
const membersState = ref<SheetViewState>('loading')

const saving = ref(false)
const syncing = ref(false)
let loadId = 0

const changeCount = computed(() => countChanges(saved.value, draft.value))
const preview = computed(() => buildPermissionPreview(modules.value, draft.value))
const memberCount = computed(() => role.value?.member_count ?? 0)

const visibleModules = computed(() => query.value.trim() === ''
  ? modules.value
  : modules.value.filter(module => module.switches.some(item => matchesPermissionQuery(item, query.value))))
const activeModule = computed(() => visibleModules.value.find(module => module.key === activeModuleKey.value)
  ?? visibleModules.value[0])
const activeSwitches = computed(() => activeModule.value?.switches.filter(item => matchesPermissionQuery(item, query.value)) ?? [])

const applySaved = (permissions: readonly PermissionResponse[]): void => {
  savedIdByCode.value = new Map(permissions.map(permission => [permission.code, permission.id]))
  saved.value = new Set(savedIdByCode.value.keys())
  draft.value = new Set(saved.value)
}

const loadPermissions = async (roleId: number, requestId: number): Promise<void> => {
  permissionState.value = 'loading'
  try {
    const [catalog, detail] = await Promise.all([permissionApi.getCatalog(), roleApi.getRole(roleId)])
    const sync = detail.template_key !== null && detail.template_pending_count > 0
      ? await roleApi.getTemplateSync(roleId)
      : null
    if (requestId !== loadId) return
    role.value = detail
    modules.value = buildPermissionModules(catalog)
    catalogIdByCode.value = new Map(catalog.flatMap(group => group.permissions.map(item => [item.code, item.id])))
    pending.value = sync?.pending ?? []
    applySaved(detail.permissions)
    permissionState.value = 'ready'
  } catch {
    if (requestId === loadId) permissionState.value = 'error'
  }
}

const loadMembers = async (roleId: number, requestId: number): Promise<void> => {
  membersState.value = 'loading'
  try {
    const users = await roleApi.getRoleUsers(roleId)
    if (requestId !== loadId) return
    members.value = users
    membersState.value = users.length === 0 ? 'empty' : 'ready'
  } catch {
    if (requestId === loadId) membersState.value = 'error'
  }
}

watch(() => [props.open, props.roleId] as const, ([open, roleId]) => {
  if (!open || roleId === null) return
  const requestId = ++loadId
  role.value = null
  savedIdByCode.value = new Map()
  saved.value = new Set()
  draft.value = new Set()
  pending.value = []
  members.value = []
  activeTab.value = 'permissions'
  query.value = ''
  activeModuleKey.value = ''
  bannerExpanded.value = false
  void loadPermissions(roleId, requestId)
  void loadMembers(roleId, requestId)
}, { immediate: true })

watch([(): string | undefined => activeModule.value?.key, query], () => {
  if (permissionListRef.value !== null) {
    permissionListRef.value.scrollTop = 0
  }
})

/** 有未保存修改时先确认放弃；返回是否可以继续。 */
const confirmLeaveDraft = async (): Promise<boolean> => changeCount.value === 0 || await confirmDiscardChanges('close')

const handleOpenChange = async (open: boolean): Promise<void> => {
  if (!open && !(await confirmLeaveDraft())) return
  emit('update:open', open)
}

const handleCopy = async (): Promise<void> => {
  if (role.value === null || !(await confirmLeaveDraft())) return
  emit('copy', role.value)
}

const handleGoMembers = async (): Promise<void> => {
  if (!(await confirmLeaveDraft())) return
  emit('update:open', false)
  void router.push('/settings/members')
}

const handleScopeChange = (control: ScopeControl, level: ScopeLevel): void => {
  draft.value = writeScope(draft.value, control, level, modules.value)
}

const handleSwitchChange = (item: PermissionCatalogItem, enabled: boolean): void => {
  draft.value = toggleSwitch(draft.value, item, enabled, modules.value)
}

const handleSave = async (): Promise<void> => {
  if (props.roleId === null || changeCount.value === 0) return
  const ids = [...draft.value].flatMap((code) => {
    const id = catalogIdByCode.value.get(code) ?? savedIdByCode.value.get(code)
    return id === undefined ? [] : [id]
  })
  saving.value = true
  try {
    applySaved(await roleApi.updateRolePermissions(props.roleId, ids))
    toast.success('权限已保存')
    emit('changed')
  } catch (error) {
    handleApiError(error, '保存权限')
  } finally {
    saving.value = false
  }
}

const handleSync = async (): Promise<void> => {
  if (props.roleId === null) return
  syncing.value = true
  try {
    await roleApi.syncTemplate(props.roleId)
    const added = pending.value
    savedIdByCode.value = new Map([...savedIdByCode.value, ...added.map(permission => [permission.code, permission.id] as const)])
    saved.value = new Set([...saved.value, ...added.map(permission => permission.code)])
    draft.value = new Set([...draft.value, ...added.map(permission => permission.code)])
    pending.value = []
    bannerExpanded.value = false
    toast.success(`已同步 ${added.length} 项模板权限`)
    emit('changed')
  } catch (error) {
    handleApiError(error, '同步模板权限')
  } finally {
    syncing.value = false
  }
}
</script>

<template>
  <DetailSheetSurface :open="open" @update:open="handleOpenChange">
    <DetailSheetHeader class="shrink-0 border-b border-border px-space-6 pt-space-4 pb-0">
      <div class="flex items-start justify-between gap-space-4">
        <div class="flex min-w-0 flex-1 items-start gap-space-3">
          <Avatar class="h-12 w-12 shrink-0 bg-wash-hover text-xl font-semibold text-brand" aria-hidden="true">
            <AvatarFallback>{{ role?.name.charAt(0) || '角' }}</AvatarFallback>
          </Avatar>
          <div class="grid min-w-0 flex-1 gap-space-1">
            <DetailSheetTitle class="text-title font-semibold break-words">
              {{ role?.name ?? '角色权限' }}
            </DetailSheetTitle>
            <DetailSheetDescription class="flex flex-wrap items-center gap-space-2 text-caption text-muted-foreground">
              <template v-if="role">
                <Badge v-if="role.template_key" variant="secondary">系统模板</Badge>
                <Badge v-else variant="secondary" class="bg-brand/10 text-brand hover:bg-brand/10">自定义</Badge>
                <span class="tabular-nums">{{ memberCount }} 名成员</span>
              </template>
              <span v-else>正在加载角色</span>
            </DetailSheetDescription>
          </div>
        </div>
        <Button
          v-if="canManageRoles && role"
          type="button"
          variant="outline"
          size="sm"
          class="shrink-0"
          @click="handleCopy"
        >
          <Copy class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
          复制为新角色
        </Button>
      </div>
      <Tabs
        :model-value="activeTab"
        class="mt-3"
        @update:model-value="activeTab = String($event)"
      >
        <TabsList class="-mb-px h-auto w-full justify-start gap-6 rounded-none bg-transparent p-0 text-muted-foreground">
          <TabsTrigger
            v-for="tab in TABS"
            :key="tab.key"
            :value="tab.key"
            class="rounded-none border-b-2 border-transparent px-1 pt-1 pb-2.5 text-body font-medium text-muted-foreground shadow-none hover:text-foreground data-[state=active]:border-brand data-[state=active]:bg-transparent data-[state=active]:font-semibold data-[state=active]:text-brand data-[state=active]:shadow-none"
          >
            {{ tab.label }}
          </TabsTrigger>
        </TabsList>
      </Tabs>
    </DetailSheetHeader>

    <div
      v-if="activeTab !== 'preview'"
      data-testid="role-sheet-body"
      class="flex-1 min-h-0 overflow-y-auto bg-background md:flex md:flex-col md:overflow-hidden"
    >
      <div class="px-space-6 py-space-6 md:flex md:flex-1 md:min-h-0 md:flex-col">
        <DataViewStatePanel
          v-if="activeTab === 'permissions'"
          :state="permissionState"
          class="md:flex md:flex-1 md:min-h-0 md:flex-col"
          error-title="角色权限加载失败"
          error-description="请检查网络连接后重新加载。"
          @retry="roleId !== null && loadPermissions(roleId, loadId)"
        >
          <div class="grid gap-4 md:flex md:flex-1 md:min-h-0 md:flex-col">
            <div
              v-if="canEditPermissions && pending.length > 0"
              class="shrink-0 rounded-lg border border-warning/30 bg-warning/10 p-3"
            >
              <div class="flex flex-wrap items-center justify-between gap-2 text-body">
                <span class="flex items-center gap-2 text-foreground">
                  <Info class="h-4 w-4 shrink-0 text-tone-warning" aria-hidden="true" />
                  <span>模板新增 <span class="tabular-nums font-medium">{{ pending.length }}</span> 项权限</span>
                </span>
                <Button
                  type="button"
                  variant="link"
                  size="sm"
                  class="h-auto p-0"
                  :aria-expanded="bannerExpanded"
                  @click="bannerExpanded = !bannerExpanded"
                >
                  {{ bannerExpanded ? '收起' : '查看并同步' }}
                </Button>
              </div>
              <div v-if="bannerExpanded" class="mt-3 grid gap-3">
                <ul class="grid max-h-36 gap-1 overflow-y-auto text-caption text-muted-foreground">
                  <li v-for="permission in pending" :key="permission.id">{{ permission.name }}</li>
                </ul>
                <p class="text-caption text-muted-foreground">同步只新增以上权限，已有配置不变。</p>
                <div>
                  <Button type="button" variant="outline" size="sm" :loading="syncing" @click="handleSync">
                    同步 {{ pending.length }} 项权限
                  </Button>
                </div>
              </div>
            </div>

            <div class="grid gap-4 md:flex-1 md:min-h-0 md:grid-cols-[12rem_minmax(0,1fr)] md:grid-rows-[minmax(0,1fr)]">
              <nav class="grid content-start gap-2 md:flex md:min-h-0 md:flex-col" aria-label="权限模块">
                <InputField
                  id="role-permission-search"
                  class="shrink-0"
                  :model-value="query"
                  placeholder="搜索权限名称或说明"
                  @update:model-value="query = String($event)"
                />
                <div class="grid content-start gap-2 md:min-h-0 md:flex-1 md:overflow-y-auto">
                  <Button
                    v-for="module in visibleModules"
                    :key="module.key"
                    type="button"
                    variant="ghost"
                    class="h-auto justify-between gap-2 px-3 py-2"
                    :class="module.key === activeModule?.key ? 'bg-brand/10 text-brand hover:bg-brand/10 hover:text-brand' : ''"
                    :aria-current="module.key === activeModule?.key ? 'true' : undefined"
                    @click="activeModuleKey = module.key"
                  >
                    <span class="font-medium">{{ module.name }}</span>
                    <span
                      class="text-caption tabular-nums"
                      :class="module.key === activeModule?.key ? 'text-brand' : 'text-muted-foreground'"
                    >
                      {{ moduleSummary(module, draft) }}
                    </span>
                  </Button>
                  <p v-if="visibleModules.length === 0" class="px-3 text-caption text-muted-foreground">
                    没有匹配的权限
                  </p>
                </div>
              </nav>

              <section
                v-if="activeModule"
                class="grid content-start gap-4 md:flex md:min-h-0 md:flex-col"
                :aria-label="`${activeModule.name}权限`"
              >
                <template v-if="query.trim() === ''">
                  <div
                    v-for="control in activeModule.scopes"
                    :key="control.key"
                    class="flex shrink-0 flex-wrap items-center justify-between gap-3 rounded-lg border bg-card px-4 py-3"
                  >
                    <span :id="`role-scope-${control.key}`" class="inline-flex h-5 items-center text-body font-medium text-foreground">
                      {{ control.label }}
                    </span>
                    <div class="w-full sm:w-64">
                      <SegmentedChoiceControl
                        :model-value="readScope(control, draft)"
                        :options="control.options.map(option => ({ value: option.value, label: option.label, tone: 'choice' as const }))"
                        :disabled="!canEditPermissions"
                        :labelled-by="`role-scope-${control.key}`"
                        :id-prefix="`role-scope-${control.key}`"
                        :style="{ '--segmented-choice-columns': String(control.options.length) }"
                        @update:model-value="handleScopeChange(control, $event as ScopeLevel)"
                      />
                    </div>
                  </div>
                </template>
                <div
                  ref="permissionListRef"
                  data-testid="role-permission-list-card"
                  class="divide-y rounded-lg border bg-card md:flex-1 md:min-h-0 md:overflow-y-auto"
                >
                  <div
                    v-for="item in activeSwitches"
                    :key="item.code"
                    class="flex items-start justify-between gap-4 px-4 py-3"
                  >
                    <div class="grid min-w-0 gap-1">
                      <Label :for="`role-permission-${item.id}`" class="text-body font-medium text-foreground">
                        {{ item.name }}
                      </Label>
                      <p v-if="item.description" class="text-caption text-muted-foreground">{{ item.description }}</p>
                      <p
                        v-for="name in missingRequirements(item, draft, modules)"
                        :key="name"
                        class="text-caption text-muted-foreground"
                      >
                        需先开启「{{ name }}」
                      </p>
                    </div>
                    <Switch
                      :id="`role-permission-${item.id}`"
                      :model-value="draft.has(item.code)"
                      :disabled="!canEditPermissions || (!draft.has(item.code) && missingRequirements(item, draft, modules).length > 0)"
                      @update:model-value="handleSwitchChange(item, $event)"
                    />
                  </div>
                </div>
              </section>
            </div>
          </div>
        </DataViewStatePanel>

        <div v-else class="grid gap-3 md:flex md:flex-1 md:min-h-0 md:flex-col">
          <div class="flex shrink-0 justify-end">
            <Button type="button" variant="link" size="sm" class="h-auto p-0" @click="handleGoMembers">
              去成员管理
            </Button>
          </div>
          <DataViewStatePanel
            :state="membersState"
            class="md:flex md:flex-1 md:min-h-0 md:flex-col"
            loading-type="list"
            error-title="成员加载失败"
            error-description="请检查网络连接后重新加载。"
            empty-title="暂无成员"
            empty-description="在成员管理中为成员分配该角色。"
            @retry="roleId !== null && loadMembers(roleId, loadId)"
          >
            <ul
              data-testid="role-member-list-card"
              class="divide-y rounded-lg border bg-card md:flex-1 md:min-h-0 md:overflow-y-auto"
            >
              <li v-for="member in members" :key="member.id" class="flex items-center justify-between gap-4 px-4 py-3">
                <div class="grid min-w-0 gap-1">
                  <span class="truncate text-body font-medium text-foreground">{{ member.name }}</span>
                  <span class="truncate text-caption text-muted-foreground">{{ member.email }}</span>
                </div>
                <StatusBadge
                  type="generic"
                  :status="resolveMemberStatus(member.status).status"
                  :label="resolveMemberStatus(member.status).label"
                  size="small"
                />
              </li>
            </ul>
          </DataViewStatePanel>
        </div>
      </div>
    </div>

    <ScrollArea v-else class="flex-1 min-h-0 bg-background">
      <div class="px-space-6 py-space-6">
        <DataViewStatePanel
          :state="permissionState"
          error-title="角色权限加载失败"
          error-description="请检查网络连接后重新加载。"
          @retry="roleId !== null && loadPermissions(roleId, loadId)"
        >
          <div class="grid gap-6">
            <p v-if="changeCount > 0" class="rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-caption text-foreground">
              预览包含 <span class="tabular-nums font-medium">{{ changeCount }}</span> 项未保存的修改。
            </p>
            <div class="grid gap-4 md:grid-cols-2">
              <section class="grid content-start gap-3 rounded-lg border bg-card p-4" aria-labelledby="role-preview-menus">
                <h3 id="role-preview-menus" class="text-body font-semibold text-foreground">可见菜单</h3>
                <div class="grid gap-3 sm:grid-cols-2">
                  <div v-for="group in preview.businessMenus" :key="group.label" class="grid content-start gap-1">
                    <span class="text-caption text-muted-foreground">{{ group.label }}</span>
                    <span v-for="item in group.items" :key="item.path" class="text-body text-foreground">{{ item.label }}</span>
                  </div>
                  <div class="grid content-start gap-1">
                    <span class="text-caption text-muted-foreground">设置</span>
                    <span v-for="item in preview.settingsMenus" :key="item.id" class="text-body text-foreground">{{ item.label }}</span>
                  </div>
                </div>
              </section>
              <section class="grid content-start gap-3 rounded-lg border bg-card p-4" aria-labelledby="role-preview-scopes">
                <h3 id="role-preview-scopes" class="text-body font-semibold text-foreground">数据范围</h3>
                <dl class="grid gap-2">
                  <div
                    v-for="scope in preview.scopes"
                    :key="`${scope.module}-${scope.label}`"
                    class="flex items-center justify-between gap-2 text-body"
                  >
                    <dt class="text-muted-foreground">{{ scope.module }} · {{ scope.label }}</dt>
                    <dd :class="scopeValueClass(scope.value)">{{ scope.value }}</dd>
                  </div>
                </dl>
              </section>
            </div>
            <section class="grid gap-3" aria-labelledby="role-preview-abilities">
              <h3 id="role-preview-abilities" class="text-body font-semibold text-foreground">能做与不能做</h3>
              <div class="grid gap-3 md:grid-cols-2">
                <div v-for="module in preview.modules" :key="module.key" class="grid content-start gap-2 rounded-lg border bg-card p-4">
                  <div class="flex items-center justify-between gap-2">
                    <span class="text-body font-medium text-foreground">{{ module.name }}</span>
                    <span class="text-caption tabular-nums text-muted-foreground">
                      {{ module.can.length }}/{{ module.can.length + module.cannot.length }}
                    </span>
                  </div>
                  <ul class="grid gap-1">
                    <li
                      v-for="item in module.can"
                      :key="`can-${item}`"
                      class="flex items-center gap-2 text-caption text-foreground"
                    >
                      <Check class="h-3.5 w-3.5 shrink-0 text-tone-success" aria-hidden="true" />
                      <span>{{ item }}</span>
                    </li>
                    <li
                      v-for="item in module.cannot"
                      :key="`cannot-${item}`"
                      class="flex items-center gap-2 text-caption text-muted-foreground"
                    >
                      <X class="h-3.5 w-3.5 shrink-0 text-tone-danger" aria-hidden="true" />
                      <span>{{ item }}</span>
                    </li>
                  </ul>
                </div>
              </div>
            </section>
          </div>
        </DataViewStatePanel>
      </div>
    </ScrollArea>

    <DetailSheetFooter class="shrink-0 flex-row items-center justify-between gap-space-2 border-t border-border px-space-6 py-space-3">
      <div class="flex items-center gap-space-2">
        <template v-if="canEditPermissions && permissionState === 'ready'">
          <span class="text-caption tabular-nums text-muted-foreground">已修改 {{ changeCount }} 项</span>
          <Button type="button" variant="outline" :disabled="changeCount === 0 || saving" @click="draft = new Set(saved)">
            <RotateCcw class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
            放弃修改
          </Button>
        </template>
      </div>
      <div class="flex items-center gap-space-2">
        <Button
          v-if="canEditPermissions && permissionState === 'ready'"
          type="button"
          :disabled="changeCount === 0"
          :loading="saving"
          @click="handleSave"
        >
          <Check class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
          保存
        </Button>
        <Button type="button" variant="outline" :disabled="saving" @click="handleOpenChange(false)">
          <X class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
          关闭
        </Button>
      </div>
    </DetailSheetFooter>
  </DetailSheetSurface>
</template>
