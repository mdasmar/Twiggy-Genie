import test from 'node:test'
import assert from 'node:assert/strict'
import { activeIds, followOrder } from '../src/tracking.js'

function stream(statuses, done = true) {
  let text = statuses.map(status => 'event: order_status\ndata: ' + JSON.stringify({
    order_id: 4, status, observed_at: '2026-01-02T04:00:00Z',
  }) + '\n\n').join(': heartbeat\n\n')
  if (done) text += 'event: done\ndata: {}\n\n'
  return new Response(text, { headers: { 'content-type': 'text/event-stream' } })
}

test('refresh restores active orders only', () => {
  assert.deepEqual(activeIds(['PLACED', 'ACCEPTED', 'DELIVERED', 'CANCELLED', 'OUT_FOR_DELIVERY']
    .map((status, order_id) => ({ order_id, status }))), [0, 1, 4])
})

test('interruption reconnects without duplicate notifications and stops on delivery', async () => {
  const statuses = []
  let attempts = 0
  const api = { async open(path, options) {
    assert.equal(path, '/api/orders/4/events')
    assert.equal(options.stream, true)
    attempts++
    return attempts === 1 ? stream(['PLACED', 'PLACED'], false)
      : stream(['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED'])
  } }
  const stop = followOrder(api, 4, e => statuses.push(e.status), () => {})
  await new Promise(resolve => setTimeout(resolve, 2200))
  stop()
  assert.equal(attempts, 2)
  assert.deepEqual(statuses, ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED'])
})

test('cancelled order closes without retrying', async () => {
  let lost = false
  const statuses = []
  const stop = followOrder({ open: async () => stream(['CANCELLED']) }, 4,
    e => statuses.push(e.status), value => { lost ||= value })
  await new Promise(resolve => setImmediate(resolve))
  stop()
  assert.deepEqual(statuses, ['CANCELLED'])
  assert.equal(lost, false)
})

test('unmount aborts connection and ignores late responses', async () => {
  let signal
  const updates = []
  const stop = followOrder({ open: async (_, options) => {
    signal = options.signal
    return stream(['ACCEPTED'])
  } }, 4, e => updates.push(e), () => {})
  stop()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(signal.aborted, true)
  assert.deepEqual(updates, [])
})
