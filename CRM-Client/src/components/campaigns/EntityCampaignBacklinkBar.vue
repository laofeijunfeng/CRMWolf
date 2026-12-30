<script setup lang="ts">
/**
 * EntityCampaignBacklinkBar - 详情抽屉顶部「所属专题清单」轻量只读展示条
 * - 仅展示当前登录人可见的进行中专题清单与核心状态/卡点摘要；
 * - 已归档清单自动撤下，不常驻打扰；
 * - 审批只读下钻（readonly）或嵌入模式（embedded）下严格隐藏。
 */
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { ArrowUpRight } from 'lucide-vue-next'
import { campaignListApi } from '@/api/campaignList'
import type { CampaignEntityType, EntityCampaignBacklinkItem } from '@/schemas/campaignList'
import { buildCampaignFocusRoute, campaignTextToneClass } from './campaignUtils'

interface Props {
  entityType: CampaignEntityType
  entityId: string | null | undefined
  sourceHint?: string | undefined
  readonly?: boolean | undefined
  embedded?: boolean | undefined
}

const props = withDefaults(defineProps<Props>(), {
  sourceHint: undefined,
  readonly: false,
  embedded: false,
})

const emit = defineEmits<{
  navigate: [campaignListId: string]
}>()

const activeLists = ref<EntityCampaignBacklinkItem[]>([])
const archivedCount = ref(0)
const loading = ref(false)
let fetchSeq = 0

const shouldRender = computed(
  () => !props.readonly && !props.embedded && activeLists.value.length > 0,
)

const primaryBlockerItem = computed<EntityCampaignBacklinkItem | null>(
  () => activeLists.value.find((item) => item.blocker_text !== null && item.blocker_text !== undefined && item.blocker_text.trim() !== '') ?? null,
)

async function refresh(): Promise<void> {
  const id = props.entityId?.trim() ?? ''
  if (props.readonly || props.embedded || id === '') {
    activeLists.value = []
    archivedCount.value = 0
    return
  }
  const seq = ++fetchSeq
  loading.value = true
  try {
    const res = await campaignListApi.getEntityBacklinks(props.entityType, id)
    if (seq !== fetchSeq) return
    activeLists.value = res.active_lists
    archivedCount.value = res.archived_count
  } catch {
    if (seq !== fetchSeq) return
    activeLists.value = []
    archivedCount.value = 0
  } finally {
    if (seq === fetchSeq) loading.value = false
  }
}

function handleOpenCampaign(item: EntityCampaignBacklinkItem): void {
  emit('navigate', item.campaign_list_id)
}

watch(
  () => [props.entityType, props.entityId, props.readonly, props.embedded] as const,
  () => {
    void refresh()
  },
  { immediate: true },
)

defineExpose({ refresh })
</script>

<template>
  <section
    v-if="shouldRender"
    class="flex flex-col gap-space-2 border-b border-hairline pb-space-4"
    aria-label="所属专题清单"
    data-testid="entity-campaign-backlink-bar"
  >
    <div class="flex flex-wrap items-center gap-space-2">
      <span class="text-caption font-semibold text-muted-foreground">
        所属专题清单 · {{ activeLists.length }}
      </span>
      <span
        v-if="sourceHint"
        class="text-caption text-muted-foreground"
        data-testid="campaign-backlink-source-hint"
      >
        （{{ sourceHint }}）
      </span>
      <RouterLink
        v-for="item in activeLists"
        :key="item.campaign_list_id"
        :to="buildCampaignFocusRoute(item.campaign_list_id, item.entity_public_id)"
        class="inline-flex max-w-full items-center gap-space-1 rounded-pill border border-hairline bg-surface-inset px-space-3 py-space-1 text-caption no-underline transition-colors hover:border-brand/40 hover:bg-brand/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
        :data-testid="`campaign-backlink-pill-${item.campaign_list_id}`"
        @click="handleOpenCampaign(item)"
      >
        <span class="truncate font-semibold text-foreground">{{ item.campaign_list_name }}</span>
        <template v-if="item.primary_status_label">
          <span class="text-muted-foreground" aria-hidden="true">·</span>
          <span class="shrink-0 font-medium" :class="campaignTextToneClass(item.primary_status_tone)">
            {{ item.primary_status_label }}
          </span>
        </template>
        <template v-if="item.secondary_tag_label">
          <span class="text-muted-foreground" aria-hidden="true">·</span>
          <span class="shrink-0 font-semibold" :class="campaignTextToneClass(item.secondary_tag_tone)">
            {{ item.secondary_tag_label }}
          </span>
        </template>
        <ArrowUpRight class="ml-space-1 size-3.5 shrink-0 text-brand" aria-hidden="true" />
      </RouterLink>
    </div>

    <p
      v-if="primaryBlockerItem || archivedCount > 0"
      class="m-0 text-caption leading-relaxed text-muted-foreground"
      data-testid="campaign-backlink-summary"
    >
      <template v-if="primaryBlockerItem">
        {{ primaryBlockerItem.blocker_column_name || '本周卡点' }}（{{ primaryBlockerItem.campaign_list_name }}）：{{ primaryBlockerItem.blocker_text }}
      </template>
      <template v-if="primaryBlockerItem && archivedCount > 0"> · </template>
      <template v-if="archivedCount > 0">
        已归档历史清单（{{ archivedCount }}）
      </template>
    </p>
  </section>
</template>
