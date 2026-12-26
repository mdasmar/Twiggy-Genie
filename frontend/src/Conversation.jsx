import { useEffect, useRef, useState } from 'react'
import { Speaker } from './Voice.jsx'
import { Receipt, Approval, Placed } from './Checkout.jsx'
import { approvalMessage } from './orders.js'
import { LoaderCircle } from 'lucide-react'
import { applyEvent, failureMessage, recommendationLines, streamChat } from './chat.js'
import { useTracking } from './useTracking.js'
import { formatDate } from './format.js'
import './chat.css'

export function useChat(api, refreshCart, revision, profile) {
  const tracking = useTracking(api, profile?.id)
  const [turns, setTurns] = useState([])
  const [busy, setBusy] = useState(false)
  const conversation = useRef(null)
  const sequence = useRef(0)
  const active = useRef(null)

  function detach() {
    active.current?.abort()
    active.current = null
  }

  useEffect(() => detach, [])

  function reset() {
    if (active.current) refreshCart()
    detach()
    conversation.current = null
    setBusy(false)
    setTurns([])
    tracking.clearFinished()
  }

  async function send(message) {
    if (!message || active.current) return
    const controller = new AbortController()
    active.current = controller
    setBusy(true)
    let turn = { revision, profile, id: ++sequence.current, message, text: '', issue: '', tools: [] }
    setTurns(previous => [...previous.slice(-49), turn])

    function update(next) {
      if (active.current !== controller) return
      turn = next
      setTurns(previous => [...previous.slice(0, -1), next])
    }

    let cartChanged = false
    try {
      conversation.current ??= crypto.randomUUID()
      await streamChat(api, message, conversation.current, controller.signal, (event, data) => {
        if (event === 'cart_updated' || event === 'cart_snapshot' || event === 'order_placed') cartChanged = true
        const next = applyEvent(turn, event, data)
        if (event === 'order_placed' && next.placed) tracking.track(next.placed.order_id)
        if (next !== turn) update(next)
      })
      if (!turn.text && !turn.issue) update({ ...turn, issue: 'No reply received. Check your cart or orders.' })
    } catch (error) {
      cartChanged = true
      update({ ...turn, issue: failureMessage(error) })
    } finally {
      if (active.current === controller) {
        if (cartChanged) refreshCart()
        active.current = null
        setBusy(false)
      }
    }
  }
  return { ...tracking, turns, busy, revision, profile, send, reset, stop: () => active.current?.abort() }
}

export default function Conversation({ voice, turns, updates, offline, busy, revision, profile, send, blocked }) {
  const feed = useRef(null)
  const following = useRef(true)
  useEffect(() => { following.current = true }, [turns.at(-1)?.id])
  useEffect(() => {
    const node = feed.current
    if (following.current) node.scrollTop = node.scrollHeight
  }, [turns, busy, updates])

  return <section className="thread" aria-label="Conversation" tabIndex={0} ref={feed}
    onScroll={({ currentTarget: node }) => {
      following.current = node.scrollHeight - node.clientHeight - node.scrollTop < 60
    }}>
    {turns.map((turn, index) => {
      const { id, message, text, tools, issue, preview, approval, placed } = turn
      const pending = busy && index === turns.length - 1
      const start = text.indexOf('\n1. ')
      const heading = start < 0 ? '' : text.slice(0, start)
      const dishes = !pending && !issue && recommendationLines(text.slice(start + 1), tools)
      const running = tools.find(tool => tool.outcome === 'Running')
      return <article key={id} className="turn">
        <p className="question" aria-label="You">{message}</p>
        <div className="reply">
          <img src="/genie.svg" alt="" width="33" height="33" />
          <div>
            <strong>Genie</strong>
            {!!tools.length && <details>
              <summary>Tool activity · {tools.length}</summary>
              {tools.map((tool, i) => <div className="activity" key={i}>
                <span>{tool.label}<small>{tool.name}</small></span>
                {tool.outcome === 'Running' && !pending ? 'Unverified' : tool.outcome}
              </div>)}
            </details>}
            {pending && !text && <span role="status" className="thinking">
              <LoaderCircle className="spin" size={16} />{running?.label || 'Working on your request'}…
            </span>}
            {preview && <Receipt order={preview} />}
            {placed && <Placed order={placed} />}
            {!preview && !placed && <div aria-live="polite" aria-busy={pending}>
              {dishes && heading && <p>{heading}</p>}
              {dishes ? <ol className="picks" aria-label="Recommended dishes">
                {dishes.map(row => <li key={row}>{row}</li>)}
              </ol> : <p>{text}</p>}
            </div>}
            {approval && !issue && !pending && !placed && index === turns.length - 1 &&
              <Approval {...approval} disabled={blocked || voice?.listening} stale={turn.revision !== revision || turn.profile !== profile}
                accept={() => send(approvalMessage(approval.stage))} reject={() => send('no')} />}
            {!pending && <Speaker turn={turn} voice={voice} />}
            {issue && <p role="alert" className="issue">{issue}</p>}
          </div>
        </div>
      </article>
    })}
    <div className="delivery-feed" role="status" aria-live="polite" aria-relevant="additions text">
      {updates.map(update => <article className="delivery-update" key={update.order_id}>
        <strong>Order #{update.order_id}</strong>
        <span>{update.status.replaceAll('_', ' ').toLowerCase()}</span>
        <time dateTime={update.observed_at}>{formatDate(update.observed_at)}</time>
      </article>)}
      {offline.length > 0 && <p>Reconnecting to order updates…</p>}
    </div>
  </section>
}
