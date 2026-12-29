#!/usr/bin/env node
/**
 * 设计系统治理门禁。
 *
 * 默认检查暂存文件的新增行；--worktree 检查工作区改动；--all 全量审计 CRM-Client/src（CI 阻断）。
 * 三种模式运行同一组规则；确需保留的存量登记在 governance/exceptions.json。
 */
import fs from 'node:fs'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const scriptDir = path.dirname(fileURLToPath(import.meta.url))
const clientRoot = path.resolve(scriptDir, '..')
const repoRoot = path.resolve(clientRoot, '..')
const governanceDir = path.join(repoRoot, 'CRM-Docs/design-system/governance')
const inventoryPath = path.join(governanceDir, 'inventory.json')
const exceptionsPath = path.join(governanceDir, 'exceptions.json')
const ratchetPath = path.join(governanceDir, 'ratchet.json')

const sourceExtensions = new Set(['.vue', '.scss', '.css', '.ts', '.tsx', '.js', '.jsx'])

const SRC = 'CRM-Client/src/'
const UI = `${SRC}components/ui/`
const CRMWOLF = `${SRC}components/crmwolf/`
const COMPONENTS = `${SRC}components/`
const VIEWS = `${SRC}views/`
const IMPORT_SPECIFIER = /(?:\bfrom\s+|\bimport\s*\(\s*|^\s*import\s+)['"]([^'"]+)['"]/g
// ui/sheet 由 float-layer-drift（GATE-11）按白名单拦截。
const RESTRICTED_PRIMITIVE = /^CRM-Client\/src\/components\/ui\/(?:alert-dialog|form)(?:\/|$)/
// ui/form 已由 restricted-primitive 拦截，这里只补 input、label。
const PAGE_FORM_PRIMITIVE = /^CRM-Client\/src\/components\/ui\/(?:input|label)(?:\/|$)/
// GATE-11：浮层原件只经 ui/detail-sheet、ui/sidebar 封装使用，白名单在 exceptions.json。
const FLOAT_LAYER_PRIMITIVE = /^CRM-Client\/src\/components\/ui\/(?:sheet|drawer)(?:\/|$)/
const STYLES = `${SRC}styles/`
// GATE-06：任意值只允许引用令牌（var(...)）；*Content 上的像素宽度另行拦截。
const GEOMETRY_LITERALS = [
  /(?<![\w-])text-\[\d+(?:\.\d+)?px\]/,
  /(?<![\w-])h-\[(?!var\()[^\]]+\]/,
  /(?<![\w-])rounded(?:-[trblse]{1,2})?-\[(?!var\()[^\]]+\]/,
  /(?<![\w-])p[xytrblse]?-\[\d+(?:\.\d+)?px\]/,
  /\bfont-size\s*:\s*\d+(?:\.\d+)?px/,
]
const CONTENT_PX_WIDTH = /(?<![\w-])(?:[a-z]+:)?max-w-\[\d+px\]/
const BASE_CSS_PATH = path.join(repoRoot, 'CRM-Client/src/styles/base.css')
const BASE_CSS_VARS = new Set(
  (fs.existsSync(BASE_CSS_PATH) ? fs.readFileSync(BASE_CSS_PATH, 'utf8') : '')
    .match(/--[a-zA-Z0-9_-]+(?=\s*:)/g) ?? [],
)
const ALLOWED_RUNTIME_CSS_VAR_PREFIXES = [
  '--reka-',
  '--vis-',
  '--color-',
  '--sidebar-',
  '--segmented-choice-',
  '--tw-',
  '--assistant-',
  '--data-table-',
]
const ALLOWED_RUNTIME_CSS_VARS = new Set([
  '--tone',
  '--tone-indicator',
])
const DEAD_TAILWIND_CLASS = /(?<![\w-])(?:(?:p|px|py|pt|pr|pb|pl|ps|pe|m|mx|my|mt|mr|mb|ml|ms|me|gap|gap-x|gap-y|space-x|space-y|top|right|bottom|left|inset|inset-x|inset-y|w|h|min-w|min-h|max-w|max-h|size)-space-(?:0\.5|1\.5|2\.5|3\.5|5|7)|shadow-xs|rounded-xs|h-control-md|w-control-sm|min-h-18|min-h-control-sm)(?![\w.-])/
const INTERACTIVE_TAGS = new Set(['Button', 'button', 'a', 'RouterLink', 'Input', 'InputGroup', 'SelectTrigger', 'Switch', 'TabsList', 'TabsTrigger', 'SidebarMenuButton'])
const NON_INTERACTIVE_REM_TAGS = new Set(['Skeleton', 'svg', 'SidebarGroupLabel', 'Avatar'])

function collectLocalCssVars(lines) {
  const vars = new Set()
  const whole = lines.join('\n')
  for (const match of whole.matchAll(/(?:['"])?(--[a-zA-Z0-9_-]+)(?:['"])?\s*:/g)) {
    vars.add(match[1])
  }
  for (const match of whole.matchAll(/setProperty\(\s*['"](--[a-zA-Z0-9_-]+)['"]/g)) {
    vars.add(match[1])
  }
  return vars
}

function hasUndefinedCssVar(text, localCssVars) {
  for (const match of text.matchAll(/var\(\s*(--[a-zA-Z0-9_-]+)/g)) {
    const name = match[1]
    if (
      BASE_CSS_VARS.has(name)
      || ALLOWED_RUNTIME_CSS_VARS.has(name)
      || ALLOWED_RUNTIME_CSS_VAR_PREFIXES.some((prefix) => name.startsWith(prefix))
      || localCssVars?.has(name)
    ) {
      continue
    }
    return true
  }
  return false
}

function isTestFile(filePath) {
  return /\/__tests__\/|\.(?:test|spec)\.[cm]?[jt]sx?$/.test(filePath)
}

function resolveImports(filePath, text) {
  const targets = []
  for (const [, specifier] of text.matchAll(IMPORT_SPECIFIER)) {
    if (specifier.startsWith('@/')) targets.push(`${SRC}${specifier.slice(2)}`)
    else if (specifier.startsWith('.')) targets.push(path.posix.join(path.posix.dirname(filePath), specifier))
  }
  return targets
}

function layerOf(repoPath) {
  const dir = `${repoPath}/`
  if (dir.startsWith(UI)) return 'ui'
  if (dir.startsWith(CRMWOLF)) return 'crmwolf'
  if (dir.startsWith(COMPONENTS)) return 'components'
  if (dir.startsWith(VIEWS)) return 'views'
  return null
}

// 层级只能向下依赖：views → components → crmwolf → ui。
const FORBIDDEN_LAYERS = {
  ui: new Set(['crmwolf', 'components', 'views']),
  crmwolf: new Set(['components', 'views']),
  components: new Set(['views']),
}

const RULES = [
  {
    category: 'raw-color',
    pattern: /(?:^|[=:,(]|\s)(?:#[0-9a-f]{3,8}\b|rgba?\s*\(\s*(?:#?[0-9]|\d))/i,
    message: 'UI 颜色必须使用 base.css 语义 Token。',
    // 唯一数值源：base.css :root 定义 Token 原始值。
    exemptFiles: ['CRM-Client/src/styles/base.css'],
  },
  {
    category: 'dark-mode',
    pattern: /(?:(?:^|[\s"'`])dark:|\.dark\b|-dark-v2\b|prefers-color-scheme)/,
    message: '当前只有浅色主题，禁止 dark 写法。',
  },
  {
    category: 'palette-color',
    pattern: /\b(?:text|bg|border|ring)-(?:red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|slate|gray|zinc|neutral|stone)-(?:[1-9]\d?\d?)(?:\/[0-9]+)?\b/i,
    message: '禁止 Tailwind 调色板类；状态色用 data-tone / Badge variant="status"，其余用语义 Token。',
  },
  {
    category: 'layer-direction',
    appliesTo: (filePath) => Boolean(FORBIDDEN_LAYERS[layerOf(filePath)]),
    test: (text, filePath) => {
      const forbidden = FORBIDDEN_LAYERS[layerOf(filePath)]
      return resolveImports(filePath, text).some((target) => forbidden.has(layerOf(target)))
    },
    message: '组件层级只能向下依赖（views → components → crmwolf → ui），禁止反向引用。',
  },
  {
    category: 'barrel-reexport',
    appliesTo: (filePath) => filePath === `${CRMWOLF}index.ts`,
    test: (text, filePath) => resolveImports(filePath, text).some((target) => layerOf(target) === 'ui'),
    message: 'crmwolf/index.ts 不得转出 ui 原件；需要原件能力时在 crmwolf 中封装。',
  },
  {
    category: 'restricted-primitive',
    appliesTo: (filePath) => !filePath.startsWith(UI) && !filePath.startsWith(CRMWOLF),
    test: (text, filePath) => resolveImports(filePath, text).some((target) => RESTRICTED_PRIMITIVE.test(target)),
    message: 'ui 的 alert-dialog / form 只能经 crmwolf 组件使用，见 components/registry.md。',
  },
  {
    category: 'native-dialog',
    appliesTo: (filePath) => !isTestFile(filePath),
    pattern: /(?:\b(?:window|globalThis)\.|(?<![\w$.]|function\s+))(?:confirm|alert|prompt)\s*\(/,
    message: '禁止浏览器原生 confirm / alert / prompt，使用 confirmDialog / confirmDelete。',
  },
  {
    category: 'page-status-style',
    appliesTo: (filePath) => filePath.endsWith('.vue') && filePath !== `${CRMWOLF}StatusBadge.vue`,
    pattern: /\.status-(?:success|warning|danger|info|muted|default)(?![\w-])/,
    message: '页面不得自定义 .status-* 色板，业务状态统一用 StatusBadge。',
  },
  {
    category: 'page-status-style',
    exemptFiles: [`${SRC}utils/statusPresentation.ts`, `${CRMWOLF}StatusBadge.vue`],
    pattern: /\b(?:function\s+|(?:const|let|var)\s+)get\w*Status\w*(?:Class|Color|Tone|Variant)\w*\b/,
    message: '状态映射只在 utils/statusPresentation.ts 定义，页面不得自写 get*Status* 映射函数。',
  },
  {
    category: 'geometry-token',
    appliesTo: (filePath) => /\.(?:vue|s?css)$/.test(filePath) && !filePath.startsWith(UI) && !filePath.startsWith(STYLES),
    test: (text, _filePath, ctx) => GEOMETRY_LITERALS.some((pattern) => pattern.test(text)) || ((/Content\b/.test(text) || /Content$/.test(ctx.tag)) && CONTENT_PX_WIDTH.test(text)),
    message: '宽度、字号、高度、圆角、内边距走令牌：弹窗用 size，其余用 --control-h-* / --radius-* / 字号令牌，见 foundations/token-values.md。',
  },
  {
    category: 'page-form-primitive',
    appliesTo: (filePath) => filePath.startsWith(VIEWS) && !isTestFile(filePath),
    test: (text, filePath) => resolveImports(filePath, text).some((target) => PAGE_FORM_PRIMITIVE.test(target)),
    message: '页面表单用 crmwolf *Field 组件，不得直接组合 ui/input、ui/label；无法封装的内联组合登记在 governance/exceptions.json。',
  },
  {
    category: 'float-layer-drift',
    // 原件包内部互相引用不算漂移。
    appliesTo: (filePath) => !isTestFile(filePath) && !FLOAT_LAYER_PRIMITIVE.test(filePath),
    test: (text, filePath) => resolveImports(filePath, text).some((target) => FLOAT_LAYER_PRIMITIVE.test(target)),
    message: 'ui/sheet、ui/drawer 只能由 governance/exceptions.json 白名单内的封装引用；侧滑详情用 ui/detail-sheet。',
  },
  {
    category: 'off-scale-alpha',
    // 透明度修饰符不在 opacity 刻度（步长 5）内时类名不生成 CSS，属于静默失效；
    // 前置的 (?<![\w-]) 排除 slide-in-from-left-1/2 这类位移分数。
    appliesTo: (filePath) => !isTestFile(filePath) && /\.(?:vue|ts|tsx|js|jsx)$/.test(filePath),
    pattern: /(?<![\w-])(?:bg|border|text|ring|from|to|via|fill|stroke|outline|decoration|divide|placeholder|caret|accent|shadow)-[a-z0-9-]+\/\d*[1-46-9](?!\w)/,
    message: '颜色类的透明度修饰符必须落在 opacity 刻度内（0–100 步长 5），否则不生成 CSS；状态浅底走 data-tone。',
  },
  {
    category: 'drawer-legacy-container',
    // 纸面抽屉：抽屉本体是唯一白卡；抽屉内不得再用 ListCard / DetailSheetSectionCard / info-card。
    appliesTo: (filePath) => !isTestFile(filePath)
      && (filePath.startsWith(`${SRC}components/panels/`)
        || filePath.startsWith(`${SRC}components/business-journey/`)
        || filePath.startsWith(`${SRC}components/discussions/`)
        || filePath.startsWith(`${SRC}components/notes/`)
        || filePath.startsWith(`${SRC}components/todo/`)
        || filePath.startsWith(`${SRC}components/campaigns/`)
        || filePath === `${VIEWS}ApprovalCenter.vue`
        || filePath === `${VIEWS}CustomerTracking.vue`),
    test: (text, filePath) => resolveImports(filePath, text).some((target) => /^CRM-Client\/src\/components\/(?:crmwolf\/ListCard(?:\.vue)?|ui\/detail-sheet\/DetailSheetSectionCard\.vue)$/.test(target))
      || /(?<![\w-])info-card/.test(text)
      || /\bDetailSheetSectionCard\b/.test(text),
    // 经 crmwolf 桶导入 ListCard 可能写成多行，按整文件匹配。
    fileTest: (text) => /import\s*\{[^}]*\bListCard\b[^}]*\}\s*from\s*['"]@\/components\/crmwolf(?:\/index\.ts)?['"]/.test(text),
    message: '抽屉内不得使用 ListCard、DetailSheetSectionCard 或 info-card；改用 DetailGroup + DetailRowList + 行型（见 components/detail-sheet-rows.md）。',
  },
  {
    category: 'dead-tailwind-class',
    appliesTo: (filePath) => !isTestFile(filePath) && /\.(?:vue|ts|tsx|js|jsx)$/.test(filePath),
    pattern: DEAD_TAILWIND_CLASS,
    message: '禁止不存在于 tailwind.config.ts 的死类（space-0.5/1.5/2.5/3.5/5/7、shadow-xs、rounded-xs、h-control-md、w-control-sm、min-h-18、min-h-control-sm）。',
  },
  {
    category: 'undefined-css-var',
    appliesTo: (filePath) => !isTestFile(filePath) && /\.(?:vue|s?css|ts|tsx|js|jsx)$/.test(filePath) && filePath !== 'CRM-Client/src/styles/base.css',
    test: (text, _filePath, ctx) => hasUndefinedCssVar(text, ctx.localCssVars),
    message: '禁止引用未在 base.css 或当前文件定义的 CSS 变量。',
  },
  {
    category: 'native-date-input',
    appliesTo: (filePath) => filePath.endsWith('.vue') && !filePath.startsWith(UI) && !isTestFile(filePath),
    test: (text, _filePath, ctx) => /<(?:input|Input)\b[^>]*\btype=["']date["']/.test(text) || ((ctx.tag === 'input' || ctx.tag === 'Input') && /\btype=["']date["']/.test(text)),
    message: '禁止使用原生 type="date" 输入框，日期选择统一使用 DateField / DatePicker。',
  },
  {
    category: 'touch-target-trap',
    appliesTo: (filePath) => filePath.endsWith('.vue') && !filePath.startsWith(UI) && !isTestFile(filePath),
    test: (text, _filePath, ctx) => {
      if (/(?<![\w-])!min-[hw]-0(?![\w-])/.test(text)) return true
      if (!/(?<![\w-])(?:h-11|min-h-11|h-8|h-7|min-h-7)(?![\w-])/.test(text)) return false
      if (NON_INTERACTIVE_REM_TAGS.has(ctx.tag) || /<(?:Skeleton|svg|SidebarGroupLabel|Avatar)\b/.test(text)) return false
      return INTERACTIVE_TAGS.has(ctx.tag)
        || /<(?:Button|button|a|RouterLink|Input|InputGroup|SelectTrigger|Switch|TabsList|TabsTrigger|SidebarMenuButton)\b/.test(text)
        || /\b(?:role=["'](?:button|tab)["']|@click|size=["']icon["'])/.test(text)
    },
    message: '禁止使用 !min-h-0 / !min-w-0 或 rem 陷阱高度（h-11/h-8/h-7/min-h-7）破坏控件对齐与触控热区，改用 h-touch-target / h-control / h-control-sm / size="sm"。',
  },
  {
    category: 'narrow-overlay-width',
    appliesTo: (filePath) => filePath.endsWith('.vue') && !filePath.startsWith(UI) && !isTestFile(filePath),
    test: (text, _filePath, ctx) => (/(?:DropdownMenu|Popover|Select)Content\b/.test(text) || /(?:DropdownMenu|Popover|Select)Content$/.test(ctx.tag)) && /(?<![\w-])(?:w-40|w-44|w-64)(?![\w-])/.test(text),
    message: '浮层内容宽度禁止硬写 w-40 / w-44 / w-64，改用 min-w-menu / w-popover-sm / w-popover-md。',
  },
  {
    category: 'settings-table-contract',
    appliesTo: (filePath) => /^CRM-Client\/src\/views\/settings\/.*Page\.vue$/.test(filePath) && !isTestFile(filePath),
    test: () => false,
    fileTest: (wholeText) => /<DataTable\b/.test(wholeText) && !/:?get-row-actions\b|:?getRowActions\b/.test(wholeText),
    message: '设置页 DataTable 必须提供 :get-row-actions 契约（行菜单/右键/Shift+F10），只读表请在 exceptions.json 登记。',
  },
  {
    category: 'settings-desktop-h1',
    appliesTo: (filePath) => filePath.startsWith(`${VIEWS}settings/`) && filePath.endsWith('.vue') && !isTestFile(filePath),
    pattern: /<h1\b/i,
    message: '设置页由壳层顶栏承载标题，桌面内容区禁止再放 <h1>。',
  },
  {
    category: 'semantic-color-drift',
    appliesTo: (filePath) => filePath.endsWith('.vue') && !filePath.startsWith(UI) && !isTestFile(filePath),
    test: (text, _filePath, ctx) => {
      if (/(?<![\w-])(?:(?:hover|focus|active|group-hover):)?(?:text-destructive|text-warning)(?![\w-])/.test(text)) return true
      if ((/(?:<a\b|<RouterLink\b|hover:underline)/.test(text) || ctx.tag === 'a' || ctx.tag === 'RouterLink') && /(?<![\w-])text-primary(?![\w-])/.test(text)) return true
      if ((/<Button\b/.test(text) || ctx.tag === 'Button') && /(?<![\w-])bg-brand(?![\w-/])/.test(text)) return true
      return false
    },
    message: '禁止语义色漂移：危险/警告文字用 text-tone-danger / text-tone-warning，链接用 text-brand，主按钮用默认黑色 Button（禁止 bg-brand）。',
  },
  {
    category: 'transition-all',
    appliesTo: (filePath) => filePath.endsWith('.vue') && !filePath.startsWith(UI) && !isTestFile(filePath),
    pattern: /\btransition-all\b/,
    message: '禁止 transition-all，请显式指定过渡属性（如 transition-colors / transition-opacity）。',
  },
  {
    category: 'error-state-retry-prop',
    appliesTo: (filePath) => filePath.endsWith('.vue') && !isTestFile(filePath),
    test: (text, _filePath, ctx) => /<ErrorState\b[^>]*@retry\b/.test(text) || (ctx.tag === 'ErrorState' && /@retry\b/.test(text)),
    message: 'ErrorState 不支持 @retry 事件，请通过 #action 插槽传入重试 <Button>。',
  },
  {
    category: 'focus-ring-suppressed',
    appliesTo: (filePath) => filePath.endsWith('.vue') && !filePath.startsWith(UI) && !isTestFile(filePath),
    test: (text, _filePath, ctx) => {
      if (!/(?<![\w-])focus-visible:outline-none(?![\w-])/.test(text)) return false
      let tagBlock = text
      if (ctx.lines) {
        const stripQuotes = (s) => s.replace(/"[^"]*"|'[^']*'/g, '')
        let start = ctx.index
        while (start > 0 && !/<[A-Za-z]/.test(stripQuotes(ctx.lines[start]))) start -= 1
        let end = ctx.index
        while (end + 1 < ctx.lines.length && !/>/.test(stripQuotes(ctx.lines[end]))) end += 1
        tagBlock = ctx.lines.slice(start, end + 1).join(' ')
      }
      if (/(?<![\w-])focus-visible:(?:ring-[124]|outline-[12])(?![\w-])/.test(tagBlock)) return false
      const activeTag = ctx.tag || (/<(input|textarea|ComboboxInput)\b/i.exec(tagBlock)?.[1] ?? '')
      if (/(?<![\w-])focus-visible:ring-0(?![\w-])/.test(text) && /^(?:input|textarea|ComboboxInput)$/i.test(activeTag)) return false
      return true
    },
    message: '禁止裸写 focus-visible:outline-none 消除键盘焦点框；必须配套 focus-visible:ring-2 focus-visible:ring-ring。',
  },
  {
    category: 'line-clamp-display-conflict',
    appliesTo: (filePath) => filePath.endsWith('.vue') && !filePath.startsWith(UI) && !isTestFile(filePath),
    test: (text) => /(?<![\w:-])(?:block|inline-block|inline|flex|inline-flex|grid|inline-grid)(?![\w-])/.test(text)
      && /(?<![\w:-])line-clamp-\d+(?![\w-])/.test(text),
    message: '禁止与 line-clamp-* 同行混用 block/flex/grid，否则会覆写 -webkit-box 导致多行截断静默失效。',
  },
]

function readJson(filePath) {
  return JSON.parse(fs.readFileSync(filePath, 'utf8'))
}

function toRepoPath(filePath) {
  return path.relative(repoRoot, path.resolve(repoRoot, filePath)).split(path.sep).join('/')
}

function runGit(args) {
  try {
    return execFileSync('git', args, { cwd: repoRoot, encoding: 'utf8' })
  } catch {
    return ''
  }
}

function collectChangedPaths({ staged = true } = {}) {
  const diffArgs = staged
    ? ['diff', '--cached', '--name-only', '--diff-filter=ACMR']
    : ['diff', 'HEAD', '--name-only', '--diff-filter=ACMR']
  const tracked = runGit(diffArgs).split('\n').filter(Boolean)
  // 暂存模式只检查 index 中的文件；未跟踪文件可能尚未加入本次提交，不能误阻断提交。
  const untracked = staged
    ? []
    : runGit(['ls-files', '--others', '--exclude-standard']).split('\n').filter(Boolean)
  return [...new Set([...tracked, ...untracked])]
    .filter((file) => file.startsWith('CRM-Client/'))
    .filter((file) => sourceExtensions.has(path.extname(file)))
}

function collectAddedLines(filePath, { staged = true } = {}) {
  const absolutePath = path.join(repoRoot, filePath)
  if (!fs.existsSync(absolutePath)) return []

  const isUntracked = runGit(['ls-files', '--others', '--exclude-standard', '--', filePath]).trim() === filePath
  if (isUntracked) {
    return fs.readFileSync(absolutePath, 'utf8').split('\n').map((text, index) => ({ line: index + 1, text }))
  }

  const diffArgs = staged
    ? ['diff', '--cached', '--unified=0', '--no-color', '--', filePath]
    : ['diff', 'HEAD', '--unified=0', '--no-color', '--', filePath]
  const diff = runGit(diffArgs)
  const lines = []
  let currentLine = 0
  for (const rawLine of diff.split('\n')) {
    if (rawLine.startsWith('@@')) {
      const match = /\+(\d+)(?:,\d+)?/.exec(rawLine)
      currentLine = match ? Number(match[1]) : currentLine
      continue
    }
    if (rawLine.startsWith('+') && !rawLine.startsWith('+++')) {
      lines.push({ line: currentLine, text: rawLine.slice(1) })
      currentLine += 1
      continue
    }
    if (!rawLine.startsWith('-') && !rawLine.startsWith('\\')) currentLine += 1
  }
  return lines
}

function wildcardToRegExp(pattern) {
  return new RegExp(`^${pattern.split('*').map((part) => part.replace(/[.+?^${}()|[\]\\]/g, '\\$&')).join('.*')}$`)
}

function ruleApplies(rule, filePath) {
  if (rule.exemptFiles?.includes(filePath)) return false
  return rule.appliesTo ? rule.appliesTo(filePath) : true
}

function ruleMatches(rule, text, filePath, ctx) {
  const scanText = text.replace(/\/\/.*$/, '').replace(/\/\*.*?\*\//g, '')
  return rule.test ? rule.test(scanText, filePath, ctx) : rule.pattern.test(scanText)
}

// 行落在多行开始标签内部时返回该标签名（如 `<DialogContent` 换行写 class），否则为空串。
function enclosingTag(lines, index) {
  const before = lines.slice(Math.max(0, index - 30), index).join('\n')
  return /<([A-Za-z][\w.-]*)\b(?:[^<>"']|"[^"]*"|'[^']*')*$/.exec(before)?.[1] ?? ''
}

function inspectLine(filePath, line, text, exceptions, ctx = { tag: '', localCssVars: null, lines: null, index: 0 }) {
  const violations = []
  for (const rule of RULES) {
    if (!ruleApplies(rule, filePath)) continue
    if (!ruleMatches(rule, text, filePath, ctx)) continue
    if (exceptions.some((exception) => exceptionMatches(exception, filePath, rule.category, text))) continue
    violations.push({ category: rule.category, file: filePath, line, message: rule.message, text: text.trim() })
  }
  return violations
}

function exceptionMatches(exception, filePath, category, text) {
  if (exception.status !== 'active' || exception.category !== category) return false
  if (!exception.files.some((file) => wildcardToRegExp(file).test(filePath))) return false
  return new RegExp(exception.match, 'i').test(text)
}

function validateGovernanceFiles() {
  const violations = []
  const inventory = readJson(inventoryPath)
  const exceptions = readJson(exceptionsPath)
  const requiredFields = ['id', 'file', 'category', 'target', 'owner', 'batch', 'risk', 'verification', 'status', 'lastVerified']
  for (const entry of inventory.entries ?? []) {
    for (const field of requiredFields) {
      if (entry[field] === undefined || entry[field] === '') {
        violations.push({ category: 'inventory', file: 'governance/inventory.json', line: 0, message: `${entry.id ?? 'unknown'} 缺少字段 ${field}` })
      }
    }
  }
  const today = new Date().toISOString().slice(0, 10)
  for (const exception of exceptions.exceptions ?? []) {
    for (const field of ['id', 'category', 'files', 'match', 'reason', 'owner', 'reviewDate', 'status']) {
      if (exception[field] === undefined || exception[field] === '' || (Array.isArray(exception[field]) && exception[field].length === 0)) {
        violations.push({ category: 'exception', file: 'governance/exceptions.json', line: 0, message: `${exception.id ?? 'unknown'} 缺少字段 ${field}` })
      }
    }
    if (exception.reviewDate && exception.reviewDate < today) {
      violations.push({ category: 'exception', file: 'governance/exceptions.json', line: 0, message: `${exception.id} reviewDate 已过期` })
    }
  }
  return violations
}

// 暂存模式读 index 中的内容（与本次提交一致），否则读工作区。
function readSourceLines(filePath, { staged = true } = {}) {
  const content = staged ? runGit(['show', `:${filePath}`]) : ''
  if (content) return content.split('\n')
  const absolutePath = path.join(repoRoot, filePath)
  return fs.existsSync(absolutePath) ? fs.readFileSync(absolutePath, 'utf8').split('\n') : []
}

// 整文件级规则（如多行桶导入）：按全文匹配一次，命中记在第 0 行。
function inspectFile(filePath, lines, exceptions) {
  const wholeText = lines.join('\n').replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|\n)\s*\/\/[^\n]*/g, '$1')
  const violations = []
  for (const rule of RULES) {
    if (!rule.fileTest || !ruleApplies(rule, filePath)) continue
    if (!rule.fileTest(wholeText, filePath)) continue
    if (exceptions.some((exception) => exceptionMatches(exception, filePath, rule.category, wholeText))) continue
    violations.push({ category: rule.category, file: filePath, line: 0, message: rule.message, text: '' })
  }
  return violations
}

export function inspectLines(files, options = {}) {
  const exceptions = readJson(exceptionsPath).exceptions ?? []
  const violations = []
  for (const filePath of files) {
    const added = collectAddedLines(filePath, options)
    if (added.length === 0) continue
    const source = readSourceLines(filePath, options)
    const localCssVars = collectLocalCssVars(source)
    const addedLineSet = new Set(added.map(({ line }) => line))
    for (const { line, text } of added) {
      violations.push(...inspectLine(filePath, line, text, exceptions, { tag: enclosingTag(source, line - 1), localCssVars, lines: source, index: line - 1 }))
    }
    violations.push(...findButtonIconMargins(filePath, source.join('\n'), exceptions).filter((v) => addedLineSet.has(v.line)))
    // 文件被改动时同时检查整文件级规则（如多行桶导入 ListCard）。
    violations.push(...inspectFile(filePath, source, exceptions))
  }
  return violations
}

/**
 * 按全部规则检查给定内容，增量与 --all 共用。
 */
export function inspectContent(filePath, lines, exceptions = readJson(exceptionsPath).exceptions ?? []) {
  const localCssVars = collectLocalCssVars(lines)
  return [
    ...lines.flatMap((text, index) => inspectLine(filePath, index + 1, text, exceptions, { tag: enclosingTag(lines, index), localCssVars, lines, index })),
    ...findButtonIconMargins(filePath, lines.join('\n'), exceptions),
    ...inspectFile(filePath, lines, exceptions),
  ]
}

export function inspectAll(files) {
  const exceptions = readJson(exceptionsPath).exceptions ?? []
  return files.flatMap((filePath) => {
    const lines = fs.readFileSync(path.join(repoRoot, filePath), 'utf8').split('\n')
    return inspectContent(filePath, lines, exceptions)
  })
}

function printViolations(violations) {
  for (const violation of violations) {
    console.error(`✗ ${violation.file}:${violation.line} [${violation.category}] ${violation.message}`)
    if (violation.text) console.error(`  ${violation.text}`)
  }
}

// GATE-07：components/**/*.vue（ui 除外）必须有生产代码消费方；经桶文件转出时要求消费方使用转出名。
export function findOrphanComponents(sources, exceptions = []) {
  const resolveTarget = (target) => [target, `${target}.vue`, `${target}.ts`, `${target}/index.ts`].find((candidate) => sources.has(candidate))
  const importers = new Map()
  for (const [filePath, content] of sources) {
    for (const target of resolveImports(filePath, content)) {
      const resolved = resolveTarget(target)
      if (!resolved || resolved === filePath) continue
      if (!importers.has(resolved)) importers.set(resolved, new Set())
      importers.get(resolved).add(filePath)
    }
  }
  const barrelNames = (barrel, component) => {
    const names = []
    for (const [, list, specifier] of sources.get(barrel).matchAll(/export\s*\{([^}]*)\}\s*from\s*['"]([^'"]+)['"]/g)) {
      if (resolveImports(barrel, `from '${specifier}'`).map(resolveTarget)[0] !== component) continue
      names.push(...list.split(',').map((name) => name.trim().split(/\s+as\s+/).pop()).filter(Boolean))
    }
    return names
  }
  const isConsumed = (component) => [...(importers.get(component) ?? [])].some((importer) => {
    if (!importer.endsWith('/index.ts')) return true
    const names = barrelNames(importer, component)
    return [...(importers.get(importer) ?? [])].some((consumer) => consumer !== component
      && names.some((name) => new RegExp(`\\b${name}\\b`).test(sources.get(consumer))))
  })
  return [...sources.keys()]
    .filter((filePath) => filePath.startsWith(COMPONENTS) && !filePath.startsWith(UI) && filePath.endsWith('.vue'))
    .filter((filePath) => !isConsumed(filePath))
    .filter((filePath) => !exceptions.some((exception) => exceptionMatches(exception, filePath, 'orphan-component', filePath)))
    .map((filePath) => ({ category: 'orphan-component', file: filePath, line: 0, message: '组件没有生产代码消费方：删除，或在 governance/exceptions.json 登记到期日。' }))
}

// GATE-08：views 私有样式只减不增，基线在 governance/ratchet.json。
export function measureViewStyles(sources) {
  let styleLines = 0
  let deepSelectors = 0
  for (const [filePath, content] of sources) {
    if (!filePath.startsWith(VIEWS) || !filePath.endsWith('.vue')) continue
    for (const [, body] of content.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/g)) {
      styleLines += body.replace(/^\n|\n$/g, '').split('\n').length
      deepSelectors += body.match(/:deep\(/g)?.length ?? 0
    }
  }
  return { styleLines, deepSelectors }
}

export function measureComponentStyles(sources) {
  let componentStyleLines = 0
  let componentDeepSelectors = 0
  for (const [filePath, content] of sources) {
    if (!filePath.startsWith(COMPONENTS) || filePath.startsWith(UI) || !filePath.endsWith('.vue')) continue
    for (const [, body] of content.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/g)) {
      componentStyleLines += body.replace(/^\n|\n$/g, '').split('\n').length
      componentDeepSelectors += body.match(/:deep\(/g)?.length ?? 0
    }
  }
  return { componentStyleLines, componentDeepSelectors }
}

export function checkStyleRatchet(measured, baseline) {
  return Object.entries(measured)
    .filter(([key, value]) => baseline[key] !== undefined && value > baseline[key])
    .map(([key, value]) => ({
      category: 'style-ratchet',
      file: 'governance/ratchet.json',
      line: 0,
      message: `${key.startsWith('component') ? 'components' : 'views'} ${key} ${value} 超过基线 ${baseline[key]}，样式下沉到 crmwolf 或令牌。`,
    }))
}

// GATE-09：只有图标的 Button / button 必须有 aria-label。自闭合与嵌套标签不参与匹配。
const BUTTON_ELEMENT = /<(Button|button)\b((?:[^>"'/]|\/(?!>)|"[^"]*"|'[^']*')*)>((?:(?!<\1\b)[\s\S])*?)<\/\1>/g

export function findIconOnlyButtons(filePath, content, exceptions = []) {
  if (!filePath.endsWith('.vue') || filePath.startsWith(UI) || isTestFile(filePath)) return []
  const violations = []
  for (const match of content.matchAll(BUTTON_ELEMENT)) {
    const [element, _tagName, attrs, inner] = match
    if (/(?:^|\s)(?::|v-bind:)?aria-label(?:ledby)?=|\sv-bind=/.test(attrs)) continue
    if (/<slot\b/.test(inner) || /<img\b[^>]*\balt=/.test(inner)) continue
    const visibleText = inner.replace(/<!--[\s\S]*?-->/g, '').replace(/<[^>]*>/g, '').trim()
    if (visibleText || !/<[A-Z]\w*|<svg\b|<component\b/.test(inner)) continue
    const text = element.split('\n')[0].trim()
    if (exceptions.some((exception) => exceptionMatches(exception, filePath, 'icon-button-label', text))) continue
    violations.push({ category: 'icon-button-label', file: filePath, line: content.slice(0, match.index).split('\n').length, message: '只有图标的 Button / button 必须提供 aria-label。', text })
  }
  return violations
}

// Button / DropdownMenuItem 内部已自带 flex gap，禁止在内部图标上叠加 mr-* / ml-*（ml-auto / mr-auto 除外）。
const BUTTON_OR_MENU_ITEM = /<(Button|DropdownMenuItem)\b((?:[^>"'/]|\/(?!>)|"[^"]*"|'[^']*')*)>((?:(?!<\1\b)[\s\S])*?)<\/\1>/g
const ICON_WITH_MARGIN = /<[A-Z][A-Za-z0-9]*\b(?:[^>"'/]|\/(?!>)|"[^"]*"|'[^']*')*\b:?class="[^"]*\b(?:mr|ml)-(?:0\.5|1|1\.5|2|2\.5|3|4|space-\d+(?:\.\d+)?)[^"]*"/g

export function findButtonIconMargins(filePath, content, exceptions = []) {
  if (!filePath.endsWith('.vue') || filePath.startsWith(UI) || isTestFile(filePath)) return []
  const violations = []
  for (const containerMatch of content.matchAll(BUTTON_OR_MENU_ITEM)) {
    const [container, , , inner] = containerMatch
    const innerStart = containerMatch.index + container.indexOf(inner)
    for (const iconMatch of inner.matchAll(ICON_WITH_MARGIN)) {
      const iconText = iconMatch[0].split('\n')[0].trim()
      if (exceptions.some((exception) => exceptionMatches(exception, filePath, 'button-icon-margin', iconText))) continue
      const line = content.slice(0, innerStart + iconMatch.index).split('\n').length
      violations.push({
        category: 'button-icon-margin',
        file: filePath,
        line,
        message: 'Button / DropdownMenuItem 自带 flex 间距，禁止在内部图标上写 mr-* / ml-*。',
        text: iconText,
      })
    }
  }
  return violations
}

// 暂存模式只看 index：未跟踪或未暂存的半成品不能阻断本次提交。
function readRepositorySources({ staged }) {
  const sources = new Map()
  if (staged) {
    const entries = runGit(['ls-files', '-s', '--', SRC]).split('\n').filter(Boolean)
      .map((entry) => { const [meta, filePath] = entry.split('\t'); return { sha: meta.split(' ')[1], filePath } })
      .filter(({ filePath }) => sourceExtensions.has(path.extname(filePath)) && !isTestFile(filePath))
    const batch = execFileSync('git', ['cat-file', '--batch'], { cwd: repoRoot, input: entries.map(({ sha }) => sha).join('\n') + '\n', maxBuffer: 1 << 30 })
    let offset = 0
    for (const { filePath } of entries) {
      const headerEnd = batch.indexOf(10, offset)
      const size = Number(batch.toString('utf8', offset, headerEnd).split(' ')[2])
      sources.set(filePath, batch.toString('utf8', headerEnd + 1, headerEnd + 1 + size))
      offset = headerEnd + 1 + size + 1
    }
    return sources
  }
  for (const filePath of runGit(['ls-files', '--cached', '--others', '--exclude-standard', SRC]).split('\n')) {
    if (!sourceExtensions.has(path.extname(filePath)) || isTestFile(filePath)) continue
    const absolutePath = path.join(repoRoot, filePath)
    if (fs.existsSync(absolutePath)) sources.set(filePath, fs.readFileSync(absolutePath, 'utf8'))
  }
  return sources
}

function inspectRepository({ staged }) {
  const exceptions = readJson(exceptionsPath).exceptions ?? []
  const sources = readRepositorySources({ staged })
  const measured = { ...measureViewStyles(sources), ...measureComponentStyles(sources) }
  const baseline = readJson(ratchetPath)
  for (const [key, value] of Object.entries(measured)) {
    if (baseline[key] !== undefined && value < baseline[key]) {
      console.log(`${key.startsWith('component') ? 'components' : 'views'} ${key} 已降到 ${value}（基线 ${baseline[key]}），请同步下调 governance/ratchet.json。`)
    }
  }
  return [
    ...findOrphanComponents(sources, exceptions),
    ...checkStyleRatchet(measured, baseline),
    ...[...sources].flatMap(([filePath, content]) => findIconOnlyButtons(filePath, content, exceptions)),
  ]
}

function main() {
  const args = new Set(process.argv.slice(2))
  const all = args.has('--all')
  const staged = !args.has('--worktree')
  const files = collectChangedPaths({ staged })
  const configViolations = validateGovernanceFiles()
  if (configViolations.length) printViolations(configViolations)
  const repositoryViolations = inspectRepository({ staged: staged && !all })
  printViolations(repositoryViolations)
  const blocked = configViolations.length > 0 || repositoryViolations.length > 0

  if (all) {
    const sourceFiles = runGit(['ls-files', '--cached', '--others', '--exclude-standard', 'CRM-Client/src']).split('\n')
      .filter((file) => sourceExtensions.has(path.extname(file)) && fs.existsSync(path.join(repoRoot, file)))
    const violations = inspectAll(sourceFiles)
    console.log(`设计系统全量审计：${sourceFiles.length} 个源码文件，发现 ${violations.length} 条违规（例外见 governance/exceptions.json）。`)
    printViolations(violations.slice(0, 40))
    if (violations.length > 40) console.log(`…其余 ${violations.length - 40} 条仅保留在审计统计中。`)
    process.exit(violations.length || blocked ? 1 : 0)
  }

  if (files.length === 0) {
    console.log('设计系统增量检查：没有暂存的前端源码文件。')
    process.exit(blocked ? 1 : 0)
  }
  const violations = inspectLines(files, { staged })
  printViolations(violations)
  if (violations.length || blocked) process.exit(1)
  console.log(`✓ 设计系统增量检查通过：${files.length} 个文件。`)
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) main()
