<script setup lang="ts">
/**
 * DetailSplitSheet - 并排抽屉容器（v2 两级并排 50 : 50）
 *
 * - single：只渲染目录（display:contents），抽屉外壳的卡壳仍由 DetailSheetContent 画；
 *   第一行是 DetailSheetBar（行首「×」关整个抽屉 + 发丝线 + 右侧 `bar-extra`）。
 * - split：目录与焦点各占一半，同一张纸（卡壳由 DetailSheetContent 画），中间一条发丝线，
 *   不再各画一张带阴影的卡——阴影被外壳裁掉后只在两卡之间剩一道深色，像半截边框；
 *   目录抬头是关闭行（DetailSheetBar），焦点抬头行首是「×」关闭右栏——一级就在左边，二级不画路径；
 *   只有三级下钻（右栏换成了下一件、二级看不见了）才画「‹ 一级 › 二级 › 三级」；两条抬头同高、底线连成一条；
 *   右栏从右滑入（只动位移，--duration-overlay）。
 * - replace：窄视口的原地替换——焦点占满，卡壳仍由 DetailSheetContent 画，目录正文不渲染；
 *   关闭行和焦点抬头并成同一行（「×」关整张 +「‹」退回上一级），二级同样不画路径，整张抽屉的「×」在三种模式下都在左上角同一格；
 *   目录看不见了，它的 `bar-extra`（问助手、更多）也先收起，不和焦点自己的动作挤在一行。
 * - hideBar：整张抽屉被嵌进别人的右栏时不画自己的关闭行——右栏抬头行首已经有「×」，再画就是上下两个。
 */
import { computed, ref } from 'vue'
import DetailSheetBar from './DetailSheetBar.vue'
import DetailSplitHeader from './DetailSplitHeader.vue'
import type { DetailSplitMode, DetailSplitPathSegment } from './detailSplit'

interface Props {
  mode: DetailSplitMode
  /** 路径段：上级可点，最后一段是当前 */
  path?: DetailSplitPathSegment[] | undefined
  /** 右栏是否下钻了（行首「‹」返回）；没有就是「×」关闭右栏 */
  drilled?: boolean | undefined
  backLabel?: string | undefined
  /** 关闭行「×」：关整个抽屉 */
  closeLabel?: string | undefined
  /** 右栏抬头行首的「×」（没下钻时）：关右栏 */
  focusCloseLabel?: string | undefined
  /** 嵌在别人的右栏里：不画自己的关闭行 */
  hideBar?: boolean | undefined
}

const props = withDefaults(defineProps<Props>(), {
  path: () => [],
  drilled: true,
  backLabel: '返回上一级',
  closeLabel: '关闭',
  focusCloseLabel: '关闭右栏',
  hideBar: false,
})

const emit = defineEmits<{
  back: []
  navigate: [index: number]
  close: []
}>()

/** 二级不画路径——并排时一级就在左边，原地替换时退路就是行首的「‹」；只有下钻了才画「‹ 一级 › 二级 › 三级」 */
const focusPath = computed<DetailSplitPathSegment[]>(() => (props.drilled ? props.path : []))
/** 原地替换时行首永远是「‹」：退回上一级；并排时只有下钻了才是「‹」，否则「×」关右栏 */
const focusDrilled = computed<boolean>(() => props.mode === 'replace' || props.drilled)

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
    <section class="split__pane split__pane--dir" data-testid="split-directory">
      <DetailSheetBar v-if="!hideBar" :close-label="closeLabel" @close="emit('close')">
        <template v-if="$slots['bar-extra'] && mode !== 'replace'" #extra>
          <slot name="bar-extra" />
        </template>
      </DetailSheetBar>
      <div v-show="mode !== 'replace'" class="split__body">
        <slot name="directory" />
      </div>
    </section>

    <Transition name="split-pane" appear>
      <section v-if="mode !== 'single'" class="split__pane split__pane--focus" data-testid="split-focus">
        <DetailSplitHeader
          :path="focusPath"
          :drilled="focusDrilled"
          :close-label="focusCloseLabel"
          @back="emit('back')"
          @navigate="emit('navigate', $event)"
        >
          <template v-if="$slots['focus-title']" #title>
            <slot name="focus-title" />
          </template>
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

// 窄桌面原地替换：关闭行和焦点抬头并成一行（同一网格的第一行，底线连成一条），其下焦点占满；
// 目录卡透明，它的关闭行落在第一列，正文不渲染
.split--replace {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  grid-template-rows: auto minmax(0, 1fr);
  flex: 1 1 auto;
  min-height: 0;
  min-width: 0;

  > .split__pane--dir {
    display: contents;

    > .split-head {
      grid-column: 1;
      grid-row: 1;
    }
  }

  // 焦点同样拆开：抬头接在关闭行右边，正文从第二行起占满整张（否则关闭行下面会空出一条）
  > .split__pane--focus {
    display: contents;

    > .split-head {
      grid-column: 2;
      grid-row: 1;
    }

    > .split__body {
      grid-column: 1 / -1;
      grid-row: 2;
      container-type: inline-size;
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
