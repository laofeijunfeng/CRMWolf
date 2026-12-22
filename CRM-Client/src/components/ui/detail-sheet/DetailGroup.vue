<script setup lang="ts">
/**
 * DetailGroup - 纸面抽屉分组
 *
 * 小标题（12/16 500 muted，内联「· N」计数）+ 可选帮助气泡 + 右侧文字按钮；
 * 桌面标题可带一枚 20px 语气小图标片（`icon` + `tone`），给黑白字段表一个锚点；颜色只在片子上。
 * 组内用发丝线分隔，无卡片、无阴影。contained 变体给内嵌浅底（提醒规则 / 移动空面板）；
 * mobileCard 变体让 <768px 回到旧子面板卡片皮肤（标题入卡、计数胶囊、隐藏文字按钮）。
 */
import type { Component } from 'vue'
import { CircleHelp } from 'lucide-vue-next'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import type { DetailTone } from './detailTone'

interface Props {
  title: string
  count?: number | undefined
  /** 计数的 data-testid，供既有测试契约定位 */
  countTestId?: string | undefined
  icon?: Component | undefined
  help?: string | undefined
  /** 右侧文字按钮文案；等价于自定义 #action 插槽 */
  actionLabel?: string | undefined
  /** 右侧文字按钮的 aria-label；缺省时用按钮文案作无障碍名称 */
  actionAriaLabel?: string | undefined
  contained?: boolean | undefined
  /** <768px 时渲染为旧 ListCard 子面板卡片皮肤（桌面不受影响） */
  mobileCard?: boolean | undefined
  /** 不画标题行（内容自己就能说明是什么，比如客户详情的业务旅程页签——＋ 在页签条右端） */
  showHead?: boolean | undefined
  /** 标题小图标片的语气；没有 icon 时不画片子 */
  tone?: DetailTone | undefined
  /** 紧跟上一段（段落间距已经把它和上一段分开）：不再叠标题上方的内边距，标题顶边到上一段底边 = 段落间距 */
  offset?: boolean | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  count: undefined,
  countTestId: undefined,
  icon: undefined,
  help: undefined,
  actionLabel: undefined,
  actionAriaLabel: undefined,
  contained: false,
  mobileCard: false,
  showHead: true,
  class: undefined,
  tone: undefined,
  offset: false,
})

const emit = defineEmits<{
  /** actionLabel 按钮点击；自定义按钮请用 #action 插槽 */
  action: []
}>()
</script>

<template>
  <section :class="cn('grp', contained && 'grp--contained', mobileCard && 'grp--mobile-card', !showHead && 'grp--headless', offset && 'grp--offset', props.class)">
    <div v-if="showHead" class="grp__head">
      <h3 class="grp__title">
        <span v-if="icon" class="grp__icon" :data-tone="props.tone" aria-hidden="true"><component :is="icon" /></span>
        <span>{{ title }}<template v-if="count !== undefined"><span class="grp__dot"> · </span><span class="grp__count" :data-testid="countTestId">{{ count }}</span></template></span>
        <slot name="titleHelp" />
        <Tooltip v-if="help">
          <TooltipTrigger as-child>
            <button type="button" class="grp__help" :aria-label="help" @click.stop>
              <CircleHelp aria-hidden="true" />
            </button>
          </TooltipTrigger>
          <TooltipContent>{{ help }}</TooltipContent>
        </Tooltip>
      </h3>
      <div class="grp__acts">
        <div v-if="$slots['headerExtra']" class="grp__extra">
          <slot name="headerExtra" />
        </div>
        <slot name="action">
          <button v-if="actionLabel" type="button" class="grp__btn" :aria-label="actionAriaLabel" @click="emit('action')">
            <slot name="actionIcon" />
            <span>{{ actionLabel }}</span>
          </button>
        </slot>
      </div>
    </div>
    <slot />
  </section>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.grp {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px 0;

  &:last-child {
    padding-bottom: 0;
  }

  & + & {
    border-top: 1px solid var(--hairline);
  }
}

// 没有标题行（headless）或紧跟上一段（offset）：不再留标题上方的 12px，内容 / 标题直接落在段落间距上
.grp--headless,
.grp--offset {
  padding-top: 0;
}

.grp--contained {
  background: var(--surface-inset);
  border-radius: var(--radius-lg);
  padding: 12px 16px;
}

.grp__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 24px;
}

.grp__title {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  min-width: 0;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  font-weight: 500;
  color: hsl(var(--muted-foreground));
}

// 桌面（v2）：分组标题 14/20 600 前景色，计数保持次要色；<768px 沿用旧皮肤。
@media (min-width: $bp-sm) {
  .grp__title {
    font-size: var(--font-size-body);
    line-height: var(--line-height-body);
    font-weight: 600;
    color: hsl(var(--foreground));
  }

  // 计数「· N」整体回到 12/16 次要色（设计稿：标题 14/600，计数 12/500 muted）
  .grp__dot,
  .grp__count {
    font-size: var(--font-size-caption);
    line-height: var(--line-height-caption);
    font-weight: 500;
    color: hsl(var(--muted-foreground));
  }
}

.grp__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--icon-xs);
  height: var(--icon-xs);
  flex: none;

  svg {
    width: var(--icon-xs);
    height: var(--icon-xs);
  }
}

// 桌面（v2）：带语气的标题小图标片 = 20px，配方同入口行图标片（底 12%、图形 62%；neutral / 不传语气 = 灰底块）
@media (min-width: $bp-sm) {
  .grp__icon[data-tone] {
    width: var(--entry-record-icon);
    height: var(--entry-record-icon);
    border-radius: var(--radius-sm);
    background: hsl(var(--muted));
    color: hsl(var(--muted-foreground));

    &:not([data-tone='neutral']) {
      background: color-mix(in srgb, hsl(var(--tone)) var(--status-bg-mix), transparent);
      color: color-mix(in srgb, hsl(var(--tone)) var(--status-fg-mix), hsl(var(--foreground)));
    }
  }
}

// <768px：标题不带图标片（移动端面板标题保持原样）
@media (max-width: $bp-sm - 1) {
  .grp__icon {
    display: none;
  }
}

.grp__help {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  padding: 0;
  border: 0;
  background: transparent;
  color: hsl(var(--muted-foreground));
  cursor: pointer;

  svg {
    width: var(--icon-xs);
    height: var(--icon-xs);
  }

  &:hover {
    color: hsl(var(--foreground));
  }
}

.grp__acts {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: none;
}

.grp__extra {
  display: contents;
}

.grp__btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: var(--control-h-xs);
  padding: 0 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition:
    background-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
    color: hsl(var(--foreground));
  }

  :deep(svg) {
    width: var(--icon-xs);
    height: var(--icon-xs);
  }
}

// <768px：回到旧 ListCard 子面板卡片皮肤——标题入卡、计数胶囊、卡内列表不再叠圆角；
// 旧移动端隐藏卡头操作按钮，但 #headerExtra（如风险提示）保持可见。
@media (max-width: $bp-sm - 1) {
  .grp.grp--mobile-card {
    gap: 0;
    padding: 0;
    overflow: hidden;
    background: hsl(var(--card));
    border: 1px solid hsl(var(--border) / 0.55);
    border-radius: var(--mobile-panel-radius);
    box-shadow: var(--shadow-1);

    &:last-child {
      padding-bottom: 0;
    }
  }

  .grp--mobile-card .grp__head {
    min-height: 0;
    padding: 11px 16px 6px;
  }

  .grp--mobile-card .grp__title {
    font-size: var(--font-size-body);
    line-height: var(--line-height-body);
    font-weight: 600;
    color: hsl(var(--foreground));
  }

  .grp--mobile-card .grp__dot {
    display: none;
  }

  .grp--mobile-card .grp__count {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 18px;
    height: 18px;
    padding: 0 5px;
    border-radius: var(--radius-pill);
    background: hsl(var(--muted));
    color: hsl(var(--muted-foreground));
    font-size: var(--font-size-caption);
    font-weight: 600;
    line-height: 1;
  }

  .grp--mobile-card .grp__acts > :not(.grp__extra) {
    display: none;
  }

  // 宿主可能还给卡内列表留着旧的移动端卡片样式，这里一并归零（选择器多一级以保证优先）。
  .grp.grp--mobile-card :deep(.list-card) {
    border: 0;
    border-radius: 0;
    background: transparent;
    box-shadow: none;
  }
}
</style>
