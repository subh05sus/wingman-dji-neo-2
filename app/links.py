"""Where pictures and flight data come from. Every link offers the same few methods.

sticks are -1…1: right, forward, up, turn right. No fresh stick message for 250 ms means hover.
"""
import math
import threading
import time
from dataclasses import replace

import numpy as np

from .core import Telemetry, urgent, wrap
from .world import World

HOME = (40.78120, -73.96650)   # the practice town pretends to be here
STICK_AGE = .25


def to_gps(x, y, home=HOME):
    return home[0] + y / 111320, home[1] + x / (111320 * math.cos(math.radians(home[0])))


def from_gps(latitude, longitude, home=HOME):
    return (longitude - home[1]) * 111320 * math.cos(math.radians(home[0])), (latitude - home[0]) * 111320


class Link:
    kind = 'none'
    title = 'Nothing connected'
    fov = 80.
    has_gps = False
    can_fly = False

    def __init__(self, frames, hub):
        self.frames, self.hub = frames, hub
        self.lock = threading.RLock()
        self.closing = threading.Event()

    def start(self): pass
    def close(self): self.closing.set()
    def telemetry(self): return Telemetry()
    def problem(self): return None      # why take-off is not safe right now, in words
    def sticks(self, right, forward, up, turn): pass
    def alive(self): pass
    def takeoff(self): raise ValueError('Connect a drone or the simulator first.')
    def land(self): pass
    def force_land(self): pass
    def stop(self): pass
    def gimbal(self, pitch): pass
    def photo(self): pass
    def record(self, on): pass


class Model:
    """Simple flight physics: speeds follow the sticks with a short lag."""
    HORIZONTAL, VERTICAL, TURN = 3., 1.5, 70.

    def __init__(self, x=0., y=0., z=0., yaw=0.):
        self.x, self.y, self.z, self.yaw = x, y, z, yaw
        self.home = x, y
        self.v = np.zeros(3)
        self.rate = self.bank = self.lean = self.seconds = 0.
        self.camera = self.camera_target = -4.
        self.state, self.battery = 'ready', 100.
        self.input, self.input_at = (0., 0., 0., 0.), -math.inf
        self.recording = False

    def step(self, dt, blocked=None):
        fresh = time.monotonic() - self.input_at <= STICK_AGE
        right, forward, up, turn = self.input if fresh and self.state == 'flying' else (0, 0, 0, 0)
        if self.state != 'ready':
            self.seconds += dt
            self.battery = max(0, self.battery - dt / 10.8)
            if self.battery <= 5 and self.state == 'flying':
                self.state = 'landing'
        if self.state == 'taking_off':
            up = .75
            if self.z >= 1.2:
                self.state = 'flying'
        elif self.state == 'landing':
            up = -.65
        a = math.radians(self.yaw)
        k = 1 - math.exp(-dt / .35)
        want = np.array([(math.sin(a) * forward + math.cos(a) * right) * self.HORIZONTAL,
                         (math.cos(a) * forward - math.sin(a) * right) * self.HORIZONTAL, up * self.VERTICAL])
        self.v += (want - self.v) * k
        self.rate += (turn * self.TURN - self.rate) * k
        if self.state == 'ready':
            self.v[:] = 0
            self.rate = 0
        nx, ny, nz = self.x + self.v[0] * dt, self.y + self.v[1] * dt, self.z + self.v[2] * dt
        if blocked and blocked(nx, ny, max(nz, .4)) and self.state != 'landing':   # like the Neo 2's own obstacle braking
            if not blocked(nx, self.y, max(self.z, .4)):
                ny, self.v[1] = self.y, 0
            elif not blocked(self.x, ny, max(self.z, .4)):
                nx, self.v[0] = self.x, 0
            else:
                nx, ny, self.v[0], self.v[1] = self.x, self.y, 0, 0
            if blocked(nx, ny, max(nz, .4)):
                nz, self.v[2] = self.z, 0
        self.x, self.y, self.z = nx, ny, nz
        self.yaw = wrap(self.yaw + self.rate * dt)
        ahead = self.v[0] * math.sin(a) + self.v[1] * math.cos(a)
        aside = self.v[0] * math.cos(a) - self.v[1] * math.sin(a)
        k = 1 - math.exp(-dt / .25)
        self.bank += (aside * 5 + ahead * self.rate * .14 - self.bank) * k
        self.lean += (ahead * 5 - self.lean) * k
        self.camera += max(-60 * dt, min(60 * dt, self.camera_target - self.camera))
        if self.z <= .03 and self.state == 'landing':
            self.z, self.state, self.seconds = 0., 'ready', 0.
        self.z = max(0., self.z)

    def telemetry(self):
        x, y = self.x - self.home[0], self.y - self.home[1]
        lat, lon = to_gps(x, y)
        return Telemetry(state=self.state, airborne=self.state != 'ready', battery=round(self.battery), altitude=self.z, speed=math.hypot(self.v[0], self.v[1]),
                         vx=float(self.v[0]), vy=float(self.v[1]), vz=float(self.v[2]), yaw=self.yaw, pitch=-self.lean, roll=self.bank, gimbal=self.camera,
                         satellites=16, latitude=lat, longitude=lon, x=x, y=y, flight_seconds=self.seconds, recording=self.recording, braking='on')


class VirtualLink(Link):
    """Flight physics without a drone; subclasses decide what the camera shows."""
    can_fly = True
    RATE = 60

    def __init__(self, frames, hub):
        super().__init__(frames, hub)
        self.model = Model()
        self.began = self.at = time.monotonic()
        self.thread = threading.Thread(target=self._run, name='virtual-drone', daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        super().close()
        if self.thread.is_alive() and threading.current_thread() is not self.thread:
            self.thread.join(1)

    def _blocked(self): return None

    def _run(self):
        urgent()
        while not self.closing.is_set():
            now = time.monotonic()
            with self.lock:
                steps = max(1, math.ceil((now - self.at) / .02))
                for _ in range(min(steps, 25)):
                    self.model.step((now - self.at) / steps, self._blocked())
                self.at = now
            self.closing.wait(max(.001, 1 / self.RATE - (time.monotonic() - now)))

    def telemetry(self):
        with self.lock:
            return self.model.telemetry()

    def sticks(self, right, forward, up, turn):
        with self.lock:
            self.model.input, self.model.input_at = (right, forward, up, turn), time.monotonic()

    def takeoff(self):
        with self.lock:
            if self.model.state != 'ready':
                raise ValueError('Already in the air.')
            if self.model.battery < 10:
                self.model.battery = 100.
            self.model.home = self.model.x, self.model.y
            self.model.state = 'taking_off'

    def land(self):
        with self.lock:
            if self.model.state != 'ready':
                self.model.state = 'landing'
    force_land = land

    def stop(self):
        with self.lock:
            self.model.input = (0., 0., 0., 0.)
            if self.model.state == 'landing' and self.model.z > .5:
                self.model.state = 'flying'

    def gimbal(self, pitch):
        with self.lock:
            self.model.camera_target = max(-90., min(0., pitch))

    def record(self, on):
        with self.lock:
            self.model.recording = on


class SimLink(VirtualLink):
    kind, title, has_gps = 'sim', 'Simulator', True

    def __init__(self, frames, hub, scene='town', size=(1280, 720)):
        super().__init__(frames, hub)
        self.world = World(scene, *size)
        x, y, z = self.world.start
        self.model = Model(x, y, z, self.world.start_yaw)
        self.has_gps = not self.world.indoor
        if self.world.indoor:
            self.model.HORIZONTAL, self.model.VERTICAL = 1.1, .8
        self.camera = threading.Thread(target=self._camera, name='virtual-camera', daemon=True)

    def start(self):
        super().start()
        self.camera.start()

    def close(self):
        super().close()
        if self.camera.is_alive():
            self.camera.join(1)

    def _blocked(self):
        return self.world.blocked

    def view(self):
        """Seconds since the start, and where the camera is: x, y, z, yaw, pitch."""
        with self.lock:
            m = self.model
            return self.at - self.began, m.x, m.y, max(.12, m.z + .08), m.yaw, m.camera

    def _camera(self):
        """Pictures for the detector, photos, recordings and the phone. The HUD draws its own, so a few a second are enough until somebody wants more."""
        while not self.closing.is_set():
            now = time.monotonic()
            t, *pose = self.view()
            self.world.advance(t)
            image = self.world.render(pose[:3], *pose[3:])
            if not self.closing.is_set():
                self.frames.put(image, pose=tuple(pose))
            self.closing.wait(max(.004, 1 / self.frames.wanted() - (time.monotonic() - now)))

    def telemetry(self):
        t = super().telemetry()
        return t if self.has_gps else replace(t, satellites=3, latitude=None, longitude=None)


class WebcamLink(VirtualLink):
    """The picture is this Mac's camera, sent by the page. The flight is pretend."""
    kind, title = 'webcam', 'Webcam'
    fov = 68.

    def telemetry(self):
        return replace(super().telemetry(), satellites=0, latitude=None, longitude=None, braking='')
