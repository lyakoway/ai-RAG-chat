import { describe, expect, it } from 'vitest'
import { buildDocumentSuggestions } from './suggestions'
import type { DocumentItem } from './types'

const doc = (filename: string, status = 'ready'): DocumentItem =>
  ({
    id: filename,
    filename,
    status,
  }) as DocumentItem

describe('buildDocumentSuggestions', () => {
  it('pads to three suggestions by cycling predicates over the documents', () => {
    const out = buildDocumentSuggestions(
      [doc('Политика_удалённой_работы.docx'), doc('Тарифы_и_скидки.xlsx')],
      'ru',
    )
    expect(out).toHaveLength(3)
    expect(new Set(out).size).toBe(3) // уникальные вопросы
    expect(out[0]).toContain('Политика_удалённой_работы')
    expect(out[1]).toContain('Тарифы_и_скидки')
    expect(out[2]).toContain('Политика_удалённой_работы') // предикаты циклятся
  })

  it('falls back to static prompts without documents', () => {
    expect(buildDocumentSuggestions([], 'ru')).toHaveLength(3)
    expect(buildDocumentSuggestions([], 'en')).not.toEqual(buildDocumentSuggestions([], 'ru'))
  })

  it('ignores documents that are not ready', () => {
    const out = buildDocumentSuggestions(
      [doc('processing.docx', 'processing'), doc('error.docx', 'error')],
      'en',
    )
    expect(out).toEqual(buildDocumentSuggestions([], 'en'))
  })

  it('returns exactly three unique suggestions even with many documents', () => {
    const out = buildDocumentSuggestions(
      Array.from({ length: 10 }, (_, i) => doc(`doc_${i}.docx`)),
      'en',
    )
    expect(out).toHaveLength(3)
    expect(new Set(out).size).toBe(3)
  })

  it('truncates long file names to the stem with an ellipsis', () => {
    const long = 'a'.repeat(40) + '.docx'
    const out = buildDocumentSuggestions([doc(long)], 'en')
    expect(out[0]).toContain('…')
    expect(out[0]).not.toContain('.docx')
  })
})
