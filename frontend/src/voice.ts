/** Voice in and out with the browser's own free speech features. Speech only fills the chat box; it never sends. */

import { useEffect, useRef, useState } from 'react'

const LANGUAGE = 'en-IN'

// TypeScript's DOM types do not include speech recognition yet.
interface Recognition {
  lang: string
  interimResults: boolean
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
  start(): void
  stop(): void
  abort(): void
}
type RecognitionClass = new () => Recognition

const browser = window as unknown as { SpeechRecognition?: RecognitionClass; webkitSpeechRecognition?: RecognitionClass }
const RecognitionClass = browser.SpeechRecognition ?? browser.webkitSpeechRecognition

export const canListen = Boolean(RecognitionClass)
export const canSpeak = 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window

const PROBLEMS: Record<string, string> = {
  'not-allowed': 'The microphone is blocked. Allow it in the browser settings, or keep typing.',
  'service-not-allowed': 'This browser does not allow voice input. You can keep typing.',
  'audio-capture': 'No microphone was found. You can keep typing.',
  'no-speech': 'I did not hear anything. Tap the mic to try again, or keep typing.',
  network: 'Voice input could not reach the speech service. You can keep typing.',
}

/** The mic button. `onText` gets the words heard so far; the user still presses send. */
export function useMic(onText: (text: string) => void, onProblem: (text: string) => void) {
  const [listening, setListening] = useState(false)
  const active = useRef<Recognition | null>(null)

  const cancel = () => {
    const recognition = active.current
    active.current = null
    if (recognition) {
      recognition.onresult = recognition.onerror = recognition.onend = null // late words must not refill the box
      recognition.abort()
    }
    setListening(false)
  }

  const toggle = () => {
    if (active.current) {
      active.current.stop() // the last words still arrive
      return
    }
    if (!RecognitionClass) return
    const recognition = new RecognitionClass()
    recognition.lang = LANGUAGE
    recognition.interimResults = true
    recognition.onresult = (event) => {
      if (active.current !== recognition) return // already sent
      onText(Array.from(event.results, (result) => result[0].transcript).join(' '))
    }
    recognition.onerror = (event) => {
      if (event.error !== 'aborted') onProblem(PROBLEMS[event.error] ?? 'Voice input stopped. You can keep typing.')
    }
    recognition.onend = () => {
      active.current = null
      setListening(false)
    }
    try {
      recognition.start()
      active.current = recognition
      setListening(true)
    } catch {
      onProblem('Voice input could not start. You can keep typing.')
    }
  }

  useEffect(() => cancel, [])
  return { listening, toggle, cancel }
}

/** Plain sentences for reading aloud: no markdown or dish IDs, with prices and times as words. */
export function toSpeech(markdown: string): string[] {
  return markdown
    .replace(/\s*\(\s*`?[DR]\d{3,4}`?\s*\)/g, '')
    .replace(/₹\s*([\d,]+(?:\.\d+)?)/g, '$1 rupees')
    .replace(/(\d)\/5\b/g, '$1 out of 5')
    .replace(/(\d)\s*min\b/g, '$1 minutes')
    .replace(/(\d)×/g, '$1')
    .replace(/[*`#_~]/g, '')
    .replace(/[|•]/g, ', ')
    .split(/\n+/)
    .map((line) => line.replace(/^\s*-\s+/, '').replace(/\s+/g, ' ').trim())
    .filter((line) => /[\p{L}\p{N}]/u.test(line))
}

export function stopSpeaking() {
  if (canSpeak) window.speechSynthesis.cancel()
}

/** One piece per line, because some browsers cut off a long text. */
export function speak(text: string) {
  if (!canSpeak) return
  stopSpeaking()
  for (const line of toSpeech(text)) {
    const utterance = new SpeechSynthesisUtterance(line)
    utterance.lang = LANGUAGE
    window.speechSynthesis.speak(utterance)
  }
}
