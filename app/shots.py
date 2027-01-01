"""Flight programs: camera shots, relative moves, map pins, panoramas, music moves.

The shot geometry and the picture-based controller follow farchonDrone (MIT, see bridge/LICENSE-farchonDrone).
Because the drone faces its target, "away" is backwards, "around" is sideways, and its own turn says how far it got.
"""
import math
import threading
import time
from dataclasses import dataclass

from .core import wrap

NEUTRAL = (0., 0., 0., 0.)


@dataclass
class Command:
    sticks: tuple = NEUTRAL
    gimbal: float | None = None
    end: str | None = None


class Program:
    name = title = 'program'
    shares_sticks = False   # True: the person keeps flying while the program helps
    on_ground = False       # True: also allowed with the motors off

    def __init__(self):
        self.done, self.result = threading.Event(), None
        self.progress = 0.
        self.elapsed = 0.

    def begin(self, pilot, t):
        self.pilot = pilot

    def step(self, dt, t, person):
        raise NotImplementedError

    def finish(self, result):
        if not self.done.is_set():
            self.result = result
            self.done.set()

    def horizontal(self, east, north, yaw, limit):
        """World speed in m/s to right and forward sticks."""
        a, r = math.radians(yaw), self.pilot.response.horizontal
        forward, right = (math.sin(a) * east + math.cos(a) * north) / r, (math.cos(a) * east - math.sin(a) * north) / r
        h = math.hypot(forward, right)
        k = min(1., limit / h) if h > 1e-6 else 1.
        return right * k, forward * k


SHOTS = {
    'circle': ('Circle', 'Flies once around the target'), 'dronie': ('Dronie', 'Pulls back and up, facing the target'),
    'rocket': ('Rocket', 'Climbs straight up, looking down at the target'), 'helix': ('Helix', 'Climbs away while circling'),
    'boomerang': ('Boomerang', 'Flies an oval and comes back'), 'follow': ('Follow', 'Keeps its distance to a moving target'),
    'spotlight': ('Spotlight', 'Keeps the camera on the target while you fly'), 'reveal': ('Reveal', 'Rises from low to high with the target in frame'),
    'orbit_half': ('Half orbit', 'A slow half circle, good for intros'),
}


class Shot(Program):
    """Flies a shot from what the camera sees of the locked target."""

    def __init__(self, kind, vision, distance=None, travel=None, climb=None, speed=1.5, clockwise=True, seconds=None):
        super().__init__()
        if kind not in SHOTS:
            raise ValueError(f'Unknown shot: {kind}')
        self.kind, self.name, self.title = kind, kind, SHOTS[kind][0]
        self.vision, self.given, self.travel, self.climb = vision, distance, travel, climb
        self.speed, self.direction, self.seconds = max(.3, min(4, speed)), 1 if clockwise else -1, seconds
        self.shares_sticks = kind == 'spotlight'
        self.turned = self.unseen = self.wall = self.stuck = 0.
        self.size = self.start_size = self.last_yaw = None
        self.since_gimbal = 1.

    def begin(self, pilot, t):
        super().begin(pilot, t)
        target = self.vision.target()
        if target is None:
            raise ValueError('Lock onto something first.')
        self.fov, self.aspect = pilot.link.fov, self.vision.aspect
        self.distance = max(1.2, min(40, self.given or self.vision.distance(t) or 6))
        room = max(.5, pilot.settings['max_distance'] - t.distance - 1)
        self.travel = min(room, self.travel if self.travel is not None else self.distance * 1.1)
        top = max(0., pilot.settings['max_altitude'] - (t.altitude or 0) - .6)
        self.climb = min(top, self.climb if self.climb is not None else max(1.5, self.distance * .55))
        self.height0, self.last_yaw, self.angle = t.altitude or 0., t.yaw, t.gimbal
        length = sum(math.dist(self._cartesian(i / 200), self._cartesian((i + 1) / 200)) for i in range(200))
        self.duration = 0 if self.kind in ('follow', 'spotlight') else max(2, length / self.speed * 1.5)

    def shape(self, u):
        """Distance from the target, angle around it, height."""
        turn, bulge = 2 * math.pi * u * self.direction, math.sin(math.pi * u) ** 2
        d, h, travel, climb = self.distance, self.height0, self.travel, self.climb
        return {'dronie': (d + travel * u, 0, h + climb * u), 'rocket': (d, 0, h + climb * u), 'reveal': (d, 0, h + climb * u),
                'circle': (d, turn, h), 'orbit_half': (d, turn / 2, h), 'helix': (d + travel * .6 * u, turn, h + climb * u),
                'boomerang': (d + travel * .7 * bulge, turn, h + climb * bulge)}.get(self.kind, (d, 0, h))

    def _cartesian(self, u):
        r, a, h = self.shape(u)
        return r * math.sin(a), r * math.cos(a), h

    def plan(self, seconds):
        x = min(1., max(0., seconds / self.duration)) if self.duration else 0.
        return self.shape(x * x * (3 - 2 * x))

    def step(self, dt, t, person):
        r = self.pilot.response
        self.wall += dt
        self.since_gimbal += dt
        moved = wrap(t.yaw - self.last_yaw) if t.yaw is not None and self.last_yaw is not None else 0
        self.last_yaw = t.yaw
        self.turned += moved
        target = self.vision.target()
        if target is None:
            self.unseen += dt
            if self.kind in ('circle', 'helix', 'boomerang', 'orbit_half') and self.elapsed > 1.5 and self.unseen < 4.5:
                # Something is in front of the target. Keep to the planned curve at reduced speed until it shows again.
                self.elapsed += dt * .6
                now, soon = self.plan(self.elapsed), self.plan(self.elapsed + .1)
                rate = (soon[1] - now[1]) / .1 * .6 + .5 * (now[1] - math.radians(self.turned))
                return Command((max(-.8, min(.8, -rate * now[0] / r.horizontal)), 0, 0, max(-.8, min(.8, math.degrees(rate) / r.turn))))
            patience = 4 if self.kind in ('follow', 'spotlight') else 1.8
            return Command(person if self.shares_sticks else NEUTRAL, end='lost_target' if self.unseen > patience else None)
        self.unseen = 0
        x, y, w, h = target
        size = math.sqrt(w * h)
        if self.size is None:
            self.size = self.start_size = size
        self.size += (size - self.size) * min(1, dt * 4)
        cx, cy = x + w / 2, y + h / 2
        right = forward = up = feed = 0.
        if self.duration:
            if self.wall > self.duration * 2 + 8:
                return Command(end='timeout')
            self.elapsed += dt
            now, soon = self.plan(self.elapsed), self.plan(self.elapsed + .1)
            circling = self.kind in ('circle', 'helix', 'boomerang', 'orbit_half')
            if circling:
                rate = (soon[1] - now[1]) / .1 + .8 * (now[1] - math.radians(self.turned))
                right = -rate * now[0] / r.horizontal     # clockwise seen from above is to the left
                feed = math.degrees((soon[1] - now[1]) / .1)
            planned = math.hypot(now[0], now[2])
            seen = self.start_size / max(.001, self.size) * math.hypot(self.distance, self.height0)
            outward = (soon[0] - now[0]) / .1
            if abs(cx - .5) < .3 and .04 < cy < .96:
                outward += .35 * max(-3, min(3, planned - seen))
            if self.kind in ('rocket', 'reveal'):
                outward = 0
            forward = -outward / r.horizontal
            up = ((soon[2] - now[2]) / .1 + .8 * (now[2] - (t.altitude if t.altitude is not None else now[2]))) / r.vertical
            limit = min(1, self.speed * 1.6 / r.horizontal)
            length = math.hypot(right, forward)
            if length > limit:
                right, forward = right * limit / length, forward * limit / length
            self.progress = min(1, self.elapsed / self.duration)
        elif self.kind == 'follow':
            error = self.start_size / max(.001, self.size) - 1
            forward = 0 if abs(error) < .06 else max(-1, min(1, error * self.distance * .7 / r.horizontal))
            if self.seconds and self.wall >= self.seconds:
                return Command(end='finished')
        else:
            right, forward, up, _ = person
        if self.kind != 'spotlight':
            self.stuck = self.stuck + dt if math.hypot(right, forward) > .2 and (t.speed or 0) < .12 and self.wall > 2 else 0
            if self.stuck > 2.5:
                return Command(end='blocked')
        half = math.tan(math.radians(self.fov) / 2)
        sideways = math.degrees(math.atan((cx - .5) * 2 * half))
        turn = (feed + 1.8 * sideways) / r.turn
        command = Command((right, forward, max(-1, min(1, up)), max(-1, min(1, turn))))
        low = math.degrees(math.atan((cy - .5) * 2 * half / self.aspect))
        if self.since_gimbal > .2 and abs(low) > 1.5:
            self.angle = min(0, max(-90, self.angle - low * .7))
            command.gimbal, self.since_gimbal = self.angle, 0
        if self.duration and self.elapsed >= self.duration:
            goal = {'circle': 352, 'helix': 352, 'boomerang': 352, 'orbit_half': 174}.get(self.kind, 0)
            if abs(self.turned) >= goal:
                return Command(end='finished')
        return command


class Move(Program):
    """A short hop relative to where the drone is now, in metres and degrees."""
    name = 'move'

    def __init__(self, forward=0., right=0., up=0., turn=0., title=None):
        super().__init__()
        self.want = max(-20, min(20, forward)), max(-20, min(20, right)), max(-20, min(20, up)), max(-720, min(720, turn))
        self.title = title or 'Short move'
        self.settled = self.turned = 0.

    def begin(self, pilot, t):
        super().begin(pilot, t)
        forward, right, up, self.turn = self.want
        a = math.radians(t.yaw or 0)
        self.goal = (t.x + math.sin(a) * forward + math.cos(a) * right, t.y + math.cos(a) * forward - math.sin(a) * right)
        floor = .6 if t.altitude and t.altitude > .6 else t.altitude or 0
        self.height = max(floor, min(pilot.settings['max_altitude'] - .4, (t.altitude or 0) + up))
        self.yaw = t.yaw or 0
        self.moves = bool(forward or right)
        self.limit = pilot.settings['speed']
        self.allowed = 6 + math.hypot(forward, right) / .25 + abs(up) / .2 + abs(self.turn) / 12

    def step(self, dt, t, person):
        self.elapsed += dt
        self.turned += wrap(t.yaw - self.yaw)
        self.yaw = t.yaw
        r = self.pilot.response
        dx, dy = (self.goal[0] - t.x, self.goal[1] - t.y) if self.moves else (0, 0)
        dz, left = self.height - t.altitude, self.turn - self.turned
        right, forward = self.horizontal(dx * .9 - t.vx * .25, dy * .9 - t.vy * .25, t.yaw, self.limit) if self.moves else (0, 0)
        up = max(-.7, min(.7, dz * 1.1 / r.vertical))
        turn = max(-.75, min(.75, left * 1.7 / r.turn))
        near = math.hypot(dx, dy) < .25 and abs(dz) < .2 and abs(left) < 3
        self.settled = self.settled + dt if near else 0
        if self.settled > .3:
            return Command(end='finished')
        if self.elapsed > self.allowed:
            return Command(end='timeout')
        return Command((right, forward, up if abs(dz) > .08 else 0, turn if abs(left) > 1 else 0))


class Goto(Program):
    """Flies to points on the map, one after the other, keeping the nose forward or on a subject."""
    name, title = 'goto', 'Fly to pin'

    def __init__(self, points, look_at=None, speed=2., title=None):
        super().__init__()
        self.points, self.look_at, self.speed = [tuple(map(float, p)) for p in points], look_at, speed
        self.index = 0
        self.held = 0.
        self.title = title or self.title
        self.since_gimbal = 1.

    def begin(self, pilot, t):
        super().begin(pilot, t)
        limit = pilot.settings['max_distance']
        for p in self.points:
            if math.hypot(p[0], p[1]) > limit:
                raise ValueError(f'That pin is {math.hypot(p[0], p[1]):.0f} m away. Your limit is {limit:.0f} m.')
        if pilot.link.kind == 'neo2' and (t.satellites or 0) < 10:
            raise ValueError('Map pins need at least 10 satellites. Try again outdoors.')
        last, self.length = (t.x, t.y), 0
        for p in self.points:
            self.length += math.dist(last, p[:2])
            last = p[:2]
        self.allowed = 20 + self.length / .3
        self.stuck = 0.

    def step(self, dt, t, person):
        self.elapsed += dt
        self.since_gimbal += dt
        r, p = self.pilot.response, self.points[self.index]
        dx, dy = p[0] - t.x, p[1] - t.y
        distance = math.hypot(dx, dy)
        height = min(self.pilot.settings['max_altitude'] - .4, p[2]) if len(p) > 2 else t.altitude
        dz = height - t.altitude
        final = self.index == len(self.points) - 1
        speed = min(self.speed, max(.3, distance * .8)) if final else self.speed
        scale = speed / max(.01, distance)
        aim = self.look_at if self.look_at else (p if distance > 1.5 else None)
        turn = 0.
        command = Command()
        if aim is not None:
            bearing = math.degrees(math.atan2(aim[0] - t.x, aim[1] - t.y))
            error = wrap(bearing - t.yaw)
            turn = max(-.8, min(.8, error * 1.6 / r.turn)) if abs(error) > 2 else 0
            if self.look_at and len(self.look_at) > 2 and self.since_gimbal > .3:
                pitch = math.degrees(math.atan2(self.look_at[2] - t.altitude, math.hypot(aim[0] - t.x, aim[1] - t.y)))
                command.gimbal, self.since_gimbal = max(-90, min(0, pitch)), 0
        right, forward = self.horizontal(dx * scale, dy * scale, t.yaw, self.pilot.settings['speed'] * 1.4)
        command.sticks = (right, forward, max(-.7, min(.7, dz / r.vertical)), turn)
        self.stuck = self.stuck + dt if (t.speed or 0) < .12 and distance > 1 and abs(dz) < .4 else 0
        if self.stuck > 6:
            return Command(end='blocked')
        if distance < (.5 if final else 1.) and abs(dz) < .4:
            self.held += dt
            if not final:
                self.index, self.held = self.index + 1, 0
            elif self.held > .6:
                return Command(end='finished')
        if self.elapsed > self.allowed:
            return Command(end='timeout')
        self.progress = (self.index + 1 - min(1, distance / 20)) / len(self.points)
        return command


class Spin(Program):
    """A slow turn on the spot. Calls back at even steps, which is how Wingman looks around."""
    name, title = 'spin', 'Look around'

    def __init__(self, degrees=360., rate=32., steps=8, on_view=None, sway=0., until=None, title=None):
        super().__init__()
        self.degrees, self.rate, self.steps, self.on_view, self.sway, self.until = degrees, rate, steps, on_view, sway, until
        self.turned, self.taken = 0., 0
        self.title = title or self.title

    def begin(self, pilot, t):
        super().begin(pilot, t)
        self.yaw, self.height = t.yaw, t.altitude

    def step(self, dt, t, person):
        self.elapsed += dt
        self.turned += wrap(t.yaw - self.yaw)
        self.yaw = t.yaw
        if self.on_view and self.taken < self.steps and abs(self.turned) >= abs(self.degrees) * self.taken / self.steps:
            self.on_view(self.taken, t)
            self.taken += 1
        self.progress = min(1, abs(self.turned / self.degrees))
        if self.until and self.until():
            return Command(end='found')
        if abs(self.turned) >= abs(self.degrees):
            return Command(end='finished')
        if self.elapsed > abs(self.degrees) / self.rate * 3 + 8:
            return Command(end='timeout')
        r = self.pilot.response
        side = self.sway * math.cos(self.elapsed * 1.1) / r.horizontal
        return Command((side, 0, max(-.4, min(.4, (self.height - t.altitude) / r.vertical)), math.copysign(min(1, self.rate / r.turn), self.degrees)))


class ScanPath(Program):
    """For Room to 3D: small side steps while turning, three times: level, lower, and at the floor. Depth needs the camera to move, not just turn."""
    name, title = 'scan', 'Scanning the room'

    def __init__(self, on_view, radius=.6, rate=17., rings=((0., -8.), (.5, -36.), (.5, -66.))):
        super().__init__()
        self.on_view, self.radius, self.rate, self.rings = on_view, radius, rate, rings      # a ring: metres up, camera angle
        self.turned = 0.
        self.last_view = -99.

    def begin(self, pilot, t):
        super().begin(pilot, t)
        self.yaw, self.yaw0, self.center, self.height0 = t.yaw, t.yaw, (t.x, t.y), t.altitude

    def step(self, dt, t, person):
        self.elapsed += dt
        self.turned += wrap(t.yaw - self.yaw)
        self.yaw = t.yaw
        total = 360 * len(self.rings)
        self.progress = min(1, self.turned / total)
        if self.turned - self.last_view >= (12 if self.turned < 720 else 24):
            self.on_view(t)
            self.last_view = self.turned
        if self.turned >= total:
            return Command(end='finished')
        if self.elapsed > total / self.rate * 2.5 + 10:
            return Command(end='timeout')
        r = self.pilot.response
        a = math.radians(self.yaw0 + self.turned)
        goal = self.center[0] + math.sin(a) * self.radius, self.center[1] + math.cos(a) * self.radius   # a ring, looking outwards
        w = math.radians(self.rate) * self.radius
        east = (goal[0] - t.x) * 1.2 + math.cos(a) * w
        north = (goal[1] - t.y) * 1.2 - math.sin(a) * w
        right, forward = self.horizontal(east, north, t.yaw, .6)
        up, pitch = self.rings[min(len(self.rings) - 1, int(max(0, self.turned) // 360))]
        height = self.height0 + up
        return Command((right, forward, max(-.5, min(.5, (height - t.altitude) * 1.2 / r.vertical)), min(1, self.rate / r.turn)), gimbal=pitch)


class Dance(Program):
    """Small moves on the beat of a song, always around the same spot."""
    name, title = 'dance', 'Dancing'

    def __init__(self, beats, started, energy=None, size=.45):
        super().__init__()
        self.beats, self.started, self.energy, self.size = beats, started, energy or [1.] * len(beats), size

    def begin(self, pilot, t):
        super().begin(pilot, t)
        self.home, self.height, self.yaw = (t.x, t.y), t.altitude, t.yaw

    def step(self, dt, t, person):
        now = time.monotonic() - self.started
        if not self.beats or now > self.beats[-1] + 1:
            return Command(end='finished')
        i = next((k for k, b in enumerate(self.beats) if b > now), len(self.beats)) - 1
        self.progress = now / self.beats[-1]
        if i < 0:
            return Command()
        start, end = self.beats[i], self.beats[i + 1] if i + 1 < len(self.beats) else self.beats[i] + .5
        u = (now - start) / max(.1, end - start)
        side, k = (1 if i % 2 == 0 else -1), self.size * self.energy[i]
        figure = (i // 8) % 4
        x = y = z = yaw = 0.
        if figure == 0: x = side * k
        elif figure == 1: z = side * k * .6
        elif figure == 2: yaw = side * 32 * self.energy[i]
        else: x, y = math.sin((i % 8 + u) / 8 * 2 * math.pi) * k, math.cos((i % 8 + u) / 8 * 2 * math.pi) * k - k
        a, r = math.radians(self.yaw), self.pilot.response
        gx, gy = self.home[0] + math.cos(a) * x + math.sin(a) * y, self.home[1] - math.sin(a) * x + math.cos(a) * y
        right, forward = self.horizontal((gx - t.x) * 2.6, (gy - t.y) * 2.6, t.yaw, .9)
        return Command((right, forward, max(-.9, min(.9, (self.height + z - t.altitude) * 2.6 / r.vertical)),
                        max(-.9, min(.9, wrap(self.yaw + yaw - t.yaw) * 3 / r.turn))))
