<script setup lang="ts">
/**
 * DetailHero - 纸面抽屉顶栏主行
 *
 * 结构：头像（默认 56px 首字圆形）+ 名称/徽标/编号 + 事实行；右侧可放头像栈与至多一个 KPI。
 * 头像、徽标、编号、事实、KPI 均走插槽透传，保持 ui 层不依赖 crmwolf。
 */
import { computed } from 'vue'

import type { DetailHeroFact } from './detailHero'

export type { DetailHeroFact }

interface Props {
  title?: string | undefined
  initial?: string | undefined
  /** 编号等可复制值；未提供 #number 插槽时按纯文本渲染 */
  number?: string | null | undefined
  facts?: (string | DetailHeroFact | null | undefined)[] | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  title: undefined,
  initial: undefined,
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
</script>

<template>
  <div :class="['hero', props.class]">
    <div class="hero__row">
    <slot name="avatar">
      <span v-if="initial" class="hero__mav" aria-hidden="true">{{ initial }}</span>
    </slot>
    <div class="hero__text">
      <div v-if="title !== undefined || $slots['title'] || $slots['badge'] || $slots['number'] || number" class="hero__name">
        <slot name="title">
          <h2 class="hero__title-text">{{ title }}</h2>
        </slot>
        <slot name="badge" />
        <span v-if="$slots['number'] || (number !== undefined && number !== null && number !== '')" class="hero__num">
          <slot name="number">{{ number }}</slot>
        </span>
      </div>
      <div v-if="$slots['facts'] || visibleFacts.length > 0" class="hero__facts">
        <slot name="facts">
          <span
            v-for="(fact, index) in visibleFacts"
            :key="index"
            :data-tone="fact.tone"
            :class="fact.mono ? 'hero__fact--mono' : undefined"
          >{{ fact.text }}</span>
        </slot>
      </div>
    </div>
    <div v-if="$slots['journey']" class="hero__journey">
      <slot name="journey" />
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
  gap: 16px;
  min-width: 0;
}

.hero__mav {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 56px;
  height: 56px;
  flex: none;
  border-radius: 50%;
  background: var(--wash-hover);
  color: hsl(var(--brand));
  font-size: var(--font-size-title);
  line-height: var(--line-height-title);
  font-weight: 600;
}

.hero__text {
  display: flex;
  flex-direction: column;
  gap: 4px;
  flex: 1 1 auto;
  min-width: 0;
}

.hero__name {
  // 徽标与编号在窄容器里换到标题下一行，而不是把标题挤成几个字宽。
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 10px;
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

.hero__num {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: none;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));

  :slotted(.copyable-text) {
    font-size: var(--font-size-caption);
    line-height: var(--line-height-caption);
    color: hsl(var(--muted-foreground));
    text-decoration-line: none;
  }

  :slotted(.copyable-text:hover) {
    color: hsl(var(--brand));
  }
}

.hero__facts {
  display: flex;
  flex-wrap: wrap;
  column-gap: 8px;
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));

  span {
    white-space: nowrap;
  }

  span + span::before {
    content: '·';
    margin-right: 8px;
  }

  :slotted(span) {
    white-space: nowrap;
  }
}

.hero__fact--mono {
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
}

.hero__journey {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: none;
  align-self: flex-start;
  margin-top: 4px;
  max-width: 40%;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
}

// 容器很窄（审批中心下钻面等）：文字列保住最小宽度，头像栈 / KPI 换到下一行。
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
