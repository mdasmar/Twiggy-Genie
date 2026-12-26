export function capabilities(browser) {
  return {
    recognition: browser.SpeechRecognition || browser.webkitSpeechRecognition,
    playback: Boolean(browser.speechSynthesis && browser.SpeechSynthesisUtterance),
  }
}

const errors = {
  'not-allowed': 'Microphone blocked. Allow access in your browser or type instead.',
  'service-not-allowed': 'Speech recognition is blocked. Type your request instead.',
  'no-speech': 'No speech detected. Try again or type your request.',
  'audio-capture': 'No working microphone found.',
  'language-not-supported': 'This language is unavailable. Try another language.',
  network: 'Speech service unavailable. Check your connection or type instead.',
}

export function listen(browser, language, complete) {
  const { recognition: Recognition } = capabilities(browser)
  if (!Recognition) return null
  browser.speechSynthesis?.cancel()
  const mic = new Recognition()
  mic.lang = language
  mic.continuous = false
  mic.interimResults = false
  let active = true
  let transcript = ''
  function finish(error) {
    if (!active) return
    active = false
    complete(error ? '' : transcript, error || (transcript ? '' : errors['no-speech']))
  }
  mic.onresult = event => {
    transcript = Array.from(event.results, result => result[0].transcript).join(' ').trim()
  }
  mic.onerror = event => finish(errors[event.error] || 'Speech input failed. Please try typing.')
  mic.onend = () => finish()
  mic.start()
  return {
    stop() { if (active) mic.stop() },
    cancel() {
      if (!active) return
      active = false
      mic.abort()
    },
  }
}

export function speak(browser, text, language, finished) {
  // Only final assistant prose is eligible. Never read structured payloads or keys.
  const sensitive = /[{}]|\b(?:bearer|api[_ -]?key|confirmation_id|password|token)\b|eyJ[\w-]+\./i
  if (!capabilities(browser).playback || !text?.trim() || sensitive.test(text)) return null
  const synth = browser.speechSynthesis
  synth.cancel()
  const message = new browser.SpeechSynthesisUtterance(text)
  const voices = synth.getVoices()
  const preferred = voices.find(v => v.lang === language)
    || voices.find(v => v.lang.startsWith(language.split('-')[0] + '-'))
  if (preferred) message.voice = preferred
  message.lang = language
  message.onend = () => finished('')
  message.onerror = () => finished('Voice playback unavailable. You can read the reply above.')
  synth.speak(message)
  return () => {
    message.onend = message.onerror = null
    synth.cancel()
  }
}
