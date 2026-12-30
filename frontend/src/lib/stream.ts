import { translate } from './translations'
import type { AgentStep, ChatMode, Source } from './types'

export interface ChatStreamRequest {
  message: string
  conversation_id?: string | null
  model: string
  category?: string | null
  document_ids?: string[] | null
  lang?: string
  mode?: ChatMode
}

export interface ChatStreamHandlers {
  onAgentStep?: (step: AgentStep) => void
  onSources?: (conversationId: string, sources: Source[]) => void
  onToken?: (delta: string) => void
  onDone?: (messageId: string, conversationId: string) => void
  onError?: (message: string) => void
  /** Сгенерированный заголовок диалога (после done) */
  onTitle?: (conversationId: string, title: string) => void
  /** Follow-up подсказки для текущего ответа (после done) */
  onFollowups?: (questions: string[]) => void
}

function uiLang(): 'ru' | 'en' {
  return localStorage.getItem('lang') === 'en' ? 'en' : 'ru'
}

/** Текст отказа сервера {"detail": "..."}; null, если его нет (не JSON,
 * или detail — список ошибок валидации 422). */
async function errorDetail(res: Response): Promise<string | null> {
  try {
    const body = (await res.json()) as { detail?: unknown }
    return typeof body.detail === 'string' && body.detail.trim() ? body.detail : null
  } catch {
    return null
  }
}

/** Понятное сообщение об отказе (Stage 15.4): 429 — с Retry-After, 422 —
 * «слишком длинное», остальные — текст сервера (например 409 о модели),
 * и только потом код состояния. */
async function friendlyError(res: Response): Promise<string> {
  const lang = uiLang()
  if (res.status === 429) {
    const retry = Number.parseInt(res.headers.get('Retry-After') ?? '', 10)
    return translate(lang, 'errRateLimited', {
      seconds: Number.isFinite(retry) ? retry : 60,
    })
  }
  if (res.status === 422) {
    return translate(lang, 'errMessageTooLong')
  }
  return (await errorDetail(res)) ?? `HTTP ${res.status}`
}

/**
 * POST /api/chat and parse the Server-Sent-Events stream.
 * Returns an AbortController so the caller can cancel generation.
 */
export function streamChat(
  req: ChatStreamRequest,
  handlers: ChatStreamHandlers,
): AbortController {
  const controller = new AbortController()

  ;(async () => {
    // done/error получены? Если стрим закрылся без них (упавший бэкенд,
    // рестарт Space, рваное соединение) — сообщаем об ошибке, иначе
    // индикатор «думает…» останется навсегда.
    let finished = false
    const finishHandlers = {
      ...handlers,
      onDone: (id: string, cid: string) => {
        finished = true
        handlers.onDone?.(id, cid)
      },
      onError: (msg: string) => {
        finished = true
        handlers.onError?.(msg)
      },
    }
    try {
      const res = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(req),
        signal: controller.signal,
      })
      if (!res.ok || !res.body) throw new Error(await friendlyError(res))

      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { value, done } = await reader.read()
        // ВАЖНО: последний чанк приходит ВМЕСТЕ с done:true — обрабатываем
        // value и только потом выходим, иначе теряем финальные токены и done.
        if (value) {
          buffer += decoder.decode(value, { stream: true })
          const { frames, rest } = splitFrames(buffer)
          buffer = rest
          for (const frame of frames) dispatch(frame, finishHandlers)
        }
        if (done) break
      }
      if (!finished && !controller.signal.aborted) {
        finishHandlers.onError?.(
          translate(uiLang(), 'errConnectionLost'),
        )
      }
    } catch (err) {
      if (controller.signal.aborted) return // user cancelled — not an error
      finishHandlers.onError?.(
        err instanceof Error ? err.message : translate(uiLang(), 'errConnection'),
      )
    }
  })()

  return controller
}

/** Кадры SSE разделены пустой строкой (\n\n); хвост без завершающего
 * разделителя остаётся в буфере до следующего чанка. */
export function splitFrames(buffer: string): { frames: string[]; rest: string } {
  const frames: string[] = []
  let rest = buffer
  let sep: number
  while ((sep = rest.indexOf('\n\n')) !== -1) {
    frames.push(rest.slice(0, sep))
    rest = rest.slice(sep + 2)
  }
  return { frames, rest }
}

/** Разбирает один SSE-кадр и вызывает нужный обработчик. Некорректный JSON
 * и неизвестные события не бросают наружу. */
export function dispatch(frame: string, handlers: ChatStreamHandlers): void {
  let event = 'message'
  let data = ''
  for (const line of frame.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) data += line.slice(5).trim()
  }
  if (!data) return
  let payload: {
    message_id?: string
    conversation_id?: string
    delta?: string
    sources?: Source[]
    followups?: string[]
    title?: string
    message?: string
  }
  try {
    payload = JSON.parse(data)
  } catch {
    return // битый кадр — не роняем стрим
  }
  switch (event) {
    case 'agent_step':
      handlers.onAgentStep?.(payload as AgentStep)
      break
    case 'sources':
      handlers.onSources?.(payload.conversation_id ?? '', payload.sources ?? [])
      break
    case 'token':
      handlers.onToken?.(payload.delta ?? '')
      break
    case 'done':
      handlers.onDone?.(payload.message_id ?? '', payload.conversation_id ?? '')
      break
    case 'error':
      handlers.onError?.(payload.message ?? '')
      break
    case 'title':
      handlers.onTitle?.(payload.conversation_id ?? '', payload.title ?? '')
      break
    case 'followups':
      handlers.onFollowups?.(payload.followups ?? [])
      break
    default:
      break // неизвестное событие — игнорируем
  }
}
