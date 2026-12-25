import { test } from 'node:test'
import assert from 'node:assert/strict'
import { ApiError, createApiClient } from '../src/api.js'
import { formatDate, formatPrice } from '../src/format.js'

test('query lists, zero, false and optional parameters', async t => {
  const api = createApiClient({ baseUrl: 'https://api.example.com/' })
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url, 'https://api.example.com/api/restaurants?exclude_allergen=tree_nut&exclude_allergen=soy&open_only=false&min_rating=0')
    assert.equal(init.headers.Authorization, undefined)
    return Response.json([])
  })
  assert.deepEqual(await api.request('/api/restaurants', {
    query: { exclude_allergen: ['tree_nut', 'soy'], open_only: false, min_rating: 0, city: null },
  }), [])
})

test('sends JSON and the current credential, with explicit opt-out', async t => {
  const api = createApiClient({ getToken: () => 'test' })
  const mock = t.mock.method(globalThis, 'fetch', async () => Response.json({}))
  await api.request('/api/chat', { method: 'POST', body: { message: 'hello' } })
  const [path, options] = mock.mock.calls[0].arguments
  assert.equal(path, '/api/chat')
  assert.equal(options.headers.Authorization, 'Bearer test')
  assert.equal(options.body, '{"message":"hello"}')
  assert.equal(options.method, 'POST')
  assert.equal(options.redirect, 'error')
  await api.request('/health', { auth: false })
  assert.equal(mock.mock.calls[1].arguments[1].headers.Authorization, undefined)
  await assert.rejects(api.request('https://other.example.com/api/cart'), TypeError)
  assert.equal(mock.mock.callCount(), 2)
})

test('late unauthorized responses cannot expire a newer session', async t => {
  let token = 'old'
  const expired = t.mock.fn()
  const api = createApiClient({ getToken: () => token, onUnauthorized: expired })
  t.mock.method(globalThis, 'fetch', async () => {
    token = 'new'
    return Response.json({ detail: 'Unauthorized' }, { status: 401 })
  })
  await assert.rejects(api.request('/api/auth/me'), { status: 401 })
  await assert.rejects(api.request('/api/auth/login', { auth: false }), { status: 401 })
  assert.equal(expired.mock.callCount(), 0)
  await assert.rejects(api.request('/api/auth/me'), { status: 401 })
  assert.equal(expired.mock.callCount(), 1)
})

test('preserves validation fields and handles unresolved allergens', async t => {
  const details = [
    [{ loc: ['body', 'email'], msg: 'Invalid email' }],
    { code: 'unresolved_allergens', allergens: { nuts: 'ambiguous', sesame: 'unsupported' } },
  ]
  t.mock.method(globalThis, 'fetch', async () => Response.json({ detail: details.shift() }, { status: 422 }))
  const api = createApiClient()
  await assert.rejects(api.request('/api/auth/register'), { fields: { email: 'Invalid email' } })
  await assert.rejects(api.request('/api/dishes'), error =>
    error.code === 'unresolved_allergens' && error.message.includes('tree nuts') && error.message.includes('lacks data'))
})

test('handles non-JSON failures safely and never retries an uncertain mutation', async t => {
  const mock = t.mock.method(globalThis, 'fetch', async () => { throw new TypeError('internal details') })
  const api = createApiClient()
  await assert.rejects(api.request('/api/orders/place', { method: 'POST' }),
    e => e instanceof ApiError && !e.message.includes('internal details'))
  assert.equal(mock.mock.callCount(), 1)
  mock.mock.mockImplementation(async () => new Response('private details', { status: 500 }))
  await assert.rejects(api.request('/health'), e => e.status === 500 && !e.message.includes('private'))
  mock.mock.mockImplementation(async () => new Response('<html>'))
  await assert.rejects(api.request('/health'), /Unexpected server response/)
})

test('propagates cancellation and keeps streams unread', async t => {
  const controller = new AbortController()
  const api = createApiClient()
  t.mock.method(globalThis, 'fetch', async (_, init) => {
    init.signal?.throwIfAborted()
    assert.equal(init.headers.Accept, 'text/event-stream')
    return new Response('event: done')
  })
  controller.abort()
  await assert.rejects(api.request('/api/cart', { signal: controller.signal }), { name: 'AbortError' })
  const response = await api.open('/api/chat/stream', { stream: true, method: 'POST' })
  assert.equal(response.bodyUsed, false)
})

test('uses Indian currency grouping and local delivery time', () => {
  assert.match(formatPrice(150000), /₹1,50,000/)
  assert.match(formatDate('2026-12-25T19:00:00Z'), /26 Dec 2026/)
})
