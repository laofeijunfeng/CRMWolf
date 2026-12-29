<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Loader2, MessageSquareOff } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { useInternalDiscussionInboxStore } from '@/stores/internalDiscussionInbox'

const route = useRoute()
const router = useRouter()
const inboxStore = useInternalDiscussionInboxStore()

const loading = ref(true)
const failed = ref(false)

async function resolveAndOpen(): Promise<void> {
  const rawId = route.params['publicId']
  const publicId = typeof rawId === 'string' ? rawId.trim() : ''
  if (!publicId) {
    failed.value = true
    loading.value = false
    return
  }

  loading.value = true
  failed.value = false
  const opened = await inboxStore.openDiscussionByPublicId(publicId)
  loading.value = false
  if (opened) {
    void router.replace('/assistant')
  } else {
    failed.value = true
  }
}

function goHome(): void {
  void router.replace('/assistant')
}

onMounted(() => {
  void resolveAndOpen()
})
</script>

<template>
  <div
    class="flex min-h-[60vh] items-center justify-center p-[var(--page-padding)]"
    data-testid="discussion-deep-link-view"
  >
    <div
      v-if="loading"
      class="flex w-full max-w-[var(--dialog-w-sm)] flex-col items-center gap-2 rounded-xl border border-border bg-card px-6 py-8 text-center shadow-1"
    >
      <Loader2 class="size-icon-lg animate-spin text-brand" aria-hidden="true" />
      <p class="m-0 text-body-strong font-semibold text-foreground">正在打开协作讨论…</p>
      <p class="m-0 text-caption text-muted-foreground">正在校验查看权限：有权者直达客户动态，受限角色将打开脱敏回复浮层</p>
    </div>

    <div
      v-else-if="failed"
      class="flex w-full max-w-[var(--dialog-w-sm)] flex-col items-center gap-2 rounded-xl border border-border bg-card px-6 py-8 text-center shadow-1"
    >
      <MessageSquareOff class="size-icon-lg text-muted-foreground" aria-hidden="true" />
      <p class="m-0 text-body-strong font-semibold text-foreground">无法打开该讨论</p>
      <p class="m-0 text-caption text-muted-foreground">该讨论可能已被删除，或你当前没有查看权限。</p>
      <div class="mt-2 flex items-center gap-2">
        <Button type="button" variant="outline" size="sm" @click="resolveAndOpen">
          重试
        </Button>
        <Button type="button" size="sm" @click="goHome">
          返回工作台
        </Button>
      </div>
    </div>
  </div>
</template>
