<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowLeft, Info } from 'lucide-vue-next'
import automationApi from '@/api/automation'
import type { AutomationTemplate } from '@/schemas/automation'
import AutomationTemplateCard from '@/components/automation/AutomationTemplateCard.vue'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { ErrorState, LoadingSkeleton, TableToolbarButton } from '@/components/crmwolf'
import { usePageTitle } from '@/composables/usePageTitle'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { getSettingsNavigationItem } from '@/settingsNavigation'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import SettingsContent from '@/views/settings/SettingsContent.vue'
usePageTitle()

const router = useRouter()
const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const { canAccess, permissionsPending, permissionsUnavailable } = useSettingsAccess()
const settingsItem = getSettingsNavigationItem('automation')
const canCreate = computed(
  () =>
    settingsItem !== undefined
    && canAccess(settingsItem)
    && permissionStore.hasPermission('automation:create'),
)
const retryingPermissions = computed(() => permissionStore.loadState === 'loading')

const retryPermissions = async (): Promise<void> => {
  await teamStore.retryPermissionSync()
}
const templates = ref<AutomationTemplate[]>([])
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)

const businessTemplates = computed(() => templates.value.filter((t) => t.category !== 'base'))
const baseTemplates = computed(() => templates.value.filter((t) => t.category === 'base'))

const loadTemplates = async (): Promise<void> => {
  loading.value = true
  loadError.value = null
  try {
    templates.value = await automationApi.templates()
  } catch (err) {
    loadError.value = toFeedbackError(err, '加载自动化模板失败')
  } finally {
    loading.value = false
  }
}

watch(
  [canCreate, (): number | undefined => teamStore.currentTeam?.id],
  () => {
    if (canCreate.value && teamStore.currentTeam?.id !== undefined) {
      void loadTemplates()
    }
  },
  { immediate: true },
)
const selectTemplate = (tpl: AutomationTemplate): void => {
  void router.push({ path: '/settings/automation/new/edit', query: { template: tpl.key } })
}
</script>

<template>
  <SettingsContent ariaLabel="选择自动化模板">
    <ErrorState
      v-if="permissionsUnavailable"
      variant="error"
      title="权限信息暂不可用"
      description="暂时无法确认你的自动化权限，请重试权限同步。"
    >
      <template #action>
        <Button type="button" variant="outline" size="sm" :loading="retryingPermissions" @click="retryPermissions">
          重试权限同步
        </Button>
      </template>
    </ErrorState>

    <LoadingSkeleton v-else-if="permissionsPending" :rows="4" />

    <ErrorState
      v-else-if="!canCreate"
      variant="forbidden"
      title="无权新建自动化"
      description="当前角色缺少「新建自动化」权限，请联系团队管理员授权。"
    />

    <template v-else>
      <div class="flex flex-col gap-space-2 md:flex-row md:items-center md:justify-between">
        <div class="flex min-w-0 items-center gap-space-3">
          <TableToolbarButton
            icon-only
            tooltip="返回自动化列表"
            aria-label="返回自动化列表"
            @click="router.push('/settings/automation')"
          >
            <ArrowLeft class="size-4" aria-hidden="true" />
          </TableToolbarButton>
          <div class="min-w-0">
            <div class="text-body-strong text-foreground">选择一个助手型流程模板</div>
            <p class="mt-space-1 text-caption text-muted-foreground">
              首版自动化以结构化模板配置为主，先跑通关键业务场景，所有 CRM 写入动作都会先交由人工确认。
            </p>
          </div>
        </div>
      </div>

      <Alert variant="info">
        <Info class="size-4" aria-hidden="true" />
        <AlertDescription>
          范围说明：助手型流程支持只读查数、发送飞书卡片，以及需人工确认的新增客户动态、新建跟进任务、补充联系人资料；暂不开放修改合同/回款/发票或自动发起审批。
        </AlertDescription>
      </Alert>

      <ErrorState
        v-if="loadError"
        :title="loadError.title"
        :description="loadError.description"
      >
        <template #action>
          <Button type="button" variant="outline" size="sm" @click="loadTemplates">
            重新加载
          </Button>
        </template>
      </ErrorState>

      <LoadingSkeleton v-else-if="loading" :rows="4" />

      <template v-else>
        <section class="flex flex-col gap-space-3">
          <h2 class="text-body-strong text-foreground">业务场景模板</h2>
          <div class="grid grid-cols-1 gap-space-4 md:grid-cols-2">
            <AutomationTemplateCard
              v-for="tpl in businessTemplates"
              :key="tpl.key"
              :template="tpl"
              @select="selectTemplate"
            />
          </div>
        </section>

        <section v-if="baseTemplates.length > 0" class="flex flex-col gap-space-3">
          <h2 class="text-body-strong text-foreground">基础定时提醒</h2>
          <div class="grid grid-cols-1 gap-space-4 md:grid-cols-2">
            <AutomationTemplateCard
              v-for="tpl in baseTemplates"
              :key="tpl.key"
              :template="tpl"
              @select="selectTemplate"
            />
          </div>
        </section>
      </template>
    </template>
  </SettingsContent>
</template>
