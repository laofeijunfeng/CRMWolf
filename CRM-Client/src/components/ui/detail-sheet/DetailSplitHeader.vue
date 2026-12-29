<script setup lang="ts">
/**
 * DetailSplitHeader - 并排抽屉右栏的路径抬头（v2）
 *
 * 行首按钮 + 路径段：上级段可点（emit navigate(index)），当前段不可点；右侧 extra 槽放「＋」或关键数字。
 * 行首按钮看右栏有没有下钻：下钻了（右栏内容比它的根深一层）是「‹」返回上一级；
 * 没下钻（右栏就是根：清单、阅读抽屉、旅程本身）按它是「×」关闭右栏——两态都发 `back`，由宿主决定退哪一层。
 */
import { ChevronLeft, ChevronRight, X } from 'lucide-vue-next'
import type { DetailSplitPathSegment } from './detailSplit'

interface Props {
  /** 路径段：上级可点，最后一段是当前；空数组 = 只有行首按钮（DetailSheetBar 的关闭行） */
  path: DetailSplitPathSegment[]
  /** 右栏是否下钻了：true 行首是「‹」，false 是「×」 */
  drilled?: boolean | undefined
  backLabel?: string | undefined
  closeLabel?: string | undefined
  backTestId?: string | undefined
}

withDefaults(defineProps<Props>(), {
  drilled: true,
  backLabel: '返回上一级',
  closeLabel: '关闭',
  backTestId: 'split-pane-back',
})

const emit = defineEmits<{
  back: []
  navigate: [index: number]
}>()
</script>

<template>
  <header class="split-head">
    <button
      type="button"
      class="split-head__back"
      :class="{ 'split-head__back--close': !drilled }"
      :aria-label="drilled ? backLabel : closeLabel"
      :data-testid="backTestId"
      @click="emit('back')"
    >
      <ChevronLeft v-if="drilled" aria-hidden="true" />
      <X v-else aria-hidden="true" />
    </button>
    <!-- 只有一段（清单 / 阅读抽屉，图 69 / 73）：抬头就是标题 18/600；两段以上才是路径 -->
    <h2 v-if="path.length === 1" class="split-head__title">{{ path[0]?.label }}</h2>
    <nav v-else-if="path.length > 1" class="split-head__path" aria-label="当前位置">
      <template v-for="(segment, index) in path" :key="`${index}-${segment.label}`">
        <button
          v-if="segment.clickable === true && index < path.length - 1"
          type="button"
          class="split-head__seg"
          :aria-label="`返回${segment.label}`"
          @click="emit('navigate', index)"
        >
          {{ segment.label }}
        </button>
        <span v-else class="split-head__cur" aria-current="page">{{ segment.label }}</span>
        <ChevronRight v-if="index < path.length - 1" class="split-head__sep" aria-hidden="true" />
      </template>
    </nav>
    <div v-else-if="$slots['title']" class="split-head__custom-title">
      <slot name="title" />
    </div>
    <div v-if="$slots['extra']" class="split-head__extra">
      <slot name="extra" />
    </div>
  </header>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.split-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
  // 右侧与顶栏内容同一条右边线（$space-6）：行尾的「＋」/ 关键数字 / 「问助手」都对齐
  padding: 12px 24px 10px 12px;
  border-bottom: 1px solid var(--hairline);
}

.split-head__title {
  flex: 1 1 auto;
  min-width: 0;
  margin: 0;
  padding-left: 4px;
  font-size: var(--font-size-title);
  line-height: var(--line-height-title);
  font-weight: 600;
  color: hsl(var(--foreground));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.split-head__custom-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
}

.split-head__back {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--control-h-md);
  height: var(--control-h-md);
  margin-left: -8px;
  padding: 0;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: hsl(var(--muted-foreground));
  cursor: pointer;
  flex: none;
  transition: background-color var(--duration-base) var(--ease-standard), color var(--duration-base) var(--ease-standard);

  svg {
    width: var(--icon-sm);
    height: var(--icon-sm);
  }

  &:hover,
  &:focus-visible {
    background: var(--wash-hover);
    color: hsl(var(--foreground));
  }
}

// 「×」落在标题文字的起点上，和目录右上角的「×」同一列宽
.split-head__back--close {
  margin-left: -4px;
}

.split-head__path {
  display: flex;
  align-items: center;
  gap: 2px;
  flex: 1 1 auto;
  min-width: 0;
  height: 28px;
}

.split-head__seg {
  display: inline-flex;
  align-items: center;
  height: 28px;
  max-width: 220px;
  padding: 0 6px;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: pointer;
  transition: background-color var(--duration-base) var(--ease-standard), color var(--duration-base) var(--ease-standard);

  &:hover,
  &:focus-visible {
    background: var(--wash-hover);
    color: hsl(var(--foreground));
  }
}

.split-head__cur {
  display: inline-flex;
  align-items: center;
  height: 28px;
  padding: 0 4px;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 600;
  color: hsl(var(--foreground));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}

.split-head__sep {
  width: var(--icon-sm);
  height: var(--icon-sm);
  color: hsl(var(--muted-foreground));
  flex: none;
}

.split-head__extra {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
  // 抬头没有路径时（关闭行）也靠右
  margin-left: auto;
}
</style>
