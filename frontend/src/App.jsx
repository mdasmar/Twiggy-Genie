import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import {
  Send, Square, ArrowUpRight, Check, LogOut, CircleUserRound, Compass, Copy,
  Flame, Leaf, Menu, Plus, ReceiptText, RefreshCw, ShoppingBag,
  SlidersHorizontal, Sparkles, Timer, Wallet, X,
} from 'lucide-react'
import { publicApi } from './api.js'
import { useVoice, VoiceControls } from './Voice.jsx'
import { currentMeal } from './meal.js'
import Conversation, { useChat } from './Conversation.jsx'
import Basket, { useCart } from './Cart.jsx'
import Orders from './Orders.jsx'
import Checkout from './Checkout.jsx'
import Discover from './Discover.jsx'
import Account from './Account.jsx'
import { useSession } from './session.jsx'
import bowl from './bowl.svg'
import bag from './bag.svg'

const pages = [
  { path: '/', label: 'Genie Assistant', icon: Sparkles },
  { path: '/discover', label: 'Discover', icon: Compass },
  { path: '/orders', label: 'My orders', icon: ReceiptText },
  { path: '/profile', label: 'Profile & preferences', icon: SlidersHorizontal },
]

const prompts = meal => [
  { icon: Flame, title: 'Spicy & vegetarian', subtitle: 'Under ₹300', tone: 'coral',
    text: 'Find spicy vegetarian food under Rs. 300.' },
  { icon: Timer, title: 'Quick delivery', subtitle: 'Within 30 minutes', tone: 'blue',
    text: 'Show restaurants delivering within 30 minutes.' },
  { icon: Leaf, title: meal + ' picks', subtitle: 'Jain-friendly', tone: 'green',
    text: 'Recommend Jain-friendly ' + meal.toLowerCase() + ' options.' },
  { icon: Wallet, title: 'Under ₹500', subtitle: meal + ' ideas', tone: 'gold',
    text: 'Find ' + meal.toLowerCase() + ' under Rs. 500.' },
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
    return <button className="connection retry" aria-label="Offline · Retry" onClick={() => setAttempt(n => n + 1)}>
      <RefreshCw size={14} /> <span>Offline · Retry</span>
    </button>
  }
  return <span className={'connection ' + status} role="status">
    <i />{status === 'online' ? 'Connected' : 'Connecting'}
  </span>
}

function Sidebar({ onNew, onClose }) {
  const { profile, logout } = useSession()
  const navigate = useNavigate()
  const { pathname } = useLocation()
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
      <CircleUserRound size={30} />
      {profile ? <>
        <Link to="/profile" onClick={onClose} title={profile.email}>
          {profile.email}<span>{profile.city}</span>
        </Link>
        <button className="icon" aria-label="Sign out" title="Sign out" onClick={() => {
          onClose?.()
          logout()
          // Protected routes already redirect to login and remember their path.
          if (pathname === '/') navigate('/login', { replace: true })
        }}><LogOut size={19} /></button>
      </> : <Link className="signin" to="/login" onClick={onClose}>Sign in</Link>}
    </div>
  </div>
}

function Cart({ shop, onClose }) {
  const { profile } = useSession()
  return <div className="cart">
    <header><ShoppingBag size={21} /><h2>Your cart</h2>
      {onClose && <button className="icon" aria-label="Close cart" onClick={onClose}><X /></button>}
    </header>
    {profile ? <Basket shop={shop} onClose={onClose} /> : <div className="empty">
      <img src={bag} alt="" width="154" height="128" />
      <h3>Your cart is waiting</h3>
      <Link className="signin" to="/login" onClick={onClose}>Sign in to view your cart</Link>
    </div>}
  </div>
}

function Welcome({ draft, onChange, input, chat, blocked }) {
  const { profile } = useSession()
  const [notice, setNotice] = useState('')
  const [meal, setMeal] = useState(currentMeal)
  useEffect(() => {
    const timer = setInterval(() => setMeal(currentMeal()), 60000)
    return () => clearInterval(timer)
  }, [])
  const voice = useVoice(chat, draft, edit)
  function submit() {
    if (!profile || blocked || voice.listening || chat.busy || !draft.trim()) return
    chat.send(draft.trim())
    edit('')
    input.current.focus()
  }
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
  const hasThread = chat.turns.length || chat.updates.length || chat.offline.length
  return <div className={hasThread ? 'assistant chatting' : 'assistant'}>
    {hasThread ? <Conversation voice={voice} {...chat} blocked={blocked} /> : <section className="welcome" aria-labelledby="greeting">
      <img className="hero" src={bowl} alt="" width="220" height="153" />
      <h2 id="greeting">What are you <em>craving?</em></h2>
      <p>Pick an idea or write your own food request.</p>
      <div className="suggestions">
        {prompts(meal).map(({ icon: Icon, title, subtitle, tone, text }) =>
          <button className="suggestion" disabled={voice.listening} key={title} onClick={() => {
            edit(text)
            input.current.focus()
          }}>
            <span className={'tile ' + tone}><Icon size={22} /></span>
            <span>{title}<small>{subtitle}</small></span>
            <ArrowUpRight className="arrow" size={17} />
          </button>
        )}
      </div>
    </section>}
    <div className="composer-area">
      {profile && <VoiceControls voice={voice} busy={chat.busy || blocked} />}
      <div className="composer">
        <textarea readOnly={voice.listening} ref={input} rows={2} maxLength={2000} aria-label={profile ? 'Message Genie' : 'Food request draft'}
          onKeyDown={event => {
            if (profile && event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              if (!event.repeat) submit()
            }
          }}
          value={draft} onChange={event => edit(event.target.value)}
          placeholder="Describe a dish, budget or dietary preference…" />
        {draft && !voice.listening && <button className="icon" aria-label="Clear request" onClick={() => {
          edit('')
          input.current.focus()
        }}><X size={18} /></button>}
        {chat.busy ? <button className="primary copy" onClick={chat.stop} aria-label="Stop response">
          <Square size={17} fill="currentColor" />
        </button> : profile ? <button className="primary copy" disabled={blocked || voice.listening || !draft.trim()} onClick={submit}
          aria-label="Send message"><Send size={19} /></button> :
        <button className="primary copy" disabled={!draft.trim()} onClick={copyDraft}
          aria-label="Copy request" title="Copy request">
          {notice === 'Request copied' ? <Check size={19} /> : <Copy size={19} />}
        </button>}
      </div>
      <small role="status">{notice || voice.status || (profile ? 'Enter to send · Shift + Enter for a new line' : 'Guest mode · Draft and copy a request before signing in.')}</small>
    </div>
  </div>
}

export default function App() {
  const { pathname, state } = useLocation()
  const { profile, expired, api } = useSession()
  const basket = useCart(api, profile)
  const revision = basket.cart?.revision
  const chat = useChat(api, basket.refresh, revision, profile)
  const [lastOrder, setLastOrder] = useState(null)
  const [preview, setPreview] = useState(null)
  const [reviewing, setReviewing] = useState(false)
  const [reviewError, setReviewError] = useState('')
  const shop = { ...basket, busy: basket.busy || chat.busy || reviewing, review, reviewError, reviewing }

  async function review() {
    if (shop.busy || preview) return
    setReviewing(true)
    setReviewError('')
    try {
      const snapshot = await api.request('/api/orders/preview', { method: 'POST' })
      close()
      setPreview({ snapshot, revision, profile })
    } catch (err) {
      setReviewError(err.message)
      basket.refresh()
    } finally {
      setReviewing(false)
    }
  }
  useEffect(() => setReviewError(''), [revision, profile])
  const navigate = useNavigate()
  const [draft, setDraft] = useState('')
  const [version, setVersion] = useState(0)
  const [panel, setPanel] = useState(null)
  const dialog = useRef(null)
  const input = useRef(null)
  const previousPath = useRef(pathname)
  const page = pages.find(item => item.path === pathname) || pages[0]
  function close() {
    dialog.current?.close()
    setPanel(null)
  }
  function start() {
    close()
    navigate('/')
    chat.reset()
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
  useEffect(() => {
    close()
    document.title = (pathname === '/login' ? 'Sign in' : pathname === '/register' ? 'Create account' : page.label) + ' · Twiggy Genie'
    if (previousPath.current !== pathname) {
      document.getElementById('main')?.focus({ preventScroll: true })
      previousPath.current = pathname
    }
    window.scrollTo(0, 0)
  }, [pathname, page.label, profile?.id])
  if (pathname === '/login' || pathname === '/register') {
    if (profile) {
      const target = pages.some(item => item.path === state?.from) ? state.from : '/'
      return <Navigate to={target} replace />
    }
    return <Account key={pathname} mode={pathname.slice(1)} />
  }
  if (!profile && (pathname !== '/' || expired)) {
    return <Navigate to="/login" state={{ from: pathname }} replace />
  }
  return <div className="shell">
    <a className="skip" href="#main">Skip to content</a>
    <aside className="left"><Sidebar onNew={start} /></aside>
    <main id="main" tabIndex={-1}>
      <header className="top">
        <button className="icon menu-toggle" aria-label="Open navigation" aria-expanded={panel === 'nav'} aria-haspopup="dialog" onClick={() => setPanel('nav')}><Menu /></button>
        {page.path === '/' && <span className="mobile-brand" aria-hidden="true">
          <img src="/genie.svg" alt="" width="30" height="30" /> Twiggy <b>Genie</b>
        </span>}
        <h1>{page.label}</h1>
        <Connection />
        {!profile && <Link className="signin" to="/login">Sign in</Link>}
        <button className="icon cart-toggle" aria-label="Open cart" aria-expanded={panel === 'cart'} aria-haspopup="dialog" onClick={() => setPanel('cart')}><ShoppingBag /></button>
      </header>
      <Routes>
        <Route path="/" element={<Welcome chat={chat} blocked={basket.busy || reviewing} key={version} draft={draft} onChange={setDraft} input={input} />} />
        <Route path="/profile" element={<Account mode="profile" />} />
        <Route path="/discover" element={<Discover shop={shop} />} />
        <Route path="/orders" element={<Orders key={lastOrder} />} />
        <Route path="*" element={<Navigate replace to="/" />} />
      </Routes>
    </main>
    {preview && <Checkout api={api} snapshot={preview.snapshot}
      stale={revision !== preview.revision || profile !== preview.profile}
      close={() => setPreview(null)} onPlaced={id => { setLastOrder(id); chat.track(id); basket.refresh() }} refresh={basket.refresh} />}
    <aside className="right"><Cart shop={shop} /></aside>
    <dialog ref={dialog} className={panel || ''} aria-label={panel === 'cart' ? 'Your cart' : 'Navigation'}
      onCancel={close} onClick={event => { if (event.target === dialog.current) close() }}>
      {panel === 'nav' && <Sidebar onClose={close} onNew={start} />}
      {panel === 'cart' && <Cart shop={shop} onClose={close} />}
    </dialog>
  </div>
}
