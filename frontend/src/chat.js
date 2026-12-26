import { ApiError } from './api.js'

const labels = {
  get_preferences: 'Checking your past orders',
  search_restaurants: 'Finding restaurants', get_menu: 'Checking the menu',
  add_to_cart: 'Adding a dish', view_cart: 'Reading your cart', update_cart: 'Updating your cart',
  preview_order: 'Reviewing your order', place_order: 'Submitting approval',
  track_order: 'Checking order status', cancel_order: 'Requesting cancellation',
}

export function applyEvent(turn, event, data) {
  if (event === 'order_preview') return { ...turn, preview: data }
  if (event === 'confirmation_required' && [1, 2].includes(data.stage)) {
    const { stage, total, expires_at } = data
    return { ...turn, approval: { stage, total, expires_at } }
  }
  if (event === 'order_placed' && data.order_id && data.total > 0) {
    return { ...turn, placed: { order_id: data.order_id, total: data.total } }
  }
  if (event === 'text_delta' && typeof data.text === 'string') {
    return { ...turn, text: turn.text + data.text }
  }
  // Dialogue and policy rejections already have a specific assistant reply.
  if (event === 'error' && ['request_rejected', 'action_denied', 'confirmation_required', 'repeat_call'].includes(data.code)) return turn
  if (event === 'error') return { ...turn, issue: 'Genie couldn’t complete part of this request.' }
  if (!Object.hasOwn(labels, data.name)) return turn
  if (event === 'tool_start') {
    const tool = { name: data.name, label: labels[data.name], outcome: 'Running' }
    return { ...turn, tools: [...turn.tools, tool] }
  }
  if (event === 'tool_result') {
    const outcome = data.outcome === 'success' ? 'Completed'
      : data.outcome === 'rejected' ? 'Rejected' : 'Unverified'
    const tools = turn.tools.map(tool => tool.name === data.name && tool.outcome === 'Running'
      ? { ...tool, outcome } : tool)
    return { ...turn, tools }
  }
  return turn
}

export async function streamChat(api, message, conversationId, signal, emit) {
  const response = await api.open('/api/chat/stream', {
    method: 'POST', stream: true, signal, body: { message, conversation_id: conversationId },
  })
  return readEvents(response, emit)
}

export async function readEvents(response, emit) {
  if (!response.headers.get('content-type')?.startsWith('text/event-stream') || !response.body) {
    throw new Error('Unexpected response')
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8', { fatal: true })
  let buffer = ''
  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) throw new Error('Incomplete stream')
      buffer += decoder.decode(value, { stream: true })
      const blocks = buffer.split(/\r?\n\r?\n/)
      buffer = blocks.pop()
      for (const block of blocks) {
        const lines = block.split(/\r?\n/)
        const event = lines.find(line => line.startsWith('event:'))?.slice(6).trim()
        if (!event) continue
        const data = JSON.parse(lines.filter(line => line.startsWith('data:'))
          .map(line => line.slice(5)).join('\n'))
        if (event === 'done') return
        emit(event, data)
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}

export function failureMessage(error) {
  if (error instanceof ApiError && error.status === 422) {
    return error.fields.message || 'Check your message and start a new conversation.'
  }
  const reason = error.name === 'AbortError' ? 'Stopped waiting for Genie.'
    : error instanceof ApiError ? error.message : 'The reply was interrupted.'
  return reason + ' Check your cart or orders before repeating a request.'
}

// Only style complete numbered replies from a successful catalogue lookup.
export function recommendationLines(text, tools) {
  const listed = tools.some(tool => tool.outcome === 'Completed' &&
    (tool.name === 'search_restaurants' || tool.name === 'get_menu'))
  if (!listed) return null
  const rows = text.split('\n')
  if (rows.length > 5 || !rows.every((row, i) =>
    row.startsWith((i + 1) + '. ') && / at .+ - Rs\. \d+( \(\d+ min\))?$/.test(row))) return null
  return rows
}
