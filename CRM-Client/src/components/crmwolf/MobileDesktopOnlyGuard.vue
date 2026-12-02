<script setup lang="ts">
import { useRouter } from 'vue-router'
import { ArrowLeft, Copy, Monitor } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'

interface Props {
  title: string
}

defineProps<Props>()

const router = useRouter()

async function handleCopyLink(): Promise<void> {
  try {
    await navigator.clipboard.writeText(window.location.href)
    toast.success('页面链接已复制，请在桌面端打开')
  } catch {
    toast.error('复制失败，请手动复制浏览器地址栏链接')
  }
}
</script>

<template>
  <section class="settings-mobile-guard" aria-label="桌面端专属配置提示">
    <div class="settings-mobile-guard__card">
      <div class="settings-mobile-guard__icon" aria-hidden="true">
        <Monitor :size="28" />
      </div>
      <h2 class="settings-mobile-guard__title">请在桌面端管理「{{ title }}」</h2>
      <p class="settings-mobile-guard__desc">
        团队配置、审批流程与集成管理涉及复杂表单与权限规则，请在桌面浏览器中打开以获得完整体验。
      </p>
      <div class="settings-mobile-guard__actions">
        <Button type="button" class="settings-mobile-guard__btn" @click="handleCopyLink">
          <Copy :size="16" aria-hidden="true" />
          <span>复制页面链接</span>
        </Button>
        <Button type="button" variant="outline" class="settings-mobile-guard__btn" @click="router.push('/more')">
          <ArrowLeft :size="16" aria-hidden="true" />
          <span>返回更多</span>
        </Button>
      </div>
    </div>
  </section>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.settings-mobile-guard {
  display: none;
}

@media (max-width: $bp-sm - 1) {
  .settings-mobile-guard {
    display: flex;
    width: 100%;
    justify-content: center;
  }

  .settings-mobile-guard__card {
    width: 100%;
    max-width: 360px;
    padding: $space-6 $space-4;
    border-radius: var(--mobile-card-radius, var(--radius-lg));
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow, var(--shadow-1));
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    gap: $space-3;
  }

  .settings-mobile-guard__icon {
    width: 56px;
    height: 56px;
    border-radius: 50%;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: color-mix(in srgb, hsl(var(--brand)) 12%, hsl(var(--card)));
    color: hsl(var(--brand));
  }

  .settings-mobile-guard__title {
    margin: 0;
    font-size: var(--font-size-subtitle);
    font-weight: 600;
    color: hsl(var(--foreground));
  }

  .settings-mobile-guard__desc {
    margin: 0;
    font-size: var(--font-size-body);
    line-height: 1.6;
    color: hsl(var(--muted-foreground));
  }

  .settings-mobile-guard__actions {
    width: 100%;
    margin-top: $space-2;
    display: flex;
    flex-direction: column;
    gap: $space-2;
  }

  .settings-mobile-guard__btn {
    width: 100%;
    min-height: var(--touch-target);
    border-radius: var(--radius-lg);
    gap: $space-2;
  }
}
</style>
