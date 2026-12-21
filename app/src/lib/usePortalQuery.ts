import { useCallback, useEffect, useState } from 'react'
import { api, ApiError } from './portalApi'

type Result<T> = {
  path: string | null
  revision?: string
  data?: T
  loading: boolean
  error?: Error
  reconnecting?: boolean
}

export function usePortalQuery<T>(path: string | null, onError: (error: unknown) => void, active?: (data: T) => boolean, revision?: string) {
  const [result, setResult] = useState<Result<T>>({ path: null, loading: false })
  const [generation, setGeneration] = useState(0)
  const refresh = useCallback(() => setGeneration(value => value + 1), [])
  useEffect(() => {
    if (!path) return
    const model = path.includes('/workflows/model/') && path.endsWith('/view')
    const analysis = model || path.includes('/workflows/dialogue?') || path.includes('/workflows/project-analysis/')
    const recover = analysis || /\/versions\/[^/]+\/market$/.test(path)
    const scope = { path, revision }
    let started = performance.now()
    let workflow: string | undefined
    let retry = 1000
    let disposed = false
    let request: AbortController
    let timer: ReturnType<typeof setTimeout> | undefined
    const load = async () => {
      if (disposed) return
      request = new AbortController()
      const timeout = recover ? setTimeout(() => request.abort(), 30000) : undefined
      setResult(previous => previous.path === path && previous.revision === revision
        ? { ...previous, loading: true, error: undefined }
        : { ...scope, loading: true })
      try {
        const data = await api<T>(path, 'GET', undefined, undefined, request.signal)
        if (disposed) return
        if (model) {
          const view = data as { lab: boolean; id?: string; progress?: { state: string; steps: unknown[] } }
          if (typeof view?.lab !== 'boolean' || (workflow && !view.id) ||
            (view.id && (!view.progress?.state || !Array.isArray(view.progress.steps)))) {
            throw new SyntaxError('Неполный ответ сервера.')
          }
          if (workflow && workflow !== view.id) started = performance.now()
          workflow = view.id
        }
        retry = 1000
        const polling = active?.(data)
        const elapsed = performance.now() - started
        const expired = polling && elapsed >= (analysis ? 61 * 60_000 : 75_000)
        setResult({ ...scope, data, loading: false,
          error: expired && analysis ? new Error('Обновите статус задания') : undefined })
        if (polling && !expired) timer = setTimeout(load, model ? 700 : 5000)
      } catch (reason) {
        if (disposed) return
        const error = reason instanceof Error ? reason : new Error('Запрос не выполнен.')
        // WebKit can reject response.json() with a DOMException named SyntaxError.
        const transient = error instanceof ApiError
          ? error.status >= 500 || error.status === 408 || error.status === 429
          : request.signal.aborted || error instanceof TypeError ||
            ['SyntaxError', 'NetworkError', 'TimeoutError', 'AbortError'].includes(error.name)
        const reconnecting = recover && transient
        const denied = error instanceof ApiError && [401, 403, 404, 410].includes(error.status)
        setResult(previous => ({
          ...scope, loading: false, error, reconnecting,
          data: !denied && (transient || !recover) && previous.path === path && previous.revision === revision
            ? previous.data : undefined,
        }))
        if (reconnecting) {
          timer = setTimeout(load, retry)
          retry = Math.min(15000, retry * 2)
        } else onError(error)
      } finally {
        clearTimeout(timeout)
      }
    }
    void load()
    return () => { disposed = true; request.abort(); clearTimeout(timer) }
  }, [path, generation, onError, active, revision])
  return {
    ...(result.path === path && result.revision === revision ? result : { loading: !!path, data: undefined, error: undefined, reconnecting: false }),
    refresh,
  }
}
