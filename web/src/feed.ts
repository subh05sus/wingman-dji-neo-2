import { Scene } from './scene'
import { live, onPicture, onView, send, sendBytes } from './store'

const VERTEX = `#version 300 es
in vec2 p; out vec2 uv; void main(){ uv = vec2(p.x*.5+.5, .5-p.y*.5); gl_Position = vec4(p,0.,1.); }`
const FRAGMENT = `#version 300 es
precision highp float; in vec2 uv; out vec4 color; uniform sampler2D img, depth; uniform vec2 px; uniform int mode; uniform float t; uniform float dim;
float lum(vec2 q){ return dot(texture(img,q).rgb, vec3(.299,.587,.114)); }
float noise(vec2 q){ return fract(sin(dot(q, vec2(12.9898,78.233))+t)*43758.5453); }
vec3 heat(float v){ return clamp(vec3(1.6*v-.15, 1.9*v-.85, v<.5 ? .28+1.3*v-2.4*v*v*.9 : 3.2*v-2.35), 0., 1.); }
void main(){
  vec3 c = texture(img, uv).rgb;
  if (mode == 1) {
    vec2 o = px*1.5; float l = (lum(uv)*2.+lum(uv+o)+lum(uv-o)+lum(uv+vec2(o.x,-o.y))+lum(uv+vec2(-o.x,o.y)))/6.;
    l = pow(l, .62)*1.18-.13 + (noise(uv)-.5)*.08; l *= .94+.06*sin(uv.y/px.y*1.6);
    c = mix(vec3(.01,.05,.03), vec3(.62,1.,.72), clamp(l,0.,1.));
  } else if (mode == 2) {
    float a=lum(uv+px*vec2(-1,-1)),b=lum(uv+px*vec2(0,-1)),d=lum(uv+px*vec2(1,-1)),e=lum(uv+px*vec2(-1,0)),f=lum(uv+px*vec2(1,0)),g=lum(uv+px*vec2(-1,1)),h=lum(uv+px*vec2(0,1)),i=lum(uv+px*vec2(1,1));
    float s = length(vec2(d+2.*f+i-a-2.*e-g, g+2.*h+i-a-2.*b-d)); s = smoothstep(.13,.75,s);
    c = mix(c*vec3(.07,.11,.15), vec3(.66,.93,1.), s);
  } else if (mode == 3) {
    float d = texture(depth, uv).r; float line = smoothstep(.0,.04,abs(fract(d*14.)-.5)-.455);
    c = mix(vec3(.02,.05,.13), mix(vec3(.12,.42,.72), vec3(1.,.84,.55), smoothstep(.35,1.,d)), smoothstep(0.,.55,d)) + line*.1; c *= .72+.5*lum(uv);
  } else if (mode == 4) { c = heat(clamp(lum(uv)*.95+c.r*.12-c.b*.08, 0., 1.)); }
  vec2 v = uv-.5; c *= .9-dot(v,v)*.62; color = vec4(c*dim,1.);
}`
const DELAY = 0.03        // seconds the picture runs behind, so that a late message never makes it stutter
const MODES: Record<string, number> = { normal: 0, night: 1, edges: 2, depth: 3, heat: 4 }

/** Draws the camera picture through a shader, filling the canvas. */
export class Feed {
  mode = 'normal'
  dim = 1
  private gl: WebGL2RenderingContext
  private at: Record<string, WebGLUniformLocation | null> = {}
  private program: WebGLProgram
  private world: Scene | null = null
  private loads = 0
  private views: number[][] = []
  private ahead = Infinity
  private textures: WebGLTexture[]
  private video: HTMLVideoElement | null = null
  private timer = 0
  private capture = document.createElement('canvas')

  constructor(public canvas: HTMLCanvasElement) {
    const gl = (this.gl = canvas.getContext('webgl2', { alpha: false, antialias: false, powerPreference: 'low-power' })!)
    const program = (this.program = gl.createProgram()!)
    for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]] as const) {
      const shader = gl.createShader(type)!
      gl.shaderSource(shader, source); gl.compileShader(shader)
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader) ?? 'shader')
      gl.attachShader(program, shader)
    }
    gl.bindAttribLocation(program, 0, 'p'); gl.linkProgram(program); gl.useProgram(program)
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer())
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW)
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0)
    for (const name of ['img', 'depth', 'px', 'mode', 't', 'dim']) this.at[name] = gl.getUniformLocation(program, name)
    this.textures = [0, 1].map((unit) => {
      const texture = gl.createTexture()!
      gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, texture)
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([6, 10, 15, 255]))
      for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v)
      return texture
    })
    gl.uniform1i(this.at.img, 0); gl.uniform1i(this.at.depth, 1)
    onPicture.add(this.show); onView.add(this.view)
  }

  /** Lets the graphics chip draw a practice scene. Until it is ready, and if it cannot, pictures come from Wingman. */
  async scene(name: string | null) {
    const mine = ++this.loads
    this.world?.close(); this.world = null; this.views = []; this.ahead = Infinity; live.own = false
    if (!name) return
    try {
      const world = await Scene.load(this.gl, name)
      if (this.loads !== mine) return world.close()
      this.world = world; live.own = true; live.width = 1280; live.height = 720
      cancelAnimationFrame(this.timer)
      this.timer = requestAnimationFrame(this.fly)
      send({ type: 'want', what: 'pose' })
    } catch (e) { console.warn('Scene drawn by Wingman instead:', e) }
  }

  private view = (v: number[]) => {
    const now = performance.now() / 1000 - v[0]
    this.ahead = now < this.ahead ? now : this.ahead + (now - this.ahead) * 0.004        // how the two clocks differ, from the messages that came quickest
    this.views.push(v)
    if (this.views.length > 30) this.views.shift()
  }

  private last = 0
  private drawn = ''
  private fly = (now: number) => {
    if (!this.world) return
    this.timer = requestAnimationFrame(this.fly)
    const views = this.views, gap = now - this.last
    if (!views.length || document.hidden || gap < 11) return         // at most about 60 a second, also on a 120 Hz screen
    const t = now / 1000 - this.ahead - DELAY
    let i = views.length - 1
    while (i > 0 && views[i][0] > t) i--
    const a = views[i], b = views[Math.min(i + 1, views.length - 1)], k = b === a ? 0 : Math.max(0, Math.min(1, (t - a[0]) / (b[0] - a[0])))
    const at = a.map((v, n) => v + (n === 4 ? ((((b[4] - v + 180) % 360) + 360) % 360) - 180 : b[n] - v) * k)
    const key = at.slice(1, 6).map((v) => v.toFixed(3)).join()
    if (key === this.drawn && gap < 30) return                       // hovering: only the people move, 30 a second is enough
    this.last = now; this.drawn = key
    live.pose = [at[1] - at[6], at[2] - at[7], at[3], at[4], at[5]]
    const gl = this.gl
    this.world.draw(at[0], at.slice(1, 6))
    gl.useProgram(this.program); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, this.world.output)
    this.draw(this.world.width, this.world.height)
  }

  private load(unit: number, source: TexImageSource) {
    const gl = this.gl
    gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, this.textures[unit])
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source)
  }

  private show = (picture: ImageBitmap, kind: number) => {
    if (kind === 1 && this.world) return
    this.load(kind === 1 ? 0 : 1, picture)
    if (kind === 1) this.draw(picture.width, picture.height)
  }

  private draw(w: number, h: number) {
    const gl = this.gl
    if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h }
    gl.viewport(0, 0, w, h)
    gl.uniform2f(this.at.px, 1 / Math.min(w, 1280), 1 / Math.min(h, 720)); gl.uniform1i(this.at.mode, MODES[this.mode] ?? 0); gl.uniform1f(this.at.t, (performance.now() / 1000) % 60); gl.uniform1f(this.at.dim, this.dim)
    gl.drawArrays(gl.TRIANGLES, 0, 3)
  }

  clear() { this.load(0, new ImageData(new Uint8ClampedArray([6, 10, 15, 255]), 1, 1)); this.draw(16, 9) }

  /** Webcam as the picture source: drawn here at once, and sent to Wingman 12 times a second. */
  webcam(video: HTMLVideoElement | null) {
    cancelAnimationFrame(this.timer)
    this.video = video
    if (!video) return
    let sent = 0
    let last = -1
    const step = () => {
      if (this.video !== video) return
      if (video.videoWidth && video.currentTime !== last) {
        last = video.currentTime
        live.width = video.videoWidth; live.height = video.videoHeight
        this.load(0, video); this.draw(video.videoWidth, video.videoHeight)
        const now = performance.now()
        if (now - sent > 80) {
          sent = now
          const k = Math.min(1, 1280 / video.videoWidth)
          this.capture.width = Math.round(video.videoWidth * k); this.capture.height = Math.round(video.videoHeight * k)
          this.capture.getContext('2d')!.drawImage(video, 0, 0, this.capture.width, this.capture.height)
          this.capture.toBlob((b) => b && sendBytes(new Blob([new Uint8Array([1]), b])), 'image/jpeg', 0.8)
        }
      }
      this.timer = requestAnimationFrame(step)
    }
    step()
  }

  close() { onPicture.delete(this.show); onView.delete(this.view); this.scene(null); this.webcam(null); this.gl.getExtension('WEBGL_lose_context')?.loseContext() }
}
