import assert from 'node:assert/strict'
import { test, mock } from 'node:test'
import { ApiError, api, csrf } from '../src/lib/portalApi.ts'

test('CSRF decodes only the designated cookie', () => {
  assert.equal(csrf('other=a; kontur_csrf=a%3Db; tail=c'), 'a=b')
  assert.equal(csrf('kontur_csrf=%zz'), '')
})

test('JSON and multipart use cookies, no cache and an idempotency key', async () => {
  Object.defineProperty(globalThis, 'document', { value: { cookie: 'kontur_csrf=sample' }, configurable: true })
  const fetch = mock.method(globalThis, 'fetch', async () => new Response(null, { status: 204 }))
  try {
    await api('/test', 'POST', { value: 0 }, 'fixture')
    const [url, request] = fetch.mock.calls[0].arguments
    assert.equal(url, '/api/v1/test')
    assert.equal(request.credentials, 'same-origin')
    assert.equal(request.cache, 'no-store')
    assert.equal(request.headers['X-CSRF-Token'], 'sample')
    assert.equal(request.headers['Idempotency-Key'], 'fixture')
    assert.equal(request.body, '{"value":0}')
    const body = new FormData()
    body.append('files', new Blob(['fixture']), 'test.txt')
    await api('/test', 'POST', body)
    const multipart = fetch.mock.calls[1].arguments[1]
    assert.equal(multipart.body, body)
    assert.equal(multipart.headers['Content-Type'], undefined)
  } finally { fetch.mock.restore() }
})

test('server error contents are not surfaced to users', async () => {
  const fetch = mock.method(globalThis, 'fetch', async () =>
    new Response('{"detail":"PRIVATE_TRACE"}', { status: 503, headers: { 'Content-Type': 'application/problem+json' } }))
  try {
    await assert.rejects(api('/test'), error => error instanceof ApiError
      && error.status === 503 && !error.message.includes('PRIVATE_TRACE'))
  } finally { fetch.mock.restore() }
})

test('administrative changes surface each rejection without retries', async () => {
  Object.defineProperty(globalThis, 'document', { value: { cookie: 'kontur_csrf=sample' }, configurable: true })
  const codes = [401, 403, 404, 409, 422, 429, 503]
  let index = 0
  const fetch = mock.method(globalThis, 'fetch', async () =>
    new Response('{"detail":"PRIVATE_REQUEST"}', { status: codes[index++] }))
  try {
    for (const status of codes) {
      await assert.rejects(api('/admin/ai/budget', 'POST', { rub: '0.123456789012' }),
        error => error instanceof ApiError && error.status === status && !error.message.includes('PRIVATE_REQUEST'))
    }
    assert.equal(fetch.mock.callCount(), codes.length)
    assert.equal(fetch.mock.calls[0].arguments[1].body, '{"rub":"0.123456789012"}')
  } finally { fetch.mock.restore() }
})
