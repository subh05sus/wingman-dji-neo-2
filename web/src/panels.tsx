import { useEffect, useRef, useState } from 'react'
import { act, api, change, get, note, set, use, type Panel } from './store'
import { Button, Flight, Icon, Slider, Switch } from './ui'
import { canListen, chosenVoice, chooseVoice, isAlways, setAlways, voices } from './voice'

const TITLES: Record<Exclude<Panel, null>, string> = { shots: 'Shots', film: 'Film', games: 'Games', rooms: 'Room to 3D', guard: 'Guard and narrator', library: 'Library', phone: 'Phone', settings: 'Settings' }
export const DOCK: [Exclude<Panel, null>, string][] = [['shots', 'Shots'], ['film', 'Film'], ['games', 'Games'], ['rooms', '3D'], ['guard', 'Guard'], ['library', 'Library'], ['phone', 'Phone'], ['settings', 'Settings']]

export function Panels() {
  const panel = use((s) => s.panel)
  if (!panel) return null
  const Body = { shots: Shots, film: Film, games: Games, rooms: Rooms, guard: Guard, library: Library, phone: Phone, settings: Settings }[panel]
  return (
    <aside className="panel" key={panel} aria-label={TITLES[panel]}>
      <header><h2>{TITLES[panel]}</h2><Button kind="quiet" icon="close" aria-label="Close" onClick={() => set({ panel: null })} /></header>
      <div className="panel-body"><Body /></div>
    </aside>
  )
}

function Shots() {
  const shots = use((s) => s.shots), locked = use((s) => s.locked), flight = use((s) => s.flight), program = use((s) => s.program), speed = use((s) => s.settings?.speed ?? 0.5)
  const ready = Boolean(locked) && flight === 'flying'
  return (
    <>
      <p className="lead">{locked ? <>Locked on <b>{locked}</b>. <button type="button" className="link" onClick={() => act('release')}>Let go</button></> : 'Click something in the picture to lock on, or draw a box around it.'}</p>
      <div className="shots">{Object.entries(shots).map(([kind, s]) => (
        <button type="button" key={kind} className="shot" disabled={!ready} aria-pressed={program === s.title} title={s.about} onClick={() => act('shot', { kind }).then((r) => { if (r.text && r.text !== 'Done.') note(r.text) })}><Flight kind={kind} /><b>{s.title}</b></button>))}</div>
      {!ready && locked && <p className="hint">Take off first.</p>}
      <Slider label="Speed" value={speed} min={0.1} max={1} step={0.05} unit="%" onDone={(v) => change({ speed: v })} />
    </>
  )
}

const IDEAS = ['Film me like a hero intro', 'A calm travel film', 'A detective story in the rain', 'The trailer for a very boring superhero']
const LOOKS = { epic: 'Epic', warm: 'Warm', noir: 'Noir', clean: 'Clean' }
function Film() {
  const film = use((s) => s.film), track = use((s) => s.track), flight = use((s) => s.flight), shots = use((s) => s.shots)
  const [idea, setIdea] = useState('')
  const [busy, setBusy] = useState(false)
  const song = useRef<HTMLInputElement>(null)
  const plan = async (text: string) => { if (!text.trim()) return; setBusy(true); await act('film_plan', { idea: text }); setBusy(false) }
  const load = async (file?: File) => { if (!file) return; const body = new FormData(); body.append('file', file); setBusy(true); try { await api('/api/track', body); note('Song loaded. Cuts and dance moves follow its beat.') } catch (e) { note((e as Error).message, 'warning') } setBusy(false) }
  const working = film?.phase === 'shooting' || film?.phase === 'cutting'
  return (
    <>
      {!working && <form className="idea" onSubmit={(e) => { e.preventDefault(); plan(idea) }}>
        <label htmlFor="idea">What should it feel like?</label>
        <textarea id="idea" rows={2} value={idea} placeholder="Film me like a hero intro" onChange={(e) => setIdea(e.target.value)} />
        <div className="chips">{IDEAS.slice(1).map((i) => <button type="button" key={i} onClick={() => { setIdea(i); plan(i) }} disabled={busy}>{i}</button>)}</div>
        <Button kind={film ? 'plain' : 'main'} type="submit" disabled={busy}>{busy ? 'Thinking about it' : film ? 'Plan another' : 'Plan the film'}</Button>
      </form>}
      {film && <section className="film">
        <h3>{film.title}</h3><p className="hint">{film.subtitle}. {LOOKS[film.look as keyof typeof LOOKS]} look.</p>
        <ol>{film.shots.map((s, i) => <li key={i} data-state={s.state}><Flight kind={s.kind} /><span><b>{shots[s.kind]?.title}</b><small>{s.note || shots[s.kind]?.about}</small></span><em>{s.state === 'now' ? 'Filming' : s.state === 'done' || s.state === 'short' ? 'Done' : `${s.seconds.toFixed(0)} s`}</em></li>)}</ol>
        {film.phase === 'planned' && <Button kind="main" disabled={flight !== 'flying'} onClick={() => act('film_start')}>{flight === 'flying' ? 'Shoot' : 'Take off to shoot'}</Button>}
        {film.phase === 'cutting' && <p className="hint">Cutting the film</p>}
        {film.file && <video src={`/media/${film.file}`} controls playsInline />}
      </section>}
      <section><h3>Music</h3>
        <p className="hint">{track ? `${track.name}, ${track.bpm.toFixed(0)} beats a minute` : 'Add a song you may use. The film is cut to its beat, and the drone can dance to it.'}</p>
        <input ref={song} type="file" accept="audio/*" hidden onChange={(e) => load(e.target.files?.[0])} />
        <div className="row"><Button icon="music" onClick={() => song.current?.click()} disabled={busy}>{track ? 'Change song' : 'Add a song'}</Button>{track && <Button disabled={flight !== 'flying'} onClick={() => act('dance', { seconds: 40 })}>Dance</Button>}</div>
      </section>
    </>
  )
}

function Games() {
  const flight = use((s) => s.flight), source = use((s) => s.source), hunt = use((s) => s.hunt), game = use((s) => s.game)
  const [level, setLevel] = useState('normal')
  const start = (name: string, args = {}) => act(name, args).then((r) => r.ok && set({ panel: null }))
  return (
    <>
      <section className="feature"><h3>Treasure hunt</h3>
        <p>Wingman looks around, secretly picks real things it saw, and gives you riddles. Show the answer to the camera, or fly to it.</p>
        <div className="segments" role="radiogroup" aria-label="Level">{[['easy', 'Kids'], ['normal', 'Normal'], ['hard', 'Hard']].map(([k, t]) => <button type="button" role="radio" aria-checked={level === k} key={k} onClick={() => setLevel(k)}>{t}</button>)}</div>
        <Button kind="main" disabled={Boolean(hunt) && hunt!.phase !== 'done'} onClick={() => start('hunt_start', { level })}>{hunt && hunt.phase !== 'done' ? 'Hunt is running' : 'Start the hunt'}</Button>
        {source === 'sim' && flight !== 'flying' && <p className="hint">In the simulator, take off first so it can look all the way around.</p>}
      </section>
      <section><h3>Ring run</h3><p>Rings float in the live picture. Fly through all seven against the clock.</p><Button disabled={flight !== 'flying' || Boolean(game)} onClick={() => start('ring_run')}>{flight === 'flying' ? 'Show the rings' : 'Take off to play'}</Button></section>
      <section><h3>Hide and seek</h3><p>Twenty seconds to hide. Then Wingman comes looking.</p><Button disabled={Boolean(game)} onClick={() => start('hide_and_seek')}>Count down</Button></section>
      <section><h3>Fly in your own room</h3><p>Scan a room, then chase crystals through it with a virtual drone.</p><Button onClick={() => set({ panel: 'rooms' })}>Go to 3D rooms</Button></section>
    </>
  )
}

type RoomInfo = { id: string; name: string; points: number; size: number[]; measured: boolean; views: number }
type Media = { name: string; kind: string; video: boolean; time: number; note: string }
function useLibrary() {
  const version = use((s) => s.media)
  const [data, setData] = useState<{ media: Media[]; rooms: RoomInfo[] } | null>(null)
  const load = () => api('/api/library').then(setData).catch((e) => note(e.message, 'warning'))
  useEffect(() => { load() }, [version])
  return { data, load }
}

function Rooms() {
  const scan = use((s) => s.scan), flight = use((s) => s.flight), live = use((s) => s.livePoints)
  const { data, load } = useLibrary()
  const file = useRef<HTMLInputElement>(null)
  const [sent, setSent] = useState<number | null>(null)
  const upload = (f?: File) => {
    if (!f) return
    const r = new XMLHttpRequest(), body = new FormData()
    body.append('file', f)
    r.upload.onprogress = (e) => setSent(e.loaded / e.total)
    r.onloadend = () => { setSent(null); if (r.status !== 200) note(r.responseText ? JSON.parse(r.responseText).error : 'The upload stopped.', 'warning') }
    r.open('POST', '/api/scan/upload'); r.send(body)
  }
  const running = scan.state === 'collecting' || scan.state === 'building'
  return (
    <>
      {running ? <section className="feature"><h3>{scan.state === 'collecting' ? 'Looking around' : scan.step}</h3>
          <p>{scan.state === 'collecting' ? `${scan.views} pictures so far${live ? `, ${(live / 1000).toFixed(0)} thousand points` : ''}. Move sideways as well as turning.` : 'About half a minute.'}</p>
          {scan.state === 'building' && <progress value={scan.progress ?? 0} max={1} />}
          {scan.state === 'collecting' && <div className="row"><Button kind="main" onClick={() => act('scan_finish')}>Finish</Button>{live > 0 && <Button onClick={() => set({ room: 'live' })}>Peek</Button>}<Button kind="quiet" onClick={() => act('scan_cancel')}>Throw away</Button></div>}</section>
        : <section className="feature"><h3>New room</h3>
          <p>{flight === 'flying' ? 'Wingman flies a slow circle and looks outward. Give it two metres of space.' : 'Use the picture you see now, or film a slow walk around the room with your phone.'}</p>
          <div className="stack"><Button kind="main" onClick={() => act('scan_start')}>{flight === 'flying' ? 'Scan from the air' : 'Scan with this camera'}</Button>
            {flight === 'flying' && <Button onClick={() => act('scan_start', { manual: true })}>Map while I fly</Button>}
            <input ref={file} type="file" accept="video/*" hidden onChange={(e) => { upload(e.target.files?.[0]); e.target.value = '' }} />
            <Button icon="upload" disabled={sent !== null} onClick={() => file.current?.click()}>{sent === null ? 'Use a phone video' : `Uploading ${Math.round(sent * 100)}%`}</Button><Button icon="photo" onClick={() => act('relief')}>This picture in 3D</Button></div>
          {scan.error && <p className="problem">{scan.error}</p>}</section>}
      <section><h3>Your rooms</h3>{data && !data.rooms.length && <p className="hint">Finished rooms appear here.</p>}
        <ul className="rooms">{data?.rooms.map((r) => <li key={r.id}><button type="button" className="room-card" onClick={() => set({ room: r.id })}><img src={`/rooms/${r.id}/cover.jpg`} alt="" /><span><b>{r.name}</b><small>{r.views > 1 ? `${r.measured ? '' : 'about '}${r.size[0]} by ${r.size[1]} m` : 'One picture'}</small></span></button>
          <Delete what={r.name} onDelete={() => act('room_delete', { id: r.id }).then(load)} /></li>)}</ul></section>
    </>
  )
}

function Delete({ what, onDelete }: { what: string; onDelete: () => void }) {
  const [sure, setSure] = useState(false)
  useEffect(() => { if (sure) { const t = setTimeout(() => setSure(false), 3500); return () => clearTimeout(t) } }, [sure])
  return <Button kind={sure ? 'danger' : 'quiet'} icon={sure ? undefined : 'trash'} aria-label={`Delete ${what}`} onClick={() => (sure ? onDelete() : setSure(true))}>{sure ? 'Delete?' : ''}</Button>
}

function Guard() {
  const jobs = use((s) => s.jobs), s = use((x) => x.settings)!, flight = use((x) => x.flight)
  const [topic, setTopic] = useState(s.notify_topic)
  const clean = topic.trim().replace(/[^\w-]/g, '')
  return (
    <>
      <section><Switch label="Guard mode" about={flight === 'flying' ? 'Better with the drone parked. It flies for only about 19 minutes.' : 'Put the camera on a shelf. When a person appears you get a photo and an alert.'} on={jobs.includes('guard')} onChange={(on) => act('guard', { on })} />
        <Switch label="Nature narrator" about="Comments on what it sees, every quarter minute." on={jobs.includes('narrate')} onChange={(on) => act('narrate', { on })} /></section>
      <section><h3>Alerts on your phone</h3><p>The phone page shows them while it is open. To get them anywhere, use the free ntfy app and make up a long topic name that nobody can guess.</p>
        <label className="field">Topic<input value={topic} placeholder="Off" onChange={(e) => setTopic(e.target.value)} onBlur={() => clean !== s.notify_topic && change({ notify_topic: clean })} /></label>
        {s.notify_topic && <Switch label="Send the photo too" about="It then leaves this Mac and passes through ntfy.sh." on={s.notify_photos} onChange={(v) => change({ notify_photos: v })} />}</section>
      <section><h3>Ask about the picture</h3><div className="row wrap"><Button onClick={() => ask('read')}>Read a sign</Button><Button onClick={() => ask('count', { thing: 'people' })}>Count people</Button><Button onClick={() => ask('look_around')}>Describe this place</Button></div>
        <p className="hint">Lost something? Say "find my blue bottle".</p></section>
    </>
  )
}
const ask = async (name: string, args = {}) => { const r = await act(name, args); if (r.ok && r.text) note(r.text) }

function Library() {
  const { data, load } = useLibrary()
  const [chosen, setChosen] = useState<string[]>([])
  const [open, setOpen] = useState<Media | null>(null)
  const [busy, setBusy] = useState(false)
  if (!data) return null
  if (!data.media.length) return <p className="hint">Photos, clips and films land here. They stay on this Mac.</p>
  const pick = (n: string) => setChosen((c) => (c.includes(n) ? c.filter((x) => x !== n) : [...c, n]))
  const cut = async () => { setBusy(true); const r = await act('film_cut', { clips: chosen.join(','), look: 'clean' }); setBusy(false); if (r.ok) setChosen([]) }
  return (
    <>
      {open && <figure className="open">{open.video ? <video src={`/media/${open.name}`} controls autoPlay playsInline /> : <img src={`/media/${open.name}`} alt={open.note || 'Photo'} />}<figcaption>{open.note}</figcaption>
        <div className="row"><a className="button plain" href={`/media/${open.name}`} download>Download</a>{open.video && <Button onClick={() => pick(open.name)}>{chosen.includes(open.name) ? 'Leave out' : 'Use in a film'}</Button>}<Delete what={open.name} onDelete={() => api(`/media/${open.name}`, undefined, 'DELETE').then(() => { setOpen(null); load() }, (e) => note(e.message, 'warning'))} /></div></figure>}
      {chosen.length > 1 && <Button kind="main" disabled={busy} onClick={cut}>{busy ? 'Cutting' : `Cut ${chosen.length} clips into a film`}</Button>}
      <ul className="media">{data.media.map((m) => <li key={m.name}><button type="button" aria-pressed={open?.name === m.name} data-chosen={chosen.includes(m.name)} onClick={() => setOpen(m)}>{m.video ? <video src={`/media/${m.name}#t=0.5`} preload="metadata" muted playsInline tabIndex={-1} /> : <img src={`/media/${m.name}`} loading="lazy" alt="" />}<span>{{ photo: 'Photo', clip: 'Clip', film: 'Film', guard: 'Guard', treasure: 'Treasure', found: 'Found', reaction: 'Reaction', take: 'Take' }[m.kind] ?? m.kind}{m.video && <Icon name="play" size={13} />}</span></button></li>)}</ul>
    </>
  )
}

function Phone() {
  const [info, setInfo] = useState<{ on: boolean; url?: string; qr?: string; seen?: boolean }>({ on: false })
  useEffect(() => { const load = () => api('/api/phone').then(setInfo).catch(() => {}); load(); const t = setInterval(load, 2000); return () => clearInterval(t) }, [])
  const flip = (on: boolean) => api('/api/phone', { on }).then(setInfo).catch((e) => note(e.message, 'warning'))
  return (
    <>
      <section><Switch label="Phone page" about="Live picture, Stop, Land, shots and the treasure hunt, in your phone's browser. Same Wi-Fi as this Mac." on={info.on} onChange={flip} /></section>
      {info.on && <section className="qr"><img src={info.qr} alt="Code for your phone" /><p>{info.seen ? <><Icon name="check" size={18} /> Your phone is connected</> : 'Scan this with the phone camera.'}</p><p className="hint">The code is the key. Anyone who scans it can fly, so do not share it.</p></section>}
    </>
  )
}

const MODELS: [string, string][] = [['claude-opus-5-6', 'Opus 5.6, sharpest'], ['claude-sonnet-5-6', 'Sonnet 5.6, lighter'], ['claude-haiku-5-5', 'Haiku 5.5, quickest']]
function Settings() {
  const s = use((x) => x.settings)!, personas = use((x) => x.personas), labels = use((x) => x.labels), source = use((x) => x.source)
  const [list, setList] = useState(voices())
  const [always, setEver] = useState(isAlways())
  useEffect(() => { const f = () => setList(voices()); speechSynthesis.addEventListener('voiceschanged', f); return () => speechSynthesis.removeEventListener('voiceschanged', f) }, [])
  return (
    <>
      <section><h3>Picture from</h3><div className="row wrap"><Button onClick={() => set({ panel: null, source: 'none' })}>Change source</Button>{source !== 'off' && <Button kind="quiet" onClick={() => act('connect', { source: 'off' })}>Disconnect</Button>}</div></section>
      <section><h3>Manner</h3><div className="chips picks">{Object.entries(personas).map(([k, t]) => <button type="button" key={k} aria-pressed={s.persona === k} onClick={() => act('persona', { name: k })}>{t}</button>)}</div></section>
      <section><h3>Voice</h3>
        <Switch label="Talk back" on={s.voice_replies} onChange={(v) => change({ voice_replies: v })} />
        {canListen && <Switch label="Listen all the time" about={'Start with "Wingman". Stop and land work without it.'} on={always} onChange={(v) => { setEver(v); setAlways(v) }} />}
        <label className="field">Sounds like<select defaultValue={chosenVoice()} onChange={(e) => chooseVoice(e.target.value)}><option value="">Standard</option>{list.map((v) => <option key={v.name} value={v.name}>{v.name} ({v.lang})</option>)}</select></label>
        <label className="field">You speak<select defaultValue={localStorage.getItem('speech') ?? 'en-IN'} onChange={(e) => localStorage.setItem('speech', e.target.value)}><option value="en-IN">English (India)</option><option value="en-GB">English (UK)</option><option value="en-US">English (US)</option></select></label>
        <p className="hint">Chrome turns speech into text on Google's servers. Typing stays between this Mac and Claude.</p></section>
      <section><h3>Limits in the air</h3><Slider label="Height" value={s.max_altitude} min={2} max={30} unit="m" onDone={(v) => change({ max_altitude: v })} /><Slider label="Distance" value={s.max_distance} min={5} max={60} unit="m" onDone={(v) => change({ max_distance: v })} /><Slider label="Speed" value={s.speed} min={0.1} max={1} step={0.05} unit="%" onDone={(v) => change({ speed: v })} /></section>
      <section><h3>Display</h3><Switch label="Name what it sees" on={labels} onChange={(v) => act('labels', { on: v })} />
        <p className="hint">For display glasses, open <a href="/?view=visor" target="_blank" rel="noreferrer">the glasses view</a> and put it on that screen. Black is see-through there.</p>
        <label className="field">Claude model<select value={s.model} onChange={(e) => change({ model: e.target.value })}>{MODELS.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></label></section>
      <section><h3>Keys</h3><dl className="keylist"><dt>Esc</dt><dd>Stop</dd><dt>L</dt><dd>Land</dd><dt>W A S D</dt><dd>Fly</dd><dt>Arrows</dt><dd>Climb and turn</dd><dt>Shift</dt><dd>Faster</dd><dt>Space</dt><dd>Hold to talk</dd><dt>Enter</dt><dd>Type</dd><dt>C</dt><dd>Photo</dd><dt>V</dt><dd>Record</dd><dt>H</dt><dd>Hide controls</dd><dt>1 to 5</dt><dd>Vision modes</dd></dl></section>
    </>
  )
}
export const closePanel = () => get().panel && set({ panel: null })
