import { useEffect, useRef, useState } from 'react'
import { act, get, live, onTelemetry } from './store'
import { Button } from './ui'

const TILT = 0.56
/** A tilted map of the flight: the path with its height, home, and a pin to fly to. */
export function FlightMap() {
  const canvas = useRef<HTMLCanvasElement>(null)
  const range = useRef(8)
  const [pin, setPin] = useState<[number, number] | null>(null)
  useEffect(() => {
    const c = canvas.current!, x = c.getContext('2d')!
    let last = 0
    const draw = () => {
      const now = performance.now()
      if (now - last < 90) return
      last = now
      const scale = Math.min(2, devicePixelRatio), W = c.clientWidth, H = c.clientHeight, t = live.telemetry
      if (c.width !== W * scale) { c.width = W * scale; c.height = H * scale }
      x.setTransform(scale, 0, 0, scale, 0, 0); x.clearRect(0, 0, W, H)
      const far = Math.max(8, t.distance * 1.3, live.pin ? Math.hypot(...live.pin) * 1.2 : 0)
      range.current += (far - range.current) * 0.15
      const k = (W * 0.44) / range.current, cx = W / 2, cy = H * 0.6
      const at = (e: number, n: number, up = 0) => [cx + e * k, cy - n * k * TILT - up * k * 0.8] as const
      const step = range.current > 30 ? 10 : range.current > 12 ? 5 : 2
      for (let r = step; r <= range.current * 1.05; r += step) {
        x.beginPath(); x.ellipse(cx, cy, r * k, r * k * TILT, 0, 0, 7); x.strokeStyle = 'rgb(165 228 245 / .42)'; x.lineWidth = 1; x.stroke()
        x.fillStyle = 'rgb(190 236 250 / .95)'; x.font = '500 12px "Saira Variable"'; x.textAlign = 'center'; x.fillText(`${r}`, cx + r * k, cy + 3)
      }
      const [nx, ny] = at(0, range.current * 1.08); x.fillStyle = 'rgb(236 246 250 / .9)'; x.font = '600 12px "Saira Variable"'; x.textAlign = 'center'; x.fillText('N', nx, ny + 2)
      if (live.trail.length > 1) {
        x.beginPath(); live.trail.forEach(([e, n], i) => { const [a, b] = at(e, n); i ? x.lineTo(a, b) : x.moveTo(a, b) }); x.strokeStyle = 'rgb(0 0 0 / .35)'; x.lineWidth = 3; x.stroke()
        x.beginPath(); live.trail.forEach(([e, n, u], i) => { const [a, b] = at(e, n, u); i ? x.lineTo(a, b) : x.moveTo(a, b) }); x.strokeStyle = 'rgb(165 228 245 / .85)'; x.lineWidth = 1.75; x.stroke()
      }
      const [hx, hy] = at(0, 0); x.fillStyle = 'rgb(255 190 92)'; x.beginPath(); x.arc(hx, hy, 3.5, 0, 7); x.fill()
      const game = get().game
      game?.rings?.forEach(([e, n, u], i) => { if (i < (game.next ?? 0)) return; const [a, b] = at(e, n, u); x.beginPath(); x.arc(a, b, 4, 0, 7); x.strokeStyle = i === game.next ? 'rgb(255 190 92)' : 'rgb(165 228 245 / .5)'; x.lineWidth = 1.5; x.stroke() })
      if (live.pin) { const [a, b] = at(...live.pin); x.strokeStyle = 'rgb(255 190 92)'; x.lineWidth = 1.75; x.beginPath(); x.arc(a, b, 6, 0, 7); x.moveTo(a, b - 10); x.lineTo(a, b - 3); x.stroke() }
      const [gx, gy] = at(t.x, t.y), [dx, dy] = at(t.x, t.y, t.altitude ?? 0), a = ((t.yaw ?? 0) * Math.PI) / 180
      x.strokeStyle = 'rgb(236 246 250 / .5)'; x.lineWidth = 1; x.beginPath(); x.moveTo(gx, gy); x.lineTo(dx, dy); x.stroke()
      const view = (q: number, r: number) => [dx + Math.sin(a + q) * r, dy - Math.cos(a + q) * r * TILT] as const
      x.beginPath(); x.moveTo(dx, dy); x.lineTo(...view(-0.7, 46)); x.lineTo(...view(0.7, 46)); x.closePath(); x.fillStyle = 'rgb(165 228 245 / .16)'; x.fill()
      x.beginPath(); x.moveTo(...view(0, 11)); x.lineTo(...view(2.5, 9)); x.lineTo(...view(Math.PI, 4)); x.lineTo(...view(-2.5, 9)); x.closePath(); x.fillStyle = 'rgb(236 246 250)'; x.fill()
    }
    onTelemetry.add(draw)
    return () => { onTelemetry.delete(draw) }
  }, [])
  const place = (e: React.MouseEvent) => {
    const b = canvas.current!.getBoundingClientRect(), k = (b.width * 0.44) / range.current
    const p: [number, number] = [(e.clientX - b.left - b.width / 2) / k, -(e.clientY - b.top - b.height * 0.6) / k / TILT]
    live.pin = p; setPin(p)
  }
  const clear = () => { live.pin = null; setPin(null) }
  return (
    <div className="map">
      <canvas ref={canvas} onClick={place} aria-label="Flight map. Click to drop a pin." />
      {pin && <div className="map-pin"><Button kind="main" onClick={() => { act('go_to', { east: pin[0], north: pin[1] }).then(clear) }}>Fly there, {Math.hypot(pin[0] - live.telemetry.x, pin[1] - live.telemetry.y).toFixed(0)} m</Button><Button kind="quiet" icon="close" aria-label="Remove the pin" onClick={clear} /></div>}
    </div>
  )
}
