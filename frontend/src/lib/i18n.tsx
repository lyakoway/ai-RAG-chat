import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { initialPref } from './prefs'
import { LANGS, translate, type TKey, type Lang } from './translations'

interface I18nValue {
  lang: Lang
  setLang: (l: Lang) => void
  toggleLang: () => void
  t: (key: TKey, vars?: Record<string, string | number>) => string
}

const I18nContext = createContext<I18nValue | null>(null)

export function I18nProvider({ children }: { children: ReactNode }) {
  // Язык по умолчанию — английский (URL ?lang= и localStorage перекрывают).
  const [lang, setLang] = useState<Lang>(() => initialPref('lang', LANGS, 'en'))

  useEffect(() => {
    localStorage.setItem('lang', lang)
    document.documentElement.lang = lang
  }, [lang])

  const t = (key: TKey, vars?: Record<string, string | number>) => translate(lang, key, vars)

  const toggleLang = () => setLang(lang === 'ru' ? 'en' : 'ru')

  return (
    <I18nContext.Provider value={{ lang, setLang, toggleLang, t }}>
      {children}
    </I18nContext.Provider>
  )
}

// Хук по конвенции React живёт рядом с провайдером контекста; fast refresh
// для файла контекста не критичен — сознательное исключение из правила.
// oxlint-disable-next-line react/only-export-components
export function useI18n(): I18nValue {
  const ctx = useContext(I18nContext)
  if (!ctx) throw new Error('useI18n must be used within I18nProvider')
  return ctx
}
