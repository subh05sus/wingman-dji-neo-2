import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { Button } from './ui'

type Cloud = { points: Float32Array; colors: Uint8Array; path: Float32Array }
export async function loadCloud(url: string): Promise<Cloud | null> {
  const data = await (await fetch(url, { cache: 'no-store' })).arrayBuffer()
  if (data.byteLength < 8) return null
  const [n, m] = new Uint32Array(data.slice(0, 8))
  return { points: new Float32Array(data.slice(8, 8 + n * 12)), path: new Float32Array(data.slice(8 + n * 12, 8 + (n + m) * 12)), colors: new Uint8Array(data.slice(8 + (n + m) * 12)) }
}
/** Scans use z up; three.js uses y up. */
const turn = (v: Float32Array) => { const o = new Float32Array(v.length); for (let i = 0; i < v.length; i += 3) { o[i] = v[i]; o[i + 1] = v[i + 2]; o[i + 2] = -v[i + 1] } return o }

/** Which small cubes of the room are solid, where free air can be reached, and where crystals may float. */
class Solid {
  cell = 0.14
  private full = new Map<number, number>()
  low = new THREE.Vector3(); high = new THREE.Vector3()
  constructor(points: Float32Array) {
    const box = new THREE.Box3().setFromArray(points)
    this.low.copy(box.min); this.high.copy(box.max)
    for (let i = 0; i < points.length; i += 3) { const k = this.key(points[i], points[i + 1], points[i + 2]); this.full.set(k, (this.full.get(k) ?? 0) + 1) }
  }
  private key(x: number, y: number, z: number) { return Math.floor((x - this.low.x) / this.cell) * 1_000_003 + Math.floor((y - this.low.y) / this.cell) * 1009 + Math.floor((z - this.low.z) / this.cell) }
  hit(x: number, y: number, z: number, r = 0.14) {
    if (y < this.low.y + r || y > this.high.y + 0.3) return true
    for (const dx of [-r, 0, r]) for (const dy of [-r, 0, r]) for (const dz of [-r, 0, r]) if ((this.full.get(this.key(x + dx, y + dy, z + dz)) ?? 0) > 2) return true
    return false
  }
  /** Flood fill from the start, so every crystal can really be reached. */
  reach(from: THREE.Vector3, far = 5) {
    const step = 0.3, seen = new Set(['0,0,0']), list = [[0, 0, 0]], spots: THREE.Vector3[] = []
    while (list.length && seen.size < 9000) {
      const [a, b, c] = list.shift()!
      spots.push(new THREE.Vector3(from.x + a * step, from.y + b * step, from.z + c * step))
      for (const [da, db, dc] of [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]]) {
        const n = [a + da, b + db, c + dc], k = n.join()
        const x = from.x + n[0] * step, y = from.y + n[1] * step, z = from.z + n[2] * step
        if (seen.has(k) || Math.hypot(n[0], n[1], n[2]) * step > far || x < this.low.x + 0.2 || x > this.high.x - 0.2 || z < this.low.z + 0.2 || z > this.high.z - 0.2 || this.hit(x, y, z)) continue
        seen.add(k); list.push(n)
      }
    }
    return spots
  }
}

function smallDrone() {
  const g = new THREE.Group(), body = new THREE.MeshBasicMaterial({ color: 0xe9f4f8 }), dark = new THREE.MeshBasicMaterial({ color: 0x273542 }), blades = new THREE.MeshBasicMaterial({ color: 0xa5e4f5, transparent: true, opacity: 0.45, side: THREE.DoubleSide })
  g.add(new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.035, 0.13), body))
  const eye = new THREE.Mesh(new THREE.SphereGeometry(0.018, 12, 8), new THREE.MeshBasicMaterial({ color: 0xffbe5c })); eye.position.set(0, 0, -0.068); g.add(eye)
  for (const x of [-1, 1]) for (const z of [-1, 1]) {
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.05, 0.006, 6, 20), dark); ring.rotation.x = Math.PI / 2; ring.position.set(x * 0.085, 0, z * 0.075); g.add(ring)
    const blade = new THREE.Mesh(new THREE.CircleGeometry(0.047, 18), blades); blade.rotation.x = -Math.PI / 2; blade.position.copy(ring.position); g.add(blade)
  }
  return g
}

const COUNT = 8
export function Room({ url, id, name, onClose }: { url: string; id?: string; name: string; onClose: () => void }) {
  const holder = useRef<HTMLDivElement>(null)
  const engine = useRef<{ play: (on: boolean) => void; surface: (on: boolean) => void } | null>(null)
  const [state, setState] = useState<'loading' | 'ready' | 'empty'>('loading')
  const [playing, setPlaying] = useState(false)
  const [solid, setSolid] = useState(false)
  const [score, setScore] = useState({ found: 0, seconds: 0, done: false, total: COUNT })
  useEffect(() => {
    const box = holder.current!
    let gone = false, stop = () => {}
    ;(async () => {
      const cloud = await loadCloud(url).catch(() => null)
      if (gone) return
      if (!cloud || cloud.points.length < 300) { setState('empty'); return }
      const points = turn(cloud.points), path = turn(cloud.path)
      const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(62, 1, 0.03, 200), gl = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'low-power' })
      scene.background = new THREE.Color('#070b10')
      gl.setPixelRatio(Math.min(2, devicePixelRatio)); box.append(gl.domElement)
      const geometry = new THREE.BufferGeometry()
      geometry.setAttribute('position', new THREE.BufferAttribute(points, 3)); geometry.setAttribute('color', new THREE.BufferAttribute(cloud.colors, 3, true)); geometry.computeBoundingBox()
      const size = new THREE.Vector3(), middle = new THREE.Vector3(); geometry.boundingBox!.getSize(size); geometry.boundingBox!.getCenter(middle)
      const dots = new THREE.Points(geometry, new THREE.ShaderMaterial({
        uniforms: { grow: { value: 0 }, dot: { value: Math.max(0.018, Math.max(size.x, size.z) / 230) }, high: { value: 400 } }, vertexColors: true,
        vertexShader: 'varying vec3 c; uniform float grow,dot,high; void main(){ c=color; vec4 m=modelViewMatrix*vec4(position,1.); gl_Position=projectionMatrix*m; gl_PointSize=clamp(dot*high*projectionMatrix[1][1]/-m.z,1.,26.)*smoothstep(0.,.25,grow-length(position.xz)*.09); }',
        fragmentShader: 'varying vec3 c; void main(){ vec2 q=gl_PointCoord-.5; if(dot(q,q)>.25) discard; gl_FragColor=vec4(c,1.); }',
      }))
      scene.add(dots)
      const grid = new THREE.GridHelper(Math.ceil(Math.max(size.x, size.z) * 1.5), Math.ceil(Math.max(size.x, size.z) * 1.5), 0x35566a, 0x162630); grid.position.set(middle.x, geometry.boundingBox!.min.y - 0.02, middle.z); scene.add(grid)
      const walk = new THREE.Line(new THREE.BufferGeometry().setAttribute('position', new THREE.BufferAttribute(path, 3)), new THREE.LineBasicMaterial({ color: 0xffbe5c })); scene.add(walk)
      const orbit = new OrbitControls(camera, gl.domElement); orbit.enableDamping = true; orbit.target.copy(middle); orbit.maxDistance = 40
      const reach = Math.max(size.x, size.y, size.z)
      camera.position.set(middle.x + reach * 0.62, middle.y + reach * 0.66, middle.z + reach * 0.78)
      const fit = new ResizeObserver(() => { const { clientWidth: w, clientHeight: h } = box; gl.setSize(w, h); camera.aspect = w / h; camera.updateProjectionMatrix(); dots.material.uniforms.high.value = (h * gl.getPixelRatio()) / 2; dirty = 3 })
      let dirty = 3
      orbit.addEventListener('change', () => { dirty = 3 })
      // The game
      const drone = smallDrone(); drone.visible = false; scene.add(drone)
      const keys = new Set<string>(), v = new THREE.Vector3()
      let walls: Solid | null = null, game = false, yaw = 0, rate = 0, began = 0, found = 0, crystals: THREE.Mesh[] = [], mesh: THREE.Object3D | null = null
      const press = (e: KeyboardEvent) => { if (game && !e.metaKey && !e.ctrlKey && /^(Key[WASDQERF]|Arrow.*|Space|ShiftLeft)$/.test(e.code)) { e.type === 'keydown' ? keys.add(e.code) : keys.delete(e.code); e.preventDefault(); e.stopPropagation() } }
      const drop = () => keys.clear()
      window.addEventListener('keydown', press, true); window.addEventListener('keyup', press, true); window.addEventListener('blur', drop)
      const play = (on: boolean) => {
        game = on; orbit.enabled = !on; drone.visible = on; walk.visible = !on; keys.clear(); dirty = 3
        crystals.forEach((c) => scene.remove(c)); crystals = []
        if (!on) { orbit.update(); return }
        walls ??= new Solid(points)
        let start = new THREE.Vector3(path[0], path[1], path[2]), spots: THREE.Vector3[] = []       // start where there is the most room to fly
        for (let i = 0, step = Math.max(1, Math.floor(path.length / 30)) * 3; i < path.length && spots.length < 400; i += step) {
          const p = new THREE.Vector3(path[i], path[i + 1], path[i + 2])
          if (walls.hit(p.x, p.y, p.z)) continue
          const found = walls.reach(p)
          if (found.length > spots.length) { start = p; spots = found }
        }
        drone.position.copy(start); v.set(0, 0, 0); yaw = 0; found = 0; began = 0
        const rough: THREE.Vector3[] = []
        for (let k = 0; k < 400 && rough.length < COUNT && spots.length; k++) { const s = spots[Math.floor(Math.random() * spots.length)]; if (s && s.distanceTo(start) > 0.7 && rough.every((r) => r.distanceTo(s) > 0.75)) rough.push(s) }
        crystals = rough.map((s) => { const c = new THREE.Mesh(new THREE.OctahedronGeometry(0.085), new THREE.MeshBasicMaterial({ color: 0xffbe5c })); c.add(new THREE.LineSegments(new THREE.EdgesGeometry(c.geometry), new THREE.LineBasicMaterial({ color: 0xfff3dc }))); c.position.copy(s); scene.add(c); return c })
        setScore({ found: 0, seconds: 0, done: false, total: crystals.length })
      }
      const axis = (a: string, b: string, c?: string, d?: string) => Number(keys.has(a) || (c ? keys.has(c) : false)) - Number(keys.has(b) || (d ? keys.has(d) : false))
      const fly = (dt: number, now: number) => {
        const fast = keys.has('ShiftLeft') ? 2.6 : 1.5, forward = axis('KeyW', 'KeyS'), side = axis('KeyD', 'KeyA'), up = axis('ArrowUp', 'ArrowDown', 'KeyR', 'KeyF'), spin = axis('ArrowLeft', 'ArrowRight', 'KeyQ', 'KeyE')
        const want = new THREE.Vector3(side * fast, up * 1.1, -forward * fast).applyAxisAngle(new THREE.Vector3(0, 1, 0), yaw)
        v.lerp(want, 1 - Math.exp(-dt * 4)); rate += (spin * 2 - rate) * (1 - Math.exp(-dt * 6)); yaw += rate * dt
        for (const k of ['x', 'y', 'z'] as const) { const p = drone.position.clone(); p[k] += v[k] * dt; if (walls!.hit(p.x, p.y, p.z, 0.1)) v[k] *= -0.25; else drone.position[k] = p[k] }
        if (!began && (v.length() > 0.2)) began = now
        const local = v.clone().applyAxisAngle(new THREE.Vector3(0, 1, 0), -yaw)
        drone.rotation.set(local.z * 0.16, yaw, -local.x * 0.16, 'YXZ')
        const back = new THREE.Vector3(0, 0.24, 0.85).applyAxisAngle(new THREE.Vector3(0, 1, 0), yaw)
        camera.position.lerp(drone.position.clone().add(back), 1 - Math.exp(-dt * 7)); camera.lookAt(drone.position.clone().add(new THREE.Vector3(0, 0.08, -0.4).applyAxisAngle(new THREE.Vector3(0, 1, 0), yaw)))
        for (const c of crystals) { c.rotation.y += dt * 1.8; if (c.visible && c.position.distanceTo(drone.position) < 0.24) { c.visible = false; found++; const done = found === crystals.length; setScore({ found, seconds: (now - began) / 1000, done, total: crystals.length }) } }
        if (began && found < crystals.length && Math.floor(now / 100) !== Math.floor((now - dt * 1000) / 100)) setScore((s) => ({ ...s, seconds: (now - began) / 1000 }))
      }
      const surface = async (on: boolean) => {
        if (on && !mesh && id) { mesh = (await new GLTFLoader().loadAsync(`/rooms/${id}/room.glb`)).scene; if (gone) return; scene.add(mesh) }
        if (mesh) mesh.visible = on
        dots.visible = !on; dirty = 3
      }
      engine.current = { play, surface }
      if (import.meta.env.DEV || new URLSearchParams(location.search).has('test')) (window as any).roomTest = { start: () => drone.position.toArray(), crystals: () => crystals.map((c) => [c.visible, ...c.position.toArray()]), jump: (p: number[]) => drone.position.set(p[0], p[1], p[2]) }
      let last = performance.now(), timer = 0
      const loop = (now: number) => {
        timer = requestAnimationFrame(loop)
        const dt = Math.min(0.05, (now - last) / 1000); last = now
        if (document.hidden) return
        const grow = dots.material.uniforms.grow
        if (grow.value < 3) { grow.value += dt * 1.9; dirty = 2 }
        if (game) fly(dt, now); else orbit.update()
        if (game || dirty-- > 0) gl.render(scene, camera)
      }
      fit.observe(box); timer = requestAnimationFrame(loop); setState('ready')
      stop = () => { cancelAnimationFrame(timer); fit.disconnect(); orbit.dispose(); geometry.dispose(); window.removeEventListener('keydown', press, true); window.removeEventListener('keyup', press, true); window.removeEventListener('blur', drop); gl.dispose(); gl.forceContextLoss(); gl.domElement.remove(); engine.current = null }
    })()
    return () => { gone = true; stop() }
  }, [url, id])
  const play = (on: boolean) => { setPlaying(on); engine.current?.play(on) }
  return (
    <section className="room" role="dialog" aria-label={name}>
      <div ref={holder} className="room-view" />
      <header className="room-top"><h2>{name}</h2><div>
        {state === 'ready' && !playing && id && <Button onClick={() => { engine.current?.surface(!solid); setSolid(!solid) }}>{solid ? 'Show points' : 'Show surface'}</Button>}
        {id && !playing && <a className="button plain" href={`/rooms/${id}/room.glb`} download={`${name}.glb`}>Download model</a>}
        <Button icon="close" aria-label="Close" onClick={onClose} /></div></header>
      {state !== 'ready' && <p className="room-wait">{state === 'loading' ? 'Opening the room' : 'There is nothing to show here yet.'}</p>}
      {state === 'ready' && (playing
        ? <footer className="room-bottom"><strong>{!score.total ? 'This scan has too little free space for crystals' : score.done ? `All ${score.total} in ${score.seconds.toFixed(1)} seconds` : `${score.found} of ${score.total}`}</strong>{!score.done && <span className="tabular">{score.seconds.toFixed(1)} s</span>}
            <span className="keys">W A S D to fly, arrows to climb and turn</span>{score.done && <Button kind="main" onClick={() => play(true)}>Play again</Button>}<Button onClick={() => play(false)}>Leave the game</Button></footer>
        : <footer className="room-bottom"><Button kind="main" icon="play" onClick={() => play(true)}>Play in this room</Button><span className="keys">Drag to turn, scroll to zoom</span></footer>)}
    </section>
  )
}
