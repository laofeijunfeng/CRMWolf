<script setup lang="ts">
/**
 * DetailSheetBar - 抽屉自己的关闭行（桌面）
 *
 * 行首「×」关整张抽屉，下面一条发丝线——和并排右栏的路径抬头（DetailSplitHeader）同高同线：
 * 单抽屉时它是抽屉的第一行；并排时它是目录栏的抬头，右栏抬头在它右边接上同一条线。
 * 所有一级抽屉的关闭都在左上角这一格，右上角整条留给内容（关键数字 / 所属旅程）。
 * 手机端（< $bp-sm）不显示：走移动顶栏的 ‹ 和右上角圆形「×」。
 */
import DetailSplitHeader from './DetailSplitHeader.vue'

interface Props {
  /** 「×」的无障碍名字，写明关的是哪个抽屉，如「关闭合同详情」 */
  closeLabel?: string | undefined
}

withDefaults(defineProps<Props>(), {
  closeLabel: '关闭',
})

const emit = defineEmits<{
  close: []
}>()
</script>

<template>
  <DetailSplitHeader
    class="detail-sheet-bar"
    :drilled="false"
    :close-label="closeLabel"
    back-test-id="split-sheet-close"
    :path="[]"
    @back="emit('close')"
  >
    <!-- 行尾放抽屉级动作（如「问助手」）：右上角的操作归这一行，顶栏右侧留给关键数字 -->
    <template v-if="$slots['extra']" #extra>
      <slot name="extra" />
    </template>
  </DetailSplitHeader>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

@media (max-width: $bp-sm - 1) {
  .detail-sheet-bar {
    display: none;
  }
}
</style>
