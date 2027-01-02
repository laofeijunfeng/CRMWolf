<script setup lang="ts">
/**
 * DetailGroup - 详情抽屉正文里的一张白卡
 *
 * 桌面：画布上的独立圆角白卡。卡头一行 = 24px 语气图标片 + 标题 + 计数胶囊 +（徽标）+ 灰字概况 + 右侧动作；
 * 正文贴在卡头下面——行列表通栏（行自带内边距），字段表、进度、笔记留 16px 左右内边距。
 * 0 条 / 加载中 / 加载失败不占正文：压成卡头一行，动作（＋ 添加 / 重试）照样在行尾。
 * `flat`：不画卡，只有标题 + 内容，组间发丝线——给右栏白纸和思考轨迹。
 * < 768px：保持旧样式（灰底上的小标题分组；`mobileCard` = 旧 ListCard 子面板皮肤），空态由卡内列表自己说。
 */
import { computed, type Component } from 'vue'
import { CircleHelp } from 'lucide-vue-next'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { cn } from '@/lib/utils'
import type { DetailGroupState } from './detailGroup'
import type { DetailTone } from './detailTone'

interface Props {
  title: string
  count?: number | undefined
  /** 计数的 data-testid，供既有测试契约定位 */
  countTestId?: string | undefined
  icon?: Component | undefined
  /** 标题图标片的语气；不传 = 灰底块 */
  tone?: DetailTone | undefined
  help?: string | undefined
  /** 计数后面的一句灰字概况，如「已回 ¥360,000 · 待回 ¥760,000」 */
  summary?: string | undefined
  /** 右侧按钮文案；等价于自定义 #action 插槽 */
  actionLabel?: string | undefined
  /** 右侧按钮的 aria-label；缺省时用按钮文案作无障碍名称 */
  actionAriaLabel?: string | undefined
  /** 右侧按钮的图标；添加类动作传 Plus */
  actionIcon?: Component | undefined
  /** link = 品牌色文字（「打开 ›」）；默认描边小按钮 */
  actionVariant?: 'button' | 'link' | undefined
  /** 0 条时的一句话；需要同时传 count */
  emptyText?: string | undefined
  /** 首次加载 / 加载失败（已有数据时的刷新传 ready） */
  state?: DetailGroupState | undefined
  /** <768px 时渲染为旧 ListCard 子面板卡片皮肤（桌面不受影响） */
  mobileCard?: boolean | undefined
  /** 不画标题行（内容自己就能说明是什么，如阶段色块、业务旅程页签） */
  showHead?: boolean | undefined
  flat?: boolean | undefined
  /** 正文贴卡边；直接放 DetailRowList 时自动识别，列表外面包了一层才需要传 */
  flush?: boolean | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  count: undefined,
  countTestId: undefined,
  icon: undefined,
  tone: undefined,
  help: undefined,
  summary: undefined,
  actionLabel: undefined,
  actionAriaLabel: undefined,
  actionIcon: undefined,
  actionVariant: 'button',
  emptyText: undefined,
  state: 'ready',
  mobileCard: false,
  showHead: true,
  flat: false,
  flush: false,
  class: undefined,
})

const emit = defineEmits<{
  /** actionLabel 按钮点击；自定义按钮请用 #action 插槽 */
  action: []
  retry: []
}>()

const isMobile = useMobileViewport()

/** 桌面压成卡头一行的三种情况；null = 正常画正文 */
const headOnly = computed<'loading' | 'error' | 'empty' | null>(() => {
  if (isMobile.value || props.flat || !props.showHead) return null
  if (props.state !== 'ready') return props.state
  return props.emptyText !== undefined && props.count === 0 ? 'empty' : null
})
const headLine = computed<string>(() => {
  if (headOnly.value === 'loading') return '加载中…'
  if (headOnly.value === 'error') return '加载失败'
  if (headOnly.value === 'empty') return props.emptyText ?? ''
  return props.summary ?? ''
})
/** 没拿到数据时不写条数，免得把「没加载出来」看成「0 条」 */
const countVisible = computed<boolean>(() => (
  props.count !== undefined && headOnly.value !== 'loading' && headOnly.value !== 'error'
))
</script>

<template>
  <section
    :class="cn('grp', flat ? 'grp--flat' : 'grp--card', mobileCard && 'grp--mobile-card', !showHead && 'grp--headless', headOnly !== null && 'grp--head-only', props.class)"
    :aria-busy="headOnly === 'loading' ? true : undefined"
  >
    <div v-if="showHead" class="grp__head">
      <h3 class="grp__title">
        <span v-if="icon" class="grp__icon" :data-tone="tone ?? 'neutral'" aria-hidden="true"><component :is="icon" /></span>
        <span>{{ title }}<template v-if="countVisible"><span class="grp__dot"> · </span><span class="grp__count" :data-testid="countTestId">{{ count }}</span></template></span>
        <slot name="titleExtra" />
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
      <p v-if="headLine !== ''" class="grp__line" :role="headOnly !== null ? 'status' : undefined">{{ headLine }}</p>
      <div class="grp__acts">
        <div v-if="$slots['headerExtra']" class="grp__extra">
          <slot name="headerExtra" />
        </div>
        <button v-if="headOnly === 'error'" type="button" class="grp__btn" :aria-label="`重试加载${title}`" @click="emit('retry')">
          <span>重试</span>
        </button>
        <slot name="action">
          <button
            v-if="actionLabel"
            type="button"
            class="grp__btn"
            :class="{ 'grp__btn--link': actionVariant === 'link' }"
            :aria-label="actionAriaLabel"
            @click="emit('action')"
          >
            <component :is="actionIcon" v-if="actionIcon" aria-hidden="true" />
            <span>{{ actionLabel }}</span>
          </button>
        </slot>
      </div>
    </div>
    <div v-if="headOnly === null && $slots['default']" class="grp__body" :class="{ 'grp__body--flush': flush }">
      <slot />
    </div>
  </section>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// ---------- 底稿：无卡分组（flat，以及手机上的全部分组） ----------
.grp {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  padding: 12px 0;

  &:last-child {
    padding-bottom: 0;
  }

  & + & {
    border-top: 1px solid var(--hairline);
  }
}

// 没有标题行：不再留标题上方的 12px
.grp--headless {
  padding-top: 0;
}

// 无卡时正文不成盒：内容直接是分组的子项（间距沿用分组的 6px）
.grp__body {
  display: contents;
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

.grp__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: var(--control-h-xs);
  height: var(--control-h-xs);
  border-radius: var(--radius-sm);
  background: hsl(var(--muted));

  svg {
    width: var(--icon-xs);
    height: var(--icon-xs);
  }

  &[data-tone='neutral'] {
    color: hsl(var(--muted-foreground));
  }

  // 语气片：底 12%、图形 62%，和 DetailRecordRow 的图标片同一配方
  &:not([data-tone='neutral']) {
    background: color-mix(in srgb, hsl(var(--tone)) var(--status-bg-mix), transparent);
  }
}

.grp__line {
  flex: 1 1 auto;
  min-width: 0;
  margin: 0;
  font-size: var(--font-size-control-sm);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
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

// ---------- 桌面：标题 14/600、计数胶囊、独立白卡 ----------
@media (min-width: $bp-sm) {
  .grp__title {
    gap: 8px;
    font-size: var(--font-size-body);
    line-height: var(--line-height-body);
    font-weight: 600;
    color: hsl(var(--foreground));
  }

  .grp__dot {
    display: none;
  }

  .grp__count {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 20px;
    height: 20px;
    margin-left: 8px;
    padding: 0 6px;
    border-radius: var(--radius-pill);
    background: hsl(var(--muted));
    color: hsl(var(--muted-foreground));
    font-size: var(--font-size-caption);
    font-weight: 500;
    line-height: 1;
    font-variant-numeric: tabular-nums;
  }

  .grp--card {
    gap: 0;
    padding: 0;
    overflow: hidden;
    background: hsl(var(--card));
    border: 1px solid var(--hairline);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow-1);

    > .grp__head {
      min-height: 44px;
      padding: 8px $space-4;
    }

    > .grp__body {
      display: flex;
      flex-direction: column;
      gap: $space-3;
      min-width: 0;
      padding: $space-3 $space-4;
    }

    > .grp__head + .grp__body {
      border-top: 1px solid var(--hairline);
    }

    // 行列表和字段表通栏：行自带 16px 左右内边距，分隔线顶到卡边
    > .grp__body:has(> .list-card, > .fields),
    > .grp__body--flush {
      gap: 0;
      padding: 0;
    }

    .grp__acts {
      gap: 8px;
    }

    .grp__btn {
      height: var(--control-h-sm);
      padding: 0 10px;
      border: 1px solid hsl(var(--input));
      border-radius: var(--radius-md);
      background: hsl(var(--card));
      color: hsl(var(--foreground));
      font-size: var(--font-size-control-sm);

      &:hover {
        background: var(--wash-hover);
      }
    }

    .grp__btn--link {
      padding: 0 4px;
      border-color: transparent;
      color: hsl(var(--brand));
    }
  }
}

// ---------- < 768px：不带图标片；mobileCard 回到旧 ListCard 子面板皮肤 ----------
// 标题入卡、计数胶囊、卡内列表不再叠圆角；旧移动端隐藏卡头按钮，但 #headerExtra（如风险提示）保持可见。
@media (max-width: $bp-sm - 1) {
  .grp__icon {
    display: none;
  }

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
