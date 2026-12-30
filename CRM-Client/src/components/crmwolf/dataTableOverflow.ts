const EXCLUDED_ANCESTOR_SELECTOR = [
  '.data-table-selection-cell',
  '.data-table-actions-cell',
  '.data-table-empty-cell',
  '.data-table-row-detail-trigger',
  '.customer-deal-journey-trigger',
  '[data-testid="customer-license-cell"]',
  '[data-grace-area-trigger]',
  '[data-reka-hover-card-trigger]',
  '[data-slot="hover-card-trigger"]',
  '.copyable-text',
  '.inline-edit-readonly--locked',
  '.inline-edit-cell.is-editing',
  '[data-no-overflow-tooltip]',
].join(', ')

const CLIPPED_DESCENDANT_SELECTOR =
  '.truncate, .inline-edit-cell__content, [class*="line-clamp-"], span, p, a, div'

export interface OverflowTooltipCandidate {
  element: HTMLElement
  text: string
}

function isElementOverflowClipped(el: HTMLElement): boolean {
  if (el.classList.contains('data-table-row-detail-trigger')) return false
  if (el.clientWidth <= 0 || el.clientHeight <= 0) return false
  const style = window.getComputedStyle(el)
  const horizClipped =
    (style.overflowX === 'hidden' || style.overflowX === 'clip')
    && el.scrollWidth > el.clientWidth + 1
  const vertClipped =
    (style.overflowY === 'hidden' || style.overflowY === 'clip')
    && el.scrollHeight > el.clientHeight + 1
  return horizClipped || vertClipped
}

export function extractVisibleCellText(el: HTMLElement): string {
  if (el.querySelector('.data-table-row-detail-trigger, [aria-hidden="true"]') === null) {
    const rawInnerText = typeof el.innerText === 'string' ? el.innerText : ''
    const textSource = rawInnerText !== '' ? rawInnerText : (el.textContent ?? '')
    return textSource.replace(/\s+/g, ' ').trim()
  }

  const parts: string[] = []
  const walk = (node: Node): void => {
    if (node.nodeType === Node.TEXT_NODE) {
      const value = node.textContent ?? ''
      if (value.trim() !== '') parts.push(value)
      return
    }
    if (!(node instanceof HTMLElement)) return
    if (
      node.classList.contains('data-table-row-detail-trigger')
      || node.getAttribute('aria-hidden') === 'true'
    ) {
      return
    }
    for (const child of Array.from(node.childNodes)) {
      walk(child)
    }
  }
  walk(el)
  return parts.join(' ').replace(/\s+/g, ' ').trim()
}

function hasNativeOrRichTooltipAncestor(target: HTMLElement, stopAt: HTMLElement): boolean {
  let curr: HTMLElement | null = target
  while (curr !== null) {
    const titleAttr = curr.getAttribute('title')
    if (titleAttr !== null && titleAttr.trim() !== '') return true
    if (curr === stopAt) break
    curr = curr.parentElement
  }
  return false
}

export function findOverflowTooltipCandidate(
  rawTarget: EventTarget | null,
  tbodyEl: HTMLElement | null,
): OverflowTooltipCandidate | null {
  if (!(rawTarget instanceof HTMLElement) || tbodyEl === null) return null
  if (!tbodyEl.contains(rawTarget)) return null

  const td = rawTarget.closest<HTMLTableCellElement>('td.data-table-cell')
  if (td === null || !tbodyEl.contains(td)) return null
  if (rawTarget.closest(EXCLUDED_ANCESTOR_SELECTOR) !== null) return null
  if (td.matches(EXCLUDED_ANCESTOR_SELECTOR)) return null
  if (hasNativeOrRichTooltipAncestor(rawTarget, td)) return null

  // 1. Walk up from hovered/focused element to cell to catch innermost clipped text container
  let curr: HTMLElement | null = rawTarget
  while (curr !== null) {
    if (isElementOverflowClipped(curr)) {
      const text = extractVisibleCellText(curr)
      if (text !== '') {
        return { element: curr, text }
      }
    }
    if (curr === td) break
    curr = curr.parentElement
  }

  // 2. When hovering/focusing an outer trigger (e.g. InlineEditCell button, stacked cell, or td),
  // inspect clipped descendants inside that container so keyboard focus and hover both surface full text.
  const scopeRoot = rawTarget.closest<HTMLElement>('button, a, .inline-edit-cell, .data-table-stacked-cell') ?? rawTarget
  if (td.contains(scopeRoot)) {
    const descendants = scopeRoot.querySelectorAll<HTMLElement>(CLIPPED_DESCENDANT_SELECTOR)
    for (const child of descendants) {
      if (child.closest(EXCLUDED_ANCESTOR_SELECTOR) !== null) continue
      if (hasNativeOrRichTooltipAncestor(child, td)) continue
      if (!isElementOverflowClipped(child)) continue
      const text = extractVisibleCellText(child)
      if (text !== '') {
        return { element: child, text }
      }
    }
  }

  return null
}
