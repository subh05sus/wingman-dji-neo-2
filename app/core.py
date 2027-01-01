"""The pieces everything else shares: telemetry, the newest picture, and events."""
import ctypes
import math
import sys
import threading
import time
from contextlib import suppress
from dataclasses import asdict, dataclass, field

import cv2


@dataclass
class Telemetry:
    """World: x east, y north, z up, metres from take-off. Yaw clockwise from north, gimbal 0 level, -90 down."""
    state: str = 'offline'      # offline, connecting, ready, taking_off, flying, landing, link_lost
    airborne: bool = False
    battery: float | None = None
    altitude: float | None = None
    speed: float | None = None
    vx: float = 0.
    vy: float = 0.
    vz: float = 0.
    yaw: float | None = None
    pitch: float = 0.
    roll: float = 0.
    gimbal: float = 0.
    satellites: int | None = None
    latitude: float | None = None
    longitude: float | None = None
    x: float = 0.
    y: float = 0.
    flight_seconds: float = 0.
    recording: bool = False
    message: str = ''
    braking: str = ''           # the drone's own obstacle braking: on, off, unknown, checking; empty without a drone
    at: float = field(default_factory=time.monotonic)

    @property
    def distance(self):
        return math.hypot(self.x, self.y)

    def public(self):
        out = {k: round(v, 6 if k in ('latitude', 'longitude') else 3) if isinstance(v, float) else v for k, v in asdict(self).items()}
        out['distance'] = round(self.distance, 2)
        out.pop('at')
        return out


def urgent():
    """Put this thread first in the queue on a busy Mac. Flying and pictures must not wait for other programs."""
    if sys.platform == 'darwin':
        with suppress(OSError, AttributeError):
            ctypes.CDLL(None).pthread_set_qos_class_self_np(0x21, 0)     # user interactive


def wrap(degrees):
    return (degrees + 180) % 360 - 180


class Frames:
    """Holds only the newest picture. Readers that are slow skip pictures instead of falling behind."""

    def __init__(self):
        self.changed = threading.Condition()
        self.image = None
        self.number = 0
        self.at = -math.inf
        self.pose = None
        self._jpeg = (0, b'')
        self._jpeg_lock = threading.Lock()
        self._wishes = {}
        self.rate = 0.

    def want(self, rate, seconds=1.):
        """Ask a simulated camera for more pictures a second, for a moment. Real cameras ignore it."""
        self._wishes[rate] = time.monotonic() + seconds

    def wanted(self, least=10):
        now = time.monotonic()
        return max([least, *(rate for rate, until in list(self._wishes.items()) if until > now)])

    def put(self, image, pose=None, jpeg=None):
        with self.changed:
            now = time.monotonic()
            if self.number and now > self.at:
                self.rate += (min(120, 1 / (now - self.at)) - self.rate) * .05
            self.image, self.pose, self.at = image, pose, now
            self.number += 1
            if jpeg is not None:
                self._jpeg = (self.number, jpeg)
            self.changed.notify_all()

    def latest(self, maximum_age=2.):
        with self.changed:
            if self.image is None or time.monotonic() - self.at > maximum_age:
                return None, self.number, None
            return self.image, self.number, self.pose

    def wait(self, after, timeout=.5):
        with self.changed:
            self.changed.wait_for(lambda: self.number > after, timeout)
            return self.image, self.number, self.pose

    def jpeg(self, quality=78):
        """The newest picture as JPEG, encoded once however many people watch."""
        with self._jpeg_lock:
            with self.changed:
                image, number = self.image, self.number
            if image is None:
                return 0, b''
            if self._jpeg[0] != number:
                self._jpeg = (number, cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, quality])[1].tobytes())
            return self._jpeg

    def clear(self):
        with self.changed:
            self.image = self.pose = None
            self.at = -math.inf


class Hub:
    """Sends events to every open page. Safe to call from any thread."""

    def __init__(self):
        self.listeners = set()
        self.log = []
        self.lock = threading.Lock()

    def emit(self, kind, **detail):
        event = {'type': kind, **detail}
        with self.lock:
            if kind in ('say', 'note', 'warning', 'event'):
                self.log = (self.log + [{**event, 'time': time.time()}])[-200:]
            listeners = list(self.listeners)
        for listener in listeners:
            listener(event)

    def note(self, text):
        self.emit('note', text=text)

    def warn(self, text):
        self.emit('warning', text=text)
