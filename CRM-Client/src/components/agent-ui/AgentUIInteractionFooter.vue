<script setup lang="ts">
// 卡片底部操作区：确认 / 取消 / 稍后 / 修改
import { Button } from '@/components/ui/button'

import { useInjectedAgentInteraction } from './useAgentInteractionState'

const {
  activityActionOptions,
  activityDisabledHint,
  block,
  canCancel,
  canDefer,
  cancel,
  cancelReasons,
  cancelReasonsOpen,
  confirmationEdit,
  confirmationOptions,
  controlsDisabled,
  defer,
  handleOptionClick,
  isActive,
  isActivityConfirmation,
  isGenericConfirmation,
  submit,
  submitConfirmationEdit,
  submitsOnOptionClick,
  submitting
} = useInjectedAgentInteraction()
</script>

<template>
  <footer
    class="flex flex-wrap items-center justify-end gap-space-2 px-space-4 py-space-3 max-[767px]:flex-col-reverse max-[767px]:items-stretch"
    :class="cancelReasonsOpen ? '' : 'border-t border-hairline'"
  >
    <p v-if="isActivityConfirmation && activityDisabledHint" class="m-0 min-w-0 flex-1 basis-full text-caption text-muted-foreground">
      {{ activityDisabledHint }}
    </p>
    <template v-if="isActivityConfirmation">
      <Button
        v-for="option in activityActionOptions"
        :key="option.value"
        type="button"
        :variant="option.value === 'confirm' ? 'default' : 'outline'"
        :loading="option.value === 'confirm' && submitting"
        :disabled="controlsDisabled || option.disabled"
        :class="['max-sm:min-h-touch-target', option.disabled ? 'border-border bg-muted text-muted-foreground opacity-100' : '']"
        :aria-expanded="option.value === 'cancel' && cancelReasons.length > 0 ? cancelReasonsOpen : undefined"
        :aria-controls="option.value === 'cancel' && cancelReasons.length > 0 ? `${block.id}-cancel-reasons` : undefined"
        @click="handleOptionClick(option.value)"
      >
        {{ option.label }}
      </Button>
    </template>
    <template v-else-if="isGenericConfirmation">
      <Button
        type="button"
        variant="outline"
        class="max-sm:min-h-touch-target"
        :aria-expanded="cancelReasons.length > 0 ? cancelReasonsOpen : undefined"
        :aria-controls="cancelReasons.length > 0 ? `${block.id}-cancel-reasons` : undefined"
        :disabled="controlsDisabled || confirmationOptions.cancel?.disabled === true"
        @click="handleOptionClick('cancel')"
      >
        {{ confirmationOptions.cancel?.label }}
      </Button>
      <Button
        type="button"
        class="max-sm:min-h-touch-target"
        :loading="submitting"
        :disabled="controlsDisabled || confirmationOptions.confirm?.disabled === true"
        @click="handleOptionClick('confirm')"
      >
        {{ confirmationOptions.confirm?.label }}
      </Button>
    </template>
    <template v-else>
      <Button
        v-if="canCancel"
        type="button"
        variant="outline"
        class="max-sm:min-h-touch-target"
        :disabled="controlsDisabled"
        @click="cancel"
      >
        取消
      </Button>
      <Button
        v-if="canDefer"
        type="button"
        variant="outline"
        class="max-sm:min-h-touch-target"
        :disabled="controlsDisabled"
        @click="defer"
      >
        稍后补充
      </Button>
      <Button
        v-if="isActive && !submitsOnOptionClick"
        type="button"
        class="max-sm:min-h-touch-target"
        :loading="submitting"
        :disabled="controlsDisabled"
        @click="submit"
      >
        {{ block.submit_label }}
      </Button>
    </template>
    <Button
      v-if="confirmationEdit"
      type="button"
      variant="outline"
      class="max-sm:min-h-touch-target"
      :disabled="controlsDisabled || confirmationEdit.disabled"
      @click="submitConfirmationEdit"
    >
      {{ confirmationEdit.label }}
    </Button>
  </footer>
</template>
