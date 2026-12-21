const messages: Record<number, string> = {
  401: 'Сессия истекла или учётные данные неверны. Войдите снова.',
  403: 'Действие недоступно для текущего проекта или режима.',
  404: 'Запись недоступна или её ещё нет.',
  409: 'Состояние изменилось. Проверьте актуальные данные.',
  413: 'Превышен допустимый размер данных.',
  422: 'Сервер отклонил введённые данные. Проверьте поля и допустимые значения.',
  429: 'Слишком много запросов. Повторите позже.',
  503: 'Сервис временно недоступен. Повторите позже.',
}

export class ApiError extends Error {
  readonly status: number

  constructor(status: number) {
    super(messages[status] ?? 'Не удалось выполнить запрос. Повторите позже.')
    this.status = status
  }
}

export function csrf(cookie = document.cookie) {
  const match = cookie.split(';').map(part => part.trim()).find(part => part.startsWith('kontur_csrf='))
  try { return decodeURIComponent(match?.slice('kontur_csrf='.length) ?? '') } catch { return '' }
}

export async function api<T>(
  path: string, method = 'GET', body?: unknown, idempotencyKey?: string, signal?: AbortSignal,
): Promise<T> {
  const multipart = body instanceof FormData
  const response = await fetch(`/api/v1${path}`, {
    method, signal, credentials: 'same-origin', cache: 'no-store',
    headers: {
      ...(body === undefined || multipart ? {} : { 'Content-Type': 'application/json' }),
      ...(method === 'GET' ? {} : { 'X-CSRF-Token': csrf() }),
      ...(idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {}),
    },
    body: multipart ? body : body === undefined ? undefined : JSON.stringify(body),
  })
  // Error text is local. RFC 9457 responses may carry implementation details.
  if (!response.ok) {
    if (response.status===422 && path.endsWith('/prepare') && body && typeof body==='object' && 'reply' in body) {
      const problem=await response.json().catch(()=>null)
      if(typeof problem?.title==='string' && /^[А-ЯЁ]/.test(problem.title)) throw new Error(problem.title)
    }
    throw new ApiError(response.status)
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>
}
