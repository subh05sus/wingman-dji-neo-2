import { useSyncExternalStore } from 'react'

export type Box = [number, number, number, number]
export type Telemetry = {
  state: string; airborne: boolean; battery: number | null; altitude: number | null; speed: number | null; vz: number; yaw: number | null; pitch: number; roll: number; gimbal: number
  satellites: number | null; x: number; y: number; distance: number; flight_seconds: number; recording: boolean; message: string; braking: string; program: string | null; progress: number | null; fps: number
}
export type Hunt = {
  phase: 'scouting' | 'choosing' | 'playing' | 'done'; rounds: { found: boolean; skipped: boolean; points: number; seconds: number | null; photo: string | null; name: string | null }[]
  at: number; score: number; story: string; riddle: string | null; hints: string[]; hints_left: number; warmth: number | null; looks: number; busy: boolean; verdict: string | null; began: number | null
}
export type Game = { kind: 'rings' | 'seek'; rings?: [number, number, number, number][]; next?: number; total?: number; size?: number; began?: number | null; seconds?: number; best?: number; phase?: string; left?: number | null }
export type Film = { title: string; subtitle: string; look: string; phase: 'planned' | 'shooting' | 'cutting' | 'done'; at: number; file: string | null; idea: string; shots: { kind: string; seconds: number; note: string; state: string }[] }
export type ScanState = { state: 'idle' | 'collecting' | 'building' | 'ready'; views?: number; step?: string; progress?: number; id?: string; name?: string; error?: string }
export type Settings = { model: string; persona: string; voice_replies: boolean; max_altitude: number; max_distance: number; speed: number; real_flight: boolean; notify_topic: string; notify_photos: boolean; scene: string }
export type Line = { id: string; who: 'you' | 'wingman' | 'note' | 'warning' | 'alert'; text: string; live?: boolean; photo?: string; error?: boolean; at: number }
export type Panel = 'shots' | 'film' | 'games' | 'rooms' | 'guard' | 'library' | 'phone' | 'settings' | null

export type State = {
  online: boolean; source: string; title: string; linkMode: string | null; scene: string; fov: number; mode: string; labels: boolean
  flight: string; program: string | null; settings: Settings | null; shots: Record<string, { title: string; about: string }>; personas: Record<string, string>
  pending: { id: string; who: string; why: string; expires: number } | null; jobs: string[]; recording: boolean; scan: ScanState; hunt: Hunt | null; game: Game | null; film: Film | null
  track: { name: string; bpm: number; beats: number } | null; brain: string; tool: string | null; lines: Line[]; locked: string | null; panel: Panel; view: 'normal' | 'helmet' | 'visor'
  room: string | null; drones: { id: string; name?: string }[]; media: number; livePoints: number; listening: boolean; heard: string; hands: string | null; message: string; braking: string
}

let state: State = {
  online: false, source: 'none', title: '', linkMode: null, scene: 'town', fov: 80, mode: 'normal', labels: true, flight: 'offline', program: null, settings: null, shots: {}, personas: {}, pending: null, jobs: [],
  recording: false, scan: { state: 'idle' }, hunt: null, game: null, film: null, track: null, brain: 'starting', tool: null, lines: [], locked: null, panel: null,
  view: new URLSearchParams(location.search).get('view') === 'visor' ? 'visor' : 'normal', room: null, drones: [], media: 0, livePoints: 0, listening: false, heard: '', hands: null, message: '', braking: '',
}
const listeners = new Set<() => void>()
export const get = () => state
export function set(change: Partial<State>) {
  state = { ...state, ...change }
  listeners.forEach((l) => l())
}
export function use<T>(pick: (s: State) => T): T {
  return useSyncExternalStore((l) => (listeners.add(l), () => listeners.delete(l)), () => pick(state))
}

/** Changes many times a second, so it stays outside React. The canvases read it. */
export const live = {
  telemetry: { state: 'offline', airborne: false, battery: null, altitude: null, speed: null, vz: 0, yaw: null, pitch: 0, roll: 0, gimbal: 0, satellites: null, x: 0, y: 0, distance: 0, flight_seconds: 0, recording: false, message: '', braking: '', program: null, progress: null, fps: 0 } as Telemetry,
  boxes: [] as { id: number; label: string; score: number; box: Box }[],
  lock: null as null | { label: string; state: string; score: number; box: Box },
  pose: [0, 0, 0, 0, 0], seen: null as [number, number] | null, taken: 0, own: false, width: 1280, height: 720, trail: [] as [number, number, number][], pin: null as [number, number] | null,
}
export const onPicture = new Set<(picture: ImageBitmap, kind: number) => void>()
/** Where the simulated camera is: seconds, x, y, z, yaw, pitch, and the take-off point x, y. */
export const onView = new Set<(view: number[]) => void>()
export const onTelemetry = new Set<() => void>()
export const onEvent = new Set<(event: any) => void>()

let socket: WebSocket | null = null
let number = 0
const waiting = new Map<number, (r: { ok: boolean; text: string | null }) => void>()

export const send = (data: unknown) => { if (socket?.readyState === 1) socket.send(JSON.stringify(data)) }
export const sendBytes = (data: Blob | ArrayBuffer) => { if (socket?.readyState === 1 && socket.bufferedAmount < 600_000) socket.send(data) }

function line(entry: Omit<Line, 'at'>) {
  const lines = state.lines.filter((l) => l.id !== entry.id && !(entry.who === 'wingman' && l.live))
  set({ lines: [...lines, { ...entry, at: Date.now() }].slice(-60) })
}
export const note = (text: string, who: Line['who'] = 'note') => line({ id: `n${number++}`, who, text })

/** Runs an action. Failures are shown to the person, so callers may ignore the result. */
export function act(name: string, args: Record<string, unknown> = {}): Promise<{ ok: boolean; text: string | null }> {
  const id = ++number
  return new Promise((resolve) => {
    if (socket?.readyState !== 1) { note('Wingman is not running. Start it again in the terminal.', 'warning'); resolve({ ok: false, text: null }); return }
    waiting.set(id, (r) => { if (!r.ok && r.text) note(r.text, 'warning'); resolve(r) })
    send({ type: 'act', id, name, arguments: args })
  })
}
export const hear = (text: string) => send({ type: 'hear', text })
export async function api(path: string, body?: unknown, method = body === undefined ? 'GET' : 'POST') {
  const r = await fetch(path, { method, body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body) })
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(data.error ?? 'That did not work.')
  return data
}
export async function change(settings: Partial<Settings>) {
  if (state.settings) set({ settings: { ...state.settings, ...settings } })   // shown at once, corrected by the answer
  try { set({ settings: await api('/api/settings', settings) }) } catch (e) { note(String((e as Error).message), 'warning') }
}

function handle(e: any) {
  switch (e.type) {
    case 'telemetry': {
      const was = live.telemetry
      live.telemetry = e
      if (e.airborne) {
        const last = live.trail.at(-1)
        if (!was.airborne) live.trail = []
        if (!last || Math.hypot(e.x - last[0], e.y - last[1], e.altitude - last[2]) > 0.25) live.trail = [...live.trail.slice(-900), [e.x, e.y, e.altitude]]
      }
      if (state.flight !== e.state || state.program !== e.program || state.message !== e.message || state.braking !== e.braking) set({ flight: e.state, program: e.program, message: e.message, braking: e.braking })
      onTelemetry.forEach((l) => l())
      return
    }
    case 'vision': live.boxes = e.boxes; live.lock = e.lock; live.seen = e.seen ?? null; live.taken = performance.now() / 1000 - (e.age ?? 0); if ((e.lock?.label ?? null) !== state.locked) set({ locked: e.lock?.label ?? null }); return
    case 'hello':
      set({ source: e.source, title: e.title, fov: e.fov, mode: e.mode, settings: e.settings, personas: e.personas, shots: e.shots, pending: e.pending, jobs: e.jobs, recording: e.recording, scan: e.scan, hunt: e.hunt,
        film: e.film, game: e.game, track: e.track, linkMode: e.link_mode, scene: e.scene, labels: e.labels })
      break
    case 'source': live.trail = []; live.pin = null; live.boxes = []; live.lock = null; set({ source: e.source, title: e.title, fov: e.fov, linkMode: e.mode, scene: e.scene, drones: [], message: '' }); break
    case 'speaking': line({ id: e.id, who: 'wingman', text: e.text, live: true }); break
    case 'say': line({ id: e.id, who: e.who, text: e.text, error: e.error }); break
    case 'note': note(e.text); break
    case 'event': note(e.text); break
    case 'warning': note(e.text, 'warning'); break
    case 'alert': line({ id: `a${number++}`, who: 'alert', text: e.text, photo: e.photo }); set({ media: state.media + 1 }); break
    case 'result': waiting.get(e.id)?.(e); waiting.delete(e.id); return
    case 'approval': set({ pending: e.pending }); break
    case 'brain': set({ brain: e.state, tool: e.tool ?? null }); if (e.message) note(e.message, 'warning'); break
    case 'job': set({ jobs: e.on ? [...new Set([...state.jobs, e.name])] : state.jobs.filter((j) => j !== e.name) }); break
    case 'recording': set({ recording: e.on }); break
    case 'media': set({ media: state.media + 1 }); break
    case 'scan': set({ scan: e, ...(e.state === 'ready' ? { media: state.media + 1, room: e.id } : {}) }); break
    case 'scan_live': set({ livePoints: e.points }); break
    case 'hunt': set({ hunt: e.hunt }); break
    case 'game': set({ game: e.game }); break
    case 'film': set({ film: e.film }); break
    case 'track': set({ track: e.track }); break
    case 'mode': set({ mode: e.mode }); break
    case 'labels': set({ labels: e.on }); break
    case 'settings': set({ settings: e.settings }); break
    case 'choose_drone': set({ drones: e.devices }); break
    case 'link': set({ message: e.message }); break
  }
  onEvent.forEach((l) => l(e))
}

export function connect() {
  const ws = new WebSocket(`ws://${location.host}/ws`)
  ws.binaryType = 'arraybuffer'
  socket = ws
  ws.onopen = () => { set({ online: true }); alive() }
  ws.onclose = () => {
    set({ online: false })
    waiting.forEach((w) => w({ ok: false, text: null }))
    waiting.clear()
    setTimeout(connect, 1200)
  }
  ws.onmessage = async (m) => {
    if (typeof m.data === 'string') return handle(JSON.parse(m.data))
    const kind = new Uint8Array(m.data, 0, 1)[0]
    if (kind === 3) {
      const v = new DataView(m.data, 1)
      const view = [v.getFloat64(0, true), ...[8, 12, 16, 20, 24, 28, 32].map((o) => v.getFloat32(o, true))]
      return onView.forEach((l) => l(view))
    }
    try {
      if (kind === 1) {
        const v = new DataView(m.data, 1, 20)
        const pose = [0, 4, 8, 12, 16].map((o) => v.getFloat32(o, true))
        const picture = await createImageBitmap(new Blob([new Uint8Array(m.data, 21)], { type: 'image/jpeg' }))
        if (!live.own) { live.pose = pose; live.width = picture.width; live.height = picture.height }
        onPicture.forEach((l) => l(picture, 1))
        picture.close()
      } else {
        const picture = await createImageBitmap(new Blob([new Uint8Array(m.data, 1)], { type: 'image/jpeg' }))
        onPicture.forEach((l) => l(picture, 2))
        picture.close()
      }
    } finally {
      if (kind === 1) send({ type: 'drawn' })
    }
  }
}
const alive = () => send({ type: 'alive', shown: !document.hidden })
setInterval(alive, 1000)
document.addEventListener('visibilitychange', alive)

if (new URLSearchParams(location.search).has('test')) (window as any).live = live
