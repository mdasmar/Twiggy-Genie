import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Minus, Plus, Trash2 } from 'lucide-react'
import { formatPrice } from './format.js'
import { allergens } from './profile.js'
import { restrictionPatch } from './shop.js'
import { useSession } from './session.jsx'

export function useCart(api, profile) {
  const [cart, setCart] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const current = useRef(null)
  const writing = useRef(false)

  async function refresh(path, method, body) {
    if (!profile || writing.current) return
    current.current?.abort()
    const controller = new AbortController()
    current.current = controller
    const signal = controller.signal
    writing.current = Boolean(method)
    setBusy(true)
    setError('')
    try {
      if (method) await api.request('/api/cart' + path, { method, body, signal })
      const view = await api.request('/api/cart/view', { signal })
      if (!signal.aborted) setCart(view)
      return true
    } catch (err) {
      if (signal.aborted) return
      if (!method || !err.status || err.status >= 500) setCart(null)
      setError(err.message)
      return false
    } finally {
      if (current.current === controller) {
        writing.current = false
        setBusy(false)
      }
    }
  }

  useEffect(() => {
    refresh()
    const focus = () => refresh()
    window.addEventListener('focus', focus)
    return () => window.removeEventListener('focus', focus)
  }, [profile, api])
  useEffect(() => () => current.current?.abort(), [])
  return { cart, busy, error, refresh }
}

function Restrictions({ cart, refresh, disabled }) {
  const options = new Set([...Object.keys(allergens), ...cart.current_allergens])
  return <details className="limits">
    <summary>Order preferences</summary>
    <form key={cart.revision} onSubmit={e => {
      e.preventDefault()
      const body = restrictionPatch(new FormData(e.currentTarget), cart)
      if (Object.keys(body).length) refresh('/restrictions', 'PATCH', body)
    }}>
      <fieldset disabled={disabled}>
        <label>Budget for this order (₹)
          <input type="number" name="amount" min="1" max="2147483647" placeholder="Use profile budget"
            defaultValue={cart.current_budget ?? ''} />
        </label>
        <label><input type="checkbox" name="under" defaultChecked={cart.budget_under} /> Strictly under</label>
        <strong>Additional allergens to avoid</strong>
        {[...options].map(key => <label key={key}>
          <input type="checkbox" name="allergens" value={key} defaultChecked={cart.current_allergens.includes(key)} />
          {' '}{allergens[key] ?? key}
        </label>)}
        <button className="primary">Apply to order</button>
      </fieldset>
    </form>
  </details>
}

export default function Basket({ shop, onClose }) {
  const { api, profile } = useSession()
  const { cart, refresh, busy, error } = shop
  const [restaurant, setRestaurant] = useState(null)
  const [choices, setChoices] = useState([])
  const [menuError, setMenuError] = useState('')
  const [clear, setClear] = useState(false)
  const id = cart?.restaurant_id
  useEffect(() => {
    setClear(false)
    setChoices([])
    setMenuError('')
    if (!id) return
    const controller = new AbortController()
    const path = '/api/restaurants/' + encodeURIComponent(id)
    const options = { signal: controller.signal }
    api.request(path, options).then(setRestaurant).catch(() => setRestaurant(null))
    api.request(path + '/menu', options).then(setChoices).catch(err => {
      if (!options.signal.aborted) setMenuError(err.message)
    })
    return () => controller.abort()
  }, [api, profile, id, cart?.current_allergens.join(',')])

  if (!cart) return <div className="basket" role="status">{error || 'Loading your cart…'}
    {error && <button className="action" onClick={() => refresh()}>Reload cart</button>}
  </div>
  const limit = cart.current_budget ?? profile.default_budget
  return <div className="basket">
    <p>Deliver to <strong>{profile.city}</strong></p>
    <Link to="/profile" onClick={onClose}>{profile.address || 'Add an address'}</Link>
    {id ? <h3>{restaurant?.id === id ? restaurant.name : id}</h3> : <h3>Your cart is empty</h3>}
    {!id && <Link className="action" to="/discover" onClick={onClose}>Browse restaurants</Link>}
    {cart.items.map(item => {
      const path = '/items/' + encodeURIComponent(item.dish_id)
      const change = quantity => refresh(path, 'PATCH', { quantity })
      return <div key={item.dish_id} className="line">
        <div className="spread"><strong>{item.dish_name}</strong>{formatPrice(item.subtotal)}</div>
        <div className="spread">
          <small>{formatPrice(item.unit_price)} each</small>
          <div className="stepper">
            <button disabled={busy || item.quantity === 1} aria-label={'Decrease ' + item.dish_name}
              onClick={() => change(item.quantity - 1)}><Minus size={16} /></button>
            {item.quantity}
            <button disabled={busy} aria-label={'Increase ' + item.dish_name}
              onClick={() => change(item.quantity + 1)}><Plus size={16} /></button>
            <button disabled={busy} aria-label={'Remove ' + item.dish_name}
              onClick={() => refresh(path, 'DELETE')}><Trash2 size={16} /></button>
          </div>
        </div>
        {choices.length > 1 && <select value="" disabled={busy} aria-label={'Replace ' + item.dish_name}
          onChange={e => refresh(path + '/replace', 'POST', { replacement_dish_id: e.target.value })}>
          <option value="" disabled>Replace with…</option>
          {choices.filter(d => d.id !== item.dish_id).map(d =>
            <option key={d.id} value={d.id}>{d.name} · {formatPrice(d.price)}</option>)}
        </select>}
      </div>
    })}
    {menuError && <small>Replacements unavailable. {menuError}</small>}
    <strong className="spread" aria-live="polite">Subtotal <span>{formatPrice(cart.total)}</span></strong>
    <p>{limit == null ? 'No budget set' : 'Budget · ' + (cart.budget_under ? 'under ' : 'up to ') + formatPrice(limit)}</p>
    {!!cart.current_allergens.length && <p>Also avoiding {cart.current_allergens.join(', ')}</p>}
    {error && <p role="alert" className="issue">{error}</p>}
    {shop.reviewError && <p role="alert" className="issue">{shop.reviewError}</p>}
    {!!cart.items.length && <button className="primary" disabled={busy} onClick={shop.review}>
      {shop.reviewing ? 'Checking order…' : 'Review order'}
    </button>}
    <Restrictions cart={cart} refresh={refresh} disabled={busy} />
    {!!cart.items.length && <div className="spread">
      <button disabled={busy} className="action" onClick={() => {
        if (clear) refresh('', 'DELETE')
        setClear(!clear)
      }}>{clear ? 'Confirm clear' : 'Clear cart'}</button>
      {clear && <button onClick={() => setClear(false)}>Keep items</button>}
    </div>}
  </div>
}
