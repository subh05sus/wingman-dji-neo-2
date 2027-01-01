import { useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from 'react'

const PATHS: Record<string, string> = {
  mic: 'M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3ZM5.500 11.500a6.500 6.500 0 0 0 13 0M12 18v3', hand: 'M7 12V6.500a1.500 1.500 0 0 1 3 0V11M10 10.500V4.800a1.500 1.500 0 0 1 3 0v5.700M13 10.500V5.800a1.500 1.500 0 0 1 3 0V12M16 9.500a1.500 1.500 0 0 1 3 0V14a7 7 0 0 1-7 7c-3 0-4.500-1.500-6-4l-2-3.500a1.500 1.500 0 0 1 2.600-1.500L8 14',
  photo: 'M4 8h3l1.500-2.500h7L17 8h3v11H4zM12 16.500a3.200 3.200 0 1 0 0-6.400 3.200 3.200 0 0 0 0 6.400Z', shots: 'M12 13.500a1.500 1.500 0 1 0 0-3 1.500 1.500 0 0 0 0 3ZM20.500 12c0 2.500-3.800 4.500-8.500 4.500S3.500 14.500 3.500 12 7.300 7.500 12 7.500c2 0 3.900.4 5.300 1M17.500 5.500l.3 3.300-3.300.4',
  film: 'M4 10h16v9H4zM4 10l1-4.500 15 0L20 10M9 5.500 7.500 10M14 5.500 12.500 10', games: 'M6 21V4M6 5h11l-2.500 3.500L17 12H6', rooms: 'M12 3l8 4.500v9L12 21l-8-4.500v-9zM4 7.500l8 4.500 8-4.500M12 12v9', guard: 'M12 3l7.500 2.500V11c0 4.800-3 8-7.500 10-4.500-2-7.500-5.200-7.500-10V5.500z',
  library: 'M4 5h7v6H4zM13 5h7v6h-7zM4 13h7v6H4zM13 13h7v6h-7z', phone: 'M8 3h8a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1ZM11 18h2', settings: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 9.500a2.500 2.500 0 1 0 0-5 2.500 2.500 0 0 0 0 5ZM9 19.500a2.500 2.500 0 1 0 0-5 2.500 2.500 0 0 0 0 5Z',
  helmet: 'M12 3c-5 0-8 3.500-8 8v4l3 5h10l3-5v-4c0-4.500-3-8-8-8ZM6 12h4.500l1.500 2 1.500-2H18', close: 'M6 6l12 12M18 6 6 18', trash: 'M5 7h14M10 7V4.500h4V7M7 7l.8 12.500h8.400L17 7', download: 'M12 4v11M7.500 11 12 15.500 16.500 11M5 20h14', send: 'M5 12h14M13 6l6 6-6 6', play: 'M8 5.500v13l10.500-6.500z', music: 'M9 18V6l10-2v12M9 18a2.500 2.500 0 1 1-5 0 2.500 2.500 0 0 1 5 0ZM19 16a2.500 2.500 0 1 1-5 0 2.500 2.500 0 0 1 5 0Z',
  upload: 'M12 16V5M7.500 9.500 12 5l4.500 4.500M5 20h14', check: 'M5 12.500l4.500 4.500L19 7.500', eye: 'M2.500 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12ZM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z', drone: 'M9.500 10.500h5v3h-5zM9.500 11 6 7.500M14.500 11 18 7.500M9.500 13 6 16.500M14.500 13l3.500 3.500M3 7.500h6M15 7.500h6M3 16.500h6M15 16.500h6', town: 'M4 20V9l5-3v14M9 20V10h7v10M16 20v-7h4v7M3 20h18M11.500 13h2M11.500 16h2',
}
export const Icon = ({ name, size = 22 }: { name: string; size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={PATHS[name]} /></svg>
)

/** What each flight looks like, drawn as its path around the target. */
const FLIGHTS: Record<string, string> = {
  circle: 'M38 21c0 5-6 9-14 9s-14-4-14-9 6-9 14-9c5 0 9 1.500 11.500 4M36 11.500l-.3 5-5-.5', orbit_half: 'M10 21c0 5 6 9 14 9s14-4 14-9M34.500 24l3.500-3.500 3.500 3.500', dronie: 'M21 24 8 10M8 15.500V10h5.500', rocket: 'M33 31V8M29 12l4-4 4 4',
  helix: 'M24 32c8 0 13-2.500 13-5.500S32 21 24 21s-10 0-10-3.500S18 13 24 13s9-1.500 9-4M29.500 11.500 33 8.500l3 3.500', boomerang: 'M26 27C40 26 44 8 30 8 18 8 8 18 20 26M14.500 25.500l6 .8 .2-6', follow: 'M8 31h10M13 27l5 4-5 4M30 31h8', spotlight: 'M14 9l6 17M14 9l17 12M10 7h8', reveal: 'M12 32V9M8 13l4-4 4 4',
}
export const Flight = ({ kind }: { kind: string }) => (
  <svg viewBox="0 0 48 38" className="flight" fill="none" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="24" cy={kind === 'follow' ? 31 : 23} r="2.600" className="flight-target" /><path d={FLIGHTS[kind]} stroke="currentColor" strokeWidth="1.800" />
  </svg>
)

export function Button({ icon, children, kind = 'plain', ...rest }: { icon?: string; kind?: 'plain' | 'main' | 'quiet' | 'danger' } & ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type="button" {...rest} className={`button ${kind} ${rest.className ?? ''}`}>{icon && <Icon name={icon} size={19} />}{children}</button>
}

/** Must be held for a second. Used for take-off, so that a stray click never starts the motors. */
export function Hold({ onDone, children, seconds = 1, disabled }: { onDone: () => void; children: ReactNode; seconds?: number; disabled?: boolean }) {
  const [held, setHeld] = useState(false)
  const timer = useRef(0)
  const start = () => { if (disabled || held) return; setHeld(true); timer.current = window.setTimeout(() => { setHeld(false); onDone() }, seconds * 1000) }
  const stop = () => { clearTimeout(timer.current); setHeld(false) }
  useEffect(() => () => clearTimeout(timer.current), [])
  return (
    <button type="button" className="button main hold" data-held={held} disabled={disabled} style={{ '--hold': `${seconds}s` } as React.CSSProperties} onPointerDown={start} onPointerUp={stop} onPointerLeave={stop} onPointerCancel={stop}
      onKeyDown={(e) => { if ((e.key === 'Enter' || e.key === ' ') && !e.repeat) { e.preventDefault(); start() } }} onKeyUp={stop} onBlur={stop}>
      <span>{children}</span>
    </button>
  )
}
export const Switch = ({ on, onChange, label, about }: { on: boolean; onChange: (on: boolean) => void; label: string; about?: string }) => (
  <button type="button" role="switch" aria-checked={on} className="switch" onClick={() => onChange(!on)}><span><b>{label}</b>{about && <small>{about}</small>}</span><i aria-hidden="true" /></button>
)
export function Slider({ label, value, min, max, step = 1, unit, onDone }: { label: string; value: number; min: number; max: number; step?: number; unit: string; onDone: (v: number) => void }) {
  const [shown, setShown] = useState(value)
  useEffect(() => setShown(value), [value])
  return (
    <label className="slider"><span>{label}<output>{unit === '%' ? `${Math.round(shown * 100)}%` : `${shown} ${unit}`}</output></span>
      <input type="range" min={min} max={max} step={step} value={shown} onChange={(e) => setShown(Number(e.target.value))} onPointerUp={() => onDone(shown)} onKeyUp={() => onDone(shown)} /></label>
  )
}
