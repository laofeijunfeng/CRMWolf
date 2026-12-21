<script setup lang="ts">
/**
 * DetailSplitSheet - 并排抽屉容器（v2 两级并排 50 : 50）
 *
 * - single：只渲染目录（display:contents），抽屉外壳的卡壳仍由 DetailSheetContent 画。
 * - split：目录与焦点各占一半，同一张纸（卡壳由 DetailSheetContent 画），中间一条发丝线，
 *   不再各画一张带阴影的卡——阴影被外壳裁掉后只在两卡之间剩一道深色，像半截边框；
 *   目录右上角「×」关整个抽屉；焦点抬头是路径，行首按钮没下钻时是「×」关闭右栏（见 DetailSplitHeader）；
 *   右栏从右滑入（只动位移，--duration-overlay）。
 * - replace：窄视口的原地替换——焦点占满，外壳卡壳仍由 DetailSheetContent 画，目录不渲染。
 * 宿主持有焦点状态；本组件只管布局、路径抬头与返回/导航事件。
 */
import { ref } from 'vue'
import { X } from 'lucide-vue-next'
import DetailSplitHeader from './DetailSplitHeader.vue'
import type { DetailSplitMode, DetailSplitPathSegment } from './detailSplit'

interface Props {
  mode: DetailSplitMode
  /** 路径段：上级可点，最后一段是当前 */
  path?: DetailSplitPathSegment[] | undefined
  /** 右栏是否下钻了（行首「‹」返回）；没有就是「×」关闭右栏 */
  drilled?: boolean | undefined
  backLabel?: string | undefined
  /** 目录右上角「×」：关整个抽屉 */
  closeLabel?: string | undefined
  /** 右栏抬头行首的「×」（没下钻时）：关右栏 */
  focusCloseLabel?: string | undefined
}

withDefaults(defineProps<Props>(), {
  path: () => [],
  drilled: true,
  backLabel: '返回上一级',
  closeLabel: '关闭',
  focusCloseLabel: '关闭右栏',
})

const emit = defineEmits<{
  back: []
  navigate: [index: number]
  close: []
}>()

const rootRef = ref<HTMLElement | null>(null)

/** 把焦点交给行首的 ‹ / ×（与 DetailContextHost 同名，下钻宿主回退后触发元素已不在时用） */
function focusBackButton(): void {
  rootRef.value
    ?.querySelector<HTMLButtonElement>('[data-testid="split-pane-back"]')
    ?.focus()
}

defineExpose({ focusBackButton })
</script>

<template>
  <!-- 单一根节点：换模式只改 class，目录始终挂载（并排打开时客户页不重建、焦点不丢） -->
  <div
    ref="rootRef"
    :class="['split', `split--${mode}`]"
    :data-testid="mode === 'split' ? 'detail-split-sheet' : mode === 'replace' ? 'detail-split-replace' : undefined"
  >
    <section v-show="mode !== 'replace'" class="split__pane split__pane--dir" data-testid="split-directory">
      <button v-if="mode === 'split'" type="button" class="split__close" :aria-label="closeLabel" @click="emit('close')">
        <X aria-hidden="true" />
      </button>
      <div class="split__body">
        <slot name="directory" />
      </div>
    </section>

    <Transition name="split-pane" appear>
      <section v-if="mode !== 'single'" class="split__pane split__pane--focus" data-testid="split-focus">
        <DetailSplitHeader
          :path="path ?? []"
          :drilled="drilled"
          :back-label="backLabel"
          :close-label="focusCloseLabel"
          @back="emit('back')"
          @navigate="emit('navigate', $event)"
        >
          <template v-if="$slots['focus-extra']" #extra>
            <slot name="focus-extra" />
          </template>
        </DetailSplitHeader>
        <div class="split__body">
          <slot name="focus" />
        </div>
      </section>
    </Transition>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// 单抽屉：根、目录卡、目录正文都透明，目录内容直接成为抽屉正文的 flex 子项
.split--single {
  display: contents;

  > .split__pane--dir {
    display: contents;

    > .split__body {
      display: contents;
    }
  }

  // 右栏退场：叠在目录上淡出，不占布局（否则目录会被挤成半高 200ms）
  > .split__pane--focus {
    position: absolute;
    inset: 0;
    pointer-events: none;
  }
}

.split--split {
  display: flex;
  flex: 1 1 auto;
  min-height: 0;
  min-width: 0;
  width: 100%;

  // 同一张纸上的两栏：中间一条发丝线，和左栏入口行之间的横线同一规格
  > .split__pane--dir {
    border-right: 1px solid var(--hairline);
  }

  > .split__pane {
    flex: 1 1 0;
  }
}

// 窄桌面原地替换：焦点占满，卡壳由抽屉本体（DetailSheetContent）画
.split--replace {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-height: 0;
  min-width: 0;

  > .split__pane--focus {
    flex: 1 1 auto;

    // 原地替换时卡壳的「×」画在右上角，抬头右侧给它让位
    > :deep(.split-head) {
      padding-right: calc(#{$space-4} + var(--control-h-md));
    }
  }
}

// 两栏自己不画卡：透明、无边框、无阴影，纸是外壳的
.split__pane {
  position: relative;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  // 每栏各自是容器查询的参照（右栏 50% 时字段网格收成 3 列）
  container-type: inline-size;
  overflow: hidden;
  transition: width var(--duration-overlay) var(--ease-standard);
}

.split__close {
  position: absolute;
  top: 14px;
  right: 14px;
  z-index: 3;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--control-h-md);
  height: var(--control-h-md);
  padding: 0;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: hsl(var(--muted-foreground));
  cursor: pointer;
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

.split__body {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-height: 0;
  min-width: 0;
}

.split-pane-enter-active {
  transition:
    opacity var(--duration-overlay) var(--ease-standard),
    transform var(--duration-overlay) var(--ease-standard);
}

.split-pane-leave-active {
  transition: opacity var(--duration-overlay) var(--ease-standard);
}

.split-pane-enter-from {
  opacity: 0;
  transform: translateX(24px);
}

.split-pane-leave-to {
  opacity: 0;
}
</style>
