<script setup lang="ts">
/**
 * 客户列表「授权」格：小账本两行，最紧急的产品在上。
 * - 第一行：产品名在左，倒计时靠右；需要关注的用对应颜色（授权类型不放这里，留给产品名）。
 * - 第二行：一个产品写「类型 · 人数」，两个产品写第二个产品，三个及以上写一句话。
 * 没有授权：第一行「未授权」，第二行「—」。
 */
import { computed } from 'vue'
import {
  licenseAttention,
  licenseCountdownText,
  licenseProductName,
  licenseRestSummary,
  type CustomerLicenseItem
} from '@/utils/licenseStatus'

interface Props {
  licenses: CustomerLicenseItem[]
  today?: Date | undefined
}

const props = defineProps<Props>()

const entries = computed<CustomerLicenseItem[]>(() => props.licenses ?? [])
const first = computed<CustomerLicenseItem | undefined>(() => entries.value[0])
const second = computed<CustomerLicenseItem | undefined>(() => entries.value[1])
const unlicensed = computed<boolean>(() => entries.value.every((license) => license.license_type == null))

const typeLabel = (license: CustomerLicenseItem): string => {
  if (license.license_type == null) return ''
  return license.license_type === 'TRIAL' ? '试用' : '正式'
}

const secondLine = computed<{ name: string; type: string; value: string; tone: string } | { text: string } | null>(() => {
  if (unlicensed.value) return { text: '—' }
  if (entries.value.length === 1) {
    const users = first.value?.authorized_users
    const type = typeLabel(first.value as CustomerLicenseItem)
    const count = users == null ? '—' : `${users} 人`
    return { text: type === '' ? count : `${type} · ${count}` }
  }
  if (entries.value.length === 2 && second.value !== undefined) {
    return {
      name: licenseProductName(second.value),
      type: typeLabel(second.value),
      value: licenseCountdownText(second.value, 'compact', props.today),
      tone: licenseAttention(second.value, props.today)
    }
  }
  return { text: licenseRestSummary(entries.value.slice(1), props.today) }
})

const isProductLine = (line: typeof secondLine.value): line is { name: string; type: string; value: string; tone: string } =>
  line !== null && 'name' in line
</script>

<template>
  <span class="customer-license-cell grid min-w-0" data-testid="customer-license-cell">
    <span v-if="first === undefined || unlicensed" class="customer-license-cell__line">
      <span class="customer-license-cell__name is-muted">未授权</span>
    </span>
    <span v-else class="customer-license-cell__line">
      <span class="customer-license-cell__name">{{ licenseProductName(first) }}</span>
      <span class="customer-license-cell__value" :data-tone="licenseAttention(first, today)">{{ licenseCountdownText(first, 'compact', today) }}</span>
    </span>
    <span v-if="secondLine !== null && isProductLine(secondLine)" class="customer-license-cell__line is-second">
      <span class="customer-license-cell__name">{{ secondLine.name }}</span>
      <span class="customer-license-cell__type">{{ secondLine.type }}</span>
      <span class="customer-license-cell__value" :data-tone="secondLine.tone">{{ secondLine.value }}</span>
    </span>
    <span v-else-if="secondLine !== null" class="customer-license-cell__rest">{{ secondLine.text }}</span>
    <span v-else class="customer-license-cell__rest">—</span>
  </span>
</template>

<style scoped lang="scss">
.customer-license-cell {
  width: 100%;
  gap: 2px;
}

.customer-license-cell__line {
  display: flex;
  align-items: baseline;
  gap: 4px;
  min-width: 0;
  height: 20px;
  white-space: nowrap;
}

.customer-license-cell__name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-weight: 500;
  color: hsl(var(--foreground));

  &.is-muted {
    font-weight: 400;
    color: hsl(var(--muted-foreground));
  }
}

.customer-license-cell__type {
  flex: none;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
}

.customer-license-cell__value {
  margin-left: auto;
  padding-left: 4px;
  flex: none;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: hsl(var(--foreground));

  &[data-tone='danger'] {
    color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  &[data-tone='warning'] {
    color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  &[data-tone='neutral'] {
    font-weight: 500;
  }
}

.customer-license-cell__line.is-second {
  height: 16px;

  .customer-license-cell__name {
    font-weight: 400;
  }

  .customer-license-cell__value {
    font-weight: 500;
  }
}

.customer-license-cell__rest {
  height: 16px;
  margin-top: 2px;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  font-variant-numeric: tabular-nums;
}
</style>
