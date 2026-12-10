<script setup lang="ts">
import { CircleHelp } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { HoverInfo } from '@/components/crmwolf'
</script>

<template>
  <span class="follow-up-principles">
    <HoverInfo side="bottom" align="start" content-class="follow-up-principles__card">
      <template #trigger>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          class="follow-up-principles__trigger"
          aria-label="有效跟进评估原则"
        >
          <CircleHelp class="follow-up-principles__icon" />
        </Button>
      </template>
      <div class="follow-up-principles__content">
        <div class="follow-up-principles__title">有效跟进评估 6 大原则</div>
        <div>事实优先：记录客观事实，避免主观感受。</div>
        <div>动作闭环：明确时间、责任人和下一步。</div>
        <div>决策穿透：识别决策链和关键角色。</div>
        <div>阶段推进：体现销售阶段或关键节点变化。</div>
        <div>异议具象：写清异议原因和影响。</div>
        <div>信息可接力：他人可直接接手跟进。</div>
      </div>
    </HoverInfo>
  </span>
</template>

<style lang="scss">
@use '@/styles/tokens.scss' as *;

/* 非 scoped：悬浮卡经 Portal 渲染，content-class 落在 HoverInfo 内部元素上 */
.follow-up-principles {
  display: inline-flex;
}

.follow-up-principles .follow-up-principles__trigger {
  width: 24px;
  height: 24px;
  min-width: 24px;
  color: hsl(var(--muted-foreground));
}

.follow-up-principles .follow-up-principles__icon {
  width: 14px;
  height: 14px;
}

.follow-up-principles__card {
  width: 300px;
  padding: $space-2 $space-3;
}

.follow-up-principles__content {
  max-width: 300px;
  display: grid;
  gap: $space-1;
  font-size: var(--font-size-caption);
  line-height: 18px;
}

.follow-up-principles__title {
  color: hsl(var(--foreground));
  font-weight: 600;
}
</style>
