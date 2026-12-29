import assert from 'node:assert/strict'
import test from 'node:test'
import {
  checkStyleRatchet,
  findButtonIconMargins,
  findIconOnlyButtons,
  findOrphanComponents,
  inspectContent,
  measureComponentStyles,
  measureViewStyles,
} from '../check-design-system-governance.mjs'
test('rejects newly added UI raw colors', () => {
  const violations = inspectContent('CRM-Client/src/components/Example.vue', [
    '.example {',
    '  color: #2563eb;',
    '}',
  ], [])

  assert.equal(violations.length, 1)
  assert.deepEqual(violations[0], {
    category: 'raw-color',
    file: 'CRM-Client/src/components/Example.vue',
    line: 2,
    message: 'UI 颜色必须使用 base.css 语义 Token。',
    text: 'color: #2563eb;',
  })
})

test('allows a documented visualization exception only for matching files', () => {
  const exception = {
    id: 'DS-EX-TEST',
    category: 'raw-color',
    files: ['CRM-Client/src/views/SalesDashboard.vue'],
    match: 'background:#2563eb',
    reason: '图表序列色',
    owner: 'frontend',
    reviewDate: '2026-12-04',
    status: 'active',
  }

  assert.equal(inspectContent(
    'CRM-Client/src/views/SalesDashboard.vue',
    ['<i style="background:#2563eb"></i>'],
    [exception],
  ).length, 0)

  assert.equal(inspectContent(
    'CRM-Client/src/components/Example.vue',
    ['<i style="background:#2563eb"></i>'],
    [exception],
  ).length, 1)
})


test('rejects nested raw colors in shadows and gradients', () => {
  const violations = inspectContent('CRM-Client/src/components/Example.vue', [
    '  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);',
    '  background: linear-gradient(90deg, #2563eb, rgba(96, 165, 250, 0.16));',
  ], [])

  assert.equal(violations.filter((violation) => violation.category === 'raw-color').length, 2)
})

test('ignores colors that only appear in source comments', () => {
  const violations = inspectContent('CRM-Client/src/components/Example.vue', [
    '  color: hsl(var(--foreground)); // #020817',
  ], [])

  assert.equal(violations.length, 0)
})


test('rejects Tailwind palette classes including ring and zinc', () => {
  const violations = inspectContent('CRM-Client/src/components/Example.vue', [
    '  <span class="text-red-600 bg-red-50">已驳回</span>',
    '  <div class="ring-blue-500"></div>',
    '  <div class="border-zinc-200"></div>',
  ], [])

  assert.deepEqual(violations.map((violation) => [violation.category, violation.line]), [
    ['palette-color', 1],
    ['palette-color', 2],
    ['palette-color', 3],
  ])
})

test('allows semantic token classes and data-tone status badges', () => {
  assert.deepEqual(inspectContent('CRM-Client/src/components/Example.vue', [
    '  <Badge variant="status" :data-tone="tone" class="text-muted-foreground bg-brand/10 ring-ring" />',
    '  color: hsl(var(--status-danger) / 0.3);',
  ], []), [])
})

test('rejects dark-mode variants', () => {
  const violations = inspectContent('CRM-Client/src/components/Example.vue', [
    '  <div class="bg-card dark:bg-background"></div>',
    '.dark .card { color: inherit; }',
    '  color: var(--wolf-text-dark-v2);',
    '@media (prefers-color-scheme: dark) {',
  ], [])

  assert.deepEqual(violations.filter((violation) => violation.category === 'dark-mode').map((violation) => violation.line), [1, 2, 3, 4])
})

test('exempts only base.css from raw colors as the single value source', () => {
  const shadow = ['  --shadow-1: 0 1px 2px rgb(0 0 0 / 0.05);']
  assert.deepEqual(inspectContent('CRM-Client/src/styles/base.css', shadow, []), [])
  assert.deepEqual(inspectContent('CRM-Client/src/styles/touch-safety.css', shadow, []).map((violation) => violation.category), ['raw-color'])
})

test('registered exceptions no longer allow palette or raw colors anywhere', () => {
  assert.deepEqual(inspectContent('CRM-Client/src/components/business-journey/BusinessJourneyBoardView.vue', [
    "countBadge: 'bg-blue-50 text-blue-700 border-blue-100'",
    '  background: rgb(240 249 255);',
  ]).map((violation) => violation.category), ['palette-color', 'raw-color'])
})

const categories = (filePath, lines) => inspectContent(filePath, lines, []).map((violation) => violation.category)

test('GATE-01 rejects upward imports by alias, relative path and dynamic import', () => {
  assert.deepEqual(categories('CRM-Client/src/components/agent/Chat.vue', [
    "import CustomerDetailSheet from '@/views/CustomerDetailSheet.vue'",
    "const Sheet = defineAsyncComponent(() => import('../../views/ContractDetailSheet.vue'))",
  ]), ['layer-direction', 'layer-direction'])
  assert.deepEqual(categories('CRM-Client/src/components/crmwolf/index.ts', [
    "export { default as StatusBadge } from '../StatusBadge.vue'",
  ]), ['layer-direction'])
  assert.deepEqual(categories('CRM-Client/src/components/ui/button/Button.vue', [
    "import { DataTable } from '@/components/crmwolf'",
  ]), ['layer-direction'])
})

test('GATE-01 allows downward imports', () => {
  assert.deepEqual(categories('CRM-Client/src/views/Customers.vue', [
    "import CustomerList from '@/components/customer/CustomerList.vue'",
    "import { DataTable } from '@/components/crmwolf'",
  ]), [])
  assert.deepEqual(categories('CRM-Client/src/components/crmwolf/DataTable.vue', [
    "import { Button } from '@/components/ui/button'",
    "import Empty from './EmptyHint.vue'",
  ]), [])
})

test('GATE-02 rejects ui re-exports only in the crmwolf barrel', () => {
  const line = ["export { Button } from '@/components/ui/button'"]
  assert.deepEqual(categories('CRM-Client/src/components/crmwolf/index.ts', line), ['barrel-reexport'])
  assert.deepEqual(categories('CRM-Client/src/components/crmwolf/ConfirmDialog.vue', line), [])
})

test('GATE-03 restricts alert-dialog and form to ui and crmwolf', () => {
  assert.deepEqual(categories('CRM-Client/src/views/Customers.vue', [
    "import { AlertDialog } from '@/components/ui/alert-dialog'",
    "import { FormField } from '@/components/ui/form'",
  ]), ['restricted-primitive', 'restricted-primitive'])
  assert.deepEqual(categories('CRM-Client/src/views/Customers.vue', [
    "import { DetailSheetContent } from '@/components/ui/detail-sheet'",
  ]), [])
  assert.deepEqual(categories('CRM-Client/src/components/crmwolf/ConfirmDialog.vue', [
    "import { AlertDialog } from '@/components/ui/alert-dialog'",
  ]), [])
})

test('GATE-04 rejects native dialogs outside test files', () => {
  assert.deepEqual(categories('CRM-Client/src/views/settings/Roles.vue', [
    "if (!confirm('确定删除？')) return",
    "window.alert('done')",
    "if (confirm ('继续？')) save()",
  ]), ['native-dialog', 'native-dialog', 'native-dialog'])
  assert.deepEqual(categories('CRM-Client/src/views/settings/Roles.vue', [
    "await useConfirm().confirm({ title: '删除' })",
    'function confirm(): void {}',
  ]), [])
  assert.deepEqual(categories('CRM-Client/src/schemas/__tests__/agent-ui.test.ts', [
    "const payload = '<img onerror=alert(1)>'",
  ]), [])
})

test('GATE-05 rejects page status palettes and status mapping functions', () => {
  assert.deepEqual(categories('CRM-Client/src/views/LeadDetailSheet.vue', [
    '.status-success {',
    'const getStatusClass = (status: number): string => {',
    'function getInvoiceStatusTone(status: string) {',
    'function getStatusToneClass(status: string): string {',
  ]), ['page-status-style', 'page-status-style', 'page-status-style', 'page-status-style'])
  assert.deepEqual(categories('CRM-Client/src/views/LeadDetailSheet.vue', [
    '.status-success-banner {',
  ]), [])
})

test('GATE-05 allows the single status source', () => {
  assert.deepEqual(categories('CRM-Client/src/utils/statusPresentation.ts', [
    'export function getContractStatusTone(status: number) {',
  ]), [])
  assert.deepEqual(categories('CRM-Client/src/components/crmwolf/StatusBadge.vue', [
    '.status-success {',
  ]), [])
})

test('GATE-06 rejects new geometry literals outside ui and styles', () => {
  assert.deepEqual(categories('CRM-Client/src/views/Customers.vue', [
    '<span class="text-[13px]">',
    '<div class="h-[38px]">',
    '<div class="rounded-[10px]">',
    '<div class="px-[12px]">',
    '  font-size: 14px;',
    '<DialogContent class="max-w-[600px]">',
  ]), Array(6).fill('geometry-token'))
  assert.deepEqual(categories('CRM-Client/src/views/Customers.vue', [
    '<div class="h-[var(--control-h-md)] max-w-[600px]">',
  ]), [])
  assert.deepEqual(categories('CRM-Client/src/components/ui/button/Button.vue', ['<span class="text-[13px]">']), [])
})

test('GATE-06 rejects pixel max-w inside a multi-line *Content opening tag only', () => {
  assert.deepEqual(categories('CRM-Client/src/components/dialogs/A.vue', [
    '<DialogContent',
    '  size="sm"',
    '  @interact-outside="(event) => event.preventDefault()"',
    '  class="max-w-[600px]"',
    '>',
  ]), ['geometry-token'])
  assert.deepEqual(categories('CRM-Client/src/components/dialogs/A.vue', [
    '<DialogContent size="sm">',
    '  <div class="max-w-[600px]">',
  ]), [])
})

test('GATE-10 rejects form primitives imported by views only', () => {
  assert.deepEqual(categories('CRM-Client/src/views/Leads.vue', ["import { Input } from '@/components/ui/input'"]), ['page-form-primitive'])
  assert.deepEqual(categories('CRM-Client/src/components/crmwolf/InputField.vue', ["import { Input } from '@/components/ui/input'"]), [])
})

test('GATE-11 rejects float-layer primitives outside the allowlist in every layer', () => {
  const imports = ["import { Sheet } from '@/components/ui/sheet'", "const Drawer = () => import('../ui/drawer/Drawer.vue')"]
  assert.deepEqual(categories('CRM-Client/src/views/Customers.vue', imports.slice(0, 1)), ['float-layer-drift'])
  assert.deepEqual(categories('CRM-Client/src/components/crmwolf/Panel.vue', imports.slice(1)), ['float-layer-drift'])
  assert.deepEqual(categories('CRM-Client/src/components/ui/dialog/Dialog.vue', imports.slice(0, 1)), ['float-layer-drift'])
  assert.deepEqual(categories('CRM-Client/src/components/ui/sheet/index.ts', ["export { default as Sheet } from './Sheet.vue'"]), [])
})

test('GATE-11 allows allowlisted wrappers only for the matching import', () => {
  const allowlist = [{
    id: 'FLT-TEST',
    category: 'float-layer-drift',
    files: ['CRM-Client/src/components/ui/detail-sheet/*'],
    match: "components/ui/sheet['\"]",
    reason: 'test',
    owner: 'frontend-platform',
    reviewDate: '2099-01-01',
    status: 'active',
  }]
  const line = ["import { SheetContent } from '@/components/ui/sheet'"]
  const found = (filePath, lines) => inspectContent(filePath, lines, allowlist).map((violation) => violation.category)
  assert.deepEqual(found('CRM-Client/src/components/ui/detail-sheet/DetailSheetContent.vue', line), [])
  assert.deepEqual(found('CRM-Client/src/components/ui/detail-sheet/DetailSheetContent.vue', ["import { Drawer } from '@/components/ui/drawer'"]), ['float-layer-drift'])
  assert.deepEqual(found('CRM-Client/src/components/panels/LeadDetailSheet.vue', line), ['float-layer-drift'])
})

test('GATE-07 reports components without production consumers unless registered', () => {
  const sources = new Map([
    ['CRM-Client/src/components/Used.vue', '<template />'],
    ['CRM-Client/src/components/Orphan.vue', '<template />'],
    ['CRM-Client/src/components/crmwolf/Exported.vue', '<template />'],
    ['CRM-Client/src/components/crmwolf/Unnamed.vue', '<template />'],
    ['CRM-Client/src/components/crmwolf/index.ts', "export { default as Exported } from './Exported.vue'\nexport { default as Unnamed } from './Unnamed.vue'"],
    ['CRM-Client/src/views/Page.vue', "import Used from '@/components/Used.vue'\nimport { Exported } from '@/components/crmwolf'"],
  ])
  const orphans = (exceptions) => findOrphanComponents(sources, exceptions).map((violation) => violation.file)
  assert.deepEqual(orphans([]), ['CRM-Client/src/components/Orphan.vue', 'CRM-Client/src/components/crmwolf/Unnamed.vue'])
  assert.deepEqual(orphans([{
    id: 'EXC-T', category: 'orphan-component', files: ['CRM-Client/src/components/Orphan.vue'], match: '.*',
    reason: 'test', owner: 'frontend-platform', reviewDate: '2999-01-01', status: 'active',
  }]), ['CRM-Client/src/components/crmwolf/Unnamed.vue'])
})

test('GATE-08 blocks view style growth above the ratchet', () => {
  const measured = measureViewStyles(new Map([
    ['CRM-Client/src/views/A.vue', '<template />\n<style scoped>\n.a { color: red; }\n:deep(.b) { margin: 0; }\n</style>'],
    ['CRM-Client/src/components/B.vue', '<style>\n.b {}\n</style>'],
  ]))
  assert.deepEqual(measured, { styleLines: 2, deepSelectors: 1 })
  assert.deepEqual(checkStyleRatchet(measured, { styleLines: 2, deepSelectors: 1 }), [])
  assert.deepEqual(checkStyleRatchet(measured, { styleLines: 1, deepSelectors: 1 }).map((violation) => violation.category), ['style-ratchet'])
})

test('GATE-09 requires accessible names on icon-only buttons', () => {
  const found = (template) => findIconOnlyButtons('CRM-Client/src/views/A.vue', template).length
  assert.equal(found('<Button size="icon" title="删除"><Trash2 /></Button>'), 1)
  assert.equal(found('<Button size="icon" aria-label="删除"><Trash2 /></Button>'), 0)
  assert.equal(found('<Button size="icon" :aria-label="label"><Trash2 /></Button>'), 0)
  assert.equal(found('<Button><Plus /> 新建</Button>'), 0)
})

test('GATE-12 rejects color opacity modifiers outside the opacity scale', () => {
  const violations = inspectContent('CRM-Client/src/components/Example.vue', [
    '<div class="rounded-md border border-danger/30 bg-danger/12" />',
    '<div class="slide-in-from-left-1/2 bg-brand/10 text-brand/95 hover:bg-destructive/13" />',
    '<div class="bg-black/80 border-border/70" />',
  ], [])

  assert.deepEqual(violations.map((violation) => [violation.category, violation.line]), [
    ['off-scale-alpha', 1],
    ['off-scale-alpha', 2],
  ])
  assert.equal(inspectContent('CRM-Client/src/components/__tests__/Example.test.ts', ['bg-danger/12'], []).length, 0)
})

test('assistant surfaces are audited by every component rule', () => {
  const lines = [
    '<div class="bg-danger/12 text-[13px] bg-blue-50" style="color: #2563eb">',
    "import CustomerDetailSheet from '@/views/CustomerDetailSheet.vue'",
  ]
  const expected = categories('CRM-Client/src/components/Example.vue', lines)
  assert.equal(expected.length, 5)
  for (const file of [
    'CRM-Client/src/components/agent-ui/AgentUINoticeBlock.vue',
    'CRM-Client/src/components/sales-assistant/SalesAssistantChat.vue',
  ]) assert.deepEqual(categories(file, lines), expected)
})

test('drawer-legacy-container rejects ListCard, DetailSheetSectionCard and info-card inside drawers', () => {
  const lines = [
    "import ListCard from '@/components/crmwolf/ListCard.vue'",
    "import { DetailSheetSectionCard } from '@/components/ui/detail-sheet'",
    '<div class="info-card">',
    '<div class="info-card__body">',
    "import { ListCard } from '@/components/crmwolf'",
  ]
  const drawer = categories('CRM-Client/src/components/panels/PaymentPlanDetailContent.vue', lines)
  assert.deepEqual(drawer, [
    'drawer-legacy-container',
    'drawer-legacy-container',
    'drawer-legacy-container',
    'drawer-legacy-container',
    'drawer-legacy-container',
  ])
  assert.deepEqual(categories('CRM-Client/src/views/ApprovalCenter.vue', lines), drawer)
  assert.equal(categories('CRM-Client/src/views/Customers.vue', lines).length, 0)
  assert.equal(categories('CRM-Client/src/components/panels/__tests__/Panel.test.ts', lines).length, 0)
  assert.equal(categories('CRM-Client/src/components/panels/ContactsPanel.vue', ['<div class="other-card">']).length, 0)
})

test('drawer-legacy-container catches multi-line barrel imports and non-drawer pages stay untouched', () => {
  const multiLine = [
    'import {',
    '  AmountText,',
    '  ListCard,',
    '  StatusBadge,',
    "} from '@/components/crmwolf'",
  ]
  assert.deepEqual(categories('CRM-Client/src/components/business-journey/DealJourneyDetailHost.vue', multiLine), ['drawer-legacy-container'])
  assert.deepEqual(categories('CRM-Client/src/components/business-journey/DealJourneyDetailHost.vue', ["import ListCard from '@/components/crmwolf/ListCard'"]), ['drawer-legacy-container'])
  // 不带 ListCard 的多行桶导入、以及非抽屉页面，不报
  assert.equal(categories('CRM-Client/src/components/panels/ContactsPanel.vue', multiLine.filter((line) => !line.includes('ListCard'))).length, 0)
  assert.equal(categories('CRM-Client/src/views/PaymentRecords.vue', multiLine).length, 0)
})

test('dead-tailwind-class rejects nonexistent spacing/shadow/radius/control utilities', () => {
  const lines = [
    '<div class="gap-space-1.5 py-space-2.5 shadow-xs rounded-xs" />',
    '<button class="sm:w-control-sm h-control-md min-h-18 min-h-control-sm" />',
    '<div class="gap-space-2 py-space-3 shadow-1 rounded-md h-control size-control-sm" />',
  ]
  assert.deepEqual(categories('CRM-Client/src/components/Example.vue', lines), [
    'dead-tailwind-class',
    'dead-tailwind-class',
  ])
})

test('undefined-css-var rejects variables missing from base.css while allowing local and runtime vars', () => {
  const lines = [
    '.bad { background: var(--surface-subtle); }',
    '.bad2 { background: var(--surface-tint-brand); }',
    '.ok-local { --local-gap: 8px; gap: var(--local-gap); }',
    '.ok-base { color: hsl(var(--foreground)); border-color: var(--hairline); }',
    '.ok-runtime { width: var(--reka-popover-trigger-width); }',
  ]
  assert.deepEqual(categories('CRM-Client/src/components/Example.vue', lines), [
    'undefined-css-var',
    'undefined-css-var',
  ])
})

test('native-date-input rejects single-line and multi-line type="date" inputs', () => {
  assert.deepEqual(categories('CRM-Client/src/components/Example.vue', [
    '<Input type="date" v-model="start" />',
    '<input',
    '  class="h-control"',
    '  type="date"',
    '/>',
    '<DateField v-model="start" />',
  ]), ['native-date-input', 'native-date-input'])
})

test('GATE-09 extended checks lowercase <button> icon-only elements too', () => {
  const found = (template) => findIconOnlyButtons('CRM-Client/src/views/A.vue', template).length
  assert.equal(found('<button type="button"><Trash2 /></button>'), 1)
  assert.equal(found('<button type="button" aria-label="删除"><Trash2 /></button>'), 0)
  assert.equal(found('<button type="button"><Trash2 /><span>删除</span></button>'), 0)
  assert.equal(found('<button type="button"><slot /></button>'), 0)
})

test('touch-target-trap rejects !min-h-0 and interactive rem height traps while allowing Skeleton/svg', () => {
  assert.deepEqual(categories('CRM-Client/src/views/Example.vue', [
    '<Switch class="!min-h-0 !min-w-0" />',
    '<Button size="icon" class="h-7 w-7" aria-label="删除"><Trash2 /></Button>',
    '<button class="h-11 rounded-pill">筛选</button>',
    '<Skeleton class="h-7 w-full" />',
    '<svg class="h-7 w-16" />',
  ]), ['touch-target-trap', 'touch-target-trap', 'touch-target-trap'])
})

test('button-icon-margin rejects mr-*/ml-* on icons inside Button and DropdownMenuItem but allows ml-auto', () => {
  const template = [
    '<Button><Plus class="mr-2 size-4" />新建</Button>',
    '<DropdownMenuItem><Trash2 class="mr-space-2 size-4" />删除</DropdownMenuItem>',
    '<Button>更多<ChevronRight class="ml-auto size-4" /></Button>',
    '<div><Plus class="mr-2 size-4" />普通文本</div>',
  ]
  assert.deepEqual(findButtonIconMargins('CRM-Client/src/views/A.vue', template.join('\n')).map((v) => v.line), [1, 2])
  assert.deepEqual(categories('CRM-Client/src/views/A.vue', template), ['button-icon-margin', 'button-icon-margin'])
})

test('narrow-overlay-width rejects w-40/w-44/w-64 on *Content overlays', () => {
  assert.deepEqual(categories('CRM-Client/src/components/Example.vue', [
    '<DropdownMenuContent align="end" class="w-40">',
    '<PopoverContent',
    '  align="start"',
    '  class="w-64"',
    '>',
    '<DropdownMenuContent class="min-w-menu">',
  ]), ['narrow-overlay-width', 'narrow-overlay-width'])
})

test('settings-table-contract requires :get-row-actions on Settings*Page DataTable', () => {
  assert.deepEqual(categories('CRM-Client/src/views/settings/SettingsDemoPage.vue', [
    '<DataTable :columns="cols" :data="rows" />',
  ]), ['settings-table-contract'])
  assert.deepEqual(categories('CRM-Client/src/views/settings/SettingsDemoPage.vue', [
    '<DataTable :columns="cols" :data="rows" :get-row-actions="getRowActions" />',
  ]), [])
})

test('settings-desktop-h1 rejects <h1> inside views/settings/**', () => {
  assert.deepEqual(categories('CRM-Client/src/views/settings/automation/SettingsAutomationListPage.vue', [
    '<h1 class="text-xl font-semibold">自动化</h1>',
  ]), ['settings-desktop-h1'])
  assert.deepEqual(categories('CRM-Client/src/views/Login.vue', [
    '<h1 class="text-display">登录</h1>',
  ]), [])
})

test('semantic-color-drift rejects bare text-destructive/text-warning, text-primary links, and bg-brand Buttons', () => {
  assert.deepEqual(categories('CRM-Client/src/components/Example.vue', [
    '<p class="text-destructive">错误</p>',
    '<span class="text-warning">提示</span>',
    '<RouterLink to="/a" class="text-primary hover:underline">查看</RouterLink>',
    '<Button class="bg-brand text-brand-foreground">提交</Button>',
    '<p class="text-tone-danger">错误</p>',
    '<RouterLink to="/a" class="text-brand hover:underline">查看</RouterLink>',
    '<Button class="bg-brand/10">浅底</Button>',
  ]), ['semantic-color-drift', 'semantic-color-drift', 'semantic-color-drift', 'semantic-color-drift'])
})

test('transition-all and error-state-retry-prop reject drift patterns', () => {
  assert.deepEqual(categories('CRM-Client/src/views/Example.vue', [
    '<div class="rounded-md transition-all" />',
    '<ErrorState title="失败" @retry="reload" />',
    '<ErrorState',
    '  title="失败"',
    '  @retry="reload"',
    '/>',
    '<div class="rounded-md transition-colors" />',
  ]), ['transition-all', 'error-state-retry-prop', 'error-state-retry-prop'])
})

test('measureComponentStyles tracks non-ui component styles and enforces component ratchet', () => {
  const measured = measureComponentStyles(new Map([
    ['CRM-Client/src/components/Foo.vue', '<template />\n<style scoped>\n.a {}\n:deep(.b) {}\n</style>'],
    ['CRM-Client/src/components/ui/button/Button.vue', '<style>\n.ignored {}\n</style>'],
    ['CRM-Client/src/views/Page.vue', '<style>\n.ignored {}\n</style>'],
  ]))
  assert.deepEqual(measured, { componentStyleLines: 2, componentDeepSelectors: 1 })
  assert.deepEqual(checkStyleRatchet(measured, { componentStyleLines: 2, componentDeepSelectors: 1 }), [])
  assert.deepEqual(checkStyleRatchet(measured, { componentStyleLines: 1, componentDeepSelectors: 1 }).map((v) => v.category), ['style-ratchet'])
})

test('drawer-legacy-container covers discussions, notes, todo, and campaigns directories', () => {
  const legacy = ['<div class="info-card">']
  for (const file of [
    'CRM-Client/src/components/discussions/EntityDiscussionSection.vue',
    'CRM-Client/src/components/notes/CollaborationNoteCard.vue',
    'CRM-Client/src/components/todo/EntityCollaborationTodosGroup.vue',
    'CRM-Client/src/components/campaigns/EntityCampaignBacklinkBar.vue',
  ]) {
    assert.deepEqual(categories(file, legacy), ['drawer-legacy-container'])
  }
})

test('touch-target-trap rejects interactive h-8 while allowing Skeleton and Avatar h-8', () => {
  assert.deepEqual(categories('CRM-Client/src/views/Customers.vue', [
    '<Button size="sm" class="h-8 px-4">新增客户</Button>',
    '<InputGroup class="h-8 rounded-pill" />',
    '<TabsTrigger class="h-8">全部</TabsTrigger>',
    '<Skeleton class="h-8 w-full" />',
    '<Avatar class="h-8 w-8" />',
    '<Button class="h-control px-space-4">新增客户</Button>',
  ]), ['touch-target-trap', 'touch-target-trap', 'touch-target-trap'])
})

test('focus-ring-suppressed catches bare outline-none and allows paired focus rings or wrapped inputs', () => {
  assert.deepEqual(categories('CRM-Client/src/components/notes/Example.vue', [
    '<button class="hover:text-brand focus-visible:outline-none">打开</button>',
    '<button class="focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">确定</button>',
    '<button',
    "  :class=\"['focus-visible:outline-none',",
    "    'focus-visible:ring-2']\"",
    '>切换</button>',
    '<button',
    '  class="focus-visible:outline-none"',
    '  :disabled="count > 0"',
    '  @click="() => submit()"',
    "  :class=\"['focus-visible:ring-2', 'focus-visible:ring-ring']\"",
    '>提交</button>',
    '<input class="focus-visible:outline-none focus-visible:ring-0" />',
  ]), ['focus-ring-suppressed'])
})

test('line-clamp-display-conflict rejects block/flex/grid paired with line-clamp-*', () => {
  assert.deepEqual(categories('CRM-Client/src/views/CustomerTracking.vue', [
    '<span class="block max-w-full line-clamp-2">待办内容</span>',
    '<p class="flex line-clamp-3">多行文本</p>',
    '<p class="line-clamp-2">正常两行截断</p>',
    '<span class="block truncate">单行省略</span>',
  ]), ['line-clamp-display-conflict', 'line-clamp-display-conflict'])
})
