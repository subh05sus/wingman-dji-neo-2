import { FaceLandmarker, FilesetResolver, GestureRecognizer } from '@mediapipe/tasks-vision'
import { act, get, note, send, set } from './store'

/* One webcam stream, shared by the picture source, hand control and the helmet view. */
let stream: MediaStream | null = null
let users = 0
const video = document.createElement('video')
video.muted = true
video.playsInline = true

export async function openCamera(): Promise<HTMLVideoElement> {
  users++
  try {
    if (!stream) {
      stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } } })
      video.srcObject = stream
    }
    await video.play()
    return video
  } catch (e) {
    closeCamera()
    throw new Error((e as Error).name === 'NotAllowedError' ? 'The camera is blocked. Allow it from the icon in the address bar.' : 'No camera was found.')
  }
}
export function closeCamera() {
  users = Math.max(0, users - 1)
  if (!users && stream) { stream.getTracks().forEach((t) => t.stop()); stream = null; video.srcObject = null }
}
export const cameraStream = () => stream

let files: ReturnType<typeof FilesetResolver.forVisionTasks> | null = null
const wasm = () => (files ??= FilesetResolver.forVisionTasks('/mp/wasm'))

/**
 * Hands: an open palm takes hold, and moving the hand from where it opened moves the drone. Closing the hand lets go.
 * A fist stops everything. Two fingers take a photo. Thumb down for a second and a half lands.
 */
let hands: { stop: () => void } | null = null
export async function toggleHands() {
  if (hands) { hands.stop(); return }
  set({ hands: 'Starting' })
  let recognizer: GestureRecognizer | null = null, timer = 0, last = -1, origin: { x: number; y: number; size: number } | null = null, held = '', since = 0, fired = false
  const stop = () => { clearInterval(timer); recognizer?.close(); closeCamera(); hands = null; send({ type: 'sticks', from: 'hands', value: [0, 0, 0, 0] }); set({ hands: null }) }
  hands = { stop }
  try {
    const camera = await openCamera()
    recognizer = await GestureRecognizer.createFromOptions(await wasm(), { baseOptions: { modelAssetPath: '/mp/gesture_recognizer.task', delegate: 'GPU' }, runningMode: 'VIDEO', numHands: 1 })
    if (!hands) { recognizer.close(); return }
    set({ hands: 'Show your open palm' })
    timer = window.setInterval(() => {
      if (!recognizer || camera.currentTime === last || document.hidden) return
      last = camera.currentTime
      const r = recognizer.recognizeForVideo(camera, performance.now()), gesture = r.gestures[0]?.[0], points = r.landmarks[0]
      const name = gesture && gesture.score > 0.55 ? gesture.categoryName : 'None'
      if (name !== held) { held = name; since = performance.now(); fired = false }
      const age = performance.now() - since
      const tell = (text: string) => { if (get().hands !== text) set({ hands: text }) }
      if (!points) { origin = null; tell('Show your open palm'); return }
      if (name === 'Open_Palm') {
        const x = 1 - points[9].x, y = points[9].y, size = Math.hypot(points[0].x - points[9].x, (points[0].y - points[9].y) * 0.5625)    // mirrored, so right is your right
        if (!origin) { if (age > 180) origin = { x, y, size }; return }
        const curve = (v: number, dead: number, full: number) => Math.sign(v) * Math.min(1, Math.max(0, Math.abs(v) - dead) / full)
        const right = curve(x - origin.x, 0.04, 0.24), up = curve(origin.y - y, 0.05, 0.28), forward = curve(Math.log(size / origin.size), 0.12, 0.55)
        const k = 0.35 + 0.65 * (get().settings?.speed ?? 0.5)
        send({ type: 'sticks', from: 'hands', value: [right * k, forward * k, up * k, 0] })
        const words = [up > 0.05 && 'up', up < -0.05 && 'down', right > 0.05 && 'right', right < -0.05 && 'left', forward > 0.05 && 'forward', forward < -0.05 && 'back'].filter(Boolean)
        tell(words.length ? `Hand: ${words.join(' and ')}` : 'Holding your hand')
        return
      }
      if (origin) { origin = null; send({ type: 'sticks', from: 'hands', value: [0, 0, 0, 0] }) }
      if (name === 'Closed_Fist' && age > 120 && !fired) { fired = true; act('stop'); tell('Fist: stop') }
      else if (name === 'Victory' && age > 500 && !fired) { fired = true; act('photo'); tell('Photo') }
      else if (name === 'Thumb_Down' && !fired) { tell('Keep holding to land'); if (age > 1500) { fired = true; act('land'); tell('Landing') } }
      else if (name === 'None' && age > 600) tell('Show your open palm')
    }, 66)
  } catch (e) { stop(); note((e as Error).message, 'warning') }
}

/** Head direction for the helmet view, as two numbers from -1 to 1. */
export async function watchHead(onHead: (x: number, y: number, eyes: { x: number; y: number; r: number } | null) => void) {
  const camera = await openCamera()
  const face = await FaceLandmarker.createFromOptions(await wasm(), { baseOptions: { modelAssetPath: '/mp/face_landmarker.task', delegate: 'GPU' }, runningMode: 'VIDEO', numFaces: 1 })
  let last = -1
  const timer = window.setInterval(() => {
    if (camera.currentTime === last || document.hidden) return
    last = camera.currentTime
    const p = face.detectForVideo(camera, performance.now()).faceLandmarks[0]
    if (!p) return onHead(0, 0, null)
    const wide = Math.abs(p[454].x - p[234].x) || 1, middle = (p[454].x + p[234].x) / 2, tall = Math.abs(p[152].y - p[10].y) || 1
    onHead(Math.max(-1, Math.min(1, ((middle - p[1].x) / wide) * 3)), Math.max(-1, Math.min(1, ((p[1].y - (p[152].y + p[10].y) / 2) / tall) * 4)), { x: 1 - p[468].x, y: p[468].y, r: Math.abs(p[33].x - p[133].x) * 0.9 })
  }, 50)
  return { camera, stop: () => { clearInterval(timer); face.close(); closeCamera() } }
}
