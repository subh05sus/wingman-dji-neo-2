import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { closeCamera, openCamera, toggleHands, watchHead } from './camera'
import { Feed } from './feed'
import { cover, Hud, turned } from './hud'
import { FlightMap } from './map'
import { closePanel, DOCK, Panels } from './panels'
import { act, api, change, connect, get, hear, live, note, onEvent, send, set, use, type Line } from './store'
import { Button, Hold, Icon } from './ui'
import { canListen, isAlways, listen, useVoice } from './voice'

const Room = lazy(() => import('./room').then((m) => ({ default: m.Room })))
const MODES = [['normal', 'Normal'], ['night', 'Night'], ['edges', 'Edges'], ['depth', 'Depth'], ['heat', 'Heat']]
const BRAKING: Record<string, string> = { on: 'Obstacle braking on', checking: 'Checking obstacle braking', unknown: 'Obstacle braking not confirmed', off: 'Obstacle braking is off' }
const FLIGHT: Record<string, string> = { offline: 'Offline', connecting: 'Connecting', ready: 'On the ground', watching: 'Watching', taking_off: 'Taking off', flying: 'Flying', landing: 'Landing', link_lost: 'Connection lost' }

export function App() {
  const view = use((s) => s.view), source = use((s) => s.source), online = use((s) => s.online), room = use((s) => s.room)
  const [bare, setBare] = useState(false)
  useVoice()
  useEffect(() => { connect() }, [])
  useKeys(() => setBare((b) => !b))
  const none = source === 'none' || source === 'off'
  return (
    <main className="app" data-view={view} data-source={source} data-bare={bare} data-none={none}>
      <Picture />
      {view === 'visor' ? <Captions /> : <>
        {none ? <Start /> : <>
          <Top />
          {view === 'helmet' && <Helmet />}
          <Dock />
          <div className="left"><HuntCard /><GameCard />{source !== 'webcam' && <FlightMap />}</div>
          <Controls />
          <div className="middle"><Approval /><Captions /><Command /></div>
          <Panels />
        </>}
        {room && <Suspense><Room key={room} url={room === 'live' ? '/api/scan/live' : `/rooms/${room}/room.bin`} id={room === 'live' ? undefined : room} name={room === 'live' ? 'So far' : 'Your room'} onClose={() => set({ room: null })} /></Suspense>}
      </>}
      {!online && <div className="offline" role="alert">Wingman is not answering. Is it still running in the terminal?</div>}
      <Music />
    </main>
  )
}

function Picture() {
  const feed = useRef<HTMLCanvasElement>(null), hud = useRef<HTMLCanvasElement>(null), engine = useRef<Feed | null>(null), marks = useRef<Hud | null>(null), from = useRef<[number, number] | null>(null)
  const mode = use((s) => s.mode), source = use((s) => s.source), view = use((s) => s.view)
  useEffect(() => { const f = (engine.current = new Feed(feed.current!)), h = (marks.current = new Hud(hud.current!))
    const pick = (e: { type: string; source?: string; scene?: string }) => { if (e.type === 'hello' || e.type === 'source') f.scene(e.source === 'sim' ? e.scene! : null) }
    pick({ type: 'hello', source: get().source, scene: get().scene }); onEvent.add(pick)
    return () => { onEvent.delete(pick); f.close(); h.close() }
  }, [])
  useEffect(() => { if (engine.current) engine.current.mode = mode }, [mode])
  useEffect(() => {
    if (source === 'none' || source === 'off') engine.current?.clear()
    if (source !== 'webcam') return
    let open = true
    openCamera().then((v) => { if (open) engine.current?.webcam(v); else closeCamera() }, (e) => { open = false; note(e.message, 'warning') })
    return () => { engine.current?.webcam(null); if (open) { open = false; closeCamera() } }
  }, [source])
  const at = (e: React.PointerEvent) => { const c = cover(innerWidth, innerHeight), p = turned((e.clientX - c.x) / c.w, (e.clientY - c.y) / c.h, live.pose.slice(3, 5), live.seen); return [p.u, p.v] as const }
  return (
    <>
      <canvas ref={feed} className="feed" />
      <canvas ref={hud} className="hud" onPointerDown={(e) => { if (view !== 'normal' || e.button) return; from.current = [e.clientX, e.clientY]; e.currentTarget.setPointerCapture(e.pointerId) }}
        onPointerMove={(e) => { const f = from.current; if (f && marks.current) marks.current.drag = Math.hypot(e.clientX - f[0], e.clientY - f[1]) > 12 ? [Math.min(f[0], e.clientX), Math.min(f[1], e.clientY), Math.abs(e.clientX - f[0]), Math.abs(e.clientY - f[1])] : null }}
        onPointerCancel={() => { from.current = null; if (marks.current) marks.current.drag = null }}
        onPointerUp={(e) => {
          const f = from.current, d = marks.current?.drag
          from.current = null
          if (marks.current) marks.current.drag = null
          if (!f) return
          const [x1, y1] = at(e)
          if (d) { const c = cover(innerWidth, innerHeight), x = Math.max(0, (d[0] - c.x) / c.w), y = Math.max(0, (d[1] - c.y) / c.h); act('lock_box', { x, y, w: Math.min(1 - x, d[2] / c.w), h: Math.min(1 - y, d[3] / c.h) }) }
          else if (x1 >= 0 && x1 <= 1 && y1 >= 0 && y1 <= 1) act('lock_at', { x: x1, y: y1 })
        }} />
    </>
  )
}

function Start() {
  const source = use((s) => s.source), drones = use((s) => s.drones), online = use((s) => s.online)
  const [busy, setBusy] = useState(''), [drone, setDrone] = useState(false)
  const go = async (name: string, args = {}) => { setBusy(name); await act('connect', { source: name, ...args }); setBusy('') }
  useEffect(() => { if (source === 'neo2') setDrone(false) }, [source])
  return (
    <section className="start">
      <svg className="start-rings" viewBox="-300 -300 600 600" aria-hidden="true"><circle r="288" /><circle r="250" strokeDasharray="2 11" /><path d="M-204-142a248 248 0 0 0 0 284M204-142a248 248 0 0 1 0 284" /><circle r="186" strokeDasharray="120 26" /></svg>
      <h1>Wingman</h1><p>What should I look through?</p>
      <div className="choices">
        <button type="button" disabled={!online || Boolean(busy)} onClick={() => go('sim', { scene: 'town' })}><Icon name="town" size={30} /><b>Practice town</b><span>A simulated drone in a small square. Nothing can break.</span></button>
        <button type="button" disabled={!online || Boolean(busy)} onClick={() => go('sim', { scene: 'room' })}><Icon name="rooms" size={30} /><b>Practice room</b><span>Small, indoors and full of things to find.</span></button>
        <button type="button" disabled={!online || Boolean(busy)} onClick={() => go('webcam')}><Icon name="photo" size={30} /><b>This Mac's camera</b><span>Treasure hunt, guard, scans and the helmet. No flying.</span></button>
        <button type="button" disabled={!online || Boolean(busy)} onClick={() => setDrone(true)}><Icon name="drone" size={30} /><b>My Neo 2</b><span>Starts with the picture only. Flying is a separate step.</span></button>
      </div>
      {drones.length > 1 && <div className="row">{drones.map((d) => <Button key={d.id} onClick={() => act('choose_drone', { id: d.id })}>{d.name ?? d.id}</Button>)}</div>}
      {drone && <Neo onClose={() => setDrone(false)} onGo={(mode) => go('neo2', { mode })} />}
    </section>
  )
}

const CHECKS = ['DJI Fly is closed on every phone nearby', 'I am outdoors, or in a large empty room, with 3 metres of space', 'The propellers and guards are whole and clean', 'I can see the drone the whole time, and nobody is underneath', 'Flying is allowed here']
function Neo({ onClose, onGo }: { onClose: () => void; onGo: (mode: string) => void }) {
  const [network, setNetwork] = useState<{ stays_online: boolean } | null>(null), [fly, setFly] = useState(false), [done, setDone] = useState<number[]>([])
  useEffect(() => { api('/api/network').then(setNetwork).catch(() => {}) }, [])
  return (
    <div className="sheet-back" onClick={(e) => e.target === e.currentTarget && onClose()}><div className="sheet" role="dialog" aria-label="Connect the Neo 2">
      <header><h2>{fly ? 'Before you fly' : 'Connect the Neo 2'}</h2><Button kind="quiet" icon="close" aria-label="Close" onClick={onClose} /></header>
      {!fly ? <>
        <ol className="steps"><li>Turn the drone on and close DJI Fly.</li><li>When I ask, hold its power button for three seconds.</li><li>This Mac joins the drone's Wi-Fi and goes back to yours afterwards.</li></ol>
        {network && !network.stays_online && <p className="warning">This Mac is online through Wi-Fi, so Claude goes silent while it is on the drone's Wi-Fi. Direct controls, lock-on and shots still work. Plug in your phone by cable and share its internet to keep Claude.</p>}
        {network?.stays_online && <p className="good">You stay online through another connection, so Claude keeps working.</p>}
        <p className="hint">This connection is not made by DJI. It was worked out by the community on firmware 01.00.0500, and it has not been tried on your drone yet. Start with the picture only.</p>
        <div className="row"><Button kind="main" onClick={() => onGo('view')}>Picture only</Button><Button onClick={() => setFly(true)}>I want to fly</Button></div>
      </> : <>
        <div className="checks">{CHECKS.map((c, i) => <label key={c}><input type="checkbox" checked={done.includes(i)} onChange={() => setDone((d) => (d.includes(i) ? d.filter((x) => x !== i) : [...d, i]))} />{c}</label>)}</div>
        <div className="good"><b>Always on, and cannot be switched off here</b><ul><li>The drone's own obstacle braking, checked before every take-off</li><li>Height and distance limits, held twice</li><li>Coming back at 20% battery, landing at 10%</li><li>Stopping when something is in the way or a person is close in front</li></ul></div>
        <p className="hint">Braking can miss thin wires, glass, bare branches and anything in the dark, just as in DJI Fly. First flight: stay at knee to head height, test Stop and Land, and keep a hand near the keyboard. Land may need a second press.</p>
        <div className="row"><Button kind="main" disabled={done.length < CHECKS.length} onClick={async () => { await change({ real_flight: true }); onGo('fly') }}>Connect for flying</Button><Button onClick={() => setFly(false)}>Back</Button></div>
      </>}
    </div></div>
  )
}

function Top() {
  const title = use((s) => s.title), flight = use((s) => s.flight), mode = use((s) => s.mode), view = use((s) => s.view), message = use((s) => s.message), jobs = use((s) => s.jobs), source = use((s) => s.source), recording = use((s) => s.recording), braking = use((s) => s.braking)
  return (
    <>
      <div className="corner top-left"><b>{title}</b><span data-state={flight}>{source === 'webcam' && flight === 'ready' ? 'On' : message && flight !== 'flying' ? message : FLIGHT[flight] ?? flight}</span>{braking && <span className="braking" data-braking={braking}><Icon name="guard" size={16} />{BRAKING[braking]}</span>}{recording && <span className="live-dot">Recording</span>}{jobs.includes('guard') && <span>On guard</span>}</div>
      <div className="corner top-right"><div className="segments" role="radiogroup" aria-label="Vision">{MODES.map(([k, t]) => <button type="button" role="radio" key={k} aria-checked={mode === k} onClick={() => act('view', { mode: k })}>{t}</button>)}</div>
        <Button icon="helmet" aria-pressed={view === 'helmet'} onClick={() => set({ view: view === 'helmet' ? 'normal' : 'helmet' })}>Helmet</Button></div>
    </>
  )
}
const Dock = () => {
  const panel = use((s) => s.panel)
  return <nav className="dock" aria-label="Features">{DOCK.map(([k, t]) => <button type="button" key={k} aria-pressed={panel === k} onClick={() => set({ panel: panel === k ? null : k })}><Icon name={k} /><span>{t}</span></button>)}</nav>
}

function Controls() {
  const flight = use((s) => s.flight), source = use((s) => s.source), mode = use((s) => s.linkMode), recording = use((s) => s.recording), program = use((s) => s.program)
  const braking = use((s) => s.braking), [trusted, setTrusted] = useState(false)
  const canFly = source === 'sim' || (source === 'neo2' && mode === 'fly'), up = ['flying', 'taking_off', 'landing', 'link_lost'].includes(flight)
  return (
    <div className="controls">
      <div className="row"><Button icon="photo" title="Photo (C)" onClick={() => act('photo').then((r) => r.ok && note('Photo saved'))}>Photo</Button><Button className="record" aria-pressed={recording} title="Record (V)" onClick={() => act('record', { on: !recording })}><i />{recording ? 'Stop clip' : 'Record'}</Button></div>
      {canFly && (up ? <div className="row flight-row"><button type="button" className="big land" onClick={() => act('land')}>Land</button><button type="button" className="big stop" data-busy={Boolean(program)} onClick={() => act('stop')}>Stop</button></div>
        : braking === 'unknown' && !trusted ? <div className="card"><p>The drone did not say whether its obstacle braking is on. Look in DJI Fly under Safety, close DJI Fly again, then confirm.</p><Button onClick={() => act('trust_brake').then((r) => r.ok && setTrusted(true))}>It is on</Button></div>
        : flight === 'ready' && <Hold onDone={() => act('takeoff')}>Hold to take off</Hold>)}
    </div>
  )
}

function Approval() {
  const pending = use((s) => s.pending)
  const [left, setLeft] = useState(0)
  useEffect(() => { if (!pending) return; const f = () => setLeft(Math.max(0, Math.round(pending.expires - Date.now() / 1000))); f(); const t = setInterval(f, 500); return () => clearInterval(t) }, [pending])
  if (!pending) return null
  return <div className="approval" role="alertdialog" aria-label="Take-off"><p><b>{pending.who === 'You' ? 'Ready to take off' : 'Wingman would like to take off'}</b><span>{pending.who === 'You' ? 'Clear the space around the drone.' : pending.why}</span></p><div className="row"><Hold onDone={() => act('approve', { id: pending.id })}>Hold to take off</Hold><Button onClick={() => act('decline')}>Not now<span className="tabular dim">{left}</span></Button></div></div>
}

function Captions() {
  const lines = use((s) => s.lines), view = use((s) => s.view), heard = use((s) => s.heard)
  const [, tick] = useState(0)
  useEffect(() => { const t = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(t) }, [])
  const now = Date.now(), long = (l: Line) => (l.live ? 1e9 : l.who === 'alert' ? 60_000 : l.who === 'note' ? 4500 : 5000 + l.text.length * 70)
  const shown = lines.filter((l) => now - l.at < long(l)).slice(view === 'visor' ? -1 : -3)
  return <div className="captions" role="log" aria-live="polite">{shown.map((l) => <p key={l.id} data-who={l.who} data-error={l.error}>{l.photo && <img src={`/media/${l.photo}`} alt="" />}{l.text}</p>)}{heard && <p data-who="you" className="hearing">{heard}</p>}</div>
}

const TOOLS: Record<string, string> = { look: 'Looking', lock_on: 'Locking on', shot: 'Flying the shot', move: 'Moving', find: 'Searching', count: 'Counting', read: 'Reading', look_around: 'Looking around', request_takeoff: 'Asking for take-off', film_plan: 'Planning the film', come_back: 'Coming back' }
function Command() {
  const brain = use((s) => s.brain), tool = use((s) => s.tool), listening = use((s) => s.listening), hands = use((s) => s.hands)
  const [text, setText] = useState('')
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => { const f = (e: KeyboardEvent) => { if (e.key === 'Enter' && document.activeElement === document.body) { e.preventDefault(); input.current?.focus() } }; addEventListener('keydown', f); return () => removeEventListener('keydown', f) }, [])
  const busy = brain === 'thinking' || brain === 'acting'
  return (
    <form className="command" data-state={listening ? 'listening' : busy ? 'busy' : ''} onSubmit={(e) => { e.preventDefault(); if (text.trim()) hear(text); setText(''); input.current?.blur() }}>
      <button type="button" className="orb" aria-pressed={listening} aria-label={listening ? 'Stop listening' : 'Talk'} title={canListen ? 'Click, or hold Space, and talk' : 'This browser cannot listen'} onClick={() => listen(!listening)}><Icon name="mic" size={22} /></button>
      <input ref={input} value={text} aria-label="Tell Wingman what to do" placeholder={listening ? (isAlways() ? 'Say "Wingman" first' : 'Listening') : busy ? (tool && TOOLS[tool]) || 'Thinking' : hands ?? 'Circle that umbrella'} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === 'Escape' && input.current?.blur()} />
      {text ? <button type="submit" className="side" aria-label="Send"><Icon name="send" /></button> : <button type="button" className="side" aria-pressed={hands !== null} aria-label="Fly with your hand" title="Fly with your hand" onClick={toggleHands}><Icon name="hand" /></button>}
    </form>
  )
}

function HuntCard() {
  const h = use((s) => s.hunt)
  if (!h) return null
  const photos = h.rounds.filter((r) => r.photo)
  return (
    <section className="card hunt" aria-label="Treasure hunt">
      {h.phase === 'scouting' && <><h3>Show me around</h3><p>Turn the camera slowly across the whole scene.</p><progress value={h.looks || undefined} max={7} /></>}
      {h.phase === 'choosing' && <><h3>Hiding the treasure</h3><p>Writing riddles about things I saw.</p><progress /></>}
      {h.phase === 'playing' && <>
        <header><span>Riddle {h.at + 1} of {h.rounds.length}</span><b className="tabular">{h.score} points</b></header>
        <blockquote key={h.at}>{h.riddle}</blockquote>
        {h.hints.map((x) => <p key={x} className="clue">{x}</p>)}
        {h.warmth !== null && <div className="warmth"><meter min={0} max={100} value={h.warmth} /><span>{h.warmth > 75 ? 'Hot' : h.warmth > 45 ? 'Warm' : h.warmth > 15 ? 'Cool' : 'Cold'}</span></div>}
        <Button kind="main" disabled={h.busy} onClick={() => act('hunt_check').then((r) => r.text && note(r.text))}>{h.busy ? 'Looking closely' : 'Is this it?'}</Button>
        <div className="row"><Button disabled={!h.hints_left} onClick={() => act('hunt_hint')}>{h.hints_left ? 'Hint, 20 points' : 'No hints left'}</Button><Button kind="quiet" onClick={() => act('hunt_skip').then((r) => r.text && note(r.text))}>Skip</Button><Button kind="quiet" onClick={() => act('hunt_stop')}>End</Button></div></>}
      {h.phase === 'done' && <><h3>{h.score} points</h3><ol className="found">{h.rounds.map((r, i) => <li key={i}>{r.photo ? <img src={`/media/${r.photo}`} alt="" /> : <i />}<span><b>{r.name}</b><small>{r.found ? `${r.points} points, ${r.seconds} s` : 'Skipped'}</small></span></li>)}</ol>{!photos.length && <p>Better luck next time.</p>}
        <div className="row"><Button kind="main" onClick={() => act('hunt_start')}>Again</Button><Button kind="quiet" onClick={() => act('hunt_stop')}>Close</Button></div></>}
    </section>
  )
}

function GameCard() {
  const g = use((s) => s.game)
  const [now, setNow] = useState(Date.now())
  useEffect(() => { if (!g) return; const t = setInterval(() => setNow(Date.now()), 100); return () => clearInterval(t) }, [g])
  if (!g) return null
  return (
    <section className="card game" role="status">
      {g.kind === 'rings' ? g.seconds !== undefined ? <><h3>{g.seconds.toFixed(1)} seconds</h3><p>{g.best === g.seconds ? 'Your best run' : `Best: ${g.best?.toFixed(1)} seconds`}</p></> : <><h3 className="tabular">{g.began ? Math.max(0, now / 1000 - g.began).toFixed(1) : '0.0'} s</h3><p>Ring {(g.next ?? 0) + 1} of {g.total}</p></>
        : <><h3>{g.phase === 'hiding' ? g.left : g.phase === 'seeking' ? 'Seeking' : g.phase === 'found' ? 'Found you' : 'You win'}</h3><p>{g.phase === 'hiding' ? 'Go and hide' : g.seconds ? `${g.seconds} seconds` : 'Stay very still'}</p></>}
      <Button kind="quiet" onClick={() => act('stop')}>End game</Button>
    </section>
  )
}

/** You inside the helmet: your camera fills the screen, the drone's picture floats in front of you. */
function Helmet() {
  const holder = useRef<HTMLDivElement>(null), box = useRef<HTMLDivElement>(null), ring = useRef<HTMLDivElement>(null)
  useEffect(() => {
    let end: (() => void) | null = null, gone = false
    const app = document.querySelector<HTMLElement>('.app')!
    const shown = { x: 0, y: 0 }
    watchHead((x, y, eye) => {
      shown.x += (x - shown.x) * 0.3; shown.y += (y - shown.y) * 0.3
      app.style.setProperty('--head-x', shown.x.toFixed(3)); app.style.setProperty('--head-y', shown.y.toFixed(3))
      const r = ring.current, b = box.current, v = holder.current?.querySelector('video')
      if (!r || !b || !v) return
      r.style.opacity = eye ? '1' : '0'
      if (eye) { const k = Math.max(b.clientWidth / v.videoWidth, b.clientHeight / v.videoHeight), w = v.videoWidth * k, h = v.videoHeight * k; r.style.transform = `translate(${(b.clientWidth - w) / 2 + eye.x * w}px, ${(b.clientHeight - h) / 2 + eye.y * h}px) scale(${Math.max(0.5, (eye.r * w) / 46)})` }
    }).then(({ camera, stop }) => {
      if (gone) return stop()
      const v = document.createElement('video'); v.srcObject = camera.srcObject; v.muted = true; v.playsInline = true; v.play(); holder.current?.append(v)
      end = () => { stop(); v.srcObject = null; v.remove() }
    }, (e) => { note(e.message, 'warning'); set({ view: 'normal' }) })
    return () => { gone = true; end?.(); app.style.removeProperty('--head-x'); app.style.removeProperty('--head-y') }
  }, [])
  return <div className="helmet" ref={box}><div ref={holder} className="face" /><div className="visor-glass" /><div ref={ring} className="eye"><svg viewBox="-50 -50 100 100"><circle r="40" strokeDasharray="70 14" /><circle r="31" strokeDasharray="3 8" /><path d="M-48 0h-9M48 0h9" /></svg></div></div>
}

function Music() {
  const player = useRef<HTMLAudioElement>(null)
  useEffect(() => {
    const f = (e: any) => {
      const a = player.current!
      if (e.type !== 'music') return
      if (!e.play) return a.pause()
      a.src = `/api/track?${Date.now()}`; a.currentTime = 0
      setTimeout(() => a.play().catch(() => note('Click the page once so that it may play music.', 'warning')), Math.max(0, e.at * 1000 - Date.now()))
    }
    onEvent.add(f)
    return () => { onEvent.delete(f) }
  }, [])
  return <audio ref={player} />
}

/** Keys drive the drone only while no field is being typed in. Letting go means hover. */
function useKeys(toggleBare: () => void) {
  useEffect(() => {
    const down = new Set<string>()
    let moving = false
    const typing = () => /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName ?? '') && (document.activeElement as HTMLInputElement).type !== 'range'
    const axis = (a: string, b: string) => Number(down.has(a)) - Number(down.has(b))
    const timer = setInterval(() => {
      const k = down.has('ShiftLeft') ? 1 : Math.min(1, 0.25 + 0.75 * (get().settings?.speed ?? 0.5))
      const value = [axis('KeyD', 'KeyA') * k, axis('KeyW', 'KeyS') * k, axis('ArrowUp', 'ArrowDown') * k, axis('ArrowRight', 'ArrowLeft') * Math.min(0.9, k)]
      const on = value.some(Boolean) && live.telemetry.airborne
      if (on || moving) send({ type: 'sticks', from: 'keys', value })
      moving = on
    }, 50)
    const press = (e: KeyboardEvent) => {
      if (e.code === 'Escape') { if (live.telemetry.airborne) act('stop'); else if (get().room) set({ room: null }); closePanel(); (document.activeElement as HTMLElement)?.blur(); return }
      if (typing() || e.metaKey || e.ctrlKey || e.altKey || get().room || get().view === 'visor') return
      if (e.code === 'Space') { if ((document.activeElement as HTMLElement)?.tagName === 'BUTTON') (document.activeElement as HTMLElement).blur(); e.preventDefault(); if (!e.repeat) listen(true); return }
      if (/^(Key[WASD]|Arrow\w+|ShiftLeft)$/.test(e.code)) { down.add(e.code); if (e.code.startsWith('Arrow')) e.preventDefault(); return }
      if (e.repeat) return
      const s = get()
      if (e.code === 'KeyL' && live.telemetry.airborne) act('land')
      else if (e.code === 'KeyC' && s.source !== 'none') act('photo').then((r) => r.ok && note('Photo saved'))
      else if (e.code === 'KeyV' && s.source !== 'none') act('record', { on: !s.recording })
      else if (e.code === 'KeyH') toggleBare()
      else if (/^Digit[1-5]$/.test(e.code) && s.source !== 'none') act('view', { mode: MODES[Number(e.code[5]) - 1][0] })
    }
    const release = (e: KeyboardEvent) => { down.delete(e.code); if (e.code === 'Space' && !typing() && !isAlways()) listen(false) }
    const drop = () => down.clear()
    addEventListener('keydown', press); addEventListener('keyup', release); addEventListener('blur', drop)
    return () => { clearInterval(timer); removeEventListener('keydown', press); removeEventListener('keyup', release); removeEventListener('blur', drop) }
  }, [])
}
