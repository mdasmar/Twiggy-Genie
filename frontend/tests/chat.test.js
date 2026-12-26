import { test } from 'node:test'
import assert from 'node:assert/strict'
import { recommendationLines, applyEvent, streamChat, failureMessage } from '../src/chat.js'

function response(chunks) {
  return new Response(new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(chunk)
      controller.close()
    },
  }), { headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } })
}

const frame = (event, data) => 'event: ' + event + '\r\ndata: ' + JSON.stringify(data) + '\r\n\r\n'
const encode = text => new TextEncoder().encode(text)

test('posts the conversation and decodes fragmented and combined SSE events', async () => {
  const bytes = encode(frame('message_start', {}) + frame('text_delta', { text: '₹300' })
    + frame('text_delta', { text: ' for two' }) + frame('done', { metrics: {} }))
  const signal = new AbortController().signal
  for (const chunks of [[bytes], Array.from(bytes, b => Uint8Array.of(b))]) {
    let turn = { text: '', tools: [] }
    const api = { open(path, options) {
      assert.equal(path, '/api/chat/stream')
      assert.deepEqual(options, { method: 'POST', stream: true, signal,
        body: { conversation_id: 'meal', message: 'total?' } })
      return response(chunks)
    } }
    await streamChat(api, 'total?', 'meal', signal, (event, data) => {
      turn = applyEvent(turn, event, data)
    })
    assert.equal(turn.text, '₹300 for two')
  }
})

test('interrupted or malformed streams fail without retry', async () => {
  for (const chunk of ['event: text_delta\ndata: invalid\n\n', frame('message_start', {})]) {
    let calls = 0
    const api = { open() { calls++; return response([encode(chunk)]) } }
    await assert.rejects(streamChat(api, 'yes', 'meal', undefined, () => {}))
    assert.equal(calls, 1)
  }
})

test('tool activity exposes only known labels and outcomes', () => {
  const initial = { text: '', tools: [] }
  const tool = { name: 'preview_order', label: 'private', confirmation_id: 'private' }
  const started = applyEvent(initial, 'tool_start', tool)
  const result = applyEvent(started, 'tool_result', { ...tool, outcome: 'rejected' })
  assert.equal(result.tools[0].outcome, 'Rejected')
  assert.equal(JSON.stringify(result).includes('private'), false)
  assert.equal(applyEvent(initial, 'tool_start', { name: 'other' }), initial)
  assert.equal(applyEvent(initial, 'error', { code: 'private' }).issue.includes('private'), false)
  assert.match(failureMessage(new DOMException('private', 'AbortError')), /Stopped/)
})

test('recommendation cards preserve verified response order and fall back on unexpected text', () => {
  const menu = [{ name: 'get_menu', outcome: 'Completed' }]
  const rows = ['1. Dosa at Sample - Rs. 343 (40 min)', '2. Rice at Sample - Rs. 90']
  assert.deepEqual(recommendationLines(rows.join('\n'), menu), rows)
  assert.equal(recommendationLines(rows[0], []), null)
  assert.equal(recommendationLines(rows[1], menu), null)
  assert.equal(recommendationLines('1. 2 x Dosa - Rs. 686', menu), null)
})

test('dialogue rejections keep the reply without masking technical failures', () => {
  const turn = { text: 'Which dish?', tools: [] }
  for (const code of ['request_rejected', 'action_denied', 'confirmation_required', 'repeat_call']) {
    assert.equal(applyEvent(turn, 'error', { code }), turn)
  }
  for (const code of ['timeout', 'mcp_unavailable', 'rate_limit', 'configuration']) {
    assert.ok(applyEvent(turn, 'error', { code }).issue)
  }
})
