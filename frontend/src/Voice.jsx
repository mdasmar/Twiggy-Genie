import { useEffect, useRef, useState } from 'react'
import { Mic, Square, Volume2, X } from 'lucide-react'
import { capabilities, listen, speak } from './speech.js'
import './voice.css'

export function useVoice(chat, draft, edit) {
  const [language, setLanguage] = useState('en-IN')
  const [auto, setAuto] = useState(false)
  const [listening, setListening] = useState(false)
  const [playing, setPlaying] = useState(null)
  const [status, setStatus] = useState('')
  const mic = useRef(null)
  const stop = useRef(null)
  const awaiting = useRef(null)
  const { recognition, playback } = capabilities(window)

  useEffect(() => () => {
    mic.current?.cancel()
    stop.current?.()
  }, [])

  function silence() {
    stop.current?.()
    stop.current = null
    setPlaying(null)
  }

  function cancel() {
    mic.current?.cancel()
    mic.current = null
    setListening(false)
    setStatus('')
  }

  function record() {
    silence()
    setStatus('')
    setListening(true)
    try {
      mic.current = listen(window, language, (text, error) => {
        mic.current = null
        setListening(false)
        if (text) edit([draft.trim(), text].filter(Boolean).join(' ').slice(0, 2000))
        setStatus(error || 'Review your transcript before sending.')
      })
    } catch {
      cancel()
      setStatus('Could not start the microphone. Check browser permissions.')
    }
  }

  function play(turn) {
    silence()
    if (playing === turn.id) return
    cancel()
    try {
      setPlaying(turn.id)
      stop.current = speak(window, turn.text, language, error => {
        stop.current = null
        setPlaying(null)
        setStatus(error)
      })
      if (stop.current) return
    } catch {
      // Speech availability varies by device and installed voices.
    }
    setPlaying(null)
    setStatus('Cannot read this reply aloud.')
  }

  const latest = chat.turns.at(-1)
  useEffect(() => {
    if (chat.busy) {
      setStatus('')
      silence()
      awaiting.current = latest?.id
    } else if (latest && awaiting.current === latest.id) {
      awaiting.current = null
      if (auto && !latest.issue && latest.text) play(latest)
    }
  }, [chat.busy, latest?.id])

  return { language, setLanguage, auto, setAuto, listening, playing, status, recognition,
    playback, record, stop: () => mic.current?.stop(), cancel, play, silence }
}

export function VoiceControls({ voice, busy }) {
  return <div className="voice-bar">
    {voice.recognition ? voice.listening ? <>
      <span role="status">Listening…</span>
      <button type="button" onClick={voice.stop}><Square size={15} /> Stop</button>
      <button type="button" onClick={voice.cancel}><X size={17} /> Cancel</button>
    </> : <button type="button" disabled={busy} onClick={voice.record} aria-label="Start microphone">
      <Mic size={17} /> Speak
    </button> : <span>Mic unavailable</span>}
    {!voice.listening && (voice.recognition || voice.playback) && <select aria-label="Speech language"
      value={voice.language} onChange={e => { voice.silence(); voice.setLanguage(e.target.value) }}>
      <option value="en-IN">English (India)</option><option value="hi-IN">हिन्दी (India)</option>
    </select>}
    {voice.playback && !voice.listening && <label>
      <input type="checkbox" checked={voice.auto} onChange={e => {
        voice.setAuto(e.target.checked)
        if (!e.target.checked) voice.silence()
      }} /> Auto-read
    </label>}
    <details><summary>Voice privacy</summary>
      Speech features depend on your browser and device. Your browser may send audio or text to a speech
      service. Twiggy stores no recordings. Review and send the transcript yourself.
    </details>
  </div>
}

export function Speaker({ turn, voice }) {
  if (!voice?.playback || !turn.text || turn.issue) return null
  const active = voice.playing === turn.id
  return <button type="button" className="read-reply" aria-label={active ? 'Stop reading' : 'Read reply aloud'}
    onClick={() => voice.play(turn)}>{active ? <Square size={16} /> : <Volume2 size={17} />}
    {active ? 'Stop' : 'Listen'}</button>
}
