import test from 'node:test'
import assert from 'node:assert/strict'
import { activeOrder, approvalMessage, canCancel, placementBody, stages } from '../src/orders.js'
import { applyEvent } from '../src/chat.js'

const preview = {
  confirmation_id: 'first', total: 2058, requires_additional_confirmation: true,
  expires_at: new Date(Date.now() + 300000).toISOString(),
}
const second = { ...preview, status: 'ADDITIONAL_CONFIRMATION_REQUIRED', second_confirmation_id: 'second' }

test('manual checkout submits only references for the approved stage', () => {
  assert.deepEqual(placementBody(preview), { confirmation_id: 'first' })
  assert.deepEqual(placementBody(preview, second), { confirmation_id: 'first', second_confirmation_id: 'second' })
  assert.throws(() => placementBody({ ...preview, requires_additional_confirmation: false }, second))
})

test('expired, changed and repeated references fail closed', () => {
  assert.throws(() => placementBody({ ...preview, expires_at: new Date(0).toISOString() }))
  for (const change of [{ total: 1 }, { confirmation_id: 'other' }, { expires_at: 'invalid' },
    { second_confirmation_id: 'first' }, { second_confirmation_id: null }, { status: 'PLACED' }]) {
    assert.throws(() => placementBody(preview, { ...second, ...change }))
  }
})

test('Genie uses separate messages and public approval fields', () => {
  const { approval } = applyEvent({}, 'confirmation_required', { ...second, stage: 2 })
  assert.deepEqual(approval, { stage: 2, total: 2058, expires_at: preview.expires_at })
  assert.equal(approvalMessage(1), 'yes')
  assert.equal(approvalMessage(approval.stage), 'confirm again')
  assert.throws(() => approvalMessage(0))
  assert.equal(applyEvent({}, 'text_delta', { text: 'Order placed' }).placed, undefined)
  assert.deepEqual(applyEvent({}, 'order_placed', { order_id: 3, total: 300 }).placed, { order_id: 3, total: 300 })
})

test('status controls stop polling terminal orders and restrict cancellation', () => {
  assert.deepEqual(stages.filter(canCancel), ['PLACED', 'ACCEPTED'])
  assert.equal(canCancel('CANCELLED'), false)
  for (const status of ['CANCELLED', 'DELIVERED', 'UNKNOWN']) assert.equal(activeOrder({ status }), false)
  assert.equal(activeOrder({ status: 'OUT_FOR_DELIVERY' }), true)
})
