<script setup lang="ts">
import type { VNode } from 'vue'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import FieldHelpTip from '@/components/crmwolf/FieldHelpTip.vue'

withDefaults(defineProps<{
  cardKey: string
  title?: string
  /** 口径说明：收进标题旁的问号，悬停/聚焦时显示 */
  help?: string
  wide?: boolean
  testIdPrefix?: string
  headerClass?: string
  contentClass?: string
}>(), {
  title: '',
  help: '',
  wide: false,
  testIdPrefix: 'chart-card',
  headerClass: '',
  contentClass: '',
})

defineSlots<{
  header?: () => VNode[]
  content?: () => VNode[]
  default?: () => VNode[]
  legend?: () => VNode[]
  footer?: () => VNode[]
}>()
</script>

<template>
  <Card
    class="chart-card-frame"
    :class="wide ? 'chart-card-frame--wide' : ''"
    :data-testid="`${testIdPrefix}-${cardKey}`"
  >
    <CardHeader v-if="$slots['header'] || title || help" :class="headerClass ?? ''">
      <slot name="header">
        <div class="flex items-center gap-space-1">
          <CardTitle v-if="title">{{ title }}</CardTitle>
          <FieldHelpTip v-if="help" :label="`${title}口径`">{{ help }}</FieldHelpTip>
        </div>
      </slot>
    </CardHeader>
    <CardContent v-if="$slots['content']" :class="contentClass ?? ''">
      <slot name="content" />
    </CardContent>
    <slot v-else />
    <slot name="legend" />
    <CardFooter v-if="$slots['footer']"><slot name="footer" /></CardFooter>
  </Card>
</template>

<style scoped>
.chart-card-frame {
  min-width: 0;
}

.chart-card-frame--wide {
  grid-column: 1 / -1;
}
</style>
