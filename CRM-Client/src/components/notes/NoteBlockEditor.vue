<script setup lang="ts">
/**
 * NoteBlockEditor.vue - Q3=A 所见即所得轻块编辑器（底层存标准轻量 Markdown）
 *
 * - 不暴露 `#` / `**` / `- [ ]` 源码符号；
 * - 标题块左侧带品牌蓝竖条，清单块支持直接点击打勾，正文支持行内加粗；
 * - 仅在外部内容变更时同步 DOM，输入期不覆写当前焦点块 innerHTML，保证中文 IME 流畅与光标稳定；
 * - 全程经 escapeHtml + DOM 文本遍历序列化，彻底防 XSS。
 */
import { nextTick, onMounted, ref, watch } from 'vue'
import { Check } from 'lucide-vue-next'
import {
  blocksToMarkdown,
  markdownToBlocks,
  nextNoteBlockId,
  renderNoteInlineHtml,
  serializeEditableNodeToInlineMarkdown,
  type NoteBlock,
  type NoteBlockType,
} from './noteFormat'

interface Props {
  modelValue: string
  readonly?: boolean
  placeholder?: string
}

const props = withDefaults(defineProps<Props>(), {
  readonly: false,
  placeholder: '输入买方决策链、竞品攻防、报价底线或交付交接要点，或点上方套用预置模板…',
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
  'active-block-change': [state: { type: NoteBlockType; bold: boolean }]
}>()

const blocks = ref<NoteBlock[]>(markdownToBlocks(props.modelValue))
const activeBlockId = ref<string>(blocks.value[0]?.id ?? '')
const composing = ref(false)
const blockElements = new Map<string, HTMLElement>()
let lastEmittedMarkdown = blocksToMarkdown(blocks.value)

function setBlockElement(id: string, el: unknown): void {
  if (el instanceof HTMLElement) {
    blockElements.set(id, el)
  } else {
    blockElements.delete(id)
  }
}

function hydrateAllBlockElements(): void {
  for (const block of blocks.value) {
    const el = blockElements.get(block.id)
    if (!el) continue
    const expectedHtml = renderNoteInlineHtml(block.text)
    if (el.innerHTML !== expectedHtml) {
      el.innerHTML = expectedHtml
    }
  }
}

function syncMarkdownFromBlocks(): void {
  const nextMarkdown = blocksToMarkdown(blocks.value)
  lastEmittedMarkdown = nextMarkdown
  if (nextMarkdown !== props.modelValue) {
    emit('update:modelValue', nextMarkdown)
  }
}

function emitActiveBlockState(): void {
  const active = blocks.value.find((item) => item.id === activeBlockId.value) ?? blocks.value[0]
  if (!active) return
  const hasBold = /\*\*[^*]+\*\*/.test(active.text)
  emit('active-block-change', { type: active.type, bold: hasBold })
}

watch(
  () => props.modelValue,
  async (nextValue) => {
    const normalized = nextValue.replace(/\r\n/g, '\n').replace(/\r/g, '\n').trim()
    if (normalized === lastEmittedMarkdown) return
    blocks.value = markdownToBlocks(nextValue)
    lastEmittedMarkdown = blocksToMarkdown(blocks.value)
    if (!blocks.value.some((b) => b.id === activeBlockId.value)) {
      activeBlockId.value = blocks.value[0]?.id ?? ''
    }
    await nextTick()
    hydrateAllBlockElements()
    emitActiveBlockState()
  },
)

watch(
  () => props.readonly,
  async (isReadonly, wasReadonly) => {
    if (!isReadonly && wasReadonly) {
      await nextTick()
      hydrateAllBlockElements()
      emitActiveBlockState()
    }
  },
)

onMounted(() => {
  hydrateAllBlockElements()
  emitActiveBlockState()
})

function focusBlock(id: string, atEnd = true): void {
  activeBlockId.value = id
  const el = blockElements.get(id)
  if (!el) return
  el.focus()
  const selection = window.getSelection()
  if (!selection) return
  const range = document.createRange()
  range.selectNodeContents(el)
  range.collapse(!atEnd)
  selection.removeAllRanges()
  selection.addRange(range)
  emitActiveBlockState()
}

function handleBlockFocus(id: string): void {
  activeBlockId.value = id
  emitActiveBlockState()
}

function handleBlockInput(block: NoteBlock, event: Event): void {
  if (props.readonly) return
  const target = event.target as HTMLElement | null
  if (!target) return
  block.text = serializeEditableNodeToInlineMarkdown(target)
  syncMarkdownFromBlocks()
  emitActiveBlockState()
}

function handleCompositionStart(): void {
  composing.value = true
}

function handleCompositionEnd(block: NoteBlock, event: Event): void {
  composing.value = false
  handleBlockInput(block, event)
}

function toggleChecklist(block: NoteBlock): void {
  if (props.readonly) return
  block.checked = !block.checked
  syncMarkdownFromBlocks()
}

function getCaretCharacterOffset(el: HTMLElement): number {
  const selection = window.getSelection()
  if (!selection || selection.rangeCount === 0) return el.textContent?.length ?? 0
  const range = selection.getRangeAt(0)
  if (!el.contains(range.startContainer)) return el.textContent?.length ?? 0
  const preRange = range.cloneRange()
  preRange.selectNodeContents(el)
  preRange.setEnd(range.startContainer, range.startOffset)
  return preRange.toString().length
}

async function handleBlockKeydown(block: NoteBlock, index: number, event: KeyboardEvent): Promise<void> {
  if (props.readonly || composing.value || event.isComposing) return
  const el = blockElements.get(block.id)

  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'b') {
    event.preventDefault()
    await toggleBold()
    return
  }

  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    if (el) {
      block.text = serializeEditableNodeToInlineMarkdown(el)
    }

    if (block.text.trim() === '' && block.type !== 'paragraph') {
      block.type = 'paragraph'
      block.checked = false
      syncMarkdownFromBlocks()
      emitActiveBlockState()
      return
    }

    let beforeText = block.text
    let afterText = ''
    if (el) {
      const plain = el.textContent ?? ''
      const offset = getCaretCharacterOffset(el)
      if (offset < plain.length && !block.text.includes('**')) {
        beforeText = plain.slice(0, offset).trimEnd()
        afterText = plain.slice(offset).trimStart()
      }
    }

    block.text = beforeText
    const nextType: NoteBlockType =
      block.type === 'bullet' ? 'bullet' : block.type === 'checklist' ? 'checklist' : 'paragraph'
    const newBlock: NoteBlock = {
      id: nextNoteBlockId(),
      type: nextType,
      text: afterText,
      checked: false,
    }
    blocks.value.splice(index + 1, 0, newBlock)
    syncMarkdownFromBlocks()
    await nextTick()
    hydrateAllBlockElements()
    focusBlock(newBlock.id, false)
    return
  }

  if (event.key === 'Backspace' && el) {
    const offset = getCaretCharacterOffset(el)
    const selection = window.getSelection()
    const isCollapsed = selection ? selection.isCollapsed : true
    if (isCollapsed && offset === 0) {
      if (block.type !== 'paragraph') {
        event.preventDefault()
        block.type = 'paragraph'
        block.checked = false
        syncMarkdownFromBlocks()
        emitActiveBlockState()
        return
      }
      if (index > 0) {
        event.preventDefault()
        const prev = blocks.value[index - 1]
        if (!prev) return
        const mergedTail = block.text.trimStart()
        if (mergedTail !== '') {
          prev.text = prev.text.trimEnd() === '' ? mergedTail : `${prev.text}${mergedTail}`
        }
        blocks.value.splice(index, 1)
        syncMarkdownFromBlocks()
        await nextTick()
        hydrateAllBlockElements()
        focusBlock(prev.id, true)
      }
    }
    return
  }

  if (event.key === 'ArrowUp' && index > 0 && el && getCaretCharacterOffset(el) === 0) {
    const prev = blocks.value[index - 1]
    if (prev) {
      event.preventDefault()
      focusBlock(prev.id, true)
    }
    return
  }

  if (
    event.key === 'ArrowDown'
    && index < blocks.value.length - 1
    && el
    && getCaretCharacterOffset(el) >= (el.textContent?.length ?? 0)
  ) {
    const next = blocks.value[index + 1]
    if (next) {
      event.preventDefault()
      focusBlock(next.id, false)
    }
  }
}

async function handleBlockPaste(block: NoteBlock, index: number, event: ClipboardEvent): Promise<void> {
  if (props.readonly) return
  const plain = event.clipboardData?.getData('text/plain')
  if (plain === undefined) return
  event.preventDefault()
  const normalized = plain.replace(/\r\n/g, '\n').replace(/\r/g, '\n')
  if (!normalized.includes('\n')) {
    const el = blockElements.get(block.id)
    const selection = window.getSelection()
    if (el && selection && selection.rangeCount > 0 && el.contains(selection.getRangeAt(0).startContainer)) {
      const range = selection.getRangeAt(0)
      range.deleteContents()
      const textNode = document.createTextNode(normalized)
      range.insertNode(textNode)
      range.setStartAfter(textNode)
      range.collapse(true)
      selection.removeAllRanges()
      selection.addRange(range)
      block.text = serializeEditableNodeToInlineMarkdown(el)
    } else {
      block.text = `${block.text}${normalized}`
    }
    syncMarkdownFromBlocks()
    await nextTick()
    hydrateAllBlockElements()
    return
  }

  const parsed = markdownToBlocks(normalized)
  if (block.text.trim() === '') {
    blocks.value.splice(index, 1, ...parsed)
  } else {
    blocks.value.splice(index + 1, 0, ...parsed)
  }
  syncMarkdownFromBlocks()
  await nextTick()
  hydrateAllBlockElements()
  const lastInserted = parsed[parsed.length - 1]
  if (lastInserted) focusBlock(lastInserted.id, true)
}

async function toggleBlockType(targetType: Exclude<NoteBlockType, 'paragraph'>): Promise<void> {
  if (props.readonly) return
  let block = blocks.value.find((item) => item.id === activeBlockId.value)
  if (!block) {
    block = blocks.value[blocks.value.length - 1]
  }
  if (!block) {
    block = { id: nextNoteBlockId(), type: targetType, text: '', checked: false }
    blocks.value.push(block)
  } else {
    block.type = block.type === targetType ? 'paragraph' : targetType
    if (block.type !== 'checklist') block.checked = false
  }
  syncMarkdownFromBlocks()
  await nextTick()
  hydrateAllBlockElements()
  focusBlock(block.id, true)
}

async function toggleBold(): Promise<void> {
  if (props.readonly) return
  const block = blocks.value.find((item) => item.id === activeBlockId.value) ?? blocks.value[0]
  if (!block) return
  const el = blockElements.get(block.id)
  const selection = window.getSelection()

  if (
    el
    && selection
    && selection.rangeCount > 0
    && !selection.isCollapsed
    && el.contains(selection.getRangeAt(0).commonAncestorContainer)
  ) {
    const range = selection.getRangeAt(0)
    const ancestor = range.commonAncestorContainer
    const existingStrong =
      ancestor instanceof HTMLElement
        ? ancestor.closest('strong, b')
        : ancestor.parentElement?.closest('strong, b')
    if (existingStrong && el.contains(existingStrong)) {
      const textNode = document.createTextNode(existingStrong.textContent ?? '')
      existingStrong.replaceWith(textNode)
    } else {
      const strong = document.createElement('strong')
      const fragment = range.extractContents()
      strong.appendChild(document.createTextNode(fragment.textContent ?? ''))
      range.insertNode(strong)
    }
    block.text = serializeEditableNodeToInlineMarkdown(el)
    syncMarkdownFromBlocks()
    await nextTick()
    hydrateAllBlockElements()
    focusBlock(block.id, true)
    return
  }

  const trimmed = block.text.trim()
  if (trimmed === '') {
    focusBlock(block.id, true)
    return
  }
  if (trimmed.startsWith('**') && trimmed.endsWith('**') && trimmed.length > 4) {
    block.text = trimmed.slice(2, -2)
  } else {
    block.text = `**${trimmed}**`
  }
  syncMarkdownFromBlocks()
  await nextTick()
  hydrateAllBlockElements()
  focusBlock(block.id, true)
}

async function appendTemplateMarkdown(templateMarkdown: string): Promise<void> {
  if (props.readonly) return
  const templateBlocks = markdownToBlocks(templateMarkdown)
  const hasRealContent = blocks.value.some((b) => b.text.trim() !== '')
  if (!hasRealContent) {
    blocks.value = templateBlocks
  } else {
    blocks.value.push(...templateBlocks)
  }
  syncMarkdownFromBlocks()
  await nextTick()
  hydrateAllBlockElements()
  const firstNew = templateBlocks[0]
  if (firstNew) {
    const el = blockElements.get(firstNew.id)
    el?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    focusBlock(firstNew.id, true)
  }
}

async function focusEnd(): Promise<void> {
  await nextTick()
  const last = blocks.value[blocks.value.length - 1]
  if (last) focusBlock(last.id, true)
}

defineExpose({
  toggleBlockType,
  toggleBold,
  appendTemplateMarkdown,
  focusEnd,
})
</script>

<template>
  <div
    class="flex min-w-0 flex-col gap-space-2 text-foreground"
    data-testid="note-block-editor"
  >
    <div
      v-for="(block, index) in blocks"
      :key="block.id"
      class="flex min-w-0 gap-space-2"
      :class="block.type === 'heading' ? 'mt-space-2 items-center first:mt-0' : 'items-start'"
      :data-block-type="block.type"
    >
      <span
        v-if="block.type === 'heading'"
        class="h-4 w-1 shrink-0 rounded-pill bg-brand"
        aria-hidden="true"
      />
      <span
        v-else-if="block.type === 'bullet'"
        class="ml-1 mt-2 h-1.5 w-1.5 shrink-0 rounded-pill bg-foreground"
        aria-hidden="true"
      />
      <button
        v-else-if="block.type === 'checklist'"
        type="button"
        role="checkbox"
        :aria-checked="block.checked"
        :aria-label="block.checked ? '取消勾选此清单项' : '勾选此清单项'"
        :disabled="readonly"
        class="-my-2.5 -ml-3.5 -mr-2.5 inline-flex shrink-0 items-center justify-center bg-transparent p-0 focus-visible:outline-none md:m-0 md:mt-0.5 md:h-4 md:w-4"
        data-testid="note-checklist-toggle"
        @click="toggleChecklist(block)"
      >
        <span
          class="inline-flex h-4 w-4 items-center justify-center rounded-sm border transition-colors"
          :class="
            block.checked
              ? 'border-success-indicator bg-success-indicator text-brand-foreground'
              : 'border-border bg-card text-transparent hover:border-brand'
          "
        >
          <Check v-if="block.checked" class="h-3 w-3 stroke-[3]" aria-hidden="true" />
        </span>
      </button>

      <div
        v-if="!readonly"
        :ref="(el) => setBlockElement(block.id, el)"
        class="min-h-6 flex-1 min-w-0 break-words outline-none empty:before:pointer-events-none empty:before:text-muted-foreground empty:before:content-[attr(data-placeholder)] [&_code]:rounded-sm [&_code]:bg-surface-inset [&_code]:px-1 [&_code]:font-mono [&_code]:text-caption [&_strong]:font-semibold [&_strong]:text-foreground"
        :class="[
          block.type === 'heading'
            ? 'text-body-strong font-semibold text-foreground'
            : 'text-body leading-relaxed',
          block.type === 'checklist' && block.checked ? 'text-muted-foreground' : 'text-foreground',
        ]"
        contenteditable="true"
        role="textbox"
        :aria-label="block.type === 'heading' ? '小节标题' : block.type === 'checklist' ? '清单项' : '笔记段落'"
        :data-placeholder="index === 0 && blocks.length === 1 ? placeholder : ''"
        data-testid="note-block-editable"
        @focus="handleBlockFocus(block.id)"
        @input="handleBlockInput(block, $event)"
        @compositionstart="handleCompositionStart"
        @compositionend="handleCompositionEnd(block, $event)"
        @keydown="handleBlockKeydown(block, index, $event)"
        @paste="handleBlockPaste(block, index, $event)"
      />
      <div
        v-else
        class="flex-1 min-w-0 break-words [&_code]:rounded-sm [&_code]:bg-surface-inset [&_code]:px-1 [&_code]:font-mono [&_code]:text-caption [&_strong]:font-semibold [&_strong]:text-foreground"
        :class="[
          block.type === 'heading'
            ? 'text-body-strong font-semibold text-foreground'
            : 'text-body leading-relaxed',
          block.type === 'checklist' && block.checked ? 'text-muted-foreground' : 'text-foreground',
        ]"
        v-html="renderNoteInlineHtml(block.text)"
      />
    </div>
  </div>
</template>
