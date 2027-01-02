<script setup lang="ts">
/**
 * DetailHero - 详情抽屉顶栏主行
 *
 * 左：44px 圆角头像片（业务对象一个字，`tone` 给语气）；
 * 中：名称 + 徽标，下面一行「编号胶囊 · 客户 · … · 所属旅程 ›」；右：至多一个 KPI。
 * 头像、徽标、编号、旅程链接、KPI 均走插槽透传，保持 ui 层不依赖 crmwolf。
 */
import { computed } from 'vue'

import type { DetailHeroFact } from './detailHero'
import type { DetailTone } from './detailTone'

export type { DetailHeroFact }

interface Props {
  title?: string | undefined
  initial?: string | undefined
  /** 头像片语气；和这类单据在列表里的图标片同一个颜色 */
  tone?: DetailTone | undefined
  /** 编号等可复制值；未提供 #number 插槽时按纯文本渲染 */
  number?: string | null | undefined
  facts?: (string | DetailHeroFact | null | undefined)[] | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  title: undefined,
  initial: undefined,
  tone: 'brand',
  number: undefined,
  facts: undefined,
  class: undefined,
})

const visibleFacts = computed<DetailHeroFact[]>(() =>
  (props.facts ?? [])
    .map((fact): DetailHeroFact | null => {
      if (fact === null || fact === undefined) return null
      if (typeof fact === 'string') return fact.trim() === '' ? null : { text: fact }
      return fact.text.trim() === '' ? null : fact
    })
    .filter((fact): fact is DetailHeroFact => fact !== null),
)
const hasNumber = computed<boolean>(() => props.number !== undefined && props.number !== null && props.number !== '')
</script>

<template>
  <div :class="['hero', props.class]">
    <div class="hero__row">
      <slot name="avatar">
        <span v-if="initial" class="hero__mav" :data-tone="tone" aria-hidden="true">{{ initial }}</span>
      </slot>
      <div class="hero__text">
        <div v-if="title !== undefined || $slots['title'] || $slots['badge']" class="hero__name">
          <slot name="title">
            <h2 class="hero__title-text">{{ title }}</h2>
          </slot>
          <slot name="badge" />
        </div>
        <div v-if="$slots['number'] || hasNumber || visibleFacts.length > 0 || $slots['journey']" class="hero__facts">
          <span v-if="$slots['number'] || hasNumber" class="hero__num">
            <slot name="number">{{ number }}</slot>
          </span>
          <span
            v-for="(fact, index) in visibleFacts"
            :key="index"
            class="hero__fact"
            :data-tone="fact.tone"
            :class="{ 'hero__fact--mono': fact.mono }"
          >{{ fact.text }}</span>
          <span v-if="$slots['journey']" class="hero__fact">
            <slot name="journey" />
          </span>
        </div>
      </div>
      <slot name="kpi" />
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.hero {
  container-type: inline-size;
  min-width: 0;
}

.hero__row {
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}

.hero__mav {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  flex: none;
  border-radius: var(--radius-md);
  background: color-mix(in srgb, hsl(var(--tone)) var(--status-bg-mix), transparent);
  font-size: var(--font-size-title);
  line-height: 1;
  font-weight: 600;

  &[data-tone='neutral'] {
    background: hsl(var(--muted));
    color: hsl(var(--muted-foreground));
  }
}

.hero__text {
  display: flex;
  flex-direction: column;
  gap: 4px;
  flex: 1 1 auto;
  min-width: 0;
}

.hero__name {
  // 徽标在窄容器里换到标题下一行，而不是把标题挤成几个字宽。
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
  min-width: 0;
}

.hero__title-text {
  margin: 0;
  font-size: var(--font-size-title);
  line-height: var(--line-height-title);
  font-weight: 600;
  min-width: 0;
  overflow-wrap: anywhere;
}

.hero__facts {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
}

.hero__num {
  display: inline-flex;
  min-width: 0;
}

.hero__fact {
  display: inline-flex;
  align-items: center;
  min-width: 0;
  overflow-wrap: anywhere;

  // 事实之间的「·」；编号胶囊自带边框，它后面不用点
  & + &::before {
    content: '·';
    margin-right: 8px;
    color: hsl(var(--muted-foreground));
  }
}

.hero__fact--mono {
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
}

// 容器很窄（审批中心下钻面等）：文字列保住最小宽度，KPI 换到下一行。
@container (max-width: 519px) {
  .hero__row {
    flex-wrap: wrap;
    row-gap: 8px;
  }

  .hero__text {
    flex: 1 1 240px;
    min-width: 240px;
  }
}
</style>
