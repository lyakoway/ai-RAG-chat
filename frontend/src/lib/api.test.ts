import { describe, expect, it, vi, afterEach } from 'vitest'
import { api } from './api'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('api error handling', () => {
  it('non-2xx with a {"detail": "..."} body rejects with the detail text', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: 'Формат .doc не поддерживается. Сохраните файл в формате .docx.' }), { status: 400 }),
    ))
    await expect(api.listModels()).rejects.toThrow('Формат .doc не поддерживается')
  })

  it('non-JSON error body falls back to the status text', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response('oops', { status: 502, statusText: 'Bad Gateway' }),
    ))
    await expect(api.listModels()).rejects.toThrow('Bad Gateway')
  })

  it('a successful response is parsed as JSON', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify([{ id: 'mock' }]), { status: 200 }),
    ))
    await expect(api.listModels()).resolves.toEqual([{ id: 'mock' }])
  })
})
