/** The practice world, drawn by the graphics chip. Python sends the scene once and then only the camera's position. */
type Surface = { texture: number; origin: number[]; u: number[]; v: number[] }
type Cutout = { textures: number[]; x: number; y: number; z: number; width: number; height: number; shadow: boolean; path: { points: [number, number][]; speed: number; offset: number } | null }
type About = { scene: string; planes: Surface[]; cutouts: Cutout[]; shadow: number; sky: number | null; fog: number[] | null; ground: number[]; near: number; fov: number; textures: { size: number; type: string }[] }
type Uniforms = Record<string, WebGLUniformLocation | null>

const SOLID = [`#version 300 es
uniform mat4 m; uniform vec3 eye; layout(location=0) in vec3 p; layout(location=1) in vec2 q; out vec2 uv; out vec3 ray;
void main(){ uv = q; ray = p-eye; gl_Position = m*vec4(p,1.); }`, `#version 300 es
precision highp float; in vec2 uv; in vec3 ray; out vec4 color; uniform sampler2D img; uniform vec4 fog;
void main(){ vec4 c = texture(img, uv); float h = fog.a*(1.-exp(-length(ray)/190.)); color = vec4(mix(c.rgb, fog.rgb*c.a, h), c.a); }`]
const SKY = [`#version 300 es
uniform mat3 turn; uniform vec2 lens; out vec3 ray;
void main(){ vec2 p = vec2(gl_VertexID==1 ? 3. : -1., gl_VertexID==2 ? 3. : -1.); ray = turn*vec3(p*lens, 1.); gl_Position = vec4(p, 1., 1.); }`, `#version 300 es
precision highp float; in vec3 ray; out vec4 color; uniform sampler2D img; uniform vec4 fog; uniform vec3 ground; uniform float high, wide;
void main(){
  vec3 d = normalize(ray);
  if (d.z < 0.) { color = vec4(mix(ground, fog.rgb, 1.-exp(high/d.z/190.)), 1.); return; }
  float east = degrees(atan(d.x, d.y)); east += east < 0. ? 360. : 0.;
  color = vec4(textureLod(img, vec2(east*8./wide, (690.-degrees(asin(d.z))*690./90.)/700.), 0.).rgb, 1.);
}`]

const WIDTH = 1600, HEIGHT = 900
const rad = (d: number) => (d * Math.PI) / 180

function program(gl: WebGL2RenderingContext, [vertex, fragment]: string[], names: string[]): [WebGLProgram, Uniforms] {
  const p = gl.createProgram()!
  for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]] as const) {
    const shader = gl.createShader(type)!
    gl.shaderSource(shader, source); gl.compileShader(shader); gl.attachShader(p, shader); gl.deleteShader(shader)
  }
  gl.linkProgram(p)
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p) ?? 'shader')
  return [p, Object.fromEntries(names.map((n) => [n, gl.getUniformLocation(p, n)]))]
}

export class Scene {
  static async load(gl: WebGL2RenderingContext, name: string) {
    const answer = await fetch(`/api/scene/${name}`)
    if (!answer.ok) throw new Error('The scene did not arrive.')
    const data = await answer.arrayBuffer(), length = new DataView(data).getUint32(0, true)
    const about = JSON.parse(new TextDecoder().decode(new Uint8Array(data, 4, length))) as About
    let at = 4 + length
    const pictures = await Promise.all(about.textures.map(({ size, type }) => createImageBitmap(new Blob([new Uint8Array(data, (at += size) - size, size)], { type }), { premultiplyAlpha: 'premultiply', colorSpaceConversion: 'none' })))
    if (gl.isContextLost()) throw new Error('The graphics chip is not available.')
    return new Scene(gl, about, pictures)
  }

  readonly width = WIDTH
  readonly height = HEIGHT
  readonly output: WebGLTexture
  private solid: [WebGLProgram, Uniforms]
  private sky: [WebGLProgram, Uniforms]
  private textures: WebGLTexture[]
  private fixed: WebGLVertexArrayObject
  private moving: WebGLVertexArrayObject
  private buffers: WebGLBuffer[]
  private smooth: WebGLFramebuffer
  private plain: WebGLFramebuffer
  private stores: WebGLRenderbuffer[]
  private wide = 1
  private quads: Float32Array
  private lengths: number[][]

  private constructor(private gl: WebGL2RenderingContext, private about: About, pictures: ImageBitmap[]) {
    this.solid = program(gl, SOLID, ['m', 'eye', 'img', 'fog']); this.sky = program(gl, SKY, ['turn', 'lens', 'img', 'fog', 'ground', 'high', 'wide'])
    const sharp = gl.getExtension('EXT_texture_filter_anisotropic')
    gl.activeTexture(gl.TEXTURE0)
    if (about.sky !== null) this.wide = pictures[about.sky].width
    this.textures = pictures.map((picture) => {
      const t = gl.createTexture()!
      gl.bindTexture(gl.TEXTURE_2D, t); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, picture); gl.generateMipmap(gl.TEXTURE_2D); picture.close()
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
      if (sharp) gl.texParameterf(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, 8)
      return t
    })
    const still = new Float32Array(about.planes.length * 20)
    about.planes.forEach((p, i) => this.quad(still, i, p.origin, p.u, p.v))
    this.quads = new Float32Array(about.cutouts.length * 40)
    this.lengths = about.cutouts.map((c) => (c.path ? c.path.points.map((a, i, all) => { const b = all[(i + 1) % all.length]; return Math.hypot(a[0] - b[0], a[1] - b[1]) }) : []))
    this.buffers = []
    const shape = (data: Float32Array, use: number) => {
      const array = gl.createVertexArray()!, buffer = gl.createBuffer()!
      gl.bindVertexArray(array); gl.bindBuffer(gl.ARRAY_BUFFER, buffer); gl.bufferData(gl.ARRAY_BUFFER, data, use)
      gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 20, 0); gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 2, gl.FLOAT, false, 20, 12)
      this.buffers.push(buffer)
      return array
    }
    this.fixed = shape(still, gl.STATIC_DRAW); this.moving = shape(this.quads, gl.DYNAMIC_DRAW)
    gl.bindVertexArray(null)

    this.output = gl.createTexture()!
    gl.bindTexture(gl.TEXTURE_2D, this.output); gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, WIDTH, HEIGHT)
    for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v)
    this.plain = gl.createFramebuffer()!; this.smooth = gl.createFramebuffer()!
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.plain); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.output, 0)
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.smooth)
    this.stores = ([[gl.RGBA8, gl.COLOR_ATTACHMENT0], [gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT]] as const).map(([format, place]) => {
      const store = gl.createRenderbuffer()!
      gl.bindRenderbuffer(gl.RENDERBUFFER, store); gl.renderbufferStorageMultisample(gl.RENDERBUFFER, 4, format, WIDTH, HEIGHT); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, place, gl.RENDERBUFFER, store)
      return store
    })
    const whole = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE
    gl.bindFramebuffer(gl.FRAMEBUFFER, null)
    if (!whole) { this.close(); throw new Error('The graphics chip cannot draw the scene.') }
  }

  private quad(to: Float32Array, i: number, o: number[], u: number[], v: number[]) {
    for (let k = 0; k < 4; k++) {
      const a = k & 1, b = k >> 1
      to.set([o[0] + a * u[0] + b * v[0], o[1] + a * u[1] + b * v[1], o[2] + a * u[2] + b * v[2], a, b], (i * 4 + k) * 5)
    }
  }

  /** People walk their paths by the same clock as in Python, so the detector sees them in the same place. */
  private stand(c: Cutout, t: number, lengths: number[]) {
    if (!c.path) return { x: c.x, y: c.y, frame: 0 }
    const { points, speed, offset } = c.path
    let s = (t * speed + offset) % lengths.reduce((a, b) => a + b, 0)
    for (let i = 0; i < points.length; i++) {
      if (s <= lengths[i]) { const a = points[i], b = points[(i + 1) % points.length], k = s / lengths[i]; return { x: a[0] + (b[0] - a[0]) * k, y: a[1] + (b[1] - a[1]) * k, frame: Math.floor(t * speed * 2.4) % c.textures.length } }
      s -= lengths[i]
    }
    return { x: points[0][0], y: points[0][1], frame: 0 }
  }

  /** Draws into `output`, first row at the top like any other picture. */
  draw(t: number, [x, y, z, yaw, pitch]: number[]) {
    const { gl, about } = this, a = rad(yaw), b = rad(pitch), sy = Math.sin(a), cy = Math.cos(a), sp = Math.sin(b), cp = Math.cos(b)
    const right = [cy, -sy, 0], down = [sy * sp, cy * sp, -cp], ahead = [sy * cp, cy * cp, sp]
    const wide = Math.tan(rad(about.fov) / 2), tall = (wide * HEIGHT) / WIDTH, far = 600, A = (far + about.near) / (far - about.near), B = (-2 * far * about.near) / (far - about.near)
    const row = (v: number[]) => [...v, -(v[0] * x + v[1] * y + v[2] * z)], r = row(right).map((v) => v / wide), d = row(down).map((v) => v / tall), f = row(ahead)
    const fog = about.fog ? [...about.fog.map((v) => v / 255), 1] : [0, 0, 0, 0]
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.smooth); gl.viewport(0, 0, WIDTH, HEIGHT); gl.activeTexture(gl.TEXTURE0)
    gl.clearColor(0.784, 0.784, 0.784, 1); gl.depthMask(true); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.disable(gl.BLEND)
    if (about.sky !== null) {
      const [p, at] = this.sky
      gl.disable(gl.DEPTH_TEST); gl.useProgram(p); gl.bindVertexArray(this.fixed); gl.bindTexture(gl.TEXTURE_2D, this.textures[about.sky])
      gl.uniformMatrix3fv(at.turn, false, [...right, ...down, ...ahead]); gl.uniform2f(at.lens, wide, tall); gl.uniform1i(at.img, 0); gl.uniform4fv(at.fog, fog); gl.uniform3fv(at.ground, about.ground.map((v) => v / 255)); gl.uniform1f(at.high, z); gl.uniform1f(at.wide, this.wide)
      gl.drawArrays(gl.TRIANGLES, 0, 3)
    }
    const [p, at] = this.solid
    gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL); gl.useProgram(p); gl.uniform1i(at.img, 0); gl.uniform3f(at.eye, x, y, z); gl.uniform4fv(at.fog, fog)
    gl.uniformMatrix4fv(at.m, false, [0, 1, 2, 3].flatMap((k) => [r[k], d[k], f[k] * A + (k === 3 ? B : 0), f[k]]))
    gl.bindVertexArray(this.fixed)
    about.planes.forEach((plane, i) => { gl.bindTexture(gl.TEXTURE_2D, this.textures[plane.texture]); gl.drawArrays(gl.TRIANGLE_STRIP, i * 4, 4) })

    const things = about.cutouts.map((c, i) => { const s = this.stand(c, t, this.lengths[i]); return { c, ...s, off: Math.hypot(s.x - x, s.y - y, c.z + c.height / 2 - z) } }).sort((m, n) => n.off - m.off)
    let n = 0
    const list: number[] = []
    for (const { c, x: cx, y: cy } of things) if (c.shadow) { const s = c.width * 0.55; this.quad(this.quads, n++, [cx - s, cy + s, c.z + 0.01], [2 * s, 0, 0], [0, -2 * s, 0]); list.push(about.shadow) }
    for (const { c, x: cx, y: cy, frame } of things) { const u = right.map((v) => v * c.width); this.quad(this.quads, n++, [cx - u[0] / 2, cy - u[1] / 2, c.z + c.height], u, [0, 0, -c.height]); list.push(c.textures[frame]) }
    gl.bindVertexArray(this.moving); gl.bindBuffer(gl.ARRAY_BUFFER, this.buffers[1]); gl.bufferSubData(gl.ARRAY_BUFFER, 0, this.quads, 0, n * 20)
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false)
    list.forEach((texture, i) => { gl.bindTexture(gl.TEXTURE_2D, this.textures[texture]); gl.drawArrays(gl.TRIANGLE_STRIP, i * 4, 4) })

    gl.disable(gl.BLEND); gl.disable(gl.DEPTH_TEST); gl.depthMask(true); gl.bindVertexArray(null)
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, this.smooth); gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, this.plain)
    gl.blitFramebuffer(0, 0, WIDTH, HEIGHT, 0, 0, WIDTH, HEIGHT, gl.COLOR_BUFFER_BIT, gl.NEAREST)
    gl.invalidateFramebuffer(gl.READ_FRAMEBUFFER, [gl.COLOR_ATTACHMENT0, gl.DEPTH_ATTACHMENT]); gl.bindFramebuffer(gl.FRAMEBUFFER, null)
  }

  close() {
    const gl = this.gl
    for (const t of [...this.textures, this.output]) gl.deleteTexture(t)
    for (const b of this.buffers) gl.deleteBuffer(b)
    for (const s of this.stores) gl.deleteRenderbuffer(s)
    gl.deleteFramebuffer(this.smooth); gl.deleteFramebuffer(this.plain); gl.deleteVertexArray(this.fixed); gl.deleteVertexArray(this.moving); gl.deleteProgram(this.solid[0]); gl.deleteProgram(this.sky[0])
  }
}
