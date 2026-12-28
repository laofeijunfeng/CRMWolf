import { describe, expect, it } from 'vitest'
import {
  avatarInitialForName,
  detectMentionTrigger,
  formatDiscussionTime,
  splitDiscussionContent,
} from '../discussionFormat'

describe('discussionFormat', () => {
  it('detects @ mention trigger at start, after space, and rejects emails', () => {
    expect(detectMentionTrigger('@赵', 2)).toEqual({ startIndex: 0, endIndex: 2, query: '赵' })
    expect(detectMentionTrigger('请核对 @周敏', 7)).toEqual({
      startIndex: 4,
      endIndex: 7,
      query: '周敏',
    })
    expect(detectMentionTrigger('test@example.com', 10)).toBeNull()
    expect(detectMentionTrigger('@周敏 你好', 6)).toBeNull()
  })

  it('highlights overlapping mention names longest-first without splitting shorter prefix', () => {
    const segments = splitDiscussionContent('@陈思远 请和 @陈思 确认条款', [
      { user_id: 1, name: '陈思' },
      { user_id: 2, name: '陈思远' },
    ])

    expect(segments).toEqual([
      { text: '@陈思远', isMention: true, userId: 2 },
      { text: ' 请和 ', isMention: false },
      { text: '@陈思', isMention: true, userId: 1 },
      { text: ' 确认条款', isMention: false },
    ])
  })

  it('formats relative and calendar Chinese timestamps accurately', () => {
    const now = new Date('2026-12-28T15:30:00')
    expect(formatDiscussionTime('2026-12-28T15:29:40', now)).toBe('刚刚')
    expect(formatDiscussionTime('2026-12-28T15:20:00', now)).toBe('10 分钟前')
    expect(formatDiscussionTime('2026-12-28T10:15:00', now)).toBe('今天 10:15')
    expect(formatDiscussionTime('2026-12-27T17:40:00', now)).toBe('昨天 17:40')
    expect(formatDiscussionTime('2026-12-20T09:05:00', now)).toBe('12-20 09:05')
  })

  it('returns fallback initial when name is empty', () => {
    expect(avatarInitialForName('赵凯')).toBe('赵')
    expect(avatarInitialForName('   ')).toBe('同')
  })
})
