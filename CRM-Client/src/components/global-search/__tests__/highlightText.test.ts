import { describe, expect, it, vi, afterEach } from 'vitest'
import {
  formatRelativeRecentTime,
  splitTextByRanges,
  splitTextByTerms,
} from '@/components/global-search/highlightText'
import {
  ASSISTANT_SEARCH_PROMPT_KEY,
  stashAssistantSearchPrompt,
  takeAssistantSearchPrompt,
} from '@/components/sales-assistant/assistantSearchPrompt'

describe('highlightText & assistantSearchPrompt', () => {
  afterEach(() => {
    window.sessionStorage.clear()
    vi.restoreAllMocks()
  })

  it('splits multi-span pinyin subsequence highlights cleanly and merges overlaps', () => {
    const chunks = splitTextByRanges('云杉智算科技有限公司', [
      { start: 4, end: 6 },
      { start: 0, end: 2 },
      { start: 1, end: 2 },
    ])
    expect(chunks).toEqual([
      { text: '云杉', highlighted: true },
      { text: '智算', highlighted: false },
      { text: '科技', highlighted: true },
      { text: '有限公司', highlighted: false },
    ])
  })

  it('preserves literal angle brackets as plain text chunks without HTML interpretation', () => {
    const chunks = splitTextByRanges('<img src=x>云杉', [{ start: 11, end: 13 }])
    expect(chunks).toEqual([
      { text: '<img src=x>', highlighted: false },
      { text: '云杉', highlighted: true },
    ])
  })

  it('highlights multiple case-insensitive keywords inside activity snippets', () => {
    const chunks = splitTextByTerms('确认私有化部署方案，二期预算约48万', ['私有化', '预算'])
    expect(chunks.filter(c => c.highlighted).map(c => c.text)).toEqual(['私有化', '预算'])
  })

  it('formats Chinese relative timestamps accurately', () => {
    const now = Date.parse('2026-12-20T12:00:00Z')
    expect(formatRelativeRecentTime('2026-12-20T11:59:30Z', now)).toBe('刚刚')
    expect(formatRelativeRecentTime('2026-12-20T11:48:00Z', now)).toBe('12 分钟前')
    expect(formatRelativeRecentTime('2026-12-20T09:00:00Z', now)).toBe('3 小时前')
    expect(formatRelativeRecentTime('2026-12-19T08:00:00Z', now)).toBe('昨天')
    expect(formatRelativeRecentTime('2026-12-16T08:00:00Z', now)).toBe('4 天前')
  })

  it('stashes and consumes search prompt once and expires stale prompts', () => {
    stashAssistantSearchPrompt('  私有化部署 预算  ')
    expect(takeAssistantSearchPrompt()).toBe('私有化部署 预算')
    expect(takeAssistantSearchPrompt()).toBeNull()

    window.sessionStorage.setItem(
      ASSISTANT_SEARCH_PROMPT_KEY,
      JSON.stringify({ text: '已过期问题', at: Date.now() - 10 * 60 * 1000 }),
    )
    expect(takeAssistantSearchPrompt()).toBeNull()
  })
})
