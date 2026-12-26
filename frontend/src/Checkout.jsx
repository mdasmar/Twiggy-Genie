import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Clock, MapPin } from 'lucide-react'
import { formatPrice } from './format.js'
import { placementBody } from './orders.js'
import './orders.css'

export function Receipt({ order }) {
  const { delivery } = order
  return <div className="receipt">
    <strong>{order.restaurant_name}</strong>
    {order.items.map((item, index) => <div className="spread" key={index}>
      <span>{item.quantity} × {item.dish_name} · {formatPrice(item.unit_price)} each</span>
      <b>{formatPrice(item.subtotal)}</b>
    </div>)}
    <strong className="spread">Total <span>{formatPrice(order.total)}</span></strong>
    <p><MapPin size={16} />{[delivery.address, delivery.city].filter(Boolean).join(', ')}</p>
    <p><Clock size={16} />Estimated delivery · {delivery.eta_minutes} min</p>
  </div>
}

export function Approval({ stage, total, expires_at, disabled, accept, reject, stale }) {
  const deadline = Date.parse(expires_at)
  const [expired, setExpired] = useState(false)
  useEffect(() => {
    const timer = setTimeout(() => setExpired(true), Math.max(0, deadline - Date.now()))
    return () => clearTimeout(timer)
  }, [deadline])
  if (stale || expired || !(deadline > Date.now())) {
    return <p role="status">{stale ? 'Checkout details changed.' : 'Preview expired.'} Request a fresh preview.</p>
  }
  return <div className="approval">
    <strong>{stage === 2 ? 'Second approval required' : 'Review before ordering'} · {formatPrice(total)}</strong>
    <small>Valid until {new Date(deadline).toLocaleTimeString('en-IN')}</small>
    <div className="spread">
      <button className="primary" disabled={disabled} onClick={() => {
        if (deadline > Date.now()) accept()
        else setExpired(true)
      }}>{stage === 2 ? 'Confirm again' : 'Confirm order'}</button>
      <button className="action" disabled={disabled} onClick={reject}>No thanks</button>
    </div>
  </div>
}

export function Placed({ order, close }) {
  return <div className="placed" role="status">
    <strong>Order #{order.order_id} placed · {formatPrice(order.total)}</strong>
    <Link className="action" to="/orders" onClick={close}>Track order</Link>
  </div>
}

export default function Checkout({ api, snapshot, stale, refresh, onPlaced, close }) {
  const dialog = useRef(null)
  const submitting = useRef(false)
  const [second, setSecond] = useState(null)
  const [placed, setPlaced] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    const node = dialog.current
    node.showModal()
    return () => node.close()
  }, [])

  async function approve() {
    if (stale || submitting.current || placed || error) return
    submitting.current = true
    setBusy(true)
    try {
      const result = await api.request('/api/orders/place', {
        method: 'POST', body: placementBody(snapshot, second),
      })
      if (!second && result.status === 'ADDITIONAL_CONFIRMATION_REQUIRED') {
        placementBody(snapshot, result)
        setSecond(result)
        return
      }
      if (result.status !== 'PLACED' || !result.order_id || result.total !== snapshot.total) {
        throw new Error('Unexpected order response.')
      }
      setPlaced(result)
      onPlaced(result.order_id)
    } catch (err) {
      setError(err.message + ' Check your orders before starting another checkout.')
      refresh()
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  return <dialog className="checkout" ref={dialog} aria-label="Review order"
    onCancel={e => { e.preventDefault(); if (!busy) close() }}>
    <h2>{placed ? 'Order confirmed' : 'Review your order'}</h2>
    <Receipt order={snapshot} />
    {placed ? <Placed order={placed} close={close} /> : error ? <p role="alert">{error}</p> : <>
      {snapshot.requires_additional_confirmation && !second && <p>Two separate approvals are required.</p>}
      <Approval key={second ? 2 : 1} stage={second ? 2 : 1} total={snapshot.total}
        expires_at={snapshot.expires_at} stale={stale} disabled={busy} accept={approve} reject={close} />
    </>}
    <button className="dismiss" disabled={busy} onClick={close}>{busy ? 'Submitting…' : 'Close'}</button>
  </dialog>
}
