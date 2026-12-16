<script setup lang="ts">
/**
 * 客户详情「授权」卡（紧跟基本信息）：桌面端是标准分区卡，手机端是移动端卡片，正文共用。
 * 一个产品一张授权卡；超过 3 张默认只展开最紧急的 3 张。
 */
import { computed, ref } from 'vue'
import { CircleHelp, ChevronUp } from 'lucide-vue-next'
import { DetailSheetSectionCard } from '@/components/ui/detail-sheet'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import type { CustomerDetailLicenseItem } from '@/utils/licenseStatus'
import CustomerLicensesBoard from './CustomerLicensesBoard.vue'

const RECORDS_HELP = '每个产品各有一条当前授权。已过期的排最前，其余按剩余天数从少到多，永久和未授权排最后。'

interface Props {
  customerId: string
  licenses: CustomerDetailLicenseItem[]
  canCreateOpportunity: boolean
  canEditCustomer: boolean
  mobile?: boolean
  today?: Date | undefined
}

const props = withDefaults(defineProps<Props>(), { mobile: false, today: () => new Date() })
const emit = defineEmits<{
  'renew': [license: CustomerDetailLicenseItem]
  'edit-customer': []
}>()

interface BoardExpose {
  reset: () => void
  collapse: () => void
  expanded: boolean
}
const board = ref<BoardExpose | null>(null)
const total = computed<number>(() => (props.licenses ?? []).length)

defineExpose({
  /** 切换客户时收回到默认状态。 */
  reset: (): void => board.value?.reset()
})
</script>

<template>
  <section
    class="customer-licenses-panel"
    :class="{ 'mobile-attr-card': mobile }"
    :data-mobile="mobile ? 'true' : undefined"
    aria-label="授权"
    data-testid="customer-licenses-panel"
  >
    <header v-if="mobile" class="mobile-attr-card__header">
      <h3 class="mobile-attr-card__title customer-licenses-panel__title">
        授权
        <span class="count-chip">{{ total }}</span>
        <TooltipProvider :delay-duration="200">
          <Tooltip>
            <TooltipTrigger as-child>
              <button type="button" class="customer-licenses-panel__help" aria-label="授权排序规则">
                <CircleHelp class="h-4 w-4" aria-hidden="true" />
              </button>
            </TooltipTrigger>
            <TooltipContent side="top" :side-offset="4">{{ RECORDS_HELP }}</TooltipContent>
          </Tooltip>
        </TooltipProvider>
      </h3>
    </header>
    <DetailSheetSectionCard v-else title="授权" class="customer-licenses-panel__card" data-testid="customer-licenses-card">
      <template #header>
        <h3 class="m-0 text-body font-semibold text-foreground customer-licenses-panel__title">
          授权
          <span class="count-chip" data-testid="customer-licenses-count">{{ total }}</span>
          <TooltipProvider :delay-duration="200">
            <Tooltip>
              <TooltipTrigger as-child>
                <button type="button" class="customer-licenses-panel__help" aria-label="授权排序规则" data-testid="customer-licenses-help">
                  <CircleHelp class="h-4 w-4" aria-hidden="true" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="top" :side-offset="4">{{ RECORDS_HELP }}</TooltipContent>
            </Tooltip>
          </TooltipProvider>
        </h3>
      </template>
      <template v-if="board?.expanded" #action>
        <Button variant="ghost" size="sm" data-testid="customer-licenses-collapse" @click="board?.collapse()">
          <ChevronUp class="h-4 w-4" aria-hidden="true" />
          收起
        </Button>
      </template>
      <CustomerLicensesBoard
        ref="board"
        :customer-id="customerId"
        :licenses="licenses"
        :can-create-opportunity="canCreateOpportunity"
        :can-edit-customer="canEditCustomer"
        :today="today"
        @renew="emit('renew', $event)"
        @edit-customer="emit('edit-customer')"
      />
    </DetailSheetSectionCard>

    <div v-if="mobile" class="customer-licenses-panel__body">
      <CustomerLicensesBoard
        ref="board"
        :customer-id="customerId"
        :licenses="licenses"
        :can-create-opportunity="canCreateOpportunity"
        :can-edit-customer="canEditCustomer"
        mobile
        :today="today"
        @renew="emit('renew', $event)"
        @edit-customer="emit('edit-customer')"
      />
      <Button
        v-if="board?.expanded"
        variant="ghost"
        size="sm"
        data-testid="customer-licenses-collapse"
        @click="board?.collapse()"
      >
        <ChevronUp class="h-4 w-4" aria-hidden="true" />
        收起
      </Button>
    </div>
  </section>
</template>

<style scoped lang="scss">
.customer-licenses-panel__title {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.count-chip {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  margin-left: 6px;
  padding: 0 5px;
  border-radius: 9999px;
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 600;
  line-height: 1;
  font-variant-numeric: tabular-nums;
  vertical-align: middle;
}

.customer-licenses-panel__help {
  display: inline-flex;
  align-items: center;
  color: hsl(var(--muted-foreground));

  &:hover {
    color: hsl(var(--foreground));
  }
}

.customer-licenses-panel[data-mobile='true'] {
  padding-bottom: 12px;

  .customer-licenses-panel__body {
    display: flex;
    flex-direction: column;
    gap: 12px;
    padding: 2px 14px 0;
  }

  :deep(.customer-licenses-board__records) {
    margin: 0;
  }
}
</style>
