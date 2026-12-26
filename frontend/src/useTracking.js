import { useCallback, useEffect, useRef, useState } from 'react'
import { activeIds, followOrder } from './tracking.js'
import { activeOrder } from './orders.js'

export function useTracking(api, userId) {
  const [updates, setUpdates] = useState([])
  const [offline, setOffline] = useState([])
  const streams = useRef(new Map())

  const track = useCallback(id => {
    if (!userId || streams.current.has(id)) return
    const stop = followOrder(api, id, update => {
      setUpdates(rows => [...rows.filter(row => row.order_id !== id), update].slice(-12))
      if (!activeOrder(update)) streams.current.delete(id)
    }, lost => setOffline(ids => lost ? [...new Set([...ids, id])] : ids.filter(n => n !== id)))
    streams.current.set(id, stop)
  }, [api, userId])

  useEffect(() => {
    if (!userId) return
    const controller = new AbortController()
    const { signal } = controller
    const connections = streams.current
    let retry
    async function restore() {
      try {
        const history = await api.request('/api/orders', { signal })
        if (!signal.aborted) activeIds(history).forEach(track)
      } catch (error) {
        if (!signal.aborted && error.status !== 401) retry = setTimeout(restore, 5000)
      }
    }
    restore()
    return () => {
      clearTimeout(retry)
      controller.abort()
      connections.forEach(stop => stop())
      connections.clear()
    }
  }, [api, userId, track])

  function clearFinished() {
    setUpdates(rows => rows.filter(activeOrder))
  }
  return { track, updates, offline, clearFinished }
}
