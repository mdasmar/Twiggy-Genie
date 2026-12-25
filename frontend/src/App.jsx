import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import {
  ArrowUpRight, Check, ChevronLeft, CircleUserRound, Compass, Copy,
  Flame, Leaf, Menu, Plus, ReceiptText, RefreshCw, ShoppingBag,
  SlidersHorizontal, Sparkles, Timer, Wallet, X,
} from 'lucide-react'
import { publicApi } from './api.js'
import bowl from './bowl.svg'
import bag from './bag.svg'

const pages = [
  { path: '/', label: 'Genie Assistant', icon: Sparkles },
  { path: '/discover', label: 'Discover', icon: Compass,
    description: 'Sign in to explore restaurants and menus that match your preferences.' },
  { path: '/orders', label: 'My orders', icon: ReceiptText,
    description: 'Sign in to see your past orders and track active deliveries.' },
  { path: '/profile', label: 'Profile & preferences', icon: SlidersHorizontal,
    description: 'Sign in to manage your address, diet, allergens and budget.' },
]

const prompts = [
  { icon: Flame, title: 'Spicy & vegetarian', subtitle: 'Under ₹300', tone: 'coral',
    text: 'Find spicy vegetarian food under Rs. 300.' },
  { icon: Timer, title: 'Quick delivery', subtitle: 'Within 30 minutes', tone: 'blue',
    text: 'Show restaurants delivering within 30 minutes.' },
  { icon: Leaf, title: 'Jain-friendly', subtitle: 'Dinner ideas', tone: 'green',
    text: 'Recommend a Jain-friendly dinner.' },
  { icon: Wallet, title: 'Budget picks', subtitle: 'Under ₹500', tone: 'gold',
    text: 'Find something under Rs. 500.' },
]

function Connection() {
  const [status, setStatus] = useState('checking')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 6000)
    let active = true
    setStatus('checking')
    publicApi.request('/health', { signal: controller.signal, auth: false })
      .then(data => { if (active) setStatus(data.status === 'ok' ? 'online' : 'offline') })
      .catch(() => { if (active) setStatus('offline') })
      .finally(() => clearTimeout(timer))
    return () => { active = false; controller.abort(); clearTimeout(timer) }
  }, [attempt])
  if (status === 'offline') {
    return <button className="connection retry" onClick={() => setAttempt(n => n + 1)}>
      <RefreshCw size={14} /> Offline · Retry
    </button>
  }
  return <span className={'connection ' + status} role="status">
    <i />{status === 'online' ? 'Connected' : 'Connecting'}
  </span>
}

function Sidebar({ onNew, onClose }) {
  return <div className="sidebar">
    <div className="brand-row">
      <Link className="brand" to="/" onClick={onClose}>
        <img src="/genie.svg" alt="" width="38" height="38" />
        <span>Twiggy <b>Genie</b></span>
      </Link>
      {onClose && <button className="icon" aria-label="Close navigation" onClick={onClose}><X /></button>}
    </div>
    <button className="primary new" onClick={onNew}><Plus size={19} /> New conversation</button>
    <nav aria-label="Main">
      {pages.map(({ path, label, icon: Icon }) =>
        <NavLink key={path} to={path} end onClick={onClose}><Icon size={20} />{label}</NavLink>
      )}
    </nav>
    <div className="identity">
      <CircleUserRound size={30} /><div>Guest<span>Signed out</span></div>
    </div>
  </div>
}

function Cart({ onClose }) {
  return <div className="cart">
    <header><ShoppingBag size={21} /><h2>Your cart</h2>
      {onClose && <button className="icon" aria-label="Close cart" onClick={onClose}><X /></button>}
    </header>
    <div className="empty">
      <img src={bag} alt="" width="154" height="128" />
      <h3>Your cart is waiting</h3>
      <p>Sign in to view your items and manage your order.</p>
    </div>
  </div>
}

function GuestPage({ page }) {
  const Icon = page.icon
  return <section className="guest-page">
    <Icon size={38} /><h2>{page.label}</h2><p>{page.description}</p>
    <Link to="/"><ChevronLeft size={18} /> Back to Genie</Link>
  </section>
}

function Welcome({ draft, onChange, input }) {
  const [notice, setNotice] = useState('')
  function edit(text) {
    setNotice('')
    onChange(text)
  }
  async function copyDraft() {
    try {
      await navigator.clipboard.writeText(draft)
      setNotice('Request copied')
    } catch {
      input.current?.select()
      setNotice('Select Copy from your device menu.')
    }
  }
  return <div className="assistant">
    <section className="welcome" aria-labelledby="greeting">
      <img className="hero" src={bowl} alt="" width="220" height="153" />
      <h2 id="greeting">What are you <em>craving?</em></h2>
      <p>Pick an idea or write your own food request.</p>
      <div className="suggestions">
        {prompts.map(({ icon: Icon, title, subtitle, tone, text }) =>
          <button className="suggestion" key={title} onClick={() => {
            edit(text)
            input.current.focus()
          }}>
            <span className={'tile ' + tone}><Icon size={22} /></span>
            <span>{title}<small>{subtitle}</small></span>
            <ArrowUpRight className="arrow" size={17} />
          </button>
        )}
      </div>
    </section>
    <div className="composer-area">
      <div className="composer">
        <textarea ref={input} rows={2} maxLength={2000} aria-label="Food request draft"
          value={draft} onChange={event => edit(event.target.value)}
          placeholder="Describe a dish, budget or dietary preference…" />
        {draft && <button className="icon" aria-label="Clear request" onClick={() => {
          edit('')
          input.current.focus()
        }}><X size={18} /></button>}
        <button className="primary copy" disabled={!draft.trim()} onClick={copyDraft}
          aria-label="Copy request" title="Copy request">
          {notice === 'Request copied' ? <Check size={19} /> : <Copy size={19} />}
        </button>
      </div>
      <small role="status">{notice || 'Guest mode · Draft and copy a request before signing in.'}</small>
    </div>
  </div>
}

export default function App() {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const [draft, setDraft] = useState('')
  const [version, setVersion] = useState(0)
  const [panel, setPanel] = useState(null)
  const dialog = useRef(null)
  const input = useRef(null)
  const page = pages.find(item => item.path === pathname) || pages[0]
  function close() {
    dialog.current?.close()
    setPanel(null)
  }
  function start() {
    close()
    navigate('/')
    setDraft('')
    setVersion(n => n + 1)
    requestAnimationFrame(() => input.current?.focus())
  }
  useEffect(() => {
    if (!panel) return
    const drawer = dialog.current
    drawer.showModal()
    const desktop = matchMedia(panel === 'cart' ? '(min-width: 1120px)' : '(min-width: 860px)')
    desktop.addEventListener('change', close)
    return () => desktop.removeEventListener('change', close)
  }, [panel])
  useEffect(() => { close() }, [pathname])
  return <div className="shell">
    <a className="skip" href="#main">Skip to content</a>
    <aside className="left"><Sidebar onNew={start} /></aside>
    <main id="main" tabIndex={-1}>
      <header className="top">
        <button className="icon menu-toggle" aria-label="Open navigation" onClick={() => setPanel('nav')}><Menu /></button>
        {page.path === '/' && <span className="mobile-brand" aria-hidden="true">
          <img src="/genie.svg" alt="" width="30" height="30" /> Twiggy <b>Genie</b>
        </span>}
        <h1>{page.label}</h1>
        <Connection />
        <button className="icon cart-toggle" aria-label="Open cart" onClick={() => setPanel('cart')}><ShoppingBag /></button>
      </header>
      <Routes>
        <Route path="/" element={<Welcome key={version} draft={draft} onChange={setDraft} input={input} />} />
        {pages.slice(1).map(item => <Route key={item.path} path={item.path} element={<GuestPage page={item} />} />)}
        <Route path="*" element={<Navigate replace to="/" />} />
      </Routes>
    </main>
    <aside className="right"><Cart /></aside>
    <dialog ref={dialog} className={panel || ''} aria-label={panel === 'cart' ? 'Your cart' : 'Navigation'}
      onCancel={close} onClick={event => { if (event.target === dialog.current) close() }}>
      {panel === 'nav' && <Sidebar onClose={close} onNew={start} />}
      {panel === 'cart' && <Cart onClose={close} />}
    </dialog>
  </div>
}
