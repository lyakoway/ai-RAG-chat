/** Detects provider-side failures worth explaining in a friendly modal:
 *  exhausted balance (429), quota, invalid/missing API key (401/403).
 *  Отдельный файл без React-экспортов (Stage 15, fast refresh). */
export function isProviderError(text: string | undefined | null): boolean {
  if (!text) return false
  return /insufficient balance|please recharge|error code:\s*429|status code:\s*429|баланс|пополн|quota|api key|unauthorized|error code:\s*401|error code:\s*403/i.test(
    text,
  )
}
