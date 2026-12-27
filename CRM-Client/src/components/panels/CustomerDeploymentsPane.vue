<script setup lang="ts">
/**
 * CustomerDeploymentsPane - 客户部署环境的纸面清单（客户信息右栏，和联系人同一套表结构）
 *
 * 列：名称（+ 默认）/ 地址（等宽、可复制）/ 授权人数 / 操作；行尾 删除 悬停或聚焦才出现。
 */
import { Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { PaperList, type PaperColumn } from '@/components/ui/detail-sheet'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import type { DeploymentInfoResponse } from '@/api/deployment'

interface Props {
  deployments: DeploymentInfoResponse[]
  canDelete?: boolean
}

withDefaults(defineProps<Props>(), { canDelete: false })

const emit = defineEmits<{
  delete: [deploymentId: number]
}>()

const columns: PaperColumn[] = [
  { key: 'name', label: '名称', width: 'minmax(0, 1.1fr)' },
  { key: 'address', label: '地址', width: 'minmax(0, 1.8fr)' },
  { key: 'users', label: '授权人数', width: 'minmax(0, 0.8fr)' },
  { key: 'acts', label: '操作', width: '86px' },
]

const usersText = (item: DeploymentInfoResponse): string =>
  item.authorized_users == null ? '-' : `${item.authorized_users} 人`
</script>

<template>
  <PaperList :columns="columns" :items="deployments" empty-text="还没有部署环境" data-testid="customer-deployments-paper">
    <template #row="{ item }">
      <span class="plist__stack">
        <span class="plist__name">{{ item.deployment_name }}</span>
        <span v-if="item.is_default" class="plist__chips"><span class="plist__chip">默认</span></span>
      </span>
      <span v-if="item.server_address" class="plist__clip"><CopyableText :value="item.server_address" label="部署地址" /></span>
      <span v-else class="plist__sub">-</span>
      <span class="plist__text tabular-nums">{{ usersText(item) }}</span>
      <span class="plist__acts">
        <Button
          v-if="canDelete"
          variant="ghost"
          size="icon-sm"
          :aria-label="`删除部署信息 ${item.deployment_name}`"
          @click="emit('delete', item.id)"
        >
          <Trash2 class="w-4 h-4" aria-hidden="true" />
        </Button>
      </span>
    </template>
  </PaperList>
</template>
