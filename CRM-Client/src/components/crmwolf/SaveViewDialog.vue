<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Lock, Users } from 'lucide-vue-next'
import type { ViewPreferenceScope } from '@/api/viewPreference'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import {
  cancelSaveViewDialog,
  confirmSaveViewDialog,
  useSaveViewDialogState,
} from '@/utils/saveViewDialog'

const state = useSaveViewDialogState()
const draftName = ref('')
const draftScope = ref<ViewPreferenceScope>('personal')
const nameTouched = ref(false)
/** `Input` is a component; its single root is the native field. */
const inputRef = ref<{ $el?: unknown } | null>(null)

const normalizedName = computed(() => draftName.value.trim())

const validationError = computed(() => {
  if (!state.value.visible) return ''
  if (normalizedName.value.length > state.value.options.maxLength) {
    return `视图名称不能超过 ${state.value.options.maxLength} 个字符`
  }
  if (normalizedName.value.length === 0) {
    return '视图名称不能为空'
  }
  return ''
})

const visibleError = computed(() => {
  if (validationError.value === '') return ''
  if (normalizedName.value.length > state.value.options.maxLength) {
    return validationError.value
  }
  return nameTouched.value ? validationError.value : ''
})

const canSubmit = computed(() => validationError.value === '')

const effectiveScope = computed<ViewPreferenceScope>(() =>
  state.value.options.canShareToTeam ? draftScope.value : 'personal',
)

const submitLabel = computed(() =>
  effectiveScope.value === 'team' ? '保存为团队共享视图' : '保存为我的视图',
)

const previewText = computed(() => {
  const { filterCount, filterPreview, sortCount, sortPreview, hasSummaries } = state.value.options
  const filterSegment = filterPreview !== ''
    ? `${filterCount} 条筛选（${filterPreview}）`
    : `${filterCount} 条筛选`
  const sortSegment = sortPreview !== ''
    ? `${sortCount} 条排序（${sortPreview}）`
    : `${sortCount} 条排序`
  const columnSegment = hasSummaries ? '列显隐与列底汇总方式' : '列显隐'
  return `将保存：${filterSegment} · ${sortSegment} · ${columnSegment} · 临时搜索词不保存`
})

function selectScope(scope: ViewPreferenceScope): void {
  if (!state.value.options.canShareToTeam && scope === 'team') return
  draftScope.value = scope
}

function handleScopeKeydown(event: KeyboardEvent): void {
  if (!state.value.options.canShareToTeam) return
  if (
    event.key === 'ArrowLeft'
    || event.key === 'ArrowRight'
    || event.key === 'ArrowUp'
    || event.key === 'ArrowDown'
  ) {
    event.preventDefault()
    draftScope.value = draftScope.value === 'personal' ? 'team' : 'personal'
  }
}

function handleOpenChange(open: boolean): void {
  if (!open) {
    cancelSaveViewDialog()
  }
}

function handleSubmit(): void {
  nameTouched.value = true
  if (!canSubmit.value) return
  confirmSaveViewDialog({
    name: normalizedName.value,
    scope: effectiveScope.value,
  })
}

watch(
  () => state.value.visible,
  async (visible) => {
    if (!visible) return
    draftName.value = state.value.options.initialName
    draftScope.value = state.value.options.canShareToTeam
      ? state.value.options.initialScope
      : 'personal'
    nameTouched.value = false
    await nextTick()
    const field = inputRef.value?.$el
    if (field instanceof HTMLInputElement) {
      field.focus()
      if (draftName.value !== '') {
        field.select()
      }
    }
  },
)
</script>

<template>
  <Dialog :open="state.visible" @update:open="handleOpenChange">
    <DialogContent size="md" class="save-view-dialog">
      <DialogHeader>
        <DialogTitle>{{ state.options.title }}</DialogTitle>
      </DialogHeader>

      <form class="save-view-dialog__form" @submit.prevent="handleSubmit">
        <div class="save-view-dialog__field">
          <label for="save-view-dialog-name" class="save-view-dialog__label">
            视图名称
          </label>
          <Input
            id="save-view-dialog-name"
            ref="inputRef"
            v-model="draftName"
            :maxlength="state.options.maxLength"
            :aria-invalid="visibleError.length > 0"
            placeholder="请输入视图名称"
            @input="nameTouched = true"
            @blur="nameTouched = true"
          />
          <p v-if="visibleError !== ''" class="save-view-dialog__error">
            {{ visibleError }}
          </p>
        </div>

        <div v-if="state.options.canShareToTeam" class="save-view-dialog__field">
          <span id="save-view-dialog-scope-label" class="save-view-dialog__label">
            可见范围
          </span>
          <div
            class="save-view-dialog__scope-grid"
            role="radiogroup"
            aria-labelledby="save-view-dialog-scope-label"
            @keydown="handleScopeKeydown"
          >
            <button
              type="button"
              role="radio"
              class="save-view-dialog__scope-card"
              :class="{ 'is-selected': effectiveScope === 'personal' }"
              :aria-checked="effectiveScope === 'personal'"
              @click="selectScope('personal')"
            >
              <div class="save-view-dialog__scope-header">
                <span class="save-view-dialog__scope-title-wrap">
                  <Lock class="save-view-dialog__scope-icon" aria-hidden="true" />
                  <span class="save-view-dialog__scope-title">仅自己可见</span>
                </span>
                <span class="save-view-dialog__scope-radio" aria-hidden="true">
                  <span class="save-view-dialog__scope-radio-dot" />
                </span>
              </div>
              <p class="save-view-dialog__scope-desc">
                保存在我的视图区，随时修改、重命名或删除
              </p>
            </button>

            <button
              type="button"
              role="radio"
              class="save-view-dialog__scope-card"
              :class="{ 'is-selected': effectiveScope === 'team' }"
              :aria-checked="effectiveScope === 'team'"
              @click="selectScope('team')"
            >
              <div class="save-view-dialog__scope-header">
                <span class="save-view-dialog__scope-title-wrap">
                  <Users class="save-view-dialog__scope-icon" aria-hidden="true" />
                  <span class="save-view-dialog__scope-title">共享给当前团队</span>
                </span>
                <span class="save-view-dialog__scope-radio" aria-hidden="true">
                  <span class="save-view-dialog__scope-radio-dot" />
                </span>
              </div>
              <p class="save-view-dialog__scope-desc">
                显示在全队成员顶部页签，带团队标识；成员仍只看各自权限内数据
              </p>
            </button>
          </div>
        </div>

        <div class="save-view-dialog__preview">
          {{ previewText }}
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" @click="cancelSaveViewDialog">
            取消
          </Button>
          <Button type="submit" :disabled="!canSubmit">
            {{ submitLabel }}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  </Dialog>
</template>

<style scoped lang="scss">
.save-view-dialog__form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.save-view-dialog__field {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.save-view-dialog__label {
  font-size: var(--font-size-control-sm);
  font-weight: 500;
  line-height: var(--line-height-body);
  color: hsl(var(--foreground));
}

.save-view-dialog__error {
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
}

.save-view-dialog__scope-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

@media (max-width: 639px) {
  .save-view-dialog__scope-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.save-view-dialog__scope-card {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 6px;
  padding: 12px;
  text-align: left;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-md);
  background: hsl(var(--card));
  color: hsl(var(--foreground));
  transition:
    border-color var(--duration-base) var(--ease-standard),
    background-color var(--duration-base) var(--ease-standard),
    box-shadow var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
    border-color: color-mix(in srgb, hsl(var(--foreground)) 20%, hsl(var(--border)));
  }

  &.is-selected {
    border-color: hsl(var(--brand));
    background: color-mix(in srgb, hsl(var(--brand)) 8%, hsl(var(--card)));
    box-shadow: inset 0 0 0 1px color-mix(in srgb, hsl(var(--brand)) 20%, transparent);
  }
}

.save-view-dialog__scope-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.save-view-dialog__scope-title-wrap {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.save-view-dialog__scope-icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
  flex-shrink: 0;
  color: hsl(var(--muted-foreground));

  .is-selected & {
    color: hsl(var(--brand));
  }
}

.save-view-dialog__scope-title {
  font-size: var(--font-size-body);
  font-weight: 600;
  line-height: var(--line-height-body);
  color: hsl(var(--foreground));
}

.save-view-dialog__scope-radio {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--icon-sm);
  height: var(--icon-sm);
  flex-shrink: 0;
  border-radius: var(--radius-pill);
  border: 1.5px solid hsl(var(--border));
  background: hsl(var(--card));
  transition: border-color var(--duration-base) var(--ease-standard);

  .is-selected & {
    border-color: hsl(var(--brand));
  }
}

.save-view-dialog__scope-radio-dot {
  width: 8px;
  height: 8px;
  border-radius: var(--radius-pill);
  background: transparent;
  transition: background-color var(--duration-base) var(--ease-standard);

  .is-selected & {
    background: hsl(var(--brand));
  }
}

.save-view-dialog__scope-desc {
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
}

.save-view-dialog__preview {
  padding: 10px 12px;
  border-radius: var(--radius-md);
  border: 1px solid hsl(var(--border));
  background: var(--surface-inset);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
}
</style>
