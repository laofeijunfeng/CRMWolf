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
import { ErrorState, LoadingSkeleton, StatusBadge } from '@/components/crmwolf'
import { usePageTitle } from '@/composables/usePageTitle'
import { useSettingsAccess } from '@/composables/useSettingsAccess'
import { getSettingsNavigationItem } from '@/settingsNavigation'
import { usePermissionStore } from '@/stores/permissions'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import SettingsContent from '@/views/settings/SettingsContent.vue'

usePageTitle()

const route = useRoute()
const router = useRouter()
const permissionStore = usePermissionStore()
const { canAccess } = useSettingsAccess()

const settingsItem = getSettingsNavigationItem('automation')
const hasAccess = computed(() => settingsItem !== undefined && canAccess(settingsItem))
const canEdit = computed(() => permissionStore.hasPermission('automation:edit'))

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
      v-if="!hasAccess"
      variant="forbidden"
      title="无权查看运行详情"
      description="当前角色未开通「查看自动化」权限。"
    />

    <ErrorState
      v-else-if="loadError"
      :title="loadError.title"
      :description="loadError.description"
      @retry="loadRun"
    />

    <LoadingSkeleton v-else-if="loading || !run" :rows="6" />

    <template v-else>
      <header class="flex flex-wrap items-start justify-between gap-4">
        <div class="min-w-0">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            class="-ml-2 mb-1"
            @click="router.push(`/settings/automation/${run.automation_public_id || automationId}`)"
          >
            <ArrowLeft class="mr-1 size-4" aria-hidden="true" />
            返回自动化详情
          </Button>
          <div class="flex flex-wrap items-center gap-2">
            <h1 class="text-xl font-semibold tracking-tight text-foreground">{{ run.automation_name }}</h1>
            <StatusBadge type="automationRun" :status="run.status" />
            <Badge v-if="run.dry_run" variant="outline" class="border-dashed">
              试运行（不发通知、不写入 CRM）
            </Badge>
          </div>
          <p class="mt-1 text-xs text-muted-foreground">
            {{ triggerSourceLabel(run.trigger_source) }}
            · {{ run.version_number > 0 ? `版本 v${run.version_number}` : '草稿试运行' }}
            · 触发于 {{ formatTime(run.created_time) }}
            <span v-if="run.object_name"> · 对象：{{ run.object_name }}</span>
          </p>
        </div>
      </header>

      <div class="grid grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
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

        <aside class="flex flex-col gap-4">
          <template v-if="run.confirmations.length > 0">
            <div class="flex items-center justify-between px-1">
              <h2 class="text-sm font-semibold text-foreground">待确认写入</h2>
              <Badge variant="secondary">{{ run.confirmations.length }} 项</Badge>
            </div>
            <AutomationConfirmationCard
              v-for="card in run.confirmations"
              :key="card.public_id"
              :card="card"
              @updated="handleConfirmationUpdated"
            />
          </template>

          <section
            v-else
            class="rounded-xl border border-dashed border-border bg-muted/25 p-5 text-xs text-muted-foreground"
          >
            {{ run.dry_run ? '本次为试运行，不会生成待确认写入卡，也不会写入 CRM。' : '本次运行未产生需要人工确认的写入动作。' }}
          </section>

          <section
            v-if="run.links.length > 0"
            class="flex flex-col gap-2.5 rounded-xl border border-border bg-card p-5 shadow-xs"
          >
            <div class="flex items-center gap-1.5 text-sm font-semibold text-foreground">
              <Link2 class="size-4 text-primary" aria-hidden="true" />
              <span>相关业务对象</span>
            </div>
            <ul class="flex flex-col gap-2">
              <li v-for="(link, idx) in run.links" :key="idx">
                <RouterLink
                  :to="link.path"
                  class="inline-flex items-center gap-1.5 text-sm text-primary hover:underline"
                >
                  <span>{{ link.label }}</span>
                  <ExternalLink class="size-3.5" aria-hidden="true" />
                </RouterLink>
              </li>
            </ul>
          </section>
        </aside>
      </div>
    </template>
  </SettingsContent>
</template>
