<template>
  <section class="mobile-attr-card">
    <header v-if="title || showProgress || $slots['header-extra']" class="mobile-attr-card__header">
      <h3 v-if="title" class="mobile-attr-card__title">{{ title }}</h3>
      <div v-if="showProgress || $slots['header-extra']" class="mobile-attr-card__header-right">
        <span v-if="showProgress" class="mobile-attr-card__progress">
          {{ filledCount }} / {{ totalCount }} 已填
        </span>
        <slot name="header-extra" />
      </div>
    </header>

    <div v-if="tileList.length > 0" class="mobile-attr-tiles">
      <div
        v-for="tile in tileList"
        :key="tile.key"
        class="mobile-attr-tile"
        :data-testid="tile.testId"
      >
        <div class="mobile-attr-tile__head">
          <span
            v-if="tile.icon"
            class="mobile-attr-tile__icon"
            :class="{ 'is-emphasis': tile.emphasis }"
          >
            <component :is="tile.icon" />
          </span>
          <span class="mobile-attr-tile__label">{{ tile.label }}</span>
        </div>
        <div
          class="mobile-attr-tile__value"
          :class="{
            'is-empty': isFieldEmpty(tile),
            'is-numeric': tile.numeric,
            'is-mono': tile.mono,
          }"
        >
          <slot :name="`tile-${tile.key}`" :tile="tile">
            {{ formatFieldValue(tile) }}
          </slot>
        </div>
      </div>
    </div>

    <div
      v-if="visibleItems.length > 0"
      class="mobile-kv-list"
      :class="{ 'has-top-border': tileList.length > 0 || Boolean(title) }"
    >
      <div
        v-for="item in visibleItems"
        :key="item.key"
        class="mobile-kv-row"
        :class="{
          'is-wide': item.wide,
          'is-no-icon': !item.icon,
        }"
        :data-testid="item.testId"
      >
        <span class="mobile-kv-row__label">
          <component :is="item.icon" v-if="item.icon" />
          <span>{{ item.label }}</span>
        </span>
        <div
          class="mobile-kv-row__value"
          :class="{
            'is-empty': isFieldEmpty(item),
            'is-numeric': item.numeric,
            'is-mono': item.mono,
          }"
        >
          <slot :name="`item-${item.key}`" :item="item">
            <a
              v-if="item.href && !isFieldEmpty(item)"
              :href="item.href"
              class="mobile-kv-row__link"
            >
              {{ formatFieldValue(item) }}
            </a>
            <template v-else>{{ formatFieldValue(item) }}</template>
          </slot>
        </div>
      </div>
    </div>

    <Button
      v-if="shouldCollapse"
      type="button"
      variant="ghost"
      size="sm"
      class="mobile-attr-card__collapse"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      <span>{{ expanded ? '收起未填项' : `展开未填项（${emptyItems.length} 项）` }}</span>
      <ChevronUp v-if="expanded" />
      <ChevronDown v-else />
    </Button>

    <footer v-if="hasAudit" class="mobile-attr-card__audit">
      <span v-if="auditPrimaryText" class="mobile-attr-card__audit-primary">
        <Clock />
        <span>{{ auditPrimaryText }}</span>
      </span>
      <span v-if="auditSecondaryText" class="mobile-attr-card__audit-secondary">
        {{ auditSecondaryText }}
      </span>
    </footer>

    <slot name="after" />
  </section>
</template>

<script setup lang="ts">
import { computed, ref, type Component } from 'vue'
import { ChevronDown, ChevronUp, Clock } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'

export interface MobileAttributeTile {
  key: string
  label: string
  value?: string | number | null | undefined
  icon?: Component | undefined
  emphasis?: boolean | undefined
  numeric?: boolean | undefined
  mono?: boolean | undefined
  empty?: boolean | undefined
  testId?: string | undefined
}

export interface MobileAttributeItem {
  key: string
  label: string
  value?: string | number | null | undefined
  icon?: Component | undefined
  wide?: boolean | undefined
  numeric?: boolean | undefined
  mono?: boolean | undefined
  href?: string | undefined
  empty?: boolean | undefined
  testId?: string | undefined
}

export interface MobileAttributeAudit {
  createdLabel?: string | undefined
  creator?: string | null | undefined
  createdAt?: string | null | undefined
  updatedLabel?: string | undefined
  updatedAt?: string | null | undefined
}

const props = withDefaults(
  defineProps<{
    title?: string | undefined
    tiles?: MobileAttributeTile[] | undefined
    items?: MobileAttributeItem[] | undefined
    audit?: MobileAttributeAudit | null | undefined
    hideProgress?: boolean | undefined
    disableCollapse?: boolean | undefined
  }>(),
  {
    title: '',
    tiles: () => [],
    items: () => [],
    audit: null,
    hideProgress: false,
    disableCollapse: false,
  },
)

const expanded = ref(false)

const isValueBlank = (value: string | number | null | undefined): boolean => {
  if (value === null || value === undefined) return true
  if (typeof value === 'number') return Number.isNaN(value)
  const trimmed = String(value).trim()
  return trimmed === '' || trimmed === '-' || trimmed === '—' || trimmed === '无'
}

const isFieldEmpty = (field: {
  value?: string | number | null | undefined
  empty?: boolean | undefined
}): boolean => {
  if (typeof field.empty === 'boolean') return field.empty
  return isValueBlank(field.value)
}

const formatFieldValue = (field: {
  value?: string | number | null | undefined
  empty?: boolean | undefined
}): string => {
  if (isFieldEmpty(field)) return '未填写'
  return String(field.value)
}

const tileList = computed(() => props.tiles ?? [])
const itemList = computed(() => props.items ?? [])

const totalCount = computed(() => tileList.value.length + itemList.value.length)

const filledCount = computed(() => {
  const filledTiles = tileList.value.filter(tile => !isFieldEmpty(tile)).length
  const filledRows = itemList.value.filter(item => !isFieldEmpty(item)).length
  return filledTiles + filledRows
})

const showProgress = computed(
  () => !props.hideProgress && totalCount.value > 0 && filledCount.value < totalCount.value,
)

const filledItems = computed(() => itemList.value.filter(item => !isFieldEmpty(item)))
const emptyItems = computed(() => itemList.value.filter(item => isFieldEmpty(item)))

const shouldCollapse = computed(
  () => !props.disableCollapse && totalCount.value >= 8 && emptyItems.value.length >= 3,
)

const visibleItems = computed(() => {
  if (!shouldCollapse.value) return itemList.value
  return expanded.value ? [...filledItems.value, ...emptyItems.value] : filledItems.value
})

const auditPrimaryText = computed(() => {
  if (!props.audit) return ''
  const parts = [props.audit.creator, props.audit.createdAt].filter(
    (part): part is string => !isValueBlank(part),
  )
  if (parts.length === 0) return ''
  const label = props.audit.createdLabel !== undefined && props.audit.createdLabel !== '' ? props.audit.createdLabel : '创建'
  return `${label}：${parts.join(' · ')}`
})

const auditSecondaryText = computed(() => {
  if (!props.audit || isValueBlank(props.audit.updatedAt)) return ''
  const label = props.audit.updatedLabel !== undefined && props.audit.updatedLabel !== '' ? props.audit.updatedLabel : '更新'
  return `${label}：${props.audit.updatedAt}`
})

const hasAudit = computed(() => Boolean(auditPrimaryText.value || auditSecondaryText.value))
</script>
