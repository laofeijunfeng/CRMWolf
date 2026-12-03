<script setup lang="ts">
import { ArrowUpRight, Pencil, Plus, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import type { CustomerRelationResponse, RelatedCustomerSummary } from '@/api/customer'
import {
  CUSTOMER_RELATION_DIRECTION_META,
  getCustomerRelationBadgeClass,
} from '@/utils/customerRelation'
import {
  licenseDisplayStatus,
  type LicenseDisplayStatusValue,
} from '@/utils/licenseStatus'

interface Props {
  relations: CustomerRelationResponse[]
  loading?: boolean
  showAdd?: boolean
  canEdit?: boolean
  canDelete?: boolean
  canNavigate?: boolean
}

withDefaults(defineProps<Props>(), {
  loading: false,
  showAdd: true,
  canEdit: true,
  canDelete: true,
  canNavigate: true,
})

const emit = defineEmits<{
  'add': []
  'edit': [relation: CustomerRelationResponse]
  'delete': [relation: CustomerRelationResponse]
  'view-customer': [customerId: string]
}>()

const LICENSE_META_LABELS: Record<LicenseDisplayStatusValue, string> = {
  permanent: '永久授权',
  official: '正式授权',
  trial: '试用授权',
  expired: '授权已过期',
  none: '未授权',
}

function formatRelationMetaText(customer: RelatedCustomerSummary): string {
  const status = licenseDisplayStatus(customer)
  const parts: string[] = [LICENSE_META_LABELS[status]]
  const expiry = customer.license_expiry_date?.trim() ?? ''
  if (status !== 'permanent' && status !== 'none' && expiry !== '') {
    parts.push(`到期 ${expiry}`)
  }
  const city = customer.city?.trim() ?? ''
  if (city !== '') {
    parts.push(city)
  }
  return parts.join(' · ')
}
</script>

<template>
  <Card class="customer-relations-card" :aria-busy="Boolean(loading)">
    <div class="customer-relations-card__header">
      <div class="customer-relations-card__title-group">
        <h3 class="customer-relations-card__title">关联客户</h3>
        <span
          v-if="relations.length > 0"
          class="customer-relations-card__count"
          :aria-label="`共 ${relations.length} 条关联客户`"
        >
          {{ relations.length }}
        </span>
      </div>
      <div v-if="showAdd" class="customer-relations-card__actions">
        <Button size="sm" @click="emit('add')">
          <Plus class="w-4 h-4 mr-1" />
          添加关联
        </Button>
      </div>
    </div>

    <div class="customer-relations-card__content">
      <div v-if="loading" class="customer-relations-card__loading" aria-label="加载中">
        <div v-for="i in 2" :key="i" class="customer-relations-card__skeleton" />
      </div>

      <div v-else-if="relations.length === 0" class="customer-relations-empty" role="status">
        <p class="customer-relations-empty__title">暂无关联客户</p>
        <p class="customer-relations-empty__desc">
          可记录集团子公司、兄弟公司、客户推荐、主体变更或其他关联
        </p>
      </div>

      <div v-else class="customer-relations-list" role="list">
        <div
          v-for="item in relations"
          :key="item.id"
          class="customer-relation-item"
          role="listitem"
        >
          <div class="customer-relation-item__content">
            <!-- 第一行：关系方向标签 + 客户名链接 + 客户状态徽章 -->
            <div class="customer-relation-item__line1">
              <span
                class="customer-relation-direction-tag"
                :class="getCustomerRelationBadgeClass(item.direction)"
              >
                {{ CUSTOMER_RELATION_DIRECTION_META[item.direction].label }}
              </span>
              <button
                v-if="canNavigate"
                type="button"
                class="customer-relation-name-link"
                @click="emit('view-customer', item.related_customer.id)"
              >
                <span class="truncate">{{ item.related_customer.account_name }}</span>
                <ArrowUpRight class="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
              </button>
              <span v-else class="font-medium text-foreground truncate">
                {{ item.related_customer.account_name }}
              </span>
              <StatusBadge
                v-if="item.related_customer.derived_status"
                type="customerDerived"
                :status="item.related_customer.derived_status"
              />
            </div>

            <!-- 第二行：授权状态圆点 + 授权文案 · 到期日 · 城市 -->
            <div class="customer-relation-item__meta">
              <span
                class="customer-relation-license-dot"
                :class="`is-${licenseDisplayStatus(item.related_customer)}`"
                aria-hidden="true"
              />
              <span>{{ formatRelationMetaText(item.related_customer) }}</span>
            </div>

            <!-- 第三行（可选）：浅灰备注条 -->
            <div v-if="item.remark" class="customer-relation-item__remark">
              备注：{{ item.remark }}
            </div>
          </div>

          <!-- 右侧操作按钮 -->
          <div v-if="canEdit || canDelete" class="customer-relation-item__actions">
            <Button
              v-if="canEdit"
              variant="ghost"
              size="sm"
              class="h-7 w-7 p-0 text-muted-foreground hover:text-foreground"
              :aria-label="`编辑与 ${item.related_customer.account_name} 的关联备注`"
              @click="emit('edit', item)"
            >
              <Pencil class="w-3.5 h-3.5" />
            </Button>
            <Button
              v-if="canDelete"
              variant="ghost"
              size="sm"
              class="h-7 w-7 p-0 text-danger hover:text-danger"
              :aria-label="`解除与 ${item.related_customer.account_name} 的关联`"
              @click="emit('delete', item)"
            >
              <Trash2 class="w-3.5 h-3.5" />
            </Button>
          </div>
        </div>
      </div>
    </div>
  </Card>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.customer-relations-card {
  display: flex;
  flex-direction: column;
  height: auto;
  background: hsl(var(--card));
  border-radius: var(--radius-lg);
  border: 1px solid hsl(var(--border));
}

.customer-relations-card__header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: $space-2;
  padding: $space-3 $space-4;
  border-bottom: 1px solid hsl(var(--border));
}

.customer-relations-card__title-group {
  display: flex;
  align-items: center;
  gap: $space-2;
  min-width: 0;
}

.customer-relations-card__title {
  margin: 0;
  font-size: var(--font-size-body);
  font-weight: 600;
  color: hsl(var(--foreground));
}

.customer-relations-card__count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  border-radius: 9999px;
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));
  font-size: 12px;
  font-weight: 500;
  line-height: 1;
}

.customer-relations-card__actions {
  display: flex;
  align-items: center;
  gap: $space-1;
  flex-shrink: 0;
}

.customer-relations-card__loading {
  display: flex;
  flex-direction: column;
  gap: $space-2;
  padding: $space-3 $space-4;
}

.customer-relations-card__skeleton {
  height: 56px;
  border-radius: var(--radius-sm);
  background: hsl(var(--muted));
}

.customer-relations-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: $space-6 $space-4;
  text-align: center;
}

.customer-relations-empty__title {
  margin: 0;
  font-size: 14px;
  font-weight: 500;
  color: hsl(var(--foreground));
}

.customer-relations-empty__desc {
  margin: 0;
  font-size: 12px;
  color: hsl(var(--muted-foreground));
}

.customer-relations-list {
  display: flex;
  flex-direction: column;
}

.customer-relation-item {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 14px $space-4;
  border-bottom: 1px solid hsl(var(--border));
  transition: background-color 0.15s ease;

  &:last-child {
    border-bottom: 0;
  }

  &:hover {
    background: hsl(var(--muted) / 0.25);
  }
}

.customer-relation-item__content {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.customer-relation-item__line1 {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
}

.customer-relation-direction-tag {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
  padding: 2px 8px;
  border-radius: 9999px;
  border: 1px solid transparent;
  font-size: 12px;
  font-weight: 500;
  line-height: 18px;
}

.customer-relation-name-link {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  min-width: 0;
  max-width: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  color: hsl(var(--primary));
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  text-align: left;

  &:hover {
    text-decoration: underline;
  }

  &:focus-visible {
    outline: 2px solid hsl(var(--ring));
    outline-offset: 2px;
    border-radius: 4px;
  }
}

.customer-relation-item__meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12px;
  line-height: 18px;
  color: hsl(var(--muted-foreground));
}

.customer-relation-license-dot {
  width: 7px;
  height: 7px;
  border-radius: 9999px;
  flex-shrink: 0;
  background: hsl(var(--muted-foreground) / 0.45);

  &.is-official,
  &.is-permanent {
    background: #10b981;
  }

  &.is-trial {
    background: #3b82f6;
  }

  &.is-expired {
    background: #ef4444;
  }
}

.customer-relation-item__remark {
  padding: 6px 10px;
  border-radius: 6px;
  background: hsl(var(--muted) / 0.55);
  font-size: 12px;
  line-height: 18px;
  color: hsl(var(--muted-foreground));
  word-break: break-word;
}

.customer-relation-item__actions {
  display: flex;
  align-items: center;
  gap: 2px;
  flex-shrink: 0;
}
</style>
