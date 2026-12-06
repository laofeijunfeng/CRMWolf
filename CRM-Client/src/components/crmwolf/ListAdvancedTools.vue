<script setup lang="ts">
import { computed } from 'vue'
import ListSortPopover from './ListSortPopover.vue'
import ColumnConfigPopover from './ColumnConfigPopover.vue'
import DataTableExportDialog, { type DataTableExportDialogField } from './DataTableExportDialog.vue'
import type { ViewPreferenceScope } from '@/api/viewPreference'
import type { ColumnConfigOption } from './columnConfigTypes'
import type { ListSortCondition, ListSortField } from './listSortTypes'
import type { ListFieldGroupMeta } from './listFieldCatalog'

const props = withDefaults(defineProps<{
  sorts: ListSortCondition[]
  sortFields: ListSortField[]
  columns: ColumnConfigOption[]
  fieldGroups?: readonly ListFieldGroupMeta[] | undefined
  columnConfigEnabled: boolean
  columnConfigActive: boolean
  columnConfigActiveCount: number
  columnConfigScope: ViewPreferenceScope
  columnPreferenceMode: 'default' | 'custom'
  columnConfigLoading: boolean
  columnConfigSaving: boolean
  viewConfigTriggerLabel?: string
  viewConfigPanelTitle?: string
  exportFields?: DataTableExportDialogField[]
  exportEnabled?: boolean
  exportTitle?: string
  exportTotal?: number
  // exactOptionalPropertyTypes rejects an undefined default for a function prop.
  // eslint-disable-next-line vue/require-default-prop
  exportHandler?: ((fieldKeys: string[]) => Promise<void>) | undefined
}>(), {
  fieldGroups: undefined,
  viewConfigTriggerLabel: '字段配置',
  viewConfigPanelTitle: '字段配置',
  exportFields: () => [],
  exportEnabled: false,
  exportTitle: '列表',
  exportTotal: 0,
})

const emit = defineEmits<{
  'update:sorts': [value: ListSortCondition[]]
  'sort-apply': [value: ListSortCondition[]]
  'sort-reset': []
  'column-config-change': [value: ColumnConfigOption[]]
  'column-config-save': [value: ViewPreferenceScope]
  'column-config-reset': []
}>()

const normalizedViewConfigTriggerLabel = computed(() => props.viewConfigTriggerLabel ?? '字段配置')
const normalizedViewConfigPanelTitle = computed(() => props.viewConfigPanelTitle ?? '字段配置')
</script>

<template>
  <ListSortPopover
    v-if="sortFields.length > 0"
    :model-value="sorts"
    :fields="sortFields"
    :field-groups="fieldGroups"
    @update:model-value="emit('update:sorts', $event)"
    @apply="emit('sort-apply', $event)"
    @reset="emit('sort-reset')"
  />
  <ColumnConfigPopover
    v-if="columnConfigEnabled"
    :columns="columns"
    :field-groups="fieldGroups"
    :active="columnConfigActive"
    :active-count="columnConfigActiveCount"
    :scope="columnConfigScope"
    :scope-editable="columnPreferenceMode === 'default'"
    :loading="columnConfigLoading"
    :saving="columnConfigSaving"
    :view-config-trigger-label="normalizedViewConfigTriggerLabel"
    :view-config-panel-title="normalizedViewConfigPanelTitle"
    @change="emit('column-config-change', $event)"
    @save="emit('column-config-save', $event)"
    @reset="emit('column-config-reset')"
  />

  <DataTableExportDialog
    v-if="exportEnabled && exportFields !== undefined && exportTotal !== undefined && exportTitle !== undefined && exportHandler !== undefined"
    :fields="exportFields"
    :total="exportTotal"
    :title="exportTitle"
    :export-handler="exportHandler"
  />
</template>
