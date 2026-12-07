<script setup lang="ts">
import { computed } from 'vue'
import { AlertCircle, CircleCheck } from 'lucide-vue-next'
import { InputField } from '@/components/crmwolf'
import {
  validatePaymentComposition,
  type PaymentCompositionForm,
} from '@/components/dialogs/paymentComposition'

interface Props {
  idPrefix: string
  form: PaymentCompositionForm
  actualAmount: string
  disabled: boolean
}

const props = withDefaults(defineProps<Props>(), {
  disabled: false,
})

const emit = defineEmits<{
  'update:form': [value: PaymentCompositionForm]
}>()

const check = computed(() => validatePaymentComposition(props.form, props.actualAmount))
const showStatus = computed(() => !check.value.empty && check.value.message.length > 0)

function fieldId(suffix: string): string {
  return `${props.idPrefix}-${suffix}`
}

function updateField(field: keyof PaymentCompositionForm, value: string | number): void {
  emit('update:form', { ...props.form, [field]: String(value) })
}
</script>

<template>
  <section class="payment-composition" aria-label="回款构成（选填）">
    <div class="payment-composition__header">
      <h3 class="payment-composition__title">回款构成（选填）</h3>
      <p class="payment-composition__hint">续购与增购金额之和须等于本次回款金额</p>
    </div>

    <div class="payment-composition__grid">
      <InputField
        :id="fieldId('renewal-headcount')"
        :model-value="form.renewalHeadcount"
        label="续购人数"
        suffix="人"
        name="renewal_headcount"
        type="number"
        inputmode="numeric"
        min="0"
        step="1"
        placeholder="0"
        :disabled="props.disabled"
        @update:model-value="updateField('renewalHeadcount', $event)"
      />
      <InputField
        :id="fieldId('renewal-amount')"
        :model-value="form.renewalAmount"
        label="续购金额"
        suffix="元"
        name="renewal_amount"
        type="number"
        inputmode="decimal"
        min="0"
        step="0.01"
        placeholder="0.00"
        :disabled="props.disabled"
        @update:model-value="updateField('renewalAmount', $event)"
      />
      <InputField
        :id="fieldId('expansion-headcount')"
        :model-value="form.expansionHeadcount"
        label="增购人数"
        suffix="人"
        name="expansion_headcount"
        type="number"
        inputmode="numeric"
        min="0"
        step="1"
        placeholder="0"
        :disabled="props.disabled"
        @update:model-value="updateField('expansionHeadcount', $event)"
      />
      <InputField
        :id="fieldId('expansion-amount')"
        :model-value="form.expansionAmount"
        label="增购金额"
        suffix="元"
        name="expansion_amount"
        type="number"
        inputmode="decimal"
        min="0"
        step="0.01"
        placeholder="0.00"
        :disabled="props.disabled"
        @update:model-value="updateField('expansionAmount', $event)"
      />
    </div>

    <p
      v-if="showStatus"
      :id="fieldId('composition-status')"
      class="payment-composition__status"
      :class="check.valid ? 'payment-composition__status--valid' : 'payment-composition__status--error'"
      :role="check.valid ? 'status' : 'alert'"
    >
      <CircleCheck v-if="check.valid" class="size-3.5 shrink-0" aria-hidden="true" />
      <AlertCircle v-else class="size-3.5 shrink-0" aria-hidden="true" />
      <span>{{ check.message }}</span>
    </p>
  </section>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.payment-composition {
  display: flex;
  flex-direction: column;
  gap: $space-3;
  padding: $space-4;
  border-radius: var(--radius-md);
  background: hsl(var(--muted) / 0.55);
}

.payment-composition__header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: $space-3;
}

.payment-composition__title {
  margin: 0;
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  font-weight: 600;
  line-height: 20px;
}

.payment-composition__hint {
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: 20px;
}

.payment-composition__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: $space-3;
}

.payment-composition__status {
  display: flex;
  align-items: flex-start;
  gap: $space-1;
  margin: 0;
  font-size: var(--font-size-caption);
  font-weight: 500;
  line-height: 20px;
}

.payment-composition__status svg {
  margin-top: 3px;
}

.payment-composition__status--valid {
  color: color-mix(in srgb, hsl(var(--status-success)) var(--status-fg-mix), hsl(var(--foreground)));
}

.payment-composition__status--error {
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
}

@media (max-width: $bp-sm - 1) {
  .payment-composition__header {
    flex-direction: column;
    gap: $space-1;
  }

  .payment-composition__grid {
    grid-template-columns: 1fr;
  }
}
</style>
