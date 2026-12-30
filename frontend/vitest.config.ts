import { defineConfig } from 'vitest/config'

// Тестируются чистые функции lib/ (SSE-парсер, api, suggestions) — node
// достаточно; React-компоненты не рендерятся (этап 15, стоп-правило).
export default defineConfig({
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts'],
  },
})
