<script setup lang="ts">
/**
 * 客户列表「授权」格的悬停卡：鼠标悬停或键盘聚焦时浮出，最多列最紧急的 3 个产品；
 * 底部「查看全部 N 个」打开客户详情并停在授权卡。
 */
import { computed, ref } from 'vue'
import { HoverInfo, StatusBadge } from '@/components/crmwolf'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Separator } from '@/components/ui/separator'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  licenseAttention,
  licenseCardStatus,
  licenseCountdownText,
  licenseExpiryNote,
  licenseProductName,
  licenseProductCount,
  licenseTermPercent,
  type CustomerLicenseItem
} from '@/utils/licenseStatus'

const PREVIEW_LIMIT = 3

interface Props {
  customerName: string
  licenses: CustomerLicenseItem[]
  today?: Date | undefined
}

const props = defineProps<Props>()
const emit = defineEmits<{
  'view-all': []
}>()

const open = ref(false)
const productCount = computed<number>(() => licenseProductCount(props.licenses))
const preview = computed<CustomerLicenseItem[]>(() => (props.licenses ?? []).slice(0, PREVIEW_LIMIT))
const restCount = computed<number>(() => Math.max(productCount.value - PREVIEW_LIMIT, 0))

const initial = (license: CustomerLicenseItem): string => (licenseProductName(license) || '?').charAt(0)

const valueClass = (license: CustomerLicenseItem): string => {
  const tone = licenseAttention(license, props.today)
  return tone === 'neutral' ? '' : `is-${tone}`
}

const note = (license: CustomerLicenseItem): string => {
  if (license.license_type == null) return '还没有授权'
  const issuedOn = license.issued_on ?? ''
  const expiry = licenseExpiryNote(license)
  if (issuedOn === '') return expiry
  return expiry === '' ? `${issuedOn} 签发` : `${issuedOn} 签发 · ${expiry}`
}

const handleOpenChange = (isOpen: boolean): void => {
  open.value = isOpen
}

const handleViewAll = (): void => {
  open.value = false
  emit('view-all')
}
</script>

<template>
  <!-- 没有任何产品和授权的客户不浮悬停卡，格子照常可点进详情。 -->
  <span v-if="licenses.length === 0" class="customer-license-hover-trigger">
    <slot name="trigger" />
  </span>
  <!-- 结构和状态列的旅程悬停卡保持一致：标题行、灰底条目、分隔线、通栏「查看全部」。 -->
  <HoverInfo
    v-else
    side="bottom"
    align="start"
    :open="open"
    :open-delay="250"
    :close-delay="180"
    content-class="customer-license-hover-card is-panel w-popover-md max-w-[calc(100vw-2rem)] p-0"
    @update:open="handleOpenChange"
  >
    <template #trigger>
      <button type="button" class="customer-license-hover-trigger" data-testid="customer-license-hover-trigger" @click.stop>
        <slot name="trigger" />
      </button>
    </template>

    <section aria-label="客户授权概览" data-testid="customer-license-hover-card">
      <header class="flex items-start justify-between gap-space-3 p-space-3">
        <Tooltip>
          <TooltipTrigger as-child>
            <h3 class="m-0 min-w-0 truncate text-body font-semibold text-foreground">{{ customerName }}</h3>
          </TooltipTrigger>
          <TooltipContent>{{ customerName }}</TooltipContent>
        </Tooltip>
        <Badge variant="status" class="status-badge shrink-0" data-tone="neutral" data-testid="customer-license-total">
          共 {{ productCount }} 个产品
        </Badge>
      </header>

      <ScrollArea class="max-h-[420px]">
        <div class="space-y-3 px-space-3 pb-space-3">
          <div
            v-for="license in preview"
            :key="license.product_public_id ?? 'unspecified'"
            class="rounded-md bg-muted p-3"
            :data-testid="`customer-license-hover-row-${license.product_public_id ?? 'unspecified'}`"
          >
            <div class="flex min-w-0 items-center gap-2">
              <span class="mono-chip" aria-hidden="true">{{ initial(license) }}</span>
              <span class="min-w-0 flex-1 truncate text-body font-medium text-muted-foreground">{{ licenseProductName(license) }}</span>
              <StatusBadge type="licenseStatus" :status="licenseCardStatus(license, today)" />
            </div>
            <template v-if="license.license_type != null">
              <div class="mt-space-2 flex items-baseline justify-between gap-space-3">
                <span class="hero tabular-nums" :class="valueClass(license)">{{ licenseCountdownText(license, 'compact', today) }}</span>
                <span class="shrink-0 text-caption text-muted-foreground tabular-nums">
                  {{ license.authorized_users != null ? `${license.authorized_users} 人` : '' }}
                </span>
              </div>
              <div v-if="licenseTermPercent(license, today) !== null" class="term mt-2">
                <span class="term-fill" :class="[valueClass(license), { 'is-permanent': license.is_permanent }]" :style="{ width: `${licenseTermPercent(license, today)}%` }"></span>
              </div>
              <p class="m-0 mt-space-2 text-caption leading-caption text-muted-foreground tabular-nums">{{ note(license) }}</p>
            </template>
            <p v-else class="m-0 mt-space-2 text-caption leading-caption text-muted-foreground">还没有授权</p>
          </div>
        </div>
      </ScrollArea>

      <Separator />
      <div class="p-space-3">
        <p class="m-0 mb-space-2 text-caption text-muted-foreground" data-testid="customer-license-hover-note">
          {{ restCount > 0 ? `只列最紧急的 3 个 · 其余 ${restCount} 个授权正常` : '最紧急的排在前' }}
        </p>
        <Button
          variant="ghost"
          size="sm"
          class="w-full justify-between text-muted-foreground hover:text-brand"
          data-testid="customer-license-view-all"
          @click="handleViewAll"
        >
          查看全部 {{ productCount }} 个
          <ChevronRight class="h-4 w-4" aria-hidden="true" />
        </Button>
      </div>
    </section>
  </HoverInfo>
</template>

<style scoped lang="scss">
// 触发器只是悬停卡的挂点：铺满格子、不画圆角也不裁字（省略由格子里自己的文本列处理），和状态列的触发器一致
.customer-license-hover-trigger {
  display: block;
  width: 100%;
  min-width: 0;
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
  text-align: left;
  cursor: pointer;

  &:focus-visible {
    outline: 2px solid hsl(var(--ring));
    outline-offset: 2px;
  }
}

.status-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 6px;
  font-size: var(--font-size-caption);
  font-weight: 500;
  border-radius: 9999px;
  white-space: nowrap;
  border: none;
}

.mono-chip {
  width: 24px;
  height: 24px;
  flex: none;
  border-radius: var(--radius-sm);
  background: hsl(var(--wash-selected));
  color: hsl(var(--foreground));
  font-size: var(--font-size-caption);
  line-height: 24px;
  font-weight: 600;
  text-align: center;
  user-select: none;
}

.hero {
  font-size: var(--font-size-control-sm);
  line-height: 18px;
  font-weight: 600;
  white-space: nowrap;

  &.is-danger {
    color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  &.is-warning {
    color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-fg-mix), hsl(var(--foreground)));
  }
}

.term {
  height: 6px;
  border-radius: 9999px;
  background: hsl(var(--foreground) / 0.08);
  overflow: hidden;
}

.term-fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: hsl(var(--foreground) / 0.34);

  &.is-danger {
    background: hsl(var(--status-danger));
  }

  &.is-warning {
    background: hsl(var(--status-warning));
  }

  &.is-permanent {
    width: 100% !important;
    background: linear-gradient(90deg, hsl(var(--foreground) / 0.34) 0%, hsl(var(--foreground) / 0.34) 72%, hsl(var(--foreground) / 0) 100%);
  }
}
</style>
