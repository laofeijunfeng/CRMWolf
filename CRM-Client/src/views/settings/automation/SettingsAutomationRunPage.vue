<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ArrowLeft, ExternalLink, Link2 } from 'lucide-vue-next'
import automationApi from '@/api/automation'
import type { AutomationConfirmation, AutomationRunDetail } from '@/schemas/automation'
import AutomationConfirmationCard from '@/components/automation/AutomationConfirmationCard.vue'
import AutomationRunTimeline from '@/components/automation/AutomationRunTimeline.vue'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { CopyableText, ErrorState, LoadingSkeleton, StatusBadge, TableToolbarButton } from '@/components/crmwolf'
import { usePageTitle } from '@/composables/usePageTitle'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { getSettingsNavigationItem } from '@/settingsNavigation'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import SettingsContent from '@/views/settings/SettingsContent.vue'

usePageTitle()

const route = useRoute()
const router = useRouter()
const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const { canAccess, permissionsPending, permissionsUnavailable } = useSettingsAccess()

const settingsItem = getSettingsNavigationItem('automation')
const hasAccess = computed(() => settingsItem !== undefined && canAccess(settingsItem))
const canEdit = computed(() => permissionStore.hasPermission('automation:edit'))
const retryingPermissions = computed(() => permissionStore.loadState === 'loading')

const retryPermissions = async (): Promise<void> => {
  await teamStore.retryPermissionSync()
}

const automationId = computed(() => String(route.params['id'] ?? ''))
const runId = computed(() => String(route.params['runId'] ?? ''))

const run = ref<AutomationRunDetail | null>(null)
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)

const loadRun = async (): Promise<void> => {
  if (!hasAccess.value || !runId.value) return
  loading.value = true
  loadError.value = null
  try {
    run.value = await automationApi.getRun(runId.value)
  } catch (err) {
    loadError.value = toFeedbackError(err, '加载运行详情失败')
  } finally {
    loading.value = false
  }
}

watch([hasAccess, runId], () => {
  void loadRun()
}, { immediate: true })

const formatTime = (iso: string | null | undefined): string => {
  if (iso === null || iso === undefined || iso === '') return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  const h = String(date.getHours()).padStart(2, '0')
  const min = String(date.getMinutes()).padStart(2, '0')
  return `${date.getFullYear()}-${m}-${d} ${h}:${min}`
}

const triggerSourceLabel = (source: string): string => {
  if (source === 'schedule') return '定时触发'
  if (source === 'event') return '事件触发'
  if (source === 'manual') return '手动运行'
  if (source === 'dry_run') return '试运行'
  return source
}

const handleConfirmationUpdated = (updated: AutomationConfirmation): void => {
  if (!run.value) return
  run.value = {
    ...run.value,
    confirmations: run.value.confirmations.map((c) => (c.public_id === updated.public_id ? updated : c)),
  }
  void loadRun()
}
</script>

<template>
  <SettingsContent ariaLabel="自动化运行详情">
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

    <LoadingSkeleton v-else-if="permissionsPending" :rows="6" />

    <ErrorState
      v-else-if="!hasAccess"
      variant="forbidden"
      title="无权查看运行详情"
      description="当前角色未开通「查看自动化」权限。"
    />

    <ErrorState
      v-else-if="loadError"
      :title="loadError.title"
      :description="loadError.description"
    >
      <template #action>
        <Button type="button" variant="outline" size="sm" @click="loadRun">
          重新加载
        </Button>
      </template>
    </ErrorState>

    <LoadingSkeleton v-else-if="loading || !run" :rows="6" />

    <template v-else>
      <div class="flex flex-col gap-space-2 md:flex-row md:items-center md:justify-between">
        <div class="flex min-w-0 items-start gap-space-3">
          <TableToolbarButton
            icon-only
            tooltip="返回自动化详情"
            aria-label="返回自动化详情"
            @click="router.push(`/settings/automation/${run.automation_public_id || automationId}`)"
          >
            <ArrowLeft class="size-4" aria-hidden="true" />
          </TableToolbarButton>
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-space-2">
              <span class="truncate text-body-strong text-foreground">{{ run.automation_name }}</span>
              <StatusBadge type="automationRun" :status="run.status" size="small" />
              <CopyableText :value="run.public_id" label="运行编号" class="text-caption" />
              <Badge v-if="run.dry_run" variant="outline" class="border-dashed font-medium">
                试运行（不发通知、不写入 CRM）
              </Badge>
            </div>
            <p class="mt-space-1 text-caption tabular-nums text-muted-foreground">
              {{ triggerSourceLabel(run.trigger_source) }}
              · {{ run.version_number > 0 ? `版本 v${run.version_number}` : '草稿试运行' }}
              · 触发于 {{ formatTime(run.created_time) }}
              <span v-if="run.object_name"> · 对象：{{ run.object_name }}</span>
            </p>
          </div>
        </div>
      </div>

      <div class="grid grid-cols-1 items-start gap-space-4 md:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <AutomationRunTimeline :run="run">
          <template #error-actions>
            <Button
              v-if="canEdit"
              type="button"
              size="sm"
              @click="router.push(`/settings/automation/${run.automation_public_id}/edit`)"
            >
              修改并重新试运行
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              @click="router.push(`/settings/automation/${run.automation_public_id}`)"
            >
              查看自动化
            </Button>
          </template>
        </AutomationRunTimeline>

        <aside class="flex flex-col gap-space-4">
          <template v-if="run.confirmations.length > 0">
            <div class="flex items-center justify-between px-space-1">
              <h2 class="text-body-strong text-foreground">待确认写入</h2>
              <Badge variant="secondary" class="font-medium tabular-nums">{{ run.confirmations.length }} 项</Badge>
            </div>
            <AutomationConfirmationCard
              v-for="card in run.confirmations"
              :key="card.public_id"
              :card="card"
              @updated="handleConfirmationUpdated"
            />
          </template>

          <Card
            v-else
            class="border-dashed bg-muted/20 p-space-4 text-caption text-muted-foreground shadow-none"
          >
            {{ run.dry_run ? '本次为试运行，不会生成待确认写入卡，也不会写入 CRM。' : '本次运行未产生需要人工确认的写入动作。' }}
          </Card>

          <Card
            v-if="run.links.length > 0"
            class="flex flex-col gap-space-3 p-space-4"
          >
            <div class="flex items-center gap-space-2 text-body-strong text-foreground">
              <Link2 class="size-4 text-brand" aria-hidden="true" />
              <span>相关业务对象</span>
            </div>
            <ul class="flex flex-col gap-space-2">
              <li v-for="(link, idx) in run.links" :key="idx">
                <RouterLink
                  :to="link.path"
                  class="inline-flex items-center gap-space-1 text-body font-medium text-brand hover:underline"
                >
                  <span>{{ link.label }}</span>
                  <ExternalLink class="size-3.5" aria-hidden="true" />
                </RouterLink>
              </li>
            </ul>
          </Card>
        </aside>
      </div>
    </template>
  </SettingsContent>
</template>
