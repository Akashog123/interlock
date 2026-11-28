/** Owns the single HTTP boundary, including server reasons and binary page responses. */
export type Result<T> = { data: T; error: null } | { data: null; error: string }
type HttpResult<T> = Result<T> & { status: number | null }
export const message = 'Could not load this information. Please retry.'
interface Decode<T> {
  message?: string
  httpError?: (status: number) => string
  decode?: (response: Response) => Promise<Result<T>>
}
/** Network and decoding errors remain data; status is retained for endpoint decisions. */
export async function request<T>(url: string, init?: RequestInit, options: Decode<T> = {}): Promise<HttpResult<T>> {
  let status: number | null = null
  try {
    const response = await fetch(url, init)
    status = response.status
    if (!response.ok) {
      const body: unknown = await response.json().catch(() => null)
      const reason = typeof body === 'object' && body !== null && 'error' in body && typeof body.error === 'string' ? body.error : null
      const error = reason ? `${reason.charAt(0).toUpperCase()}${reason.slice(1)}.`.replace(/\.\.$/, '.')
        : options.httpError?.(status) ?? `Could not load this information (HTTP ${status}). Please retry.`
      return { data: null, error, status }
    }
    const result: Result<T> = options.decode ? await options.decode(response) : { data: await response.json() as T, error: null }
    return { ...result, status }
  } catch { return { data: null, error: options.message ?? message, status } }
}
