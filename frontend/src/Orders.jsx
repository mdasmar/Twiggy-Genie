import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Check, ReceiptText } from 'lucide-react'
import { Receipt } from './Checkout.jsx'
import { formatDate, formatPrice } from './format.js'
import { activeOrder, canCancel, stages } from './orders.js'
import { useSession } from './session.jsx'

function Details({ id }) {
  const { api } = useSession()
  const [order, setOrder] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    api.request('/api/orders/' + id, { signal: controller.signal })
      .then(setOrder).catch(err => { if (!controller.signal.aborted) setError(err.message) })
    return () => controller.abort()
  }, [api, id])
  if (error) return <p role="alert">{error}</p>
  return order ? <Receipt order={order} /> : <p role="status">Loading receipt…</p>
}

function Progress({ status }) {
  if (status === 'CANCELLED') return <strong className="cancelled">Cancelled</strong>
  const current = stages.indexOf(status)
  return <ol className="progress" aria-label="Order progress">
    {stages.map((stage, index) => <li key={stage} className={index <= current ? 'reached' : ''}
      aria-current={stage === status ? 'step' : undefined}>
      <span>{index <= current && <Check size={13} />}</span>
      {stage.replaceAll('_', ' ').toLowerCase()}
    </li>)}
  </ol>
}

export default function Orders() {
  const { api } = useSession()
  const [orders, setOrders] = useState(null)
  const [expanded, setExpanded] = useState(null)
  const [confirm, setConfirm] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const request = useRef(null)

  useEffect(() => {
    if (busy) return
    const controller = new AbortController()
    request.current = controller
    const signal = controller.signal
    let timer
    async function load() {
      try {
        const rows = await api.request('/api/orders', { signal })
        if (signal.aborted) return
        setOrders(rows)
        if (rows.some(activeOrder)) timer = setTimeout(load, 10000)
      } catch (err) {
        if (!signal.aborted) setError(err.message)
      }
    }
    load()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [api, busy, retry])

  async function cancel(id) {
    if (busy || confirm !== id) return
    request.current?.abort()
    setBusy(true)
    setError('')
    setConfirm(null)
    try {
      const result = await api.request('/api/orders/' + id + '/cancel', { method: 'POST' })
      setOrders(rows => rows.map(row => row.order_id === id ? result : row))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return <section className="history">
    <div className="spread"><h2>Order history</h2>
      <button className="action" disabled={busy} onClick={() => { setError(''); setRetry(n => n + 1) }}>Refresh</button>
    </div>
    {error && <p role="alert">{error}</p>}
    {!orders && !error && <p role="status">Loading orders…</p>}
    {orders?.length === 0 && <div className="empty">
      <ReceiptText size={36} /><h3>No orders yet</h3>
      <Link className="action" to="/discover">Explore restaurants</Link>
    </div>}
    {orders?.map(order => {
      const id = order.order_id
      return <article key={id}>
        <div className="spread"><h3>{order.restaurant_name}</h3><strong>{formatPrice(order.total)}</strong></div>
        <small>Order #{id} · {formatDate(order.placed_at)} IST</small>
        <Progress status={order.status} />
        {expanded === id && <Details id={id} />}
        <div className="spread">
          <button className="action" aria-expanded={expanded === id}
            onClick={() => setExpanded(expanded === id ? null : id)}>
            {expanded === id ? 'Hide receipt' : 'View receipt'}
          </button>
          {canCancel(order.status) && (confirm === id ? <>
            <button onClick={() => setConfirm(null)}>Keep order</button>
            <button className="cancelled" onClick={() => cancel(id)}>Confirm cancellation</button>
          </> : <button className="cancelled" disabled={busy} onClick={() => setConfirm(id)}>Cancel order</button>)}
        </div>
      </article>
    })}
  </section>
}
