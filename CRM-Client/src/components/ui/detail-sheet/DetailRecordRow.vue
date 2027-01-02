<script setup lang="ts">
/**
 * DetailRecordRow - 详情抽屉唯一的记录行（1 行 = 1 条记录）
 *
 * 左：32px 图标片（`icon`）或圆形首字（`initial`），底色跟 `tone`；中：名称 + 徽标 + 灰字，第二行说明或可复制胶囊；
 * 右：金额、常显的行内动作、`chevron`（点行能打开下一级时才有）；放不下时右边整组换到下一行，名称不被挤扁。
 * 行的点击、键盘与高亮由 DetailRowList 管，这里只管长相；ui 层不依赖 crmwolf，徽标走插槽、金额传格式化好的文字。
 */
import type { Component } from 'vue'
import { ChevronRight } from 'lucide-vue-next'
import type { DetailTone } from './detailTone'

interface Props {
  name?: string | undefined
  /** 名称是编号 / 号码：等宽字 */
  mono?: boolean | undefined
  /** 名称后面的灰字，如联系人的职位 */
  note?: string | null | undefined
  /** 第二行说明；要放可复制胶囊用 #sub 插槽 */
  sub?: string | null | undefined
  /** 第二行是编号：等宽字 */
  subMono?: boolean | undefined
  icon?: Component | undefined
  tone?: DetailTone | undefined
  /** 人员行：圆形首字；要用真头像走 #avatar 插槽 */
  initial?: string | undefined
  /** 右侧金额，已格式化 */
  amount?: string | undefined
  /** 点行能打开下一级 */
  chevron?: boolean | undefined
  /** 已作废的记录：名称变灰（如已红冲的原发票） */
  muted?: boolean | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  name: undefined,
  mono: false,
  note: undefined,
  sub: undefined,
  subMono: false,
  icon: undefined,
  tone: 'neutral',
  initial: undefined,
  amount: undefined,
  chevron: false,
  muted: false,
  class: undefined,
})
</script>

<template>
  <div :class="['rec', props.class]">
    <slot name="avatar">
      <span v-if="initial" class="rec__tile rec__tile--round" :data-tone="tone" aria-hidden="true">{{ initial }}</span>
      <span v-else-if="icon" class="rec__tile" :data-tone="tone" aria-hidden="true"><component :is="icon" /></span>
    </slot>
    <div class="rec__main">
      <div class="rec__title">
        <slot name="name">
          <span class="rec__name" :class="{ 'rec__name--mono': mono, 'rec__name--muted': muted }">{{ name }}</span>
        </slot>
        <slot name="badges" />
        <span v-if="note" class="rec__note">{{ note }}</span>
      </div>
      <div v-if="$slots['sub'] || sub" class="rec__sub" :class="{ 'rec__sub--mono': subMono }">
        <slot name="sub">{{ sub }}</slot>
      </div>
    </div>
    <div v-if="amount || $slots['actions'] || chevron" class="rec__end">
      <span v-if="amount" class="rec__amount">{{ amount }}</span>
      <slot name="actions" />
      <ChevronRight v-if="chevron" class="rec__chevron" aria-hidden="true" />
    </div>
  </div>
</template>

<style scoped lang="scss">
.rec {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  min-width: 0;
  min-height: 40px;
}

.rec__tile {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: var(--control-h-md);
  height: var(--control-h-md);
  border-radius: var(--radius-md);
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));

  svg {
    width: var(--icon-sm);
    height: var(--icon-sm);
  }

  &[data-tone]:not([data-tone='neutral']) {
    background: color-mix(in srgb, hsl(var(--tone)) var(--status-bg-mix), transparent);
    color: color-mix(in srgb, hsl(var(--tone)) var(--status-fg-mix), hsl(var(--foreground)));
  }
}

.rec__tile--round {
  border-radius: 50%;
  font-size: var(--font-size-control-sm);
  line-height: 1;
  font-weight: 600;
}

.rec__main {
  display: flex;
  flex: 1 1 200px;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.rec__title {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 2px 8px;
  min-width: 0;
}

.rec__name {
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 600;
  color: hsl(var(--foreground));
  overflow-wrap: anywhere;
}

.rec__name--mono {
  font-family: var(--font-mono);
}

.rec__name--muted {
  color: hsl(var(--muted-foreground));
}

.rec__note {
  font-size: var(--font-size-control-sm);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
}

.rec__sub {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
  min-width: 0;
  font-size: var(--font-size-control-sm);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

.rec__sub--mono {
  font-family: var(--font-mono);
}

.rec__end {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
  margin-left: auto;
}

.rec__amount {
  margin-right: 4px;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 600;
  color: hsl(var(--foreground));
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.rec__chevron {
  width: var(--icon-sm);
  height: var(--icon-sm);
  flex: none;
  color: hsl(var(--muted-foreground));
}
</style>
