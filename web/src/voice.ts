import { useEffect } from 'react'
import { get, hear, note, onEvent, send, set } from './store'

/* ---- Listening: the browser's own speech recognition. On the Mac itself where the browser supports it. ---- */
const Recognition = (window as any).SpeechRecognition ?? (window as any).webkitSpeechRecognition
const URGENT = /^(?:wingman[ ,]*)?(stop|halt|freeze|ruko|abort|land|land now)[.!]?$/i
let active: any = null
let wanted = false
let always = localStorage.getItem('always') === '1'
let urgentAt = 0
export const canListen = Boolean(Recognition)
export const isAlways = () => always

export function listen(on: boolean) {
  wanted = on
  if (!on) { active?.stop(); return }
  hush()
  if (!Recognition) { note('This browser cannot listen. Use Chrome, or type below.', 'warning'); return }
  if (active) return
  const r = (active = new Recognition())
  r.lang = localStorage.getItem('speech') ?? 'en-IN'
  r.interimResults = true
  r.continuous = always
  if (localStorage.getItem('local') === '1' && 'processLocally' in r) r.processLocally = true
  r.onstart = () => set({ listening: true, heard: '' })
  r.onresult = (e: any) => {
    let words = ''
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const text: string = e.results[i][0].transcript.trim()
      if (URGENT.test(text) && Date.now() - urgentAt > 1500) { urgentAt = Date.now(); hush(); send({ type: 'hear', text }); set({ heard: '' }); if (!always) listen(false); return }
      if (e.results[i].isFinal) {
        if (Date.now() - urgentAt < 1500 && URGENT.test(text)) continue
        if (speaking()) continue                                      // its own voice coming back through the microphone
        const called = /^(?:hey |ok |okay )?wing ?man\b/i.test(text)
        if (!always || called) hear(text)
        set({ heard: '' })
        if (!always) listen(false)
        return
      }
      words += text + ' '
    }
    if (!speaking()) set({ heard: words.trim() })
  }
  r.onerror = (e: any) => {
    if (e.error === 'not-allowed') { wanted = false; note('The microphone is blocked. Allow it from the icon in the address bar.', 'warning') }
    else if (e.error === 'network') { wanted = false; note('Speech needs the internet in this browser. Type instead.', 'warning') }
    else if (e.error === 'language-not-supported') { wanted = false; localStorage.removeItem('local'); note('On-device speech is not available for this language yet.', 'warning') }
  }
  r.onend = () => { active = null; if (wanted && always) setTimeout(() => wanted && listen(true), 250); else { wanted = false; set({ listening: false, heard: '' }) } }
  try { r.start() } catch { active = null }
}
export function setAlways(on: boolean) { always = on; localStorage.setItem('always', on ? '1' : '0'); listen(false); if (on) setTimeout(() => listen(true), 300) }

/* ---- Speaking: sentence by sentence, while the answer is still being written. ---- */
let voiceName = localStorage.getItem('voice') ?? ''
let current = ''
let said = 0
let quietAt = 0
export const voices = () => speechSynthesis.getVoices().filter((v) => v.lang.startsWith('en')).sort((a, b) => Number(b.localService) - Number(a.localService))
export const chosenVoice = () => voiceName
export function chooseVoice(name: string) { voiceName = name; localStorage.setItem('voice', name); hush(); speak('This is how I sound.') }
export const speaking = () => speechSynthesis.speaking || Date.now() - quietAt < 350
export function hush() { speechSynthesis.cancel() }

function speak(text: string) {
  if (!text.trim()) return
  const u = new SpeechSynthesisUtterance(text)
  const all = speechSynthesis.getVoices()
  u.voice = all.find((v) => v.name === voiceName) ?? all.find((v) => v.name.startsWith('Daniel') && v.lang === 'en-GB') ?? all.find((v) => v.lang === 'en-GB') ?? null
  u.rate = 1.06
  u.onend = () => { quietAt = Date.now() }
  speechSynthesis.speak(u)
}

export function useVoice() {
  useEffect(() => {
    const listener = (e: any) => {
      if (!get().settings?.voice_replies) return
      if (e.type === 'speaking') {
        if (e.id !== current) { current = e.id; said = 0 }
        const ends = [...e.text.slice(said).matchAll(/[.!?]["')]*\s/g)].at(-1)
        if (ends) { const cut = said + ends.index! + ends[0].length; speak(e.text.slice(said, cut)); said = cut }
      } else if (e.type === 'say') {
        if (e.who === 'you') return hush()
        if (e.cut) return
        speak(e.id === current ? e.text.slice(said) : e.text)
        current = ''; said = 0
      }
    }
    onEvent.add(listener)
    speechSynthesis.getVoices()
    return () => { onEvent.delete(listener); hush() }
  }, [])
}
