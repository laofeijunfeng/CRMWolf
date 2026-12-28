<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ArrowLeft, ShieldCheck } from 'lucide-vue-next'
import automationApi from '@/api/automation'
import type { AutomationConfirmation } from '@/schemas/automation'
import AutomationConfirmationCard from '@/components/automation/AutomationConfirmationCard.vue'
import { Button } from '@/components/ui/button'
import { ErrorState, LoadingSkeleton } from '@/components/crmwolf'
import { usePageTitle } from '@/composables/usePageTitle'
import { usePermissionStore } from '@/stores/permissions'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import SettingsContent from '@/views/settings/SettingsContent.vue'

usePageTitle()
const route = useRoute()
const permissionStore = usePermissionStore()

const publicId = computed(() => String(route.params['publicId'] ?? ''))
const canViewAutomation = computed(() => permissionStore.hasPermission('automation:read'))

const card = ref<AutomationConfirmation | null>(null)
const loading = ref(false)
const loadError = ref<FeedbackError | null>(null)

const loadCard = async (): Promise<void> => {
  if (!publicId.value) return
  loading.value = true
  loadError.value = null
  try {
    card.value = await automationApi.getConfirmation(publicId.value)
  } catch (err) {
    loadError.value = toFeedbackError(err, '无法打开确认卡片')
  } finally {
    loading.value = false
  }
}

watch(publicId, () => {
  void loadCard()
}, { immediate: true })

const handleUpdated = (updated: AutomationConfirmation): void => {
  card.value = updated
}
</script>

<template>
  <SettingsContent ariaLabel="自动化写入确认">
    <div class="mx-auto flex w-full max-w-2xl flex-col gap-space-4">
      <div class="flex flex-wrap items-center justify-between gap-space-3">
        <Button as-child variant="ghost" size="sm">
          <RouterLink to="/assistant">
            <ArrowLeft class="size-4" aria-hidden="true" />
            返回工作台
          </RouterLink>
        </Button>

        <RouterLink
          v-if="canViewAutomation && card?.automation_public_id && card?.run_public_id"
          :to="`/settings/automation/${card.automation_public_id}/runs/${card.run_public_id}`"
          class="text-caption font-medium text-brand hover:underline"
        >
          查看完整运行记录
        </RouterLink>
      </div>

      <div class="flex items-start gap-space-3">
        <div class="flex size-10 shrink-0 items-center justify-center rounded-xl bg-surface-inset text-muted-foreground">
          <ShieldCheck class="size-5" aria-hidden="true" />
        </div>
        <div>
          <h2 class="text-body-strong text-foreground">自动化写入确认</h2>
          <p class="mt-space-1 text-body text-muted-foreground">
            {{ card?.automation_name ? `来自「${card.automation_name}」的待确认写入草稿，请核对后决定是否写入 CRM。` : '请核对以下草稿内容与依据，确认后才会写入 CRM。' }}
          </p>
        </div>
      </div>

      <ErrorState
        v-if="loadError"
        :title="loadError.title"
        :description="loadError.description"
      >
        <template #action>
          <Button type="button" variant="outline" size="sm" @click="loadCard">
            重新加载
          </Button>
        </template>
      </ErrorState>

      <LoadingSkeleton v-else-if="loading || !card" :rows="5" />

      <AutomationConfirmationCard
        v-else
        :card="card"
        @updated="handleUpdated"
      />
    </div>
  </SettingsContent>
</template>
