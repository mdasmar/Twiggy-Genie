import { useEffect, useState } from 'react'
import { ChefHat, Plus, Search, Star, Utensils } from 'lucide-react'
import { useSession } from './session.jsx'
import { diets } from './profile.js'
import { formatPrice } from './format.js'
import { matchesDish, restaurantQuery } from './shop.js'
import './shop.css'

const defaults = { open_only: true }
const kinds = { veg: 'Vegetarian', nonveg: 'Non-vegetarian', egg: 'Egg' }

function Menu({ restaurant, query, shop }) {
  const { api, profile } = useSession()
  const [menu, setMenu] = useState(null)
  const [error, setError] = useState('')
  const { cart, busy, refresh } = shop
  const { dish_name, diet, spicy_only, budget, under, max_eta_minutes } = query
  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    const request = dish_name
      ? api.request('/api/dishes', { signal, query: { name: dish_name, diet, spicy_only, budget, under, max_eta_minutes } })
      : api.request('/api/restaurants/' + encodeURIComponent(restaurant.id) + '/menu', { signal })
    request.then(rows => {
      if (!signal.aborted) setMenu(rows.filter(d => d.restaurant_id === restaurant.id))
    }).catch(err => { if (!signal.aborted) setError(err.message) })
    return () => controller.abort()
  }, [api, restaurant.id, dish_name, diet, spicy_only, budget, under, max_eta_minutes])

  if (error) return <p role="alert">{error}</p>
  if (!menu) return <p role="status">Loading menu…</p>
  const dishes = menu.filter(d => matchesDish(d, query, cart.current_budget ?? profile.default_budget, cart.budget_under))
  if (!dishes.length) return <p>No matching dishes. Try a different search.</p>
  return <div className="menu-list">
    <small>Allergen records can be incomplete. Check with the restaurant if unsure.</small>
    {max_eta_minutes && !dish_name && <p>The time filter matches restaurants with at least one qualifying dish. Search by dish for individual delivery estimates.</p>}
    {dishes.map(d => <article className="line" key={d.id}>
      <div className="spread"><strong>{d.name}</strong><b>{formatPrice(d.price)}</b></div>
      <p>{kinds[d.veg_type]}{d.jain_friendly && ' · Jain-friendly'} · Spice {d.spice_level ? d.spice_level + '/5' : 'unspecified'}</p>
      <p>{d.allergens.length ? 'Contains ' + d.allergens.join(', ').replaceAll('_', ' ') : 'No allergens recorded'}</p>
      <div className="spread">
        <small>{d.prep_minutes} min prep{d.eta_minutes != null && ' · ' + d.eta_minutes + ' min delivery'}</small>
        <button className="action" disabled={busy || !restaurant.is_open} aria-label={'Add ' + d.name}
          onClick={() => refresh('/items', 'POST', { dish_id: d.id, quantity: 1 })}>
          <Plus size={16} /> Add
        </button>
      </div>
    </article>)}
  </div>
}

export default function Discover({ shop }) {
  const { profile, api } = useSession()
  const { cart } = shop
  const [filters, setFilters] = useState(defaults)
  const [results, setResults] = useState(null)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState(null)
  const query = cart && restaurantQuery(filters, profile, cart)
  const restrictions = JSON.stringify([cart?.current_allergens, cart?.current_budget, cart?.budget_under])

  useEffect(() => {
    if (!query) return
    const controller = new AbortController()
    const signal = controller.signal
    setResults(null)
    setError('')
    setSelected(null)
    api.request('/api/restaurants', { query, signal })
      .then(rows => { if (!signal.aborted) setResults(rows) })
      .catch(err => { if (!signal.aborted) setError(err.message) })
    return () => controller.abort()
  }, [filters, profile, api, restrictions])

  function search(event) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const next = {}
    for (const [key, value] of data) {
      if (value.trim()) next[key] = value === 'on' ? true : value.trim()
    }
    setFilters(next)
  }

  return <section className="discover">
    <h2>Explore {profile.city}</h2>
    <p>Menus reflect your diet and recorded restrictions.</p>
    <form className="filters" onSubmit={search} onReset={() => setFilters({ ...defaults })}>
      <label>Dish<input name="dish_name" placeholder="Search dishes" /></label>
      <label>Cuisine<input name="cuisine" placeholder="Exact cuisine" /></label>
      <label>Diet<select name="diet">
        <option value="">My profile</option>
        {Object.entries(diets).map(([key, value]) => <option key={key} value={key}>{value}</option>)}
      </select></label>
      <label>Min. rating<input type="number" name="min_rating" min="0" max="5" step="0.1" placeholder="Out of 5" /></label>
      <label>Price (₹)<input type="number" min="1" name="budget" placeholder="Max per dish" /></label>
      <label>Delivery (min)<input type="number" min="1" name="max_eta_minutes" placeholder="Max time" disabled={profile.lat == null} /></label>
      {profile.lat == null && <small>Add coordinates to your profile to filter by delivery time.</small>}
      <label><input type="checkbox" name="open_only" defaultChecked /> Open now</label>
      <label><input type="checkbox" name="spicy_only" /> Spicy (4–5)</label>
      <label><input type="checkbox" name="under" /> Strictly under</label>
      <button className="primary" disabled={!cart}><Search size={17} /> Search</button>
      <button type="reset">Reset</button>
    </form>
    <div className="feedback" role="status">
      {shop.error || error || (!cart || !results ? 'Loading restaurants…' :
        results.length ? results.length + ' restaurants · Cart ' + formatPrice(cart.total)
          : 'No matches. Try another dish or reset your filters.')}
    </div>
    {!results && !shop.error && !error && <div className="loading-places" aria-hidden="true">
      <div /><div /><div />
    </div>}
    {cart && results?.map(row => <div key={row.id} className="place">
      <button className="place-head" aria-expanded={selected === row.id}
        onClick={() => setSelected(selected === row.id ? null : row.id)}>
        <span className="tile coral">{row.is_open ? <ChefHat /> : <Utensils />}</span>
        <span><strong>{row.name}</strong><small>{row.cuisine} · {row.city} · {row.is_open ? 'Open' : 'Closed'}</small></span>
        <span className="rating"><Star size={14} fill="currentColor" /> {row.rating}</span>
        <span className="menu-link">{selected === row.id ? 'Close' : 'Menu'}</span>
      </button>
      {selected === row.id && <Menu restaurant={row} query={query} shop={shop} />}
    </div>)}
  </section>
}
