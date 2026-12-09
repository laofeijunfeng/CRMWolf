<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Area, Donut } from '@unovis/ts'
import { VisArea, VisAxis, VisDonut, VisLine, VisSingleContainer, VisXYContainer } from '@unovis/vue'
import { Button } from '@/components/ui/button'
import { ChartContainer, ChartCrosshair, ChartTooltip, ChartTooltipContent, componentToString, type ChartConfig } from '@/components/ui/chart'
import { DataViewStatePanel, FieldHelpTip } from '@/components/crmwolf'
import ChartBucketActionList, { type ChartBucketAction } from '@/components/crmwolf/chart/ChartBucketActionList.vue'
import ChartBucketDialog from '@/components/crmwolf/chart/ChartBucketDialog.vue'
import ChartCardFrame from '@/components/crmwolf/chart/ChartCardFrame.vue'
import ChartPageShell from '@/components/crmwolf/chart/ChartPageShell.vue'
import type { CustomerChartBucket, CustomerChartBucketCustomers, CustomerChartCard, CustomerChartKey, CustomerChartResponse } from '@/schemas/customer'
import { formatCompactCurrency } from '@/utils/format'
const CHART_COLOR = 'hsl(var(--chart-1))'
const CHART_COLORS = ['hsl(var(--chart-1))', 'hsl(var(--chart-2))', 'hsl(var(--chart-3))', 'hsl(var(--chart-4))', 'hsl(var(--chart-5))']

const props = defineProps<{
  chart: CustomerChartResponse | null
  loading: boolean
  error: string
  bucketCustomers: CustomerChartBucketCustomers | null
  bucketLoading: boolean
  bucketError: string
  bucketResetToken?: number
}>()

const emit = defineEmits<{
  retry: []
  'open-customer': [customerId: string]
  'view-bucket': [card: CustomerChartCard, bucket: CustomerChartBucket]
  'load-more': []
  'close-bucket': []
}>()

interface PieDatum { key: string, label: string, count: number, ratio: number, fill: string }
interface RankDatum { index: number, label: string, count: number, ratio: number }
interface CustomerBucketAction extends ChartBucketAction { card: CustomerChartCard, bucket: CustomerChartBucket }

type ChartThemeKey = 'basic' | 'touchpoint' | 'opportunity' | 'value'

interface ChartThemeDef {
  key: ChartThemeKey
  label: string
  cardKeys: readonly CustomerChartKey[]
}

const CHART_THEMES: readonly ChartThemeDef[] = [
  { key: 'basic', label: '基础画像', cardKeys: ['status', 'license', 'scale', 'industry', 'city', 'created_month'] },
  { key: 'touchpoint', label: '触达与活跃', cardKeys: ['untouched_days', 'touchpoint_freq_30d', 'followup_compliance'] },
  { key: 'opportunity', label: '商机与转化', cardKeys: ['opportunity_coverage', 'open_opportunity_stage'] },
  { key: 'value', label: '价值与续费', cardKeys: ['license_renewal_window', 'ltv_tier', 'payment_health'] },
]

const DONUT_CARD_KEYS = new Set<CustomerChartKey>([
  'status',
  'license',
  'scale',
  'untouched_days',
  'followup_compliance',
  'opportunity_coverage',
  'license_renewal_window',
  'payment_health',
])

const TOP_EIGHT_BAR_KEYS = new Set<CustomerChartKey>(['industry', 'city'])

const activeTheme = ref<ChartThemeKey>('basic')
const population = computed(() => props.chart?.population ?? 0)
const cardMap = computed(() => {
  const map = new Map<CustomerChartKey, CustomerChartCard>()
  for (const card of props.chart?.cards ?? []) {
    map.set(card.key, card)
  }
  return map
})
const activeThemeCards = computed<CustomerChartCard[]>(() => {
  const theme = CHART_THEMES.find((item) => item.key === activeTheme.value) ?? CHART_THEMES[0]
  if (!theme) return []
  return theme.cardKeys
    .map((key) => cardMap.value.get(key))
    .filter((card): card is CustomerChartCard => card !== undefined)
})
const TOP_EIGHT_HELP = '只留数量最多的 8 个，其余并进「其他」'
const selectedCard = ref<CustomerChartCard | null>(null)
const selectedBucket = ref<CustomerChartBucket | null>(null)
const dialogOpen = ref(false)

watch(() => props.bucketResetToken, () => {
  selectedCard.value = null
  selectedBucket.value = null
  dialogOpen.value = false
})

const cardTitle = computed(() => selectedCard.value?.title ?? '')
const subtitle = computed(() => `${cardTitle.value} · 共 ${props.bucketCustomers?.total ?? selectedBucket.value?.count ?? 0} 家`)

function rememberBucket(card: CustomerChartCard, bucket: CustomerChartBucket): void {
  selectedCard.value = card
  selectedBucket.value = bucket
  dialogOpen.value = true
}

function viewBucket(card: CustomerChartCard, bucket: CustomerChartBucket): void {
  if (bucket.count === 0) return
  rememberBucket(card, bucket)
  emit('view-bucket', card, bucket)
}

function countText(bucket: CustomerChartBucket): string {
  if (bucket.amount != null) {
    return `${bucket.count} 家 · ${formatCompactCurrency(bucket.amount)}`
  }
  return `${bucket.count} 家 · ${bucket.ratio}%`
}

function isDonutCard(card: CustomerChartCard): boolean {
  return DONUT_CARD_KEYS.has(card.key)
}

function isTopEightBarCard(card: CustomerChartCard): boolean {
  return TOP_EIGHT_BAR_KEYS.has(card.key)
}

function barMaxCount(card: CustomerChartCard): number {
  const source = isTopEightBarCard(card) ? namedBuckets(card) : card.buckets
  return Math.max(...source.map((item) => item.count), 1)
}

function sliceColor(index: number, key: string): string {
  if (key === 'blank' || key === 'other') return 'hsl(var(--muted-foreground))'
  return CHART_COLORS[index % CHART_COLORS.length] ?? CHART_COLOR
}

function pieData(card: CustomerChartCard): PieDatum[] {
  return card.buckets.filter((bucket) => bucket.count > 0).map((bucket) => ({
    key: bucket.key,
    label: bucket.label,
    count: bucket.count,
    ratio: bucket.ratio,
    fill: `var(--color-${bucket.key})`,
    [bucket.key]: bucket.count,
  }))
}

function pieConfig(card: CustomerChartCard): ChartConfig {
  return Object.fromEntries(card.buckets.map((bucket, index) => [bucket.key, { label: bucket.label, color: sliceColor(index, bucket.key) }]))
}

function chartTriggers(selector: string, config: ChartConfig): Record<string, (datum: unknown, x: number | Date) => string> {
  const rendered = componentToString(config, ChartTooltipContent, { hideLabel: true })
  return rendered ? { [selector]: rendered } : {}
}

function namedBuckets(card: CustomerChartCard): CustomerChartBucket[] {
  return card.buckets.filter((bucket) => bucket.key !== 'other' && bucket.key !== 'blank')
}

function chartRows(card: CustomerChartCard): CustomerChartBucket[] {
  return card.key === 'created_month' ? card.buckets : namedBuckets(card)
}

function rankData(card: CustomerChartCard): RankDatum[] {
  return chartRows(card).map((bucket, index) => ({ index, label: bucket.label, count: bucket.count, ratio: bucket.ratio }))
}

function bucketActions(card: CustomerChartCard, includeFolded = false): CustomerBucketAction[] {
  const buckets = includeFolded ? card.buckets : namedBuckets(card)
  return buckets.map((bucket) => ({
    key: bucket.key,
    label: bucket.label,
    ariaLabel: `${bucket.label}，${countText(bucket)}`,
    value: countText(bucket),
    disabled: bucket.count === 0,
    card,
    bucket,
  }))
}

function activate(action: CustomerBucketAction): void {
  viewBucket(action.card, action.bucket)
}

const monthConfig = { count: { label: '客户', color: CHART_COLOR } } satisfies ChartConfig

function openRank(card: CustomerChartCard | null, datum: RankDatum): void {
  const bucket = card?.buckets[datum.index]
  if (card && bucket) viewBucket(card, bucket)
}
</script>

<template>
  <ChartPageShell
    :state="loading && !chart ? 'loading' : error && !chart ? 'error' : chart ? 'ready' : 'empty'"
    :refreshing="Boolean(loading && chart)"
    loading-label="正在加载客户图表…"
    aria-label="客户图表"
  >
    <template #error>
      <div class="customer-chart-page__state" role="alert">
        <span>{{ error }}</span>
        <Button type="button" variant="outline" size="sm" @click="emit('retry')">重试</Button>
      </div>
    </template>
    <template #empty><DataViewStatePanel state="empty" empty-title="暂无客户图表" /></template>
    <template #summary>
      <div class="customer-chart-page__summary-bar">
        <header class="customer-chart-page__heading">
          <h2>{{ population }} 家</h2>
          <FieldHelpTip label="客户统计口径">当前筛选范围内的全部客户，不区分负责人</FieldHelpTip>
        </header>
        <div class="customer-chart-page__themes" role="tablist" aria-label="图表主题">
          <button
            v-for="theme in CHART_THEMES"
            :key="theme.key"
            type="button"
            role="tab"
            :aria-selected="activeTheme === theme.key"
            :data-testid="`customer-chart-theme-${theme.key}`"
            class="customer-chart-page__theme-pill"
            :class="{ 'is-active': activeTheme === theme.key }"
            @click="activeTheme = theme.key"
          >
            <span>{{ theme.label }}</span>
            <span class="customer-chart-page__theme-count tabular-nums">{{ theme.cardKeys.length }}</span>
          </button>
        </div>
      </div>
    </template>
    <template #inline-error><p v-if="error" class="customer-chart-page__refresh-error" role="alert">{{ error }}</p></template>
    <div v-if="chart" class="customer-chart-page__grid">
      <template v-for="card in activeThemeCards" :key="card.key">
        <ChartCardFrame
          v-if="isDonutCard(card)"
          :card-key="card.key"
          :title="card.title"
          :help="card.description ?? ''"
          content-class="customer-chart-page__donut-content"
        >
          <template #content>
            <ChartContainer
              :config="pieConfig(card)"
              class="aspect-square h-[220px] w-[220px]"
              :style="{
                '--vis-donut-central-label-font-size': '22px',
                '--vis-donut-central-label-font-weight': '600',
                '--vis-donut-central-label-text-color': 'hsl(var(--foreground))',
                '--vis-donut-central-sub-label-text-color': 'hsl(var(--muted-foreground))',
              }"
            >
              <VisSingleContainer :data="pieData(card)" :margin="{ top: 8, bottom: 8 }">
                <VisDonut
                  :value="(datum: PieDatum) => datum.count"
                  :color="(datum: PieDatum) => datum.fill"
                  :arc-width="30"
                  :central-label-offset-y="10"
                  :central-label="String(population)"
                  central-sub-label="客户"
                  :events="{ [Donut.selectors.segment]: { click: (datum: PieDatum) => { const bucket = card.buckets.find((item) => item.key === datum.key); if (bucket) viewBucket(card, bucket) } } }"
                />
                <ChartTooltip :triggers="chartTriggers(Donut.selectors.segment, pieConfig(card))" />
              </VisSingleContainer>
            </ChartContainer>
            <ChartBucketActionList
              :actions="bucketActions(card, true).map((action, index) => ({ ...action, color: sliceColor(index, action.bucket.key) }))"
              :aria-label="card.title"
              :test-id-prefix="`customer-${card.key}-bucket`"
              @activate="activate"
            />
          </template>
        </ChartCardFrame>

        <ChartCardFrame
          v-else-if="card.key === 'created_month'"
          :card-key="card.key"
          :title="card.title"
          help="最近 6 个月，每个月新建了多少家"
          wide
        >
          <template #content>
            <ChartContainer :config="monthConfig" class="aspect-auto h-[240px]">
              <VisXYContainer :data="rankData(card)" :height="220">
                <VisArea :x="(datum: RankDatum) => datum.index" :y="(datum: RankDatum) => datum.count" :color="monthConfig.count.color" :opacity="0.4" :events="{ [Area.selectors.area]: { click: (datum: RankDatum) => openRank(card, datum) } }" />
                <VisLine :x="(datum: RankDatum) => datum.index" :y="(datum: RankDatum) => datum.count" :color="monthConfig.count.color" :line-width="1" />
                <VisAxis type="x" :tick-line="false" :domain-line="false" :grid-line="false" :num-ticks="card.buckets.length" :tick-values="rankData(card).map((datum) => datum.index)" :tick-format="(value: number) => card.buckets[Math.round(value)]?.label ?? ''" />
                <VisAxis type="y" :num-ticks="3" :tick-line="false" :domain-line="false" />
                <ChartTooltip />
                <ChartCrosshair :template="componentToString(monthConfig, ChartTooltipContent, { labelKey: 'label' })" :color="monthConfig.count.color" />
              </VisXYContainer>
            </ChartContainer>
            <ChartBucketActionList class="customer-chart-page__month-actions sr-only" :actions="bucketActions(card, true)" :aria-label="card.title" test-id-prefix="customer-month-bucket" @activate="activate" />
          </template>
        </ChartCardFrame>

        <ChartCardFrame
          v-else
          :card-key="card.key"
          :title="card.title"
          :help="isTopEightBarCard(card) ? TOP_EIGHT_HELP : (card.description ?? '')"
          :wide="card.key === 'city' || card.key === 'open_opportunity_stage'"
        >
          <template #content>
            <ChartBucketActionList
              :actions="bucketActions(card, !isTopEightBarCard(card))"
              :aria-label="card.title"
              :test-id-prefix="`customer-${card.key}-bucket`"
              @activate="activate"
            >
              <template #default="{ action }">
                <span class="grid w-full grid-cols-[104px_minmax(0,1fr)_auto] items-center gap-3 text-left text-sm">
                  <span class="truncate">{{ action.label }}</span>
                  <span class="h-2 overflow-hidden rounded-full bg-muted">
                    <span
                      class="block h-full rounded-full"
                      :style="{
                        width: `${Math.round((action.bucket.count / barMaxCount(card)) * 100)}%`,
                        backgroundColor: CHART_COLOR,
                      }"
                    />
                  </span>
                  <span class="text-muted-foreground tabular-nums">{{ countText(action.bucket) }}</span>
                </span>
              </template>
            </ChartBucketActionList>
          </template>
        </ChartCardFrame>
      </template>
    </div>
    <template #overlays>
      <ChartBucketDialog
        :open="dialogOpen"
        :title="selectedBucket?.label ?? '客户'"
        :description="bucketLoading && !bucketCustomers ? '正在读取这一组客户…' : bucketError && !bucketCustomers ? bucketError : subtitle"
        :loading="bucketLoading"
        :error="bucketError || null"
        class="customer-chart-dialog"
        :has-items="Boolean(bucketCustomers)"
        :has-more="Boolean(bucketCustomers && bucketCustomers.customers.length < bucketCustomers.total)"
        :reset-key="bucketResetToken"
        test-id-prefix="customer-chart"
        @update:open="(open) => { if (!open) { dialogOpen = false; selectedCard = null; selectedBucket = null; emit('close-bucket') } }"
        @retry="() => { if (selectedCard && selectedBucket) emit('view-bucket', selectedCard, selectedBucket) }"
        @load-more="emit('load-more')"
      >
        <template #load-more-label>{{ bucketError || '查看更多' }}</template>
        <template #items>
          <div class="customer-chart-dialog-list">
            <button v-for="customer in bucketCustomers?.customers ?? []" :key="customer.id" type="button" @click="emit('open-customer', customer.id)">
              <span>{{ customer.name }}</span>
              <small>{{ customer.owner_name || '无负责人' }}</small>
            </button>
          </div>
        </template>
      </ChartBucketDialog>
    </template>
  </ChartPageShell>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.customer-chart-page__state,
.customer-chart-page__refresh-error { display: flex; align-items: center; gap: $space-2; color: hsl(var(--muted-foreground)); }
.customer-chart-page__heading { display: flex; align-items: center; gap: $space-1; }
.customer-chart-page__heading h2 { margin: 0; font-size: var(--font-size-body-strong); line-height: 1.25; }
.customer-chart-page__summary-bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: $space-3; }
.customer-chart-page__themes { display: inline-flex; flex-wrap: wrap; align-items: center; gap: $space-2; }
.customer-chart-page__theme-pill {
  display: inline-flex;
  align-items: center;
  gap: $space-1;
  height: var(--control-h-sm);
  padding: 0 $space-3;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-md);
  background: hsl(var(--card));
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-control-sm);
  font-weight: var(--font-weight-medium);
  cursor: pointer;
  transition: background-color var(--duration-base) var(--ease-standard), color var(--duration-base) var(--ease-standard), border-color var(--duration-base) var(--ease-standard);
}
.customer-chart-page__theme-pill:hover { color: hsl(var(--foreground)); border-color: hsl(var(--foreground) / 0.2); }
.customer-chart-page__theme-pill.is-active {
  background: hsl(var(--primary));
  border-color: hsl(var(--primary));
  color: hsl(var(--primary-foreground));
}
.customer-chart-page__theme-count { opacity: 0.75; font-size: var(--font-size-caption); }
.customer-chart-page__refresh-error { margin: $space-1 0 0; color: hsl(var(--muted-foreground)); }
.customer-chart-page__grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: $space-3; }
.customer-chart-dialog-list { display: flex; flex-direction: column; }
.customer-chart-dialog-list button { display: flex; justify-content: space-between; gap: $space-3; border: 0; border-bottom: 1px solid hsl(var(--border)); background: transparent; padding: $space-2 0; text-align: left; }
:deep(.customer-chart-page__donut-content) { display: grid; grid-template-columns: 220px minmax(0, 1fr); align-items: center; gap: $space-6; padding-bottom: $space-6; }
.customer-chart-dialog { max-width: 32rem; }
.customer-chart-page__grid :deep(.chart-bucket-actions__action) { min-width: 0; }
.customer-chart-page__grid :deep(.chart-bucket-actions__value) { white-space: normal; overflow-wrap: anywhere; }
.customer-chart-page__month-actions:focus-within { position: static; width: auto; height: auto; margin: 0; overflow: visible; clip: auto; clip-path: none; white-space: normal; }
@media (max-width: 900px) { .customer-chart-page__grid { grid-template-columns: 1fr; } }
</style>
