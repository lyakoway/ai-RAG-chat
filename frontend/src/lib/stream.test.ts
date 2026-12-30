import { beforeEach, describe, expect, it, vi } from 'vitest'
import { dispatch, splitFrames, streamChat, type ChatStreamHandlers } from './stream'

describe('splitFrames', () => {
  it('splits complete frames and keeps the tail in the buffer', () => {
    const { frames, rest } = splitFrames(
      'event: token\ndata: {"delta":"a"}\n\nevent: token\ndata: {"delta":"b"}',
    )
    expect(frames).toEqual(['event: token\ndata: {"delta":"a"}'])
    expect(rest).toBe('event: token\ndata: {"delta":"b"}')
  })

  it('returns no frames without a separator', () => {
    const { frames, rest } = splitFrames('event: token\ndata: {"delta":"a"}')
    expect(frames).toEqual([])
    expect(rest).toBe('event: token\ndata: {"delta":"a"}')
  })

  it('drains several frames and leaves an empty rest', () => {
    const { frames, rest } = splitFrames('a\n\nb\n\n')
    expect(frames).toEqual(['a', 'b'])
    expect(rest).toBe('')
  })
})

function handlers() {
  return {
    onAgentStep: vi.fn(),
    onSources: vi.fn(),
    onToken: vi.fn(),
    onDone: vi.fn(),
    onError: vi.fn(),
    onTitle: vi.fn(),
    onFollowups: vi.fn(),
  } as unknown as ChatStreamHandlers & Record<'onToken' | 'onSources' | 'onDone' | 'onError', ReturnType<typeof vi.fn>>
}

describe('dispatch', () => {
  it('routes each event to its handler', () => {
    const h = handlers()
    dispatch('event: sources\ndata: {"conversation_id":"c1","sources":[]}', h)
    expect(h.onSources).toHaveBeenCalledWith('c1', [])
    dispatch('event: token\ndata: {"delta":"привет"}', h)
    expect(h.onToken).toHaveBeenCalledWith('привет')
    dispatch('event: done\ndata: {"message_id":"m1","conversation_id":"c1"}', h)
    expect(h.onDone).toHaveBeenCalledWith('m1', 'c1')
    dispatch('event: error\ndata: {"message":"boom"}', h)
    expect(h.onError).toHaveBeenCalledWith('boom')
    dispatch('event: followups\ndata: {"followups":["a","b"]}', h)
    expect(h.onFollowups).toHaveBeenCalledWith(['a', 'b'])
    dispatch('event: title\ndata: {"conversation_id":"c1","title":"Тарифы"}', h)
    expect(h.onTitle).toHaveBeenCalledWith('c1', 'Тарифы')
  })

  it('ignores unknown events', () => {
    const h = handlers()
    expect(() => dispatch('event: something_new\ndata: {"x":1}', h)).not.toThrow()
    expect(h.onToken).not.toHaveBeenCalled()
    expect(h.onError).not.toHaveBeenCalled()
  })

  it('does not throw on invalid JSON or empty frames', () => {
    const h = handlers()
    expect(() => dispatch('event: token\ndata: {oops', h)).not.toThrow()
    expect(() => dispatch('', h)).not.toThrow()
    expect(h.onToken).not.toHaveBeenCalled()
  })
})

describe('streamChat error handling', () => {
  beforeEach(() => {
    vi.unstubAllGlobals()
  })

  it('surfaces a friendly 429 message with Retry-After', async () => {
    vi.stubGlobal('localStorage', { getItem: () => null })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: 'too many' }), {
        status: 429, headers: { 'Retry-After': '7' },
      }),
    ))
    const onError = vi.fn()
    streamChat({ message: 'x', model: 'mock' }, { onError })
    await vi.waitFor(() => expect(onError).toHaveBeenCalled())
    expect(onError.mock.calls[0][0]).toContain('Слишком много запросов')
    expect(onError.mock.calls[0][0]).toContain('7')
  })

  it('passes the server detail through for 409', async () => {
    vi.stubGlobal('localStorage', { getItem: () => null })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: 'Модель «X» недоступна: проверьте ключ провайдера.' }), { status: 409 }),
    ))
    const onError = vi.fn()
    streamChat({ message: 'x', model: 'zai' }, { onError })
    await vi.waitFor(() => expect(onError).toHaveBeenCalled())
    expect(onError.mock.calls[0][0]).toBe('Модель «X» недоступна: проверьте ключ провайдера.')
  })
})
