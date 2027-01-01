import { get, live, type Box } from './store'

const ICE = '165 228 245', AMBER = '255 190 92', RED = '255 98 84', WHITE = '236 246 250'
const ink = (color: string, alpha: number) => `rgb(${color} / ${alpha})`
const rad = (d: number) => (d * Math.PI) / 180
const wrap = (d: number) => ((((d + 180) % 360) + 360) % 360) - 180

/** Where the picture sits on the screen (it fills the window and is cropped). */
export function cover(W: number, H: number) {
  const k = Math.max(W / live.width, H / live.height)
  const w = live.width * k, h = live.height * k
  return { x: (W - w) / 2, y: (H - h) / 2, w, h }
}

/** A point in the world (metres from take-off) on the picture, 0 to 1. Null when it is behind the camera. */
export function project(x: number, y: number, z: number) {
  const [px, py, pz, yaw, pitch] = live.pose
  const a = rad(yaw), p = rad(pitch), dx = x - px, dy = y - py, dz = z - pz
  const depth = dx * Math.sin(a) * Math.cos(p) + dy * Math.cos(a) * Math.cos(p) + dz * Math.sin(p)
  const right = dx * Math.cos(a) - dy * Math.sin(a)
  const up = -dx * Math.sin(a) * Math.sin(p) - dy * Math.cos(a) * Math.sin(p) + dz * Math.cos(p)
  if (depth < 0.15) return { u: right, v: -up, depth, seen: false }
  const f = 0.5 / Math.tan(rad(get().fov) / 2)
  return { u: 0.5 + (right / depth) * f, v: 0.5 - ((up / depth) * f * live.width) / live.height, depth, seen: true }
}

/** Moves a point from a picture taken facing one way (yaw, pitch) to a picture taken facing another way. */
export function turned(u: number, v: number, from: number[] | null, to: number[] | null) {
  if (!live.own || !from || !to) return { u, v }
  if (Math.abs(wrap(from[0] - to[0])) > 60) return { u, v }
  const wide = Math.tan(rad(get().fov) / 2), tall = (wide * live.height) / live.width, r = (u - 0.5) * 2 * wide, up = (0.5 - v) * 2 * tall
  const a = rad(from[0] - to[0]), p = rad(from[1]), q = rad(to[1])
  const ahead = Math.cos(p) - up * Math.sin(p), high = Math.sin(p) + up * Math.cos(p)     // level with the ground, still facing the old way
  const x = ahead * Math.sin(a) + r * Math.cos(a), y = ahead * Math.cos(a) - r * Math.sin(a), depth = y * Math.cos(q) + high * Math.sin(q)
  if (depth < 0.1) return { u, v }
  return { u: 0.5 + x / depth / (2 * wide), v: 0.5 - (high * Math.cos(q) - y * Math.sin(q)) / depth / (2 * tall) }
}

/** The detector looks at pictures that are a moment old. This follows each box and says where it is by now. */
class Follow {
  private known = new Map<string | number, { box: Box; seen: [number, number] | null; taken: number; vx: number; vy: number }>()

  place(id: string | number, box: Box, lag: number): Box {
    if (!live.own) return box
    let k = this.known.get(id)
    if (!k || live.taken - k.taken > 1.2) this.known.set(id, (k = { box, seen: live.seen, taken: live.taken, vx: 0, vy: 0 }))
    else if (k.box.some((v, i) => v !== box[i])) {
      const was = turned(k.box[0] + k.box[2] / 2, k.box[1] + k.box[3] / 2, k.seen, live.seen), dt = Math.max(0.04, live.taken - k.taken), keep = Math.exp(-dt / 0.3)
      const vx = k.vx * keep + ((box[0] + box[2] / 2 - was.u) / dt) * (1 - keep), vy = k.vy * keep + ((box[1] + box[3] / 2 - was.v) / dt) * (1 - keep)
      this.known.set(id, (k = { box, seen: live.seen, taken: live.taken, vx, vy }))
    }
    const ahead = Math.max(0, Math.min(0.45, performance.now() / 1000 - 0.03 - k.taken + lag)), now = turned(box[0] + box[2] / 2, box[1] + box[3] / 2, k.seen, live.pose.slice(3, 5))
    return [now.u + k.vx * ahead - box[2] / 2, now.v + k.vy * ahead - box[3] / 2, box[2], box[3]]
  }
  tidy() { for (const [id, k] of this.known) if (live.taken - k.taken > 3) this.known.delete(id) }
}

const shade = (color: string) => `rgb(0 8 16 / ${0.5 * Math.min(1, 1.7 * parseFloat(color.slice(color.lastIndexOf('/') + 1)))})`

/** All instruments on one canvas. Values glide to their targets, so the needles feel mechanical. */
export class Hud {
  private c: CanvasRenderingContext2D
  private shown = { altitude: 0, speed: 0, battery: 100, yaw: 0, roll: 0, pitch: 0, on: 0, home: 0 }
  private lockAt = 0
  private lockBox: Box | null = null
  private follow = new Follow()
  private lockLabel = ''
  private last = 0
  private key = ''
  private until = 0
  private timer = 0
  private still = matchMedia('(prefers-reduced-motion: reduce)').matches
  drag: Box | null = null

  constructor(private canvas: HTMLCanvasElement) {
    this.c = canvas.getContext('2d')!
    const loop = (now: number) => {
      this.timer = requestAnimationFrame(loop)
      if (now - this.last < 30 || document.hidden) return     // about 30 a second is enough and keeps the Mac cool
      const dt = Math.min(0.1, (now - this.last) / 1000), s = get(), t = live.telemetry
      const key = JSON.stringify([canvas.clientWidth, canvas.clientHeight, devicePixelRatio, s.source, s.view, s.settings, s.game, live.boxes, live.own && live.boxes.length + Number(Boolean(live.lock)) ? Math.round(now / 33) : 0, live.lock, live.pin, this.drag, live.pose.map((v) => Math.round(v * 50)),
        [t.altitude, t.speed, t.battery, t.yaw, t.roll, t.pitch, t.distance].map((v) => Math.round((v ?? 0) * 20)), t.progress, t.program, t.airborne, Math.floor(t.flight_seconds)])
      if (key !== this.key) { this.key = key; this.until = now + 900 }     // needles need a moment to settle
      else if (now > this.until) return                                   // nothing moved: nothing to draw
      this.last = now
      this.draw(dt, now)
    }
    this.timer = requestAnimationFrame(loop)
  }
  close() { cancelAnimationFrame(this.timer) }

  private text(s: string, x: number, y: number, size: number, color: string, align: CanvasTextAlign = 'left', weight = 500, width = 87) {
    const c = this.c
    c.font = `${weight} ${size}px "Saira Variable", sans-serif`
    ;(c as any).fontStretch = width < 80 ? 'condensed' : width < 95 ? 'semi-condensed' : 'normal'
    c.textAlign = align; c.fillStyle = color; c.strokeStyle = shade(color); c.lineWidth = 3.5; c.lineJoin = 'round'
    c.strokeText(s, x, y)
    c.fillText(s, x, y)
  }
  /** A dark edge under every line keeps it readable on bright ground. Blurred shadows would look the same and cost ten times more. */
  private line(color: string, width: number) {
    const c = this.c
    c.strokeStyle = shade(color); c.lineWidth = width + 2.5; c.stroke()
    c.strokeStyle = color; c.lineWidth = width; c.stroke()
  }
  private arc(x: number, y: number, r: number, from: number, to: number, color: string, width: number) {
    const c = this.c
    c.beginPath(); c.arc(x, y, r, rad(from), rad(to), to < from)
    this.line(color, width)
  }

  draw(dt: number, now: number) {
    const { canvas, c, shown } = this
    const s = get(), t = live.telemetry
    const scale = Math.min(2, devicePixelRatio), W = canvas.clientWidth, H = canvas.clientHeight
    if (canvas.width !== Math.round(W * scale) || canvas.height !== Math.round(H * scale)) { canvas.width = Math.round(W * scale); canvas.height = Math.round(H * scale) }
    c.setTransform(scale, 0, 0, scale, 0, 0)
    c.clearRect(0, 0, W, H)
    if (s.source === 'none') { shown.on = 0; return }
    const visor = s.view === 'visor', helmet = s.view === 'helmet'
    const glide = (k: 'altitude' | 'speed' | 'battery' | 'roll' | 'pitch', to: number, rate: number) => { shown[k] += (to - shown[k]) * (this.still ? 1 : 1 - Math.exp(-dt * rate)) }
    glide('altitude', t.altitude ?? 0, 7); glide('speed', t.speed ?? 0, 7); glide('battery', t.battery ?? 0, 3); glide('roll', t.roll, 9); glide('pitch', t.pitch, 9)
    shown.yaw += wrap((t.yaw ?? 0) - shown.yaw) * (this.still ? 1 : 1 - Math.exp(-dt * 12))
    shown.on = Math.min(1, shown.on + (this.still ? 1 : dt / 0.7))
    const boot = 1 - (1 - shown.on) ** 3
    c.lineCap = 'butt'
    if (!visor && !helmet) this.world(W, H, now)
    this.instruments(W, H, boot, visor || helmet ? 1.15 : 1, now)
  }

  private instruments(W: number, H: number, boot: number, big: number, now: number) {
    const { c, shown } = this
    const s = get(), t = live.telemetry, limits = s.settings
    const flying = t.airborne, cam = s.source === 'webcam' && !flying
    const X = W / 2, Y = H / 2, R = Math.min(H * 0.35, W * 0.27) * big
    const strong = flying ? 0.97 : 0.78

    // Heading tape
    const tape = Math.min(440, W * 0.34), ty = 34, per = tape / 110
    if (t.yaw !== null && !cam) {
      for (let d = -60; d <= 60; d++) {
        const h = Math.round(shown.yaw) + d, x = X + (h - shown.yaw) * per, edge = 1 - Math.abs(x - X) / (tape / 2)
        if (edge <= 0 || h % 5) continue
        const long = h % 15 === 0, n = ((h % 360) + 360) % 360
        c.beginPath(); c.moveTo(x, ty); c.lineTo(x, ty + (long ? 9 : 5)); this.line(ink(ICE, Math.min(0.85, edge * 1.6) * (long ? 1 : 0.5) * boot), 1.25)
        if (n % 45 === 0) this.text({ 0: 'N', 45: 'NE', 90: 'E', 135: 'SE', 180: 'S', 225: 'SW', 270: 'W', 315: 'NW' }[n]!, x, ty - 6, n % 90 ? 12 : 15, ink(WHITE, Math.min(1, edge * 2) * boot), 'center', 600)
        else if (n % 15 === 0) this.text(String(n), x, ty - 6, 11, ink(ICE, Math.min(0.7, edge * 1.4) * boot), 'center')
      }
      c.beginPath(); c.moveTo(X, ty + 13); c.lineTo(X - 5, ty + 20); c.lineTo(X + 5, ty + 20); c.closePath(); c.fillStyle = ink(AMBER, boot); c.fill()
      this.text(`${Math.round(((shown.yaw % 360) + 360) % 360)}°`, X, ty + 36, 14, ink(WHITE, 0.9 * boot), 'center', 600)
    }
    if (cam) return

    // Height on the left, speed on the right
    const gauge = (side: -1 | 1, value: number, top: number, number: string, unit: string, label: string, warn: boolean) => {
      const from = side < 0 ? 145 : 35, to = side < 0 ? 215 : -35, color = warn ? AMBER : ICE
      const end = from + (to - from) * boot
      this.arc(X, Y, R, from, end, ink(ICE, 0.4), 2)
      for (const long of [false, true]) {
        c.beginPath()
        for (let i = 0; i <= 20 * boot; i++) {
          if ((i % 5 === 0) !== long) continue
          const a = rad(from + ((to - from) * i) / 20), inner = R - (long ? 11 : 5)
          c.moveTo(X + Math.cos(a) * inner, Y + Math.sin(a) * inner); c.lineTo(X + Math.cos(a) * (R - 1), Y + Math.sin(a) * (R - 1))
        }
        this.line(ink(ICE, long ? 0.8 : 0.45), 1.25)
      }
      const share = Math.max(0, Math.min(1, value / top)) * boot
      if (share > 0.002) this.arc(X, Y, R + 5, from, from + (to - from) * share, ink(color, strong), 4)
      const a = rad(from + (to - from) * share), nx = X + Math.cos(a) * (R + 16), ny = Y + Math.sin(a) * (R + 16)
      c.beginPath(); c.moveTo(nx - side * 6, ny); c.lineTo(nx + side * 4, ny - 5); c.lineTo(nx + side * 4, ny + 5); c.closePath(); c.fillStyle = ink(color, strong * boot); c.fill()
      const tx = X + side * (R + 34), align = side < 0 ? 'right' : 'left'
      this.text(number, tx, Y + 10, 38, ink(WHITE, strong * boot), align, 500, 75)
      this.text(unit, tx, Y + 29, 13, ink(ICE, 0.8 * boot), align, 500)
      if (label) this.text(label, tx, Y - 26, 13, ink(warn ? AMBER : ICE, 0.75 * boot), align, 500)
    }
    const limit = limits?.max_altitude ?? 15
    gauge(-1, shown.altitude, limit, shown.altitude.toFixed(1), 'metres up', t.vz > 0.15 ? 'climbing' : t.vz < -0.15 ? 'sinking' : '', shown.altitude > limit - 1)
    gauge(1, shown.speed, 8, shown.speed.toFixed(1), 'metres a second', t.distance > 1 ? `${t.distance.toFixed(0)} m from home` : '', t.distance > (limits?.max_distance ?? 40) - 4)

    // Battery along the bottom
    if (t.battery !== null) {
      const n = 24, lit = (shown.battery / 100) * n, color = shown.battery <= 15 ? RED : shown.battery <= 30 ? AMBER : ICE
      for (let i = 0; i < n * boot; i++) {
        const a0 = 118 - i * (56 / n)
        this.arc(X, Y, R + 5, a0, a0 - 56 / n + 0.7, ink(color, i < lit ? strong : 0.16), 5)
      }
      const m = Math.floor(t.flight_seconds / 60), sec = String(Math.floor(t.flight_seconds % 60)).padStart(2, '0')
      this.text(`${Math.round(shown.battery)}%${flying ? `   ${m}:${sec}` : ''}`, X, Y + R - 10, 14, ink(color === ICE ? WHITE : color, 0.9 * boot), 'center', 600)
    }

    // Horizon
    c.save(); c.translate(X, Y); c.rotate(rad(-shown.roll)); c.translate(0, shown.pitch * 3)
    c.beginPath()
    for (const side of [-1, 1]) { c.moveTo(side * R * 0.74, 0); c.lineTo(side * R * 0.5, 0); c.lineTo(side * R * 0.5, 7) }
    this.line(ink(ICE, (flying ? 0.55 : 0.25) * boot), 1.5)
    c.restore()

    // Middle mark, or the running move
    const busy = t.program && t.progress !== null
    c.beginPath()
    for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { c.moveTo(X + dx * 5, Y + dy * 5); c.lineTo(X + dx * 12, Y + dy * 12) }
    this.line(ink(WHITE, 0.5 * boot), 1.25)
    if (busy) { this.arc(X, Y, 24, -90, 270, ink(ICE, 0.18), 2.5); this.arc(X, Y, 24, -90, -90 + 360 * Math.max(0.01, t.progress!), ink(AMBER, 0.95), 2.5) }

    // Arrow back home
    if (flying && t.distance > 2.5) {
      const bearing = (Math.atan2(-t.x, -t.y) * 180) / Math.PI - shown.yaw - 90, a = rad(bearing), r = R - 26
      c.save(); c.translate(X + Math.cos(a) * r, Y + Math.sin(a) * r); c.rotate(a)
      c.beginPath(); c.moveTo(9, 0); c.lineTo(-4, -6); c.lineTo(-1, 0); c.lineTo(-4, 6); c.closePath(); c.fillStyle = ink(AMBER, 0.9); c.fill(); c.restore()
      this.text('home', X + Math.cos(a) * (r - 24), Y + Math.sin(a) * (r - 24) + 4, 12, ink(AMBER, 0.85), 'center', 500)
    }
    void now
  }

  private brackets(b: Box, color: string, width: number, share = 0.24) {
    const c = this.c, [x, y, w, h] = b, l = Math.max(7, Math.min(w, h) * share)
    c.beginPath()
    for (const [cx, cy, sx, sy] of [[x, y, 1, 1], [x + w, y, -1, 1], [x + w, y + h, -1, -1], [x, y + h, 1, -1]]) { c.moveTo(cx + sx * l, cy); c.lineTo(cx, cy); c.lineTo(cx, cy + sy * l) }
    this.line(color, width)
  }

  private world(W: number, H: number, now: number) {
    const c = this.c, s = get(), f = cover(W, H)
    const place = (id: string | number, box: Box, lag: number): Box => { const b = this.follow.place(id, box, lag); return [f.x + b[0] * f.w, f.y + b[1] * f.h, b[2] * f.w, b[3] * f.h] }
    this.follow.tidy()
    const lock = live.lock
    for (const t of live.boxes) {
      const b = place(t.id, t.box, 0)
      if (lock && lock.state === 'locked') {       // no second frame around the locked thing
        const l = lock.box, ix = Math.min(t.box[0] + t.box[2], l[0] + l[2]) - Math.max(t.box[0], l[0]), iy = Math.min(t.box[1] + t.box[3], l[1] + l[3]) - Math.max(t.box[1], l[1])
        if (ix > 0 && iy > 0 && (ix * iy) / (t.box[2] * t.box[3]) > 0.5) continue
      }
      this.brackets(b, ink(ICE, t.label === 'person' ? 0.85 : 0.5), 1.5)
      if (b[2] > 26) this.text(t.label, Math.max(b[0], 6), b[1] < 74 ? b[1] + b[3] + 16 : b[1] - 6, 13, ink(WHITE, 0.85), 'left', 500)
    }
    if (lock) {
      const goal = place('lock', lock.box, 0)
      if (!this.lockBox || this.lockLabel !== lock.label) { this.lockAt = now; this.lockLabel = lock.label; this.lockBox = goal }
      this.lockBox = this.lockBox.map((v, i) => v + (goal[i] - v) * 0.55) as Box
      const age = this.still ? 1 : Math.min(1, (now - this.lockAt) / 220), grow = (1 - age) ** 2 * 60, [x, y, w, h] = this.lockBox
      const found = lock.state === 'locked', color = found ? AMBER : WHITE, pad = 5 + grow
      if (!found) c.setLineDash([5, 6])
      this.brackets([x - pad, y - pad, w + pad * 2, h + pad * 2], ink(color, found ? age : 0.6), 2.5, 0.3)
      c.setLineDash([])
      this.text(found ? lock.label : `${lock.label}, searching`, x - 5, y + h + 24, 15, ink(color, age), 'left', 600)
    } else this.lockBox = null
    if (this.drag) { c.setLineDash([4, 4]); c.strokeStyle = ink(AMBER, 0.9); c.lineWidth = 1.5; c.strokeRect(...this.drag); c.setLineDash([]) }

    const at = (u: number, v: number) => [f.x + u * f.w, f.y + v * f.h] as const
    if (live.telemetry.airborne || s.game?.kind === 'rings') {
      const home = project(0, 0, 0)
      if (home.seen && home.depth > 2) {
        const [x, y] = at(home.u, home.v)
        c.beginPath(); c.moveTo(x, y); c.lineTo(x - 6, y - 12); c.lineTo(x + 6, y - 12); c.closePath(); c.fillStyle = ink(AMBER, 0.85); c.fill()
        this.text(`home ${home.depth.toFixed(0)} m`, x, y - 18, 12, ink(AMBER, 0.9), 'center', 500)
      }
      if (live.pin) {
        const pin = project(live.pin[0], live.pin[1], 0)
        if (pin.seen) { const [x, y] = at(pin.u, pin.v); this.arc(x, y, 6, 0, 360, ink(AMBER, 0.95), 2); this.text(`pin ${pin.depth.toFixed(0)} m`, x, y - 12, 12, ink(AMBER, 0.95), 'center') }
      }
    }
    const game = s.game
    if (game?.kind === 'rings' && game.rings) {
      const size = game.size ?? 1
      for (let i = game.rings.length - 1; i >= (game.next ?? 0); i--) {
        const [x, y, z, yaw] = game.rings[i], a = rad(yaw), next = i === game.next, rx = Math.cos(a), ry = -Math.sin(a)
        c.beginPath()
        let open = false, all = true
        for (let k = 0; k <= 40; k++) {
          const q = (k / 40) * 2 * Math.PI, p = project(x + rx * Math.cos(q) * size, y + ry * Math.cos(q) * size, z + Math.sin(q) * size)
          if (!p.seen) { open = false; all = false; continue }
          const [sx, sy] = at(p.u, p.v)
          open ? c.lineTo(sx, sy) : c.moveTo(sx, sy); open = true
        }
        const center = project(x, y, z), w = Math.max(1.5, Math.min(14, (next ? 42 : 20) / Math.max(1, center.depth)))
        c.strokeStyle = ink(next ? AMBER : ICE, next ? 0.25 : 0.1); c.lineWidth = w * 2.4; c.stroke()
        c.strokeStyle = ink(next ? AMBER : ICE, next ? 1 : Math.max(0.2, 0.6 - 0.1 * (i - (game.next ?? 0)))); c.lineWidth = w; c.stroke()
        if (next) {
          if (center.seen && all) { const [sx, sy] = at(center.u, center.v); if (sx > 0 && sx < W && sy > 0 && sy < H) { this.text(`${center.depth.toFixed(0)} m`, sx, sy + 5, 15, ink(AMBER, 0.95), 'center', 600); continue } }
          const dx = center.seen ? center.u - 0.5 : Math.sign(center.u || 1), dy = center.seen ? center.v - 0.5 : 0, angle = Math.atan2(dy, dx), r = Math.min(W, H) * 0.24
          c.save(); c.translate(W / 2 + Math.cos(angle) * r, H / 2 + Math.sin(angle) * r); c.rotate(angle)
          c.beginPath(); c.moveTo(16, 0); c.lineTo(-8, -12); c.lineTo(-3, 0); c.lineTo(-8, 12); c.closePath(); c.fillStyle = ink(AMBER, 0.95); c.fill(); c.restore()
        }
      }
    }
  }
}
