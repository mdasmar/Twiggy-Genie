import test from 'node:test'
import assert from 'node:assert/strict'
import { capabilities, listen, speak } from '../src/speech.js'
import { currentMeal } from '../src/meal.js'

function browser() {
  const state = { cancelled: 0 }
  state.webkitSpeechRecognition = class {
    start() { state.mic = this }
    stop() { this.onend() }
    abort() { state.aborted = true }
  }
  state.SpeechSynthesisUtterance = class {
    constructor(text) { this.text = text }
  }
  state.speechSynthesis = {
    getVoices: () => [{ lang: 'hi-IN' }, { lang: 'en-IN' }],
    speak: message => { state.playing = message },
    cancel: () => { state.cancelled++ },
  }
  return state
}

test('unsupported speech features leave text input available', () => {
  assert.equal(capabilities({}).playback, false)
  assert.equal(listen({}, 'hi-IN', assert.fail), null)
  assert.equal(speak({}, 'hello', 'en-IN', assert.fail), null)
})

test('final transcript goes only to the editable draft callback', () => {
  const b = browser()
  const drafts = []
  const mic = listen(b, 'hi-IN', text => drafts.push(text))
  assert.equal(b.mic.lang, 'hi-IN')
  assert.equal(b.cancelled, 1)
  b.mic.onresult({ results: [[{ transcript: ' Haan, order kar do ' }]] })
  assert.equal(drafts.length, 0)
  mic.stop()
  b.mic.onend()
  assert.deepEqual(drafts, ['Haan, order kar do'])
})

test('cancel ignores late recognition results on unmount', () => {
  const b = browser()
  const mic = listen(b, 'en-IN', assert.fail)
  mic.cancel()
  assert.equal(b.aborted, true)
  b.mic.onend()
})

for (const [reason, expected] of [['not-allowed', /blocked/], ['network', /unavailable/],
  ['audio-capture', /microphone/], ['no-speech', /No speech/], ['', /No speech/]]) {
  test('safe failure and no submission for ' + (reason || 'silence'), () => {
    const b = browser()
    const events = []
    listen(b, 'en-IN', (text, error) => events.push([text, error]))
    if (reason) b.mic.onerror({ error: reason })
    b.mic.onend()
    assert.equal(events.length, 1)
    assert.equal(events[0][0], '')
    assert.match(events[0][1], expected)
  })
}

test('voice selection, replay, stop and cleanup', () => {
  const b = browser()
  let ended = false
  const stop = speak(b, 'Dinner', 'hi-IN', assert.fail)
  assert.equal(b.playing.voice.lang, 'hi-IN')
  stop()
  assert.equal(b.playing.onend, null)
  speak(b, 'Dinner', 'en-IN', () => { ended = true })
  b.playing.onend()
  assert.equal(ended, true)
  assert.equal(b.cancelled, 3)
})

test('synthesis ignores sensitive and structured content', () => {
  const b = browser()
  for (const text of ['{"name":"view_cart"}', 'Bearer example', 'token', 'password', '']) {
    assert.equal(speak(b, text, 'en-IN', assert.fail), null)
  }
  assert.equal(b.playing, undefined)
})

test('India time cards cover the five meal windows and midnight', () => {
  for (const [hour, meal] of [[5, 'Breakfast'], [11, 'Lunch'], [16, 'Evening snacks'],
    [18, 'Dinner'], [23, 'Late night'], [0, 'Late night']]) {
    assert.equal(currentMeal(new Date('2026-01-01T' + String(hour).padStart(2, '0') + ':00:00+05:30')), meal)
  }
})
