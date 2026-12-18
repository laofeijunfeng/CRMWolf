<script setup lang="ts">
import { computed } from 'vue'

import DataTable from '@/components/crmwolf/DataTable.vue'
import type { ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import { isAgentEntityOpenable } from '@/components/agent/agentEntityNavigation'
import type { AgentUIBlock, EntityRef } from '@/schemas/agent-contracts'
import type { VerifyRoute } from '@/types/agentUi'

import { formatAgentUIValue } from './agentUIFormatting'
import AgentUIProvenanceBar from './AgentUIProvenanceBar.vue'

type TableBlock = Extract<AgentUIBlock, { type: 'table' }>

type AgentUITableRow = Record<string, string>

const props = defineProps<{
  block: TableBlock
  disabled?: boolean
}>()

const emit = defineEmits<{
  'open-entity': [entityRef: EntityRef]
  'verify-route': [route: VerifyRoute]
}>()

// 只读嵌入：列直接来自表格块。首列是识别列，按列表页的主列样式呈现；其余列不参与筛排与字段配置。
const fields = computed<ListFieldDefinition[]>(() => props.block.columns.map((column, index) => (
  index === 0
    ? {
        key: column.key,
        label: column.label,
        column: { align: column.align },
        filter: false,
        filterDisabledReason: '助手表格只读嵌入，不提供筛选',
        sort: false,
        sortDisabledReason: '助手表格只读嵌入，不提供排序',
      }
    : {
        key: column.key,
        label: column.label,
        role: 'decoration' as const,
        column: { align: column.align },
      }
)))

const rows = computed<AgentUITableRow[]>(() => props.block.rows.map((row) => ({
  __rowId: row.id,
  ...Object.fromEntries(row.cells.map((cell) => [cell.column_key, formatAgentUIValue(cell.value)])),
})))

const entityRefMap = computed(() => {
  const map = new Map<string, Map<string, EntityRef>>()
  for (const row of props.block.rows) {
    let rowMap: Map<string, EntityRef> | undefined
    for (const cell of row.cells) {
      if (cell.entity_ref != null && isAgentEntityOpenable(cell.entity_ref)) {
        if (rowMap === undefined) {
          rowMap = new Map<string, EntityRef>()
          map.set(row.id, rowMap)
        }
        rowMap.set(cell.column_key, cell.entity_ref)
      }
    }
  }
  return map
})

const getOpenableEntityRef = (row: unknown, columnKey: string): EntityRef | null => {
  if (typeof row !== 'object' || row === null) return null
  const rowId = (row as Record<string, unknown>)['__rowId']
  if (typeof rowId !== 'string') return null
  return entityRefMap.value.get(rowId)?.get(columnKey) ?? null
}

const pageSize = computed(() => Math.max(props.block.rows.length, 1))
</script>

<template>
  <div
    class="grid min-w-0"
    :class="block.provenance ? 'overflow-hidden rounded-lg border border-hairline bg-card shadow-1' : 'gap-space-2'"
    data-agent-ui-table
  >
    <p
      v-if="block.caption"
      class="m-0 text-body font-medium text-foreground"
      :class="block.provenance ? 'border-b border-hairline px-space-4 py-space-2.5' : ''"
    >
      {{ block.caption }}
    </p>
    <div v-if="rows.length > 0" class="w-full max-w-full overflow-x-auto max-[767px]:hidden">
      <DataTable
        embedded
        :fields="fields"
        :data="rows"
        :total="rows.length"
        :page="1"
        :page-size="pageSize"
        height-strategy="auto"
      >
        <template
          v-for="column in block.columns"
          :key="column.key"
          #[`cell-${column.key}`]="{ row, value }"
        >
          <button
            v-if="getOpenableEntityRef(row, column.key)"
            type="button"
            class="inline-flex items-center whitespace-nowrap text-left font-medium text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 disabled:pointer-events-none disabled:opacity-50"
            :disabled="disabled === true"
            data-table-entity-link
            @click="emit('open-entity', getOpenableEntityRef(row, column.key)!)"
          >
            {{ value ?? '-' }}
          </button>
          <span v-else class="whitespace-nowrap">{{ value ?? '-' }}</span>
        </template>
      </DataTable>
    </div>
    <!-- 窄视口改卡片（画面 26）：首列作标题，其余列成对排列；可打开的记录仍是链接。 -->
    <ul
      v-if="rows.length > 0"
      class="m-0 hidden list-none gap-space-2 p-0 max-[767px]:grid"
      data-agent-ui-table-cards
    >
      <li
        v-for="row in block.rows"
        :key="row.id"
        class="rounded-lg border border-hairline bg-card p-space-3"
        :class="block.provenance ? 'shadow-1' : ''"
      >
        <div
          v-for="(cell, cellIndex) in row.cells"
          :key="cell.column_key"
          class="flex min-w-0 items-start justify-between gap-space-3"
          :class="cellIndex === 0 ? 'mb-space-1' : 'py-space-1'"
        >
          <span v-if="cellIndex > 0" class="shrink-0 text-caption text-muted-foreground">{{ block.columns[cellIndex]?.label }}</span>
          <button
            v-if="getOpenableEntityRef({ __rowId: row.id }, cell.column_key)"
            type="button"
            class="min-w-0 truncate text-right font-medium text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 disabled:pointer-events-none disabled:opacity-50 max-[767px]:min-h-touch-target"
            :disabled="disabled === true"
            data-agent-ui-table-card-link
            @click="emit('open-entity', getOpenableEntityRef({ __rowId: row.id }, cell.column_key)!)"
          >
            {{ formatAgentUIValue(cell.value) ?? '-' }}
          </button>
          <span
            v-else
            class="min-w-0 text-right [overflow-wrap:anywhere]"
            :class="cellIndex === 0 ? 'font-medium text-foreground' : 'text-foreground'"
          >{{ formatAgentUIValue(cell.value) ?? '-' }}</span>
        </div>
      </li>
    </ul>
    <p
      v-else
      class="m-0 text-caption text-muted-foreground"
      :class="block.provenance ? 'px-space-4 py-space-3' : ''"
    >
      没有可展示的数据。
    </p>
    <AgentUIProvenanceBar
      v-if="block.provenance"
      :provenance="block.provenance"
      :disabled="disabled"
      @verify-route="emit('verify-route', $event)"
    />
  </div>
</template>
