import { toast } from 'vue-sonner'
import { z } from 'zod'
import type { Router } from 'vue-router'
import { assistantApi } from '@/api/assistant'
import type { AssistantTurn } from '@/api/assistant'

// A turn keeps running on the server after the chat unmounts; the layout watches it and
// announces the result once, wherever the user is in the app. There is one slot per conversation, so
// switching to another conversation mid-turn never loses a hand-off, and the toast opens the conversation
// that owns the turn.
const ARMED_KEY = 'crmwolf.assistant.background-turn'
const NOTIFIED_KEY = 'crmwolf.assistant.notified-turns'
const POLL_MS = 5000
const MAX_READ_FAILURES = 12

const BackgroundTurnSchema = z.object({
  conversationId: z.string().min(1),
  targetId: z.string().min(1),
  turnId: z.string().min(1)
})
export type BackgroundTurn = z.infer<typeof BackgroundTurnSchema>
const ArmedTurnsSchema = z.record(z.string(), BackgroundTurnSchema)
type ArmedTurns = z.infer<typeof ArmedTurnsSchema>

const readStored = (key: string): unknown => {
  try {
    return JSON.parse(sessionStorage.getItem(key) ?? 'null')
  } catch {
    return null
  }
}

const readArmed = (): ArmedTurns => {
  const parsed = ArmedTurnsSchema.safeParse(readStored(ARMED_KEY))
  return parsed.success ? parsed.data : {}
}

const writeArmed = (turns: ArmedTurns): void => {
  if (Object.keys(turns).length === 0) sessionStorage.removeItem(ARMED_KEY)
  else sessionStorage.setItem(ARMED_KEY, JSON.stringify(turns))
}

export const handOffAssistantTurn = (turn: BackgroundTurn): void => {
  writeArmed({ ...readArmed(), [turn.conversationId]: turn })
}

/** The chat that owns the conversation takes its turn back, so the layout stops watching it. */
export const reclaimAssistantTurn = (conversationId: string): void => {
  writeArmed(Object.fromEntries(Object.entries(readArmed()).filter(([id]) => id !== conversationId)))
}

const claimNotice = (turnId: string): boolean => {
  const parsed = z.array(z.string()).safeParse(readStored(NOTIFIED_KEY))
  const notified = parsed.success ? parsed.data : []
  if (notified.includes(turnId)) return false
  sessionStorage.setItem(NOTIFIED_KEY, JSON.stringify([...notified, turnId].slice(-20)))
  return true
}

const announce = (turn: AssistantTurn, conversationId: string, router: Router): void => {
  const task = turn.task
  const disposition = task.follow_up_disposition
  const confirmable = task.waiting != null || disposition?.status === 'ACTIVE'
  let title = '销售助手已经处理完'
  let description = confirmable ? '有内容等你确认' : '结果已保存'
  if (turn.status === 'FAILED') {
    title = '这条还没有处理完'
    description = '回到销售助手查看原因'
  } else if (disposition != null) {
    title = `${disposition.activity_kind_label}内容已经整理完`
    if (disposition.status === 'ACTIVE' && disposition.total > 0) {
      description = `${disposition.customer_name} · ${disposition.total} 条跟进记录待确认`
    }
  }
  toast(title, {
    description,
    duration: 10_000,
    action: {
      label: turn.status === 'SUCCEEDED' && confirmable ? '去确认' : '去查看',
      onClick: () => { void router.push({ path: '/assistant', query: { c: conversationId } }) }
    }
  })
}

export const watchAssistantBackgroundTurn = (router: Router): (() => void) => {
  let reading = false
  /** Per conversation: the turn being read, the last event sequence read and the reads failed in a row. */
  const progress = new Map<string, { turnId: string; seq: number; failures: number }>()
  const watchTurn = async (turn: BackgroundTurn): Promise<void> => {
    const previous = progress.get(turn.conversationId)
    const cursor = previous !== undefined && previous.turnId === turn.turnId
      ? previous
      : { turnId: turn.turnId, seq: 0, failures: 0 }
    progress.set(turn.conversationId, cursor)
    try {
      const result = await assistantApi.getTurn(turn.targetId, turn.turnId, cursor.seq)
      cursor.failures = 0
      cursor.seq = Math.max(cursor.seq, ...result.events.map((event) => event.seq))
      if (result.status !== 'SUCCEEDED' && result.status !== 'FAILED') return
      // Reclaimed or handed off again while this read was in flight: the result is not ours to announce.
      if (readArmed()[turn.conversationId]?.turnId !== turn.turnId) return
      reclaimAssistantTurn(turn.conversationId)
      if (claimNotice(turn.turnId)) announce(result, turn.conversationId, router)
    } catch {
      // Fail closed: stop watching quietly; the chat shows the authoritative result on return.
      cursor.failures += 1
      if (cursor.failures >= MAX_READ_FAILURES) reclaimAssistantTurn(turn.conversationId)
    }
  }
  const tick = async (): Promise<void> => {
    // The chat page owns its own turn; it reclaims the hand-off when it mounts.
    if (reading || router.currentRoute.value.name === 'SalesAssistant') return
    const armed = Object.values(readArmed())
    if (armed.length === 0) return
    reading = true
    try {
      await Promise.all(armed.map(turn => watchTurn(turn)))
    } finally {
      reading = false
    }
  }
  const timer = window.setInterval(() => { void tick() }, POLL_MS)
  return (): void => { window.clearInterval(timer) }
}
