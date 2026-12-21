import assert from 'node:assert/strict'
import { test } from 'node:test'
import { uuidV4 } from '../src/lib/uuid.ts'

test('uses the native UUID generator when available', t => {
  const id = 'aabbccdd-eeff-4000-8000-0123456789ab'
  const native = t.mock.method(globalThis.crypto, 'randomUUID', () => id)
  assert.equal(uuidV4(), id)
  assert.equal(native.mock.callCount(), 1)
})

test('HTTP fallback uses fresh random bytes and sets the UUID v4 version and variant bits', t => {
  const crypto = globalThis.crypto
  Object.defineProperty(crypto, 'randomUUID', { configurable: true, value: undefined })
  t.after(() => { delete crypto.randomUUID })
  const values = [0, 255]
  t.mock.method(crypto, 'getRandomValues', bytes => {
    assert.ok(bytes instanceof Uint8Array)
    assert.equal(bytes.length, 16)
    return bytes.fill(values.shift())
  })
  assert.equal(uuidV4(), '00000000-0000-4000-8000-000000000000')
  assert.equal(uuidV4(), 'ffffffff-ffff-4fff-bfff-ffffffffffff')
  assert.equal(values.length, 0)
})
