import { readEvents } from './chat.js'
import { activeOrder, stages } from './orders.js'

export function activeIds(history) {
  return history.filter(activeOrder).map(order => order.order_id)
}

// One stream per active order. A reconnect starts with a fresh server snapshot.
export function followOrder(api, id, notify, interrupted) {
  const controller = new AbortController()
  const { signal } = controller
  let last
  let timer
  let delay = 1000

  async function connect() {
    try {
      const response = await api.open('/api/orders/' + id + '/events', { stream: true, signal })
      await readEvents(response, (event, data) => {
        if (signal.aborted || event !== 'order_status' || data.order_id !== id) return
        if (![...stages, 'CANCELLED'].includes(data.status) || !Number.isFinite(Date.parse(data.observed_at))) return
        delay = 1000
        interrupted(false)
        if (last === data.status) return
        last = data.status
        notify(data)
      })
    } catch (error) {
      if (signal.aborted || [401, 403, 404].includes(error.status)) return
    }
    if (!signal.aborted && last !== 'DELIVERED' && last !== 'CANCELLED') {
      interrupted(true)
      timer = setTimeout(connect, delay)
      delay = Math.min(delay * 2, 15000)
    }
  }
  connect()
  return () => {
    clearTimeout(timer)
    controller.abort()
  }
}
