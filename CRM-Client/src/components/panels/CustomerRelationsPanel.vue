<script setup lang="ts">
/**
 * CustomerRelationsPanel.vue - 客户「关联客户」面板
 *
 * 桌面：纸面抽屉骨架 DetailGroup（标题 · 计数 + 添加入口）+ DetailRowList + RelationRow。
 * 移动端（< 768px）：沿用原有子面板皮肤与「···」行菜单，保持不变。
 */
import { ArrowUpRight, MoreHorizontal, Pencil, Plus, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu'
import { Card } from '@/components/ui/card'
import { Empty, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { DetailGroup, DetailRowList, RelationRow } from '@/components/ui/detail-sheet'
import { useMobileViewport } from '@/composables/useMobileViewport'
import FieldHelpTip from '@/components/crmwolf/FieldHelpTip.vue'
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

const isMobile = useMobileViewport()

const LICENSE_META_LABELS: Record<LicenseDisplayStatusValue, string> = {
  permanent: '永久授权',
  official: '正式授权',
  trial: '试用授权',
  expired: '授权已过期',
  none: '未授权',
}

/** 授权信息显示最紧急的一条，并写明共几个产品。 */
function formatRelationMetaText(customer: RelatedCustomerSummary): string {
  const status = licenseDisplayStatus(customer)
  const parts: string[] = [LICENSE_META_LABELS[status]]
  if (customer.license_product_count > 0) parts.push(`共 ${customer.license_product_count} 个产品`)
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
  <!-- 桌面：纸面抽屉骨架 -->
  <DetailGroup
    v-if="!isMobile"
    title="关联客户"
    :count="relations.length"
    count-test-id="customer-relations-count"
    :action-label="showAdd ? '添加关联' : undefined"
    @action="emit('add')"
  >
    <template #titleHelp>
      <FieldHelpTip label="关联客户说明">可记录集团子公司、兄弟公司、客户推荐、主体变更或其他关联</FieldHelpTip>
    </template>

    <DetailRowList
      :items="relations"
      :loading="Boolean(loading)"
      empty-text="还没有关联客户"
      plain-rows
    >
      <template #itemMain="{ item }">
        <RelationRow>
          <template #direction>
            {{ CUSTOMER_RELATION_DIRECTION_META[item.direction].label }}
          </template>
          <template #name>
            <div class="flex min-w-0 flex-col gap-0.5">
              <div class="flex min-w-0 items-center gap-space-2">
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
              <span v-if="item.remark" class="truncate text-caption text-muted-foreground">
                备注：{{ item.remark }}
              </span>
            </div>
          </template>
          <template #meta>
            <span class="ml-auto inline-flex flex-none items-center gap-1.5 whitespace-nowrap text-caption text-muted-foreground">
              <span
                class="customer-relation-license-dot"
                :class="`is-${licenseDisplayStatus(item.related_customer)}`"
                aria-hidden="true"
              />
              {{ formatRelationMetaText(item.related_customer) }}
            </span>
          </template>
          <template v-if="canEdit || canDelete" #actions>
            <Button
              v-if="canEdit"
              variant="ghost"
              size="icon"
              class="h-7 w-7"
              :aria-label="`编辑与 ${item.related_customer.account_name} 的关联备注`"
              @click="emit('edit', item)"
            >
              <Pencil class="w-3.5 h-3.5" aria-hidden="true" />
            </Button>
            <Button
              v-if="canDelete"
              variant="ghost"
              size="icon"
              class="h-7 w-7"
              :aria-label="`解除与 ${item.related_customer.account_name} 的关联`"
              @click="emit('delete', item)"
            >
              <Trash2 class="w-3.5 h-3.5" aria-hidden="true" />
            </Button>
          </template>
        </RelationRow>
      </template>
    </DetailRowList>
  </DetailGroup>

  <!-- 移动端：沿用子面板皮肤（创建入口由详情抽屉顶栏「+」承担） -->
  <Card v-else class="customer-relations-card" :aria-busy="Boolean(loading)">
    <div class="customer-relations-card__header">
      <div class="customer-relations-card__title-group">
        <h3 class="customer-relations-card__title">关联客户</h3>
        <FieldHelpTip label="关联客户说明">可记录集团子公司、兄弟公司、客户推荐、主体变更或其他关联</FieldHelpTip>
        <span
          v-if="relations.length > 0"
          class="customer-relations-card__count"
          :aria-label="`共 ${relations.length} 条关联客户`"
        >
          {{ relations.length }}
        </span>
      </div>
      <div v-if="showAdd" class="customer-relations-card__actions">
        <Button variant="outline" size="sm" @click="emit('add')">
          <Plus class="w-4 h-4 mr-1" />
          添加关联
        </Button>
      </div>
    </div>

    <div class="customer-relations-card__content">
      <div v-if="loading" class="customer-relations-card__loading" aria-label="加载中">
        <div v-for="i in 2" :key="i" class="customer-relations-card__skeleton" />
      </div>

      <Empty v-else-if="relations.length === 0" density="compact" role="status">
        <EmptyHeader>
          <EmptyTitle>暂无关联客户</EmptyTitle>
        </EmptyHeader>
      </Empty>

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
          <div v-if="canEdit || canDelete" class="customer-relation-item__menu">
            <DropdownMenu>
              <DropdownMenuTrigger as-child>
                <Button
                  variant="ghost"
                  size="icon"
                  type="button"
                  class="customer-relation-item__menu-trigger"
                  :aria-label="`与 ${item.related_customer.account_name} 的关联更多操作`"
                >
                  <MoreHorizontal aria-hidden="true" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem v-if="canEdit" class="min-h-touch-target" @select="emit('edit', item)">
                  <Pencil aria-hidden="true" />
                  编辑备注
                </DropdownMenuItem>
                <DropdownMenuSeparator v-if="canEdit && canDelete" />
                <DropdownMenuItem v-if="canDelete" class="min-h-touch-target text-danger" @select="emit('delete', item)">
                  <Trash2 aria-hidden="true" />
                  解除关联
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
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
  border: 1px solid var(--hairline);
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
  font-size: var(--font-size-caption);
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
  transition: background-color var(--duration-base) var(--ease-standard);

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
  font-size: var(--font-size-caption);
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
  font-size: var(--font-size-body);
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
  font-size: var(--font-size-caption);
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
    background: hsl(var(--status-success));
  }

  &.is-trial {
    background: hsl(var(--brand));
  }

  &.is-expired {
    background: hsl(var(--status-danger));
  }
}

.customer-relation-item__remark {
  padding: 6px 10px;
  border-radius: 6px;
  background: hsl(var(--muted) / 0.55);
  font-size: var(--font-size-caption);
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

.customer-relation-item__menu {
  display: none;
}

// ==================== 移动端 v5 子面板皮肤（< 768px，与其它子面板统一） ====================
@media (max-width: $bp-sm - 1) {
  .customer-relations-card {
    overflow: hidden;
    border-color: hsl(var(--border) / 0.55);
    border-radius: var(--mobile-panel-radius);
  }

  .customer-relations-card__header {
    padding: 11px $space-4 6px;
    border-bottom: none;
  }

  .customer-relations-card__count {
    min-width: 18px;
    height: 18px;
    padding: 0 5px;
    font-size: var(--font-size-caption);
    font-weight: 600;
  }

  .customer-relations-card__actions,
  .customer-relation-item__actions {
    display: none;
  }

  .customer-relation-item {
    position: relative;
    align-items: center;
    gap: 10px;
    padding: 10px $space-3 10px $space-4;
    border-bottom: none;

    & + &::before {
      content: '';
      position: absolute;
      top: 0;
      left: $space-4;
      right: $space-4;
      height: 1px;
      background: hsl(var(--border) / 0.7);
    }
  }

  .customer-relation-item__menu {
    display: flex;
    flex-shrink: 0;
  }

  .customer-relation-item__menu .customer-relation-item__menu-trigger {
    width: var(--touch-target);
    height: var(--touch-target);
    margin: -8px -8px -8px 0;
    color: hsl(var(--muted-foreground));
  }
}
</style>
