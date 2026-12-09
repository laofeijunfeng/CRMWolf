<script setup lang="ts">
import { computed, type HTMLAttributes } from 'vue'
import { cn } from '@/lib/utils'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import { Button } from '@/components/ui/button'
import LoadingSkeleton from './LoadingSkeleton.vue'
import RefreshProgressBar from './RefreshProgressBar.vue'
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
  type EmptyVariants,
} from '@/components/ui/empty'
import { getEmptyStateCopy, type EmptyStateReason } from '@/types/feedback'

export type DataViewState = 'loading' | 'refreshing' | 'error' | 'empty' | 'ready'

interface Props {
  /** 当前读取状态；ready 状态渲染默认 slot。 */
  state: DataViewState
  /** 外层样式，不能覆盖页面的滚动容器。 */
  class?: HTMLAttributes['class']
  /** 默认加载骨架的类型。 */
  loadingType?: 'list' | 'card' | 'table'
  loadingRows?: number
  errorTitle?: string
  errorDescription?: string
  density?: EmptyVariants['density']
  emptyReason?: EmptyStateReason | undefined
  emptyTitle?: string | undefined
  emptyDescription?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  class: undefined,
  loadingType: 'card',
  loadingRows: 3,
  errorTitle: '加载失败',
  errorDescription: '请检查网络连接后重试。',
  density: 'default',
  emptyReason: undefined,
  emptyTitle: undefined,
  emptyDescription: undefined,
})

const loadingType = computed(() => props.loadingType ?? 'card')
const loadingRows = computed(() => props.loadingRows ?? 3)
const errorTitle = computed(() => props.errorTitle ?? '加载失败')
const errorDescription = computed(() => props.errorDescription ?? '请检查网络连接后重试。')
const density = computed(() => props.density ?? 'default')
const resolvedEmptyTitle = computed(() => (
  props.emptyTitle ?? (props.emptyReason ? getEmptyStateCopy(props.emptyReason).title : '暂无数据')
))
const resolvedEmptyDescription = computed(() => (
  props.emptyDescription ?? (props.emptyReason ? getEmptyStateCopy(props.emptyReason).description : '')
))

const emit = defineEmits<{
  retry: []
}>()
</script>

<template>
  <div :class="cn('data-view-state-panel', props.class)">
    <div
      v-if="state === 'loading'"
      class="data-view-state-panel__loading"
      role="status"
      aria-live="polite"
      aria-busy="true"
      aria-label="加载中"
    >
      <slot name="loading">
        <LoadingSkeleton :type="loadingType" :rows="loadingRows" :announce="false" aria-hidden="true" />
      </slot>
    </div>

    <ErrorState
      v-else-if="state === 'error'"
      :title="errorTitle"
      :description="errorDescription"
    >
      <template #action>
        <slot name="error-action">
          <Button type="button" variant="outline" @click="emit('retry')">
            重新加载
          </Button>
        </slot>
      </template>
    </ErrorState>

    <Empty
      v-else-if="state === 'empty'"
      :density="density"
      class="data-view-state-panel__empty"
      role="status"
      aria-live="polite"
    >
      <EmptyHeader>
        <EmptyMedia v-if="$slots['empty-media']" variant="icon">
          <slot name="empty-media" />
        </EmptyMedia>
        <EmptyTitle>{{ resolvedEmptyTitle }}</EmptyTitle>
        <EmptyDescription v-if="resolvedEmptyDescription">
          {{ resolvedEmptyDescription }}
        </EmptyDescription>
      </EmptyHeader>
      <EmptyContent v-if="$slots['empty-action']" class="flex-row justify-center gap-2">
        <slot name="empty-action" />
      </EmptyContent>
    </Empty>

    <template v-else>
      <RefreshProgressBar :active="state === 'refreshing'" label="正在刷新…" />
      <slot />
    </template>
  </div>
</template>

<style scoped>
.data-view-state-panel {
  position: relative;
  min-width: 0;
}

.data-view-state-panel__loading {
  min-width: 0;
}

</style>
