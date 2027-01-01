import math
import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ['WINGMAN_DATA'] = tempfile.mkdtemp(prefix='wingman-test-')    # before the app is imported: tests never touch your data

import pytest

from app import links, pilot
from app.core import Frames, Hub
from app.links import Link, Model


class Clock:
    """Tests fly in fast, exact, made-up time."""

    def __init__(self):
        self.now = 1000.

    def monotonic(self): return self.now
    def time(self): return self.now
    def sleep(self, seconds): self.now += seconds


class TestLink(Link):
    kind, can_fly, has_gps = 'sim', True, True

    def __init__(self, frames, hub, kind='sim'):
        super().__init__(frames, hub)
        self.kind, self.model, self.calls, self.walls, self.trouble = kind, Model(), [], None, None
        self.at = None

    def telemetry(self):
        t = self.model.telemetry()
        t.at = links.time.monotonic() if self.at is None else self.at
        return t

    def problem(self): return self.trouble
    def sticks(self, *values): self.model.input, self.model.input_at = values, links.time.monotonic()

    def takeoff(self):
        self.calls.append('takeoff')
        self.model.state = 'taking_off'

    def land(self):
        self.calls.append('land')
        self.model.state = 'landing'

    def force_land(self): self.calls.append('force_land')
    def stop(self): self.calls.append('stop')
    def gimbal(self, pitch): self.model.camera_target = pitch


class Flight:
    """A pilot, a flight model and a clock, stepped by hand."""

    def __init__(self, clock, kind='sim'):
        self.clock, self.events = clock, []
        self.hub = Hub()
        self.hub.listeners.add(self.events.append)
        self.settings = {'max_altitude': 15., 'max_distance': 40., 'speed': .5, 'real_flight': False}
        self.pilot = pilot.Pilot(self.settings, self.hub, Frames())
        self.link = TestLink(self.pilot.frames, self.hub, kind)
        self.pilot.link = self.link
        self.pilot.response = pilot.Response(3., 1.5, 70.)
        self.model = self.link.model
        self.page = True

    def run(self, seconds, until=None, each=None):
        for _ in range(round(seconds / .05)):
            self.clock.now += .05
            if self.page:
                self.pilot.heartbeat()
            if each:
                each()
            self.pilot.tick(self.clock.now, .05)
            for _ in range(2):
                self.model.step(.025, self.link.walls)
            if until and until():
                return True
        return False

    def fly(self, height=None):
        self.pilot.takeoff()
        assert self.run(6, lambda: self.model.state == 'flying')
        if height:
            self.model.z = height
        return self

    def said(self, word):
        return any(word.lower() in str(e.get('text', '')).lower() for e in self.events)

    @property
    def away(self):
        return math.hypot(self.model.x, self.model.y)


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(pilot, 'time', clock)
    monkeypatch.setattr(links, 'time', clock)
    return clock


@pytest.fixture
def flight(clock):
    return Flight(clock)


@pytest.fixture
def real(clock):
    return Flight(clock, 'neo2')
