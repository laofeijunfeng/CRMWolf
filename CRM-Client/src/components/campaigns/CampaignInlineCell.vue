<script setup lang="ts">
/**
 * CampaignInlineCell - 专题清单专属列行内即改单元格
 * 复用全站 InlineEditCell 交互与视觉契约，支持单选选项、短文本与团队成员三类专属列。
 */
import { computed } from 'vue'
import { InlineEditCell, PersonAvatar, type InlineEditOption } from '@/components/crmwolf'
import { extractInlineEditErrorMessage } from '@/composables/useInlineEdit'
import type {
  CampaignColumn,
  CampaignColumnValueDisplay,
  CampaignMemberBrief,
} from '@/schemas/campaignList'
import { campaignIndicatorBgClass, normalizeCampaignTone } from './campaignUtils'

interface Props {
  column: CampaignColumn
  value: string | null | undefined
  display?: CampaignColumnValueDisplay | null | undefined
  editable: boolean
  disabledReason?: string | undefined
  teamMembers?: readonly CampaignMemberBrief[] | undefined
  onSave: (nextValue: string | null) => Promise<void>
  testId?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  display: null,
  disabledReason: '已归档清单为只读状态',
  teamMembers: () => [],
  testId: undefined,
})

const currentLabel = computed(() => props.display?.label ?? props.value ?? '')
const currentTone = computed(() => normalizeCampaignTone(props.display?.tone))
const hasValue = computed(() => currentLabel.value.trim().length > 0)

const matchedMember = computed<CampaignMemberBrief | null>(() => {
  if (props.column.field_type !== 'TEAM_MEMBER') return null
  if (props.display?.member) return props.display.member
  const raw = (props.value ?? '').trim()
  if (raw === '') return null
  return props.teamMembers.find((member) => member.id === raw) ?? null
})

const currentMemberName = computed(() => matchedMember.value?.name ?? currentLabel.value)
const currentMemberAvatarUrl = computed(() => matchedMember.value?.avatar_url ?? null)
const currentMemberSeed = computed(() => matchedMember.value?.id ?? props.value ?? currentMemberName.value)

const selectOptions = computed<InlineEditOption[]>(() =>
  props.column.options.map((opt) => ({
    value: opt.value,
    label: opt.label,
    indicatorClass: campaignIndicatorBgClass(opt.tone),
  })),
)

const memberOptions = computed<InlineEditOption[]>(() =>
  props.teamMembers.map((member) => ({
    value: member.id,
    label: member.name,
    avatarUrl: member.avatar_url ?? null,
    avatarSeed: member.id,
  })),
)

function resolveCellSaveErrorMessage(error: unknown): string {
  if (error !== null && typeof error === 'object') {
    const response = (error as { response?: { data?: { detail?: unknown } } }).response
    const detail = response?.data?.detail
    if (typeof detail === 'string' && detail.trim().length > 0) {
      return detail.trim()
    }
  }
  return extractInlineEditErrorMessage(error, `保存「${props.column.name}」失败，已回滚`)
}

async function handleSave(nextValue: string | number): Promise<void> {
  const normalized = String(nextValue).trim()
  await props.onSave(normalized === '' ? null : normalized)
}
</script>

<template>
  <!-- 1. 单选选项列 -->
  <InlineEditCell
    v-if="column.field_type === 'SINGLE_SELECT'"
    type="select"
    :model-value="value ?? ''"
    :options="selectOptions"
    :editable="editable"
    :disabled-reason="disabledReason"
    :field-label="column.name"
    :clearable="true"
    clear-label="清空选项"
    option-test-id-prefix="opt"
    :test-id="testId"
    :resolve-error-message="resolveCellSaveErrorMessage"
    :on-save="handleSave"
  >
    <span
      v-if="hasValue"
      class="tone-surface inline-flex min-w-0 max-w-full items-center gap-space-1 rounded-pill px-space-2 py-0.5 text-caption font-medium"
      :data-tone="currentTone"
    >
      <span
        v-if="currentTone !== 'neutral'"
        class="size-1.5 shrink-0 rounded-full"
        :class="campaignIndicatorBgClass(currentTone)"
        aria-hidden="true"
      />
      <span class="min-w-0 truncate">{{ currentLabel }}</span>
    </span>
    <span v-else class="text-caption text-muted-foreground">—</span>
  </InlineEditCell>

  <!-- 2. 短文本列 -->
  <InlineEditCell
    v-else-if="column.field_type === 'SHORT_TEXT'"
    type="text"
    :model-value="value ?? ''"
    :editable="editable"
    :disabled-reason="disabledReason"
    :field-label="column.name"
    :required="false"
    :maxlength="200"
    :placeholder="`填写${column.name}…`"
    :test-id="testId"
    :resolve-error-message="resolveCellSaveErrorMessage"
    :on-save="handleSave"
  >
    <span
      class="truncate text-caption"
      :class="hasValue ? 'text-foreground' : 'text-muted-foreground'"
    >
      {{ hasValue ? currentLabel : editable ? `填写${column.name}…` : '—' }}
    </span>
  </InlineEditCell>

  <!-- 3. 团队成员列 -->
  <InlineEditCell
    v-else
    type="select"
    :model-value="value ?? ''"
    :options="memberOptions"
    :editable="editable"
    :disabled-reason="disabledReason"
    :field-label="column.name"
    :searchable="true"
    search-placeholder="搜索成员姓名…"
    empty-search-text="无匹配活跃成员"
    :clearable="true"
    clear-label="清空指派"
    option-test-id-prefix="member"
    :test-id="testId"
    :resolve-error-message="resolveCellSaveErrorMessage"
    :on-save="handleSave"
  >
    <PersonAvatar
      v-if="hasValue"
      :name="currentMemberName"
      :avatar-url="currentMemberAvatarUrl"
      :seed="currentMemberSeed"
      size="xs"
      tone="auto"
    />
    <span v-else class="text-caption text-muted-foreground">—</span>
  </InlineEditCell>
</template>
