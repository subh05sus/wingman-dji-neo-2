"""A small world for practice flights, drawn with OpenCV so it also works without a browser.

Everything is a textured flat plane: ground, walls, roofs, and cut-outs that face the camera.
Planes are drawn from far to near. There are two scenes: a town square and a furnished room.
"""
import json
import math
import struct

import cv2
import numpy as np

FOV = 80.
NEAR = .12
GRASS = np.array((96, 152, 118), np.float32)
_packed = {}


def camera_matrix(width, height, fov=FOV):
    f = width / 2 / math.tan(math.radians(fov) / 2)
    return np.array([[f, 0, width / 2], [0, f, height / 2], [0, 0, 1]])


def rotation(yaw, pitch):
    """World to camera: x right, y down, z forward."""
    a, p = math.radians(yaw), math.radians(pitch)
    sy, cy, sp, cp = math.sin(a), math.cos(a), math.sin(p), math.cos(p)
    return np.array([[cy, -sy, 0], [sy * sp, cy * sp, -cp], [sy * cp, cy * cp, sp]])


def project(points, position, yaw, pitch, width, height, fov=FOV):
    """Pixels and depth of world points."""
    q = (np.atleast_2d(points) - position) @ rotation(yaw, pitch).T
    z = q[:, 2]
    safe = np.where(np.abs(z) < 1e-6, 1e-6, z)
    f = width / 2 / math.tan(math.radians(fov) / 2)
    return np.stack([width / 2 + f * q[:, 0] / safe, height / 2 + f * q[:, 1] / safe], 1), z


# ---------------------------------------------------------------- textures
def _rng(seed):
    return np.random.default_rng(seed)


def _noise(h, w, seed, scale=8, strength=14):
    r = _rng(seed)
    out = np.zeros((h, w), np.float32)
    for s in (scale, scale * 4, scale * 12):
        small = r.normal(0, 1, (max(2, h // s), max(2, w // s))).astype(np.float32)
        out += cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    out += r.normal(0, .5, (h, w)).astype(np.float32)
    return out * strength / 2


def _tint(color, h, w, seed, strength=12, scale=8):
    base = np.empty((h, w, 3), np.float32)
    base[:] = color
    return np.clip(base + _noise(h, w, seed, scale, strength)[..., None], 0, 255).astype(np.uint8)


def _text(img, text, center, scale, color, thick=2):
    (w, h), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_DUPLEX, scale, thick)
    cv2.putText(img, text, (int(center[0] - w / 2), int(center[1] + h / 2)), cv2.FONT_HERSHEY_DUPLEX, scale, color, thick, cv2.LINE_AA)


def facade(width, height, color, seed, sign=None, door=False):
    px = 40
    w, h = int(width * px), int(height * px)
    img = _tint(color, h, w, seed, 9)
    r = _rng(seed)
    for y in range(0, h, 20):
        cv2.line(img, (0, y), (w, y), tuple(int(c * .93) for c in color), 1)
    floors, columns = max(1, int(height / 3)), max(1, int(width / 2.4))
    for f in range(floors):
        for c in range(columns):
            x, y = int((c + .5) * w / columns), int(h - (f + .55) * h / floors)
            if f == 0 and (door or sign):
                continue
            ww, hh = 24, 34
            glass = (150, 205, 245) if r.random() < .25 else (int(r.integers(95, 135)), int(r.integers(80, 105)), int(r.integers(55, 80)))
            cv2.rectangle(img, (x - ww - 4, y - hh - 4), (x + ww + 4, y + hh + 4), (232, 236, 238), -1)
            cv2.rectangle(img, (x - ww, y - hh), (x + ww, y + hh), glass, -1)
            cv2.line(img, (x - ww, y + 8), (x + ww - 16, y - hh), tuple(min(255, int(v * 1.25)) for v in glass), 3)
            cv2.line(img, (x, y - hh), (x, y + hh), (232, 236, 238), 3)
            cv2.rectangle(img, (x - ww - 8, y + hh + 4), (x + ww + 8, y + hh + 10), (190, 196, 200), -1)
    if door or sign:
        ground = h // floors
        cv2.rectangle(img, (int(w * .08), h - int(ground * .72)), (int(w * .92), h), (70, 62, 52), -1)
        for i in range(4):
            x0 = int(w * (.1 + .2 * i))
            cv2.rectangle(img, (x0 + 4, h - int(ground * .66)), (x0 + int(w * .2) - 6, h - 14), (150, 170, 176) if i != 2 else (60, 84, 130), -1)
    if sign:
        ground = h // floors
        y0 = h - ground
        cv2.rectangle(img, (int(w * .06), y0), (int(w * .94), y0 + 46), sign[1], -1)
        _text(img, sign[0], (w / 2, y0 + 23), 1.15, (250, 250, 250), 2)
    cv2.rectangle(img, (0, 0), (w, 12), tuple(int(c * .75) for c in color), -1)
    return img


def _cutout(w, h):
    return np.zeros((h, w, 4), np.uint8)


def person(shirt, trousers, hair, skin, phase):
    """A walking figure, 220 x 480, drawn with soft shading so a real detector recognises it."""
    s = 2
    img = _cutout(220 * s, 480 * s)

    def limb(a, b, thick, color):
        cv2.line(img, tuple(int(v * s) for v in a), tuple(int(v * s) for v in b), (*color, 255), int(thick * s), cv2.LINE_AA)
    swing = math.sin(phase * math.pi / 2) * 30
    dark = tuple(int(c * .72) for c in trousers)
    back = tuple(int(c * .75) for c in shirt)
    limb((132, 145), (150 - swing * .6, 205), 21, back); limb((150 - swing * .6, 205), (150 - swing, 262), 16, skin)
    limb((122, 268), (122 + swing * .6, 352), 32, dark); limb((122 + swing * .6, 352), (122 + swing, 446), 25, dark)
    limb((118 + swing, 458), (138 + swing, 460), 20, (38, 38, 42))
    limb((98, 268), (98 - swing * .6, 352), 34, trousers); limb((98 - swing * .6, 352), (98 - swing, 446), 27, trousers)
    limb((94 - swing, 458), (116 - swing, 460), 21, (46, 46, 52))
    body = np.array([[74, 124], [92, 112], [128, 112], [146, 124], [142, 200], [140, 276], [80, 276], [78, 200]]) * s
    cv2.fillConvexPoly(img, body.astype(np.int32), (*shirt, 255), cv2.LINE_AA)
    cv2.fillConvexPoly(img, (np.array([[122, 112], [146, 124], [140, 276], [120, 276]]) * s).astype(np.int32), (*back, 255), cv2.LINE_AA)
    limb((110, 104), (110, 116), 22, tuple(int(c * .9) for c in skin))
    limb((84, 140), (66 + swing * .6, 205), 23, shirt); limb((66 + swing * .6, 205), (66 + swing, 262), 17, skin)
    cv2.ellipse(img, (110 * s, 74 * s), (27 * s, 34 * s), 0, 0, 360, (*skin, 255), -1, cv2.LINE_AA)
    cv2.ellipse(img, (110 * s, 62 * s), (30 * s, 29 * s), 0, 170, 370, (*hair, 255), -1, cv2.LINE_AA)
    for x in (100, 120):
        cv2.circle(img, (x * s, 78 * s), 3 * s, (40, 36, 34, 255), -1, cv2.LINE_AA)
    cv2.ellipse(img, (110 * s, 92 * s), (8 * s, 4 * s), 0, 10, 170, (70, 70, 150, 255), s, cv2.LINE_AA)
    return cv2.GaussianBlur(cv2.resize(img, (220, 480), interpolation=cv2.INTER_AREA), (3, 3), 0)


def tree(seed):
    img, r = _cutout(360, 480), _rng(seed)
    cv2.fillConvexPoly(img, np.array([[166, 480], [194, 480], [188, 250], [172, 250]]), (52, 74, 96, 255), cv2.LINE_AA)
    for i in range(240):
        t = i / 240
        a, d = r.uniform(0, 2 * math.pi), math.sqrt(r.uniform(0, 1))
        x, y = 180 + math.cos(a) * d * 150, 165 + math.sin(a) * d * 140
        light = 1.15 - .5 * (y / 320) + .25 * t
        g = (int(52 * light), int(r.integers(112, 150) * light), int(r.integers(62, 92) * light), 255)
        cv2.circle(img, (int(x), int(y)), int(r.integers(13, 30)), tuple(min(255, c) for c in g), -1, cv2.LINE_AA)
    return img


def sphere(color, size=128, band=None):
    y, x = np.mgrid[0:size, 0:size].astype(np.float32) / (size / 2) - 1
    d = np.sqrt(x * x + y * y)
    shade = np.clip(1.1 - .55 * np.hypot(x + .35, y + .4), .35, 1.25)[..., None]
    base = np.empty((size, size, 3), np.float32)
    base[:] = color
    if band is not None:
        base[np.abs(y + .25 * x * x) < .16] = band
    out = np.clip(base * shade, 0, 255)
    return np.dstack([out, np.clip((1 - d) * size / 3, 0, 1) * 255]).astype(np.uint8)


def umbrella():
    img = _cutout(300, 320)
    cv2.line(img, (150, 60), (150, 318), (210, 214, 218, 255), 7, cv2.LINE_AA)
    for i in range(8):
        a0, a1 = 180 + i * 22.5, 180 + (i + 1) * 22.5
        cv2.ellipse(img, (150, 122), (146, 96), 0, a0, a1, ((40, 205, 250, 255) if i % 2 else (235, 245, 250, 255)), -1, cv2.LINE_AA)
    return img


def balloon():
    img = _cutout(320, 460)
    colors = [(60, 70, 220), (60, 170, 245), (235, 240, 245), (200, 130, 50)]
    for i in range(12):
        half = int(150 * math.cos(i / 12 * math.pi / 2))
        cv2.ellipse(img, (160, 160), (max(4, half), 155), 0, 0, 360, (*colors[i % 4], 255), -1, cv2.LINE_AA)
    cv2.fillConvexPoly(img, np.array([[62, 276], [258, 276], [184, 372], [136, 372]]), (60, 70, 200, 255), cv2.LINE_AA)
    for x in (138, 182):
        cv2.line(img, (x, 372), (x, 410), (90, 110, 130, 255), 3)
    cv2.rectangle(img, (134, 408), (186, 452), (60, 100, 150, 255), -1)
    return img


def cone():
    img = _cutout(160, 200)
    cv2.fillConvexPoly(img, np.array([[70, 8], [90, 8], [128, 178], [32, 178]]), (30, 110, 245, 255), cv2.LINE_AA)
    cv2.fillConvexPoly(img, np.array([[56, 72], [104, 72], [113, 112], [47, 112]]), (245, 245, 245, 255), cv2.LINE_AA)
    cv2.rectangle(img, (12, 176), (148, 196), (30, 90, 215, 255), -1)
    return img


def bottle(color):
    img = _cutout(100, 260)
    cv2.rectangle(img, (24, 92), (76, 252), (*color, 255), -1)
    cv2.ellipse(img, (50, 94), (26, 30), 0, 180, 360, (*color, 255), -1, cv2.LINE_AA)
    cv2.rectangle(img, (39, 26), (61, 74), (*color, 255), -1)
    cv2.rectangle(img, (36, 8), (64, 30), (235, 235, 235, 255), -1)
    cv2.rectangle(img, (24, 138), (76, 200), (240, 240, 240, 255), -1)
    cv2.rectangle(img, (30, 96), (36, 250), tuple(min(255, c + 70) for c in color) + (255,), -1)
    return img


def plant():
    img, r = _cutout(260, 380), _rng(5)
    for i in range(46):
        a = r.uniform(-1.3, 1.3)
        tip = (int(130 + math.sin(a) * r.uniform(70, 125)), int(250 - math.cos(a) * r.uniform(110, 235)))
        cv2.line(img, (130, 262), tip, (int(r.integers(45, 70)), int(r.integers(120, 175)), int(r.integers(50, 85)), 255), int(r.integers(8, 18)), cv2.LINE_AA)
    cv2.fillConvexPoly(img, np.array([[78, 262], [182, 262], [168, 376], [92, 376]]), (70, 110, 190, 255), cv2.LINE_AA)
    return img


def _shadow():
    y, x = np.mgrid[0:64, 0:64].astype(np.float32) / 32 - 1
    a = np.clip(1 - np.hypot(x, y), 0, 1) ** .8 * 120
    return np.dstack([np.zeros((64, 64, 3), np.uint8), a.astype(np.uint8)])


def _wood(h, w, color, seed):
    img = _tint(color, h, w, seed, 7)
    r = _rng(seed)
    for x in range(0, w, 46):
        cv2.line(img, (x, 0), (x, h), tuple(int(c * .7) for c in color), 2)
        y = int(r.integers(0, h))
        cv2.line(img, (x, y), (x + 46, y), tuple(int(c * .7) for c in color), 2)
    for _ in range(w // 4):
        x, y = int(r.integers(0, w)), int(r.integers(0, h))
        cv2.line(img, (x, y), (x, y + int(r.integers(30, 120))), tuple(int(c * r.uniform(.82, 1.1)) for c in color), 1)
    return img


# ------------------------------------------------------------------ scenes
class Plane:
    """tex on origin + u·U + v·V, with u to the right of the texture and v downwards."""
    __slots__ = ('levels', 'origin', 'u', 'v', 'center', 'normal', 'light', 'first')

    def __init__(self, texture, origin, u, v, light=1., first=False):
        self.origin, self.u, self.v = (np.asarray(k, float) for k in (origin, u, v))
        self.center = self.origin + self.u / 2 + self.v / 2
        self.normal = np.cross(self.v, self.u)
        self.first = first  # drawn before everything else: floors and the walls of a room
        if light != 1.:
            texture = texture.copy()
            texture[..., :3] = np.clip(texture[..., :3] * light, 0, 255).astype(np.uint8)
        self.levels = mip(texture)


def mip(texture):
    levels = [texture]
    while min(levels[-1].shape[:2]) > 24:
        levels.append(cv2.resize(levels[-1], None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA))
    return levels


def box(x, y, w, d, h, sides, top=None, z=0., light=True):
    """Four walls and a roof. sides is one texture or one per wall: south, east, north, west."""
    sides = sides if isinstance(sides, (list, tuple)) else [sides] * 4
    x0, x1, y0, y1, up = x - w / 2, x + w / 2, y - d / 2, y + d / 2, z + h
    shade = (.96, 1.06, .78, .84) if light else (1, 1, 1, 1)
    planes = [Plane(sides[0], (x0, y0, up), (w, 0, 0), (0, 0, -h), shade[0]),
              Plane(sides[1], (x1, y0, up), (0, d, 0), (0, 0, -h), shade[1]),
              Plane(sides[2], (x1, y1, up), (-w, 0, 0), (0, 0, -h), shade[2]),
              Plane(sides[3], (x0, y1, up), (0, -d, 0), (0, 0, -h), shade[3])]
    if top is not None:
        planes.append(Plane(top, (x0, y1, up), (w, 0, 0), (0, -d, 0), 1.08 if light else 1))
    return planes


class Cutout:
    """A picture that always faces the camera, like a cardboard figure."""

    def __init__(self, texture, x, y, width, height, z=0., name='', shadow=True, kind=''):
        self.textures = [mip(t) for t in (texture if isinstance(texture, list) else [texture])]
        self.x, self.y, self.z, self.width, self.height = x, y, z, width, height
        self.name, self.kind, self.shadow = name, kind, shadow
        self.path = None
        self.frame = 0

    def move(self, t):
        if self.path is None:
            return
        points, speed, offset = self.path
        lengths = [math.dist(a, b) for a, b in zip(points, points[1:] + points[:1])]
        s = (t * speed + offset) % sum(lengths)
        for a, b, length in zip(points, points[1:] + points[:1], lengths):
            if s <= length:
                self.x, self.y = a[0] + (b[0] - a[0]) * s / length, a[1] + (b[1] - a[1]) * s / length
                break
            s -= length
        self.frame = int(t * speed * 2.4) % len(self.textures)


class World:
    def __init__(self, scene='town', width=1280, height=720):
        self.scene, self.width, self.height = scene, width, height
        self.K = camera_matrix(width, height)
        self.planes, self.cutouts, self.solids = [], [], []
        self.items = {}         # name -> (x, y, z): what a treasure hunt or a test may look for
        self.indoor = scene == 'room'
        self.shadow = mip(_shadow())
        self.fog = np.array((226, 206, 182), np.float32)
        self.sky = None
        (self._room if self.indoor else self._town)()
        self.start = (0., -.9, 0.) if self.indoor else (0., -17., 0.)
        self.start_yaw = 0.
        self.bounds = (-2.75, 2.75, -2.6, 2.6, 2.6) if self.indoor else (-75, 75, -75, 75, 120)
        o, u, v = (np.array([getattr(p, k) for p in self.planes]) for k in ('origin', 'u', 'v'))
        self._corners = np.stack([o, o + u, o + u + v, o + v], 1)
        self._normals = np.array([p.normal for p in self.planes])

    # -------------------------------------------------------- town square
    def _town(self):
        size, px = 160, 16
        n = size * px
        ground = _tint((88, 148, 108), n, n, 1, 13, 10)

        def rect(x0, y0, x1, y1, color, seed):
            a, b = int((x0 + size / 2) * px), int((x1 + size / 2) * px)
            c, d = int((size / 2 - y1) * px), int((size / 2 - y0) * px)
            ground[c:d, a:b] = _tint(color, d - c, b - a, seed, 7)
        for o in (-33, 33):
            rect(-80, o - 5.5, 80, o + 5.5, (176, 182, 186), 2)
            rect(o - 5.5, -80, o + 5.5, 80, (176, 182, 186), 3)
        for o in (-33, 33):
            rect(-80, o - 3.6, 80, o + 3.6, (92, 90, 90), 4)
            rect(o - 3.6, -80, o + 3.6, 80, (92, 90, 90), 5)
            for k in range(-78, 78, 5):
                rect(k, o - .09, k + 2.4, o + .09, (236, 240, 240), 6)
                rect(o - .09, k, o + .09, k + 2.4, (236, 240, 240), 7)
        center = (n // 2, n // 2)
        cv2.circle(ground, center, int(15 * px), (172, 190, 204), -1, cv2.LINE_AA)
        for radius in range(2, 15, 2):
            cv2.circle(ground, center, radius * px, (142, 162, 178), 2, cv2.LINE_AA)
        for k in range(24):
            a = k * math.pi / 12
            cv2.line(ground, (int(center[0] + math.cos(a) * 3 * px), int(center[1] + math.sin(a) * 3 * px)),
                     (int(center[0] + math.cos(a) * 15 * px), int(center[1] + math.sin(a) * 15 * px)), (142, 162, 178), 2, cv2.LINE_AA)
        for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            cv2.line(ground, (center[0] + dx * 14 * px, center[1] + dy * 14 * px), (center[0] + dx * 28 * px, center[1] + dy * 28 * px), (168, 186, 200), 4 * px)
        pad = (n // 2, n // 2 + 17 * px)
        cv2.circle(ground, pad, int(1.6 * px), (70, 66, 62), -1, cv2.LINE_AA)
        cv2.circle(ground, pad, int(1.35 * px), (240, 240, 240), 3, cv2.LINE_AA)
        _text(ground, 'W', pad, .9, (240, 240, 240), 2)
        half = size / 2
        self.planes.append(Plane(ground, (-half, half, 0), (size, 0, 0), (0, -size, 0), first=True))

        roof = _tint((132, 138, 146), 200, 200, 8, 9)
        cv2.rectangle(roof, (60, 60), (100, 96), (160, 166, 172), -1)
        plots = [(-18, 46, 15, 11, 13, (150, 178, 214), ('CAFE', (52, 92, 158))), (2, 47, 14, 12, 19, (176, 186, 196), None),
                 (20, 46, 13, 11, 10, (132, 168, 200), ('BOOKS', (92, 110, 48))), (47, 16, 12, 15, 16, (186, 176, 160), ('BAKERY', (58, 74, 176))),
                 (47, -4, 12, 14, 11, (150, 196, 206), None), (46, -20, 11, 11, 22, (196, 184, 168), ('HOTEL', (120, 74, 48))),
                 (-47, 14, 12, 16, 12, (160, 172, 222), ('CINEMA', (110, 44, 110))), (-47, -8, 12, 15, 18, (190, 190, 190), None),
                 (-22, -46, 14, 11, 9, (146, 190, 190), ('FLOWERS', (120, 84, 190))), (22, -47, 16, 12, 14, (172, 160, 190), None),
                 (62, 50, 14, 14, 26, (178, 166, 150), None), (-60, 50, 14, 14, 23, (160, 176, 196), None), (62, -52, 14, 14, 18, (150, 160, 182), None),
                 (-62, -50, 13, 13, 28, (190, 178, 166), None)]
        for i, (x, y, w, d, h, color, sign) in enumerate(plots):
            sides = [facade(k, h, color, i * 4 + j, sign, True) for j, k in enumerate((w, d, w, d))]
            self.planes += box(x, y, w, d, h, sides, roof)
            self.solids.append((x, y, w, d, h))
        red = _tint((42, 42, 196), 200, 80, 30, 6)
        for r in range(4):
            cv2.rectangle(red, (14, 34 + r * 40), (66, 66 + r * 40), (200, 190, 170), -1)
        _text(red, 'TELEPHONE', (40, 17), .38, (240, 240, 240), 1)
        self.planes += box(-9, 7, 1, 1, 2.5, red, _tint((42, 42, 180), 40, 40, 31))
        chest = _wood(80, 120, (48, 92, 150), 32)
        cv2.rectangle(chest, (0, 28), (120, 36), (60, 190, 230), -1)
        cv2.rectangle(chest, (50, 22), (70, 46), (70, 210, 245), -1)
        self.planes += box(12, -12, 1.2, .8, .8, chest, _wood(80, 120, (52, 100, 160), 33))
        bench = _wood(40, 160, (176, 112, 52), 34)
        self.planes += box(7, 9.5, 2.2, .7, .5, bench, bench)
        stone = _tint((186, 192, 196), 120, 120, 35, 8)
        self.planes += box(0, 0, 3.2, 3.2, .7, stone, _tint((206, 172, 110), 120, 120, 36, 12))
        self.planes += box(0, 0, .8, .8, 2.2, stone, stone, z=.7)
        self.solids += [(-9, 7, 1, 1, 2.5), (0, 0, 3.2, 3.2, 2.9)]
        for x, y, color, along in ((-14, 31.2, (48, 52, 205), 0), (9, 34.8, (205, 128, 44), 0), (31.2, -12, (60, 196, 236), 1), (-34.8, 8, (236, 236, 236), 1)):
            self._car(x, y, color, along)
        gold = sphere((60, 190, 240))
        self.cutouts += [Cutout(gold, 0, 0, 1.1, 1.1, 2.9, 'golden globe', False), Cutout(sphere((44, 44, 214)), 5, -7, .7, .7, 0, 'red ball'),
                         Cutout(umbrella(), -6, -6, 2.7, 2.7, 0, 'yellow umbrella'), Cutout(cone(), 9, 3, .6, .75, 0, 'traffic cone'),
                         Cutout(balloon(), 26, 24, 9, 13, 24, 'hot-air balloon', False), Cutout(sphere((210, 120, 40), band=(245, 245, 245)), -12, -10, .6, .6, 0, 'blue beach ball')]
        for i, (x, y) in enumerate(((-17, 17), (17, 17), (-17, -17), (18, -18), (-23, 4), (24, 3), (-7, 23), (9, 22), (-25, -23), (26, 20), (-26, 24), (11, -25), (-12, -24), (52, 34), (-52, 32), (52, -34), (-50, -28), (70, 5), (-72, 2))):
            self.cutouts.append(Cutout(tree(i), x, y, 4.6 + i % 3 * .6, 6.1 + i % 3 * .8, 0, '', True, 'tree'))
        looks = [((52, 60, 200), (96, 70, 52), (34, 44, 62), (140, 178, 222)), ((190, 140, 60), (60, 58, 58), (28, 30, 34), (96, 132, 182)),
                 ((90, 170, 90), (130, 110, 90), (60, 110, 170), (150, 186, 228)), ((220, 220, 225), (70, 60, 110), (24, 24, 28), (70, 100, 148))]
        paths = [([(-8, -4), (8, -4), (8, 6), (-8, 6)], 1.1, 0), ([(12, 12), (-12, 12), (-12, -13), (12, -13)], 1.3, 20),
                 ([(-2, 24), (2, -22)], 1.0, 8), ([(-27, 27.5), (27, 27.5)], 1.4, 30)]
        for i, (look, path) in enumerate(zip(looks, paths)):
            c = Cutout([person(*look, k) for k in range(4)], 0, 0, .82, 1.78, 0, f'person {i + 1}', True, 'person')
            c.path = path
            self.cutouts.append(c)
        self.items = {'red ball': (5, -7, .35), 'yellow umbrella': (-6, -6, 1.8), 'treasure chest': (12, -12, .4), 'red telephone box': (-9, 7, 1.3),
                      'golden globe': (0, 0, 3.4), 'hot-air balloon': (26, 24, 30), 'traffic cone': (9, 3, .4), 'blue beach ball': (-12, -10, .3), 'wooden bench': (7, 9.5, .3)}
        self._sky()

    def _car(self, x, y, color, along):
        def side(length):
            t = _tint(color, 90, int(length * 50), 40, 4)
            return t

        def body(length):
            t = side(length)
            h, w = t.shape[:2]
            cv2.rectangle(t, (0, h - 16), (w, h), (48, 46, 46), -1)
            if length > 3:
                for c in (int(w * .2), int(w * .8)):
                    cv2.circle(t, (c, h - 18), 30, (34, 32, 32), -1, cv2.LINE_AA)
                    cv2.circle(t, (c, h - 18), 15, (186, 186, 190), -1, cv2.LINE_AA)
                cv2.line(t, (w // 2, 6), (w // 2, h - 22), tuple(int(v * .7) for v in color), 2)
            else:
                for c in (14, w - 14):
                    cv2.circle(t, (c, 36), 11, (210, 240, 255), -1, cv2.LINE_AA)
                cv2.rectangle(t, (w // 2 - 24, 50), (w // 2 + 24, 66), (240, 240, 240), -1)
            return t

        def cabin(length):
            t = side(length)
            h, w = t.shape[:2]
            cv2.rectangle(t, (8, 10), (w - 8, h - 8), (96, 80, 62), -1)
            if length > 1.9:
                cv2.rectangle(t, (w // 2 - 5, 0), (w // 2 + 5, h), color, -1)
            return t
        w, d = (1.8, 4.3) if along else (4.3, 1.8)
        sides = [body(w), body(d), body(w), body(d)]
        self.planes += box(x, y, w, d, .85, sides, _tint(color, 60, 120, 41, 4), z=.12)
        w, d = (1.55, 2.3) if along else (2.3, 1.55)
        self.planes += box(x, y, w, d, .6, [cabin(w), cabin(d), cabin(w), cabin(d)], _tint(color, 60, 60, 42, 4), z=.97)

    def _sky(self):
        h, w = 700, 2880
        t = np.linspace(0, 1, h)[:, None, None]
        top, low = np.array((205, 140, 78), np.float32), np.array((236, 214, 188), np.float32)
        sky = np.repeat(top * (1 - t) ** 1.2 + low * (1 - (1 - t) ** 1.2), w, 1).astype(np.float32)
        r = _rng(9)
        clouds = np.zeros((h, w), np.float32)
        for _ in range(26):
            cx, cy, s = r.integers(0, w), r.integers(140, 560), r.uniform(.5, 1.5)
            for _ in range(16):
                p = (int(cx + r.normal(0, 70 * s)), int(cy + r.normal(0, 13 * s)))
                cv2.ellipse(clouds, p, (int(46 * s), int(17 * s)), 0, 0, 360, 1., -1)
        clouds[:, :60] *= np.linspace(0, 1, 60); clouds[:, -60:] *= np.linspace(1, 0, 60)
        clouds = cv2.GaussianBlur(clouds, (0, 0), 15)[..., None] * .8
        self.sky = np.clip(sky * (1 - clouds) + 250 * clouds, 0, 255).astype(np.uint8)
        self.sky = np.concatenate([self.sky, self.sky[:, :1000]], 1)

    # -------------------------------------------------------------- room
    def _room(self):
        w, d, h, px = 6., 5.6, 2.8, 110
        wall = (206, 214, 218)

        def blank(length):
            t = _tint(wall, int(h * px), int(length * px), int(length * 10), 6)
            cv2.rectangle(t, (0, t.shape[0] - 14), (t.shape[1], t.shape[0]), (238, 240, 242), -1)
            return t
        north, east, south, west = blank(w), blank(d), blank(w), blank(d)
        cv2.rectangle(north, (240, 60), (420, 200), (238, 240, 242), -1)
        window = self._window()
        north[68:192, 248:412] = cv2.resize(window, (164, 124))
        cv2.line(north, (330, 62), (330, 198), (238, 240, 242), 6)
        for x, text, color in ((120, 'FLY', (60, 80, 210)), (540, 'MOON', (150, 84, 50))):
            cv2.rectangle(north, (x - 42, 70), (x + 42, 188), color, -1)
            cv2.circle(north, (x, 112), 24, (230, 236, 240), -1, cv2.LINE_AA)
            _text(north, text, (x, 164), .8, (240, 244, 246), 2)
        cv2.rectangle(east, (60, 84), (172, 308), (70, 104, 146), -1)
        cv2.rectangle(east, (74, 100), (158, 190), (84, 122, 168), -1); cv2.rectangle(east, (74, 206), (158, 294), (84, 122, 168), -1)
        cv2.circle(east, (154, 200), 5, (80, 200, 235), -1)
        r = _rng(12)
        for i in range(9):
            x, y = 250 + i % 3 * 90, 60 + i // 3 * 62
            cv2.rectangle(east, (x, y), (x + 70, y + 46), tuple(int(v) for v in r.integers(50, 220, 3)), -1)
            cv2.rectangle(east, (x, y), (x + 70, y + 46), (60, 60, 60), 2)
        for i in range(60):
            p = tuple(int(v) for v in (r.integers(40, 600), r.integers(50, 240)))
            cv2.circle(west, p, int(r.integers(4, 18)), tuple(int(v) for v in r.integers(120, 235, 3)), -1, cv2.LINE_AA)
        for i, x in enumerate(range(60, 620, 110)):
            cv2.rectangle(south, (x, 70), (x + 70, 150), tuple(int(v) for v in r.integers(60, 210, 3)), -1)
            _text(south, 'ABCDEF'[i], (x + 35, 110), 1.2, (245, 245, 245), 2)
        x0, x1, y0, y1 = -w / 2, w / 2, -d / 2, d / 2
        floor = _wood(int(d * px), int(w * px), (96, 142, 182), 13)
        cv2.ellipse(floor, (330, 320), (190, 130), 0, 0, 360, (128, 84, 62), -1, cv2.LINE_AA)
        for k in (150, 110, 70):
            cv2.ellipse(floor, (330, 320), (k, int(k * .68)), 0, 0, 360, (200, 190, 170), 7, cv2.LINE_AA)
        self.planes += [Plane(floor, (x0, y1, 0), (w, 0, 0), (0, -d, 0), first=True),
                        Plane(_tint((232, 236, 238), 560, 600, 14, 4), (x0, y0, h), (w, 0, 0), (0, d, 0), first=True),
                        Plane(north, (x0, y1, h), (w, 0, 0), (0, 0, -h), first=True), Plane(south, (x1, y0, h), (-w, 0, 0), (0, 0, -h), .92, first=True),
                        Plane(east, (x1, y1, h), (0, -d, 0), (0, 0, -h), .96, first=True), Plane(west, (x0, y0, h), (0, d, 0), (0, 0, -h), .98, first=True)]
        books = _tint((66, 96, 130), 420, 260, 15, 6)
        for shelf in range(5):
            y, x = 12 + shelf * 82, 12
            while x < 236:
                bw, bh = int(r.integers(9, 22)), int(r.integers(48, 68))
                cv2.rectangle(books, (x, y + 70 - bh), (x + bw, y + 70), tuple(int(v) for v in r.integers(40, 225, 3)), -1)
                x += bw + 2
        plain = _tint((66, 96, 130), 420, 80, 16, 6)
        self.planes += box(-2.2, 2.55, 1.3, .36, 2.1, [books, plain, plain, plain], plain)
        sofa = _tint((138, 102, 60), 120, 260, 17, 9)
        for x in range(20, 260, 24):
            cv2.line(sofa, (x, 0), (x, 120), (124, 90, 50), 2)
        self.planes += box(-2.45, -.5, .85, 2., .45, sofa, sofa) + box(-2.8, -.5, .25, 2., .9, sofa, sofa)
        table = _wood(160, 200, (70, 112, 160), 18)
        self.planes += box(.55, 1.35, 1.3, .8, .5, table, table)
        screen = np.full((180, 300, 3), 30, np.uint8)
        cv2.rectangle(screen, (10, 10), (290, 160), (150, 96, 40), -1)
        cv2.circle(screen, (215, 60), 24, (90, 200, 250), -1, cv2.LINE_AA)
        cv2.fillConvexPoly(screen, np.array([[10, 160], [110, 70], [200, 160]]), (70, 120, 60)); cv2.fillConvexPoly(screen, np.array([[120, 160], [200, 90], [290, 160]]), (56, 96, 48))
        cabinet = _wood(70, 200, (60, 84, 112), 19)
        self.planes += box(2.72, -.9, .4, 1.5, .5, cabinet, cabinet) + box(2.78, -.9, .08, 1.3, .75, [screen[:, :20], screen, screen[:, :20], screen], screen[:20], z=.55)
        gift = _tint((60, 60, 200), 80, 80, 20, 5)
        cv2.rectangle(gift, (34, 0), (46, 80), (80, 210, 245), -1)
        self.planes += box(1.9, 2.2, .4, .4, .4, gift, gift)
        self.solids += [(-2.2, 2.55, 1.3, .36, 2.1), (-2.45, -.5, .85, 2., .9), (.55, 1.35, 1.3, .8, .5), (2.72, -.9, .4, 1.5, 1.3)]
        self.cutouts += [Cutout(plant(), 2.5, 2.35, .8, 1.25, 0, 'plant'), Cutout(bottle((48, 48, 205)), .3, 1.35, .1, .27, .5, 'red bottle', False),
                         Cutout(sphere((60, 200, 90)), .95, 1.25, .17, .17, .5, 'green apple', False), Cutout(sphere((40, 130, 240), band=(40, 40, 40)), -1.2, 1.7, .26, .26, 0, 'basketball')]
        self.items = {'red bottle': (.3, 1.35, .63), 'green apple': (.95, 1.25, .58), 'basketball': (-1.2, 1.7, .13), 'plant': (2.5, 2.35, .6),
                      'gift box': (1.9, 2.2, .2), 'bookshelf': (-2.2, 2.37, 1), 'television': (2.7, -.9, .9)}
        self.sky = None

    @staticmethod
    def _window():
        img = np.empty((248, 328, 3), np.float32)
        img[:] = np.linspace((214, 156, 96), (238, 220, 196), 248)[:, None]
        cv2.circle(img, (240, 70), 22, (200, 240, 255), -1, cv2.LINE_AA)
        r = _rng(3)
        for x in range(0, 328, 36):
            top = int(r.integers(110, 190))
            cv2.rectangle(img, (x, top), (x + 34, 248), tuple(float(v) for v in r.integers(90, 160, 3)), -1)
        return img.astype(np.uint8)

    # ---------------------------------------------- for the graphics chip
    def packed(self):
        """The whole scene as one file, so that the HUD can draw it itself: length, JSON, then the textures."""
        if self.scene in _packed:
            return _packed[self.scene]
        textures, known, blobs = [], {}, []

        def add(levels, fine=True):
            texture = levels[0] if fine or min(levels[0].shape[:2]) < 400 else levels[1]
            if id(levels) not in known:
                clear = texture.shape[2] == 4
                data = cv2.imencode('.png', texture, [cv2.IMWRITE_PNG_COMPRESSION, 1])[1] if clear else cv2.imencode('.jpg', texture, [cv2.IMWRITE_JPEG_QUALITY, 92])[1]
                known[id(levels)] = len(textures)
                textures.append({'size': len(data), 'type': 'image/png' if clear else 'image/jpeg'})
                blobs.append(data.tobytes())
            return known[id(levels)]
        planes = [{'texture': add(p.levels, p.first), 'origin': p.origin.tolist(), 'u': p.u.tolist(), 'v': p.v.tolist()} for p in self.planes]
        cutouts = [{'textures': [add(t) for t in c.textures], 'x': c.x, 'y': c.y, 'z': c.z, 'width': c.width, 'height': c.height, 'shadow': c.shadow,
                    'path': c.path and {'points': [list(map(float, p)) for p in c.path[0]], 'speed': float(c.path[1]), 'offset': float(c.path[2])}} for c in self.cutouts]
        sky = None if self.sky is None else [self.sky]
        about = {'scene': self.scene, 'planes': planes, 'cutouts': cutouts, 'shadow': add(self.shadow), 'sky': None if sky is None else add(sky), 'fog': None if self.indoor else self.fog[::-1].tolist(),
                 'ground': GRASS[::-1].tolist(), 'near': NEAR, 'fov': FOV, 'textures': textures}
        text = json.dumps(about).encode()
        _packed[self.scene] = struct.pack('<I', len(text)) + text + b''.join(blobs)
        return _packed[self.scene]

    # ---------------------------------------------------------- drawing
    def advance(self, t):
        for c in self.cutouts:
            c.move(t)

    def blocked(self, x, y, z, margin=.35):
        """True inside a wall, a building or the furniture."""
        x0, x1, y0, y1, top = self.bounds
        if not (x0 + margin * .5 <= x <= x1 - margin * .5 and y0 + margin * .5 <= y <= y1 - margin * .5) or z > top:
            return True
        return any(abs(x - bx) < w / 2 + margin and abs(y - by) < d / 2 + margin and z < h + margin * .5 for bx, by, w, d, h in self.solids)

    def _visible(self, position, R):
        """Which planes can be in the picture, all worked out at once: most of a town is behind you or to the side."""
        q = (self._corners - position) @ R.T
        x, y, z = q[..., 0], q[..., 1], q[..., 2]
        side, tall = self.width / 2 / self.K[0, 0] * z, self.height / 2 / self.K[0, 0] * z
        gone = (z < NEAR).all(1) | (x > side).all(1) | (x < -side).all(1) | (y > tall).all(1) | (y < -tall).all(1)
        return ~gone & (((position - self._corners[:, 0]) * self._normals).sum(1) > 0)

    def render(self, position, yaw, pitch):
        W, H = self.width, self.height
        position = np.asarray(position, float)
        R = rotation(yaw, pitch)
        KR = self.K @ R
        f = self.K[0, 0]
        horizon = H / 2 + f * math.tan(math.radians(max(-89., min(89., pitch))))
        if self.indoor:
            img = np.full((H, W, 3), 200, np.uint8)
        else:
            img = np.empty((H, W, 3), np.uint8)
            self._backdrop(img, yaw, pitch, f, min(H, max(0, math.ceil(horizon + 1))))
        for plane in self.planes:
            if plane.first:
                if self.indoor:
                    self._draw(img, plane.levels, plane.origin, plane.u, plane.v, position, KR, R)
                else:
                    self._ground(img, plane, position, KR, R, horizon, f, pitch)
        for c in self.cutouts:
            if c.shadow:
                r = c.width * .55
                self._draw(img, self.shadow, (c.x - r, c.y + r, c.z + .01), (2 * r, 0, 0), (0, -2 * r, 0), position, KR, R)
        right = R[0]
        jobs = []
        for plane, seen in zip(self.planes, self._visible(position, R)):
            if seen and not plane.first:
                jobs.append((np.linalg.norm(plane.center - position), plane.levels, plane.origin, plane.u, plane.v))
        for c in self.cutouts:
            u, v = right * c.width, np.array((0, 0, -c.height))
            origin = np.array((c.x, c.y, c.z + c.height)) - u / 2
            jobs.append((math.dist((c.x, c.y, c.z + c.height / 2), position), c.textures[c.frame], origin, u, v))
        jobs.sort(key=lambda job: -job[0])
        for distance, levels, origin, u, v in jobs:
            self._draw(img, levels, origin, u, v, position, KR, R, 0 if self.indoor else 1 - math.exp(-distance / 190))
        return img

    def _backdrop(self, img, yaw, pitch, f, rows):
        """The sky, down to the horizon. Its rows and columns are independent, so two quick one-way steps are enough."""
        if rows <= 0:
            return
        W, per = self.width, 2880 / 360
        half = math.degrees(math.atan(W / 2 / f))
        left = ((yaw - half) % 360) * per
        up = pitch - np.degrees(np.arctan((np.arange(rows) - self.height / 2) / f))
        y = np.clip(690 - up * 690 / 90, 0, 699)
        y0, y1, x0 = int(y[0]), min(700, int(y[-1]) + 2), int(left)
        x1 = min(self.sky.shape[1], math.ceil(left + 2 * half * per) + 1)
        scale = 2 * half * per / W
        part = cv2.warpAffine(self.sky[y0:y1, x0:x1], np.array([[scale, 0, left - x0], [0, .5, 0]]), (W, (y1 - y0) * 2 - 1), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        np.take(part, np.minimum(np.rint((y - y0) * 2).astype(int), len(part) - 1), 0, img[:rows])

    def _ground(self, img, plane, position, KR, R, horizon, f, pitch):
        H, W = self.height, self.width
        top = int(max(0, math.ceil(horizon + 1)))
        if top >= H:
            return
        rows = np.arange(top, H)
        down = np.radians(-pitch) + np.arctan((rows - H / 2) / f)
        far = max(.3, position[2]) / np.maximum(np.sin(np.clip(down, 1e-3, math.pi - 1e-3)), 1e-3)
        haze = (1 - np.exp(-far / 190))[:, None]
        img[top:H] = (GRASS * (1 - haze) + self.fog * haze).astype(np.uint8)[:, None]
        cuts = [top] + [top + int(np.searchsorted(-far, -d)) for d in (60, 26, 11)] + [H]
        for y0, y1 in zip(cuts, cuts[1:]):
            if y1 > y0:
                self._draw(img, plane.levels, plane.origin, plane.u, plane.v, position, KR, R, rows=(y0, y1), distance=float(far[min(len(far) - 1, (y0 + y1) // 2 - top)]))
        n = int(np.searchsorted(-far, -8)) if far[0] > 25 else 0
        if n:
            fade = np.repeat(np.minimum(haze[:n], .96).astype(np.float32), W, 1)
            part = img[top:top + n]
            part[:] = cv2.blendLinear(part, np.full_like(part, self.fog.astype(np.uint8)), 1 - fade, fade)

    def _draw(self, img, levels, origin, u, v, position, KR, R, haze=0., rows=None, distance=None):
        H, W = img.shape[:2]
        origin, u, v = np.asarray(origin, float) - position, np.asarray(u, float), np.asarray(v, float)
        corners = np.array([origin, origin + u, origin + u + v, origin + v]) @ R.T
        if (corners[:, 2] < NEAR).all():
            return
        if (corners[:, 2] < NEAR).any():
            clipped = []
            for a, b in zip(corners, np.roll(corners, -1, 0)):
                if a[2] >= NEAR:
                    clipped.append(a)
                if (a[2] >= NEAR) != (b[2] >= NEAR):
                    clipped.append(a + (b - a) * (NEAR - a[2]) / (b[2] - a[2]))
            corners = np.array(clipped)
        p = corners[:, :2] / corners[:, 2:] * self.K[0, 0] + (W / 2, H / 2)
        x0, y0 = np.floor(p.min(0)).astype(int) - 1
        x1, y1 = np.ceil(p.max(0)).astype(int) + 1
        x0, y0, x1, y1 = max(0, x0), max(0, y0, rows[0] if rows else 0), min(W, x1), min(H, y1, rows[1] if rows else H)
        if x1 - x0 < 1 or y1 - y0 < 1:
            return
        th, tw = levels[0].shape[:2]
        if distance is not None:
            shrink = tw / np.linalg.norm(u) * distance / self.K[0, 0]
        else:
            area = abs(cv2.contourArea(p.astype(np.float32)))
            shrink = math.sqrt(th * tw / max(1., area)) if len(p) == 4 and area < 4 * W * H else 1
        texture = levels[int(min(len(levels) - 1, max(0, round(math.log2(max(1., shrink))))))]
        th, tw = texture.shape[:2]
        M = np.column_stack([KR @ (u / tw), KR @ (v / th), KR @ origin])
        M = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1.]]) @ M
        size = (int(x1 - x0), int(y1 - y0))
        try:
            warped = cv2.warpPerspective(texture, M, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT if texture.shape[2] == 4 else cv2.BORDER_REPLICATE)
        except cv2.error:
            return
        mask = np.zeros((size[1], size[0]), np.uint8)
        poly = np.clip((p - (x0, y0)) * 16, -2 ** 28, 2 ** 28).astype(np.int32)
        cv2.fillConvexPoly(mask, poly, 255, cv2.LINE_8, 4)
        target = img[y0:y1, x0:x1]
        if haze > .02:
            mix = np.eye(texture.shape[2], texture.shape[2] + 1) * (1 - haze)
            mix[:3, -1] = self.fog * haze
            if texture.shape[2] == 4:
                mix[3, 3] = 1
            warped = cv2.transform(warped, mix)
        if texture.shape[2] == 3:
            cv2.copyTo(warped, mask, target)
            return
        alpha = cv2.bitwise_and(warped[..., 3], mask).astype(np.float32) / 255
        target[:] = cv2.blendLinear(target, cv2.cvtColor(warped, cv2.COLOR_BGRA2BGR), 1 - alpha, alpha)
