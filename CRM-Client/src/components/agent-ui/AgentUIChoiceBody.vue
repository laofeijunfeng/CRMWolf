<script setup lang="ts">
// 选择题选项区（瓦片 / 列表 / 客户匹配）
import { ChevronDown } from 'lucide-vue-next'
import { computed, nextTick, ref } from 'vue'

import SegmentedChoiceControl from '@/components/crmwolf/SegmentedChoiceControl.vue'
import { segmentedChoiceOptionId } from '@/components/crmwolf/segmentedChoiceControl'
import InputField from '@/components/crmwolf/InputField.vue'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

import { useInjectedAgentInteraction } from './useAgentInteractionState'

const {
  block,
  choiceTileOptions,
  controlsDisabled,
  entityCustomerTileOptions,
  handleOptionClick,
  isEntityCustomerChoice,
  kindHintChannels,
  manualCustomer,
  manualDate,
  newCustomerOption,
  optionSelected,
  selectedValues,
  selectionError,
  submitManualCustomer,
  submitManualDate,
  submitting
} = useInjectedAgentInteraction()

// 候选超过 10 个时先列前 10 个，展开后显示全部；已选项落在后面时不折叠，免得选中项被藏起。
const CHOICE_FOLD_LIMIT = 10
const choicesExpanded = ref(false)
const choiceTiles = computed(() => (isEntityCustomerChoice.value ? entityCustomerTileOptions.value : choiceTileOptions.value))
const hiddenChoiceCount = computed(() => (
  choicesExpanded.value || choiceTiles.value.slice(CHOICE_FOLD_LIMIT).some(option => selectedValues.value.includes(option.value))
    ? 0
    : Math.max(choiceTiles.value.length - CHOICE_FOLD_LIMIT, 0)
))
const visibleChoiceTiles = computed(() => choiceTiles.value.slice(0, choiceTiles.value.length - hiddenChoiceCount.value))

// 展开后按钮消失，焦点接到第一个新露出的候选上。
const expandChoices = async (): Promise<void> => {
  const firstHidden = visibleChoiceTiles.value.length
  choicesExpanded.value = true
  await nextTick()
  const option = choiceTiles.value[firstHidden]
  if (option !== undefined) document.getElementById(segmentedChoiceOptionId(`${block.value.id}-option`, option.value))?.focus()
}
</script>

<template>
  <div v-if="block.hint && block.business_action === 'select_activity_kind'" class="grid gap-space-1" data-agent-ui-kind-hint>
    <p class="m-0 flex flex-wrap items-center gap-space-2 text-caption text-muted-foreground">
      <span>原文提到：</span>
      <Badge v-for="channel in kindHintChannels" :key="channel" variant="secondary">{{ channel }}</Badge>
      <span v-if="kindHintChannels.length === 0">{{ block.hint }}</span>
    </p>
    <p class="m-0 text-caption text-muted-foreground">
      <b class="font-semibold text-foreground">请按本次实际发生的沟通来选</b>；之后计划的会议不算本次活动。
    </p>
  </div>
  <p
    v-else-if="block.hint"
    class="m-0 text-caption text-muted-foreground"
    data-agent-ui-choice-hint
  >
    {{ block.hint }}
  </p>
  <div v-if="choiceTiles.length > 0" class="grid gap-space-2" data-agent-ui-choice>
    <SegmentedChoiceControl
      v-if="block.selection_mode === 'multiple' && !isEntityCustomerChoice"
      multiple
      :model-value="selectedValues"
      :options="visibleChoiceTiles"
      :disabled="controlsDisabled"
      :labelled-by="`${block.id}-prompt`"
      :id-prefix="`${block.id}-option`"
      :invalid="selectionError !== null"
      :described-by="selectionError === null ? undefined : `${block.id}-selection-error`"
      wrap
      class="[--segmented-choice-columns:2]"
      @update:model-value="selectedValues = $event"
    />
    <SegmentedChoiceControl
      v-else
      :model-value="selectedValues[0] ?? ''"
      :options="visibleChoiceTiles"
      :disabled="controlsDisabled"
      :labelled-by="`${block.id}-prompt`"
      :id-prefix="`${block.id}-option`"
      :invalid="selectionError !== null"
      :described-by="selectionError === null ? undefined : `${block.id}-selection-error`"
      wrap
      class="[--segmented-choice-columns:2]"
      @update:model-value="handleOptionClick"
    />
    <Button
      v-if="hiddenChoiceCount > 0"
      type="button"
      variant="ghost"
      size="sm"
      class="min-h-control max-[767px]:min-h-touch-target justify-self-start"
      data-agent-ui-choice-expand
      @click="expandChoices"
    >
      <ChevronDown class="size-icon-sm" aria-hidden="true" />
      展开其余 {{ hiddenChoiceCount }} 个候选
    </Button>
  </div>
  <template v-if="isEntityCustomerChoice">
    <div class="grid gap-space-2" data-agent-ui-customer-input>
      <Label :for="`${block.id}-manual-customer`" class="text-caption font-medium text-muted-foreground">
        {{ entityCustomerTileOptions.length > 0 ? '以上都不是？输入其他客户名称' : '存到已有客户' }}
      </Label>
      <div class="flex flex-col gap-space-2 sm:flex-row sm:items-center">
        <Input
          :id="`${block.id}-manual-customer`"
          :model-value="manualCustomer"
          placeholder="输入已有客户名称，例如：光大证券股份有限公司"
          :disabled="controlsDisabled"
          :aria-describedby="entityCustomerTileOptions.length === 0 ? `${block.id}-manual-customer-hint` : undefined"
          class="min-h-control max-[767px]:min-h-touch-target flex-1"
          @update:model-value="manualCustomer = String($event)"
          @keydown.enter.prevent="submitManualCustomer"
        />
        <Button
          type="button"
          class="min-h-control max-[767px]:min-h-touch-target shrink-0"
          :loading="submitting && selectedValues.length === 0"
          :disabled="controlsDisabled || manualCustomer.trim() === ''"
          @click="submitManualCustomer"
        >
          {{ entityCustomerTileOptions.length > 0 ? '查找' : '查找并绑定' }}
        </Button>
      </div>
      <p
        v-if="entityCustomerTileOptions.length === 0"
        :id="`${block.id}-manual-customer-hint`"
        class="m-0 text-caption text-muted-foreground"
      >
        按 Enter 提交，也可直接在下方对话框回复客户名称
      </p>
    </div>
    <div
      v-if="newCustomerOption !== null"
      class="flex items-center gap-space-3 text-caption text-muted-foreground"
      aria-hidden="true"
    >
      <span class="h-px flex-1 bg-border" />
      <span>或</span>
      <span class="h-px flex-1 bg-border" />
    </div>
    <Button
      v-if="newCustomerOption !== null"
      type="button"
      variant="outline"
      class="min-h-control max-[767px]:min-h-touch-target w-full"
      data-agent-ui-new-customer
      :loading="submitting && optionSelected(newCustomerOption.value)"
      :disabled="controlsDisabled || newCustomerOption.disabled"
      @click="handleOptionClick(newCustomerOption.value)"
    >
      {{ newCustomerOption.label }}
    </Button>
  </template>
  <InputField
    v-if="block.business_action === 'resolve_temporal_choice'"
    :id="`${block.id}-manual-date`"
    :model-value="manualDate"
    label="手动输入其他日期"
    placeholder="例如：2026-10-30"
    helper-text="选择候选或输入完整日期后继续。"
    :disabled="controlsDisabled"
    @update:model-value="manualDate = String($event)"
    @keydown.enter.prevent="submitManualDate"
  />
  <p
    v-if="selectionError !== null"
    :id="`${block.id}-selection-error`"
    class="m-0 text-body text-foreground"
    role="alert"
  >
    {{ selectionError }}
  </p>
</template>
