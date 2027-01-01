"""The only place that moves the drone.

Order of importance:
  1. Stop and land always work, from any page, without Claude.
  2. A person's own input beats any program, at once.
  3. Programs and people alike stay inside the height and distance limits.
  4. Take-off needs a person. Claude can only ask for it.
  5. If every control page is gone, the drone hovers, then lands.
  6. The drone's own obstacle braking must be on before take-off. Nothing in Wingman can switch it off.
  7. Something in the way, a person close in front, old flight data or a low battery ends every program.
"""
import math
import secrets
import threading
import time

from .core import urgent, wrap
from .links import Link

NEUTRAL = (0., 0., 0., 0.)
MANUAL_AGE = .25
PAGE_HOVER, PAGE_LAND = 4., 20.
LOW, EMPTY, LOW_WAIT = 20, 10, 10.     # battery: come back at 20% after ten seconds' notice, land at 10%
DATA_AGE = 1.2
NEAR_PERSON = 1.6


class Response:
    """Learns how fast this drone really moves for a given stick."""

    def __init__(self, horizontal=2., vertical=1., turn=45.):
        self.horizontal, self.vertical, self.turn = horizontal, vertical, turn
        self.steady = self.climb = self.rate = 0.
        self.last = None

    def observe(self, sticks, t, dt):
        last, self.last = self.last, t
        if last is None or dt <= 0 or t.altitude is None or last.altitude is None or t.yaw is None or last.yaw is None:
            return
        self.climb += ((t.altitude - last.altitude) / dt - self.climb) * min(1, dt * 3)
        self.rate += (wrap(t.yaw - last.yaw) / dt - self.rate) * min(1, dt * 3)
        h = math.hypot(sticks[0], sticks[1])
        self.steady = self.steady + dt if h > .25 or abs(sticks[2]) > .25 or abs(sticks[3]) > .25 else 0
        if self.steady < 1.2:
            return
        k = min(1, dt * .8)
        if h > .25 and t.speed and t.speed > .1:
            self.horizontal += (min(8, max(.1, t.speed / h)) - self.horizontal) * k
        if abs(sticks[2]) > .25 and self.climb * sticks[2] > .02:
            self.vertical += (min(4, max(.1, self.climb / sticks[2])) - self.vertical) * k
        if abs(sticks[3]) > .25 and self.rate * sticks[3] > .5:
            self.turn += (min(150, max(5, self.rate / sticks[3])) - self.turn) * k


class Pilot:
    RATE = 20

    def __init__(self, settings, hub, frames):
        self.settings, self.hub, self.frames = settings, hub, frames
        self.lock = threading.RLock()
        self.link = Link(frames, hub)
        self.response = Response()
        self.manual = {}            # source -> (sticks, time)
        self.program = None
        self.program_at = 0.
        self.pending = None         # a take-off waiting for a person
        self.page_at = time.monotonic()
        self.sent = NEUTRAL
        self.state = None
        self.fenced = None
        self.running = threading.Event()
        self.thread = None
        self.nearest = lambda: None     # metres to a person straight ahead, set by the studio
        self.stuck = 0.
        self.low_at = self.close_at = None
        self.emptied = self.stale = False

    # ------------------------------------------------------------ lifecycle
    def start(self):
        self.running.set()
        self.thread = threading.Thread(target=self._run, name='pilot', daemon=True)
        self.thread.start()

    def close(self):
        self.running.clear()
        if self.thread:
            self.thread.join(1)
        self.link.close()

    def use(self, link):
        with self.lock:
            if self.link.telemetry().airborne:
                raise ValueError('Land first, then switch.')
            self._end('cancelled')
            self.pending, self.manual, self.state = None, {}, None
            old, self.link = self.link, link
            virtual = link.kind in ('sim', 'webcam')
            self.response = Response(link.model.HORIZONTAL, link.model.VERTICAL, link.model.TURN) if virtual else Response()
        old.close()
        self.frames.clear()
        link.start()

    # ------------------------------------------------------------- people
    def heartbeat(self):
        self.page_at = time.monotonic()

    def steer(self, source, sticks):
        sticks = tuple(float(v) for v in sticks)
        if len(sticks) != 4 or not all(math.isfinite(v) for v in sticks):      # checked before clamping: min(1, nan) is 1
            raise ValueError('Four stick values are needed.')
        sticks = tuple(max(-1., min(1., v)) for v in sticks)
        with self.lock:
            self.page_at = time.monotonic()
            self.manual[source] = sticks, time.monotonic()
            if self.program and any(abs(v) > .08 for v in sticks) and not self.program.shares_sticks:
                self.hub.note('You have control.')
                self._end('taken_over')

    def stop(self, reason='stopped'):
        with self.lock:
            self.manual.clear()
            self._end(reason)
            self.sent = NEUTRAL
            self.link.stop()
            self.pending = None
            if self.low_at is not None:
                self.low_at = math.inf
        self.hub.emit('approval', pending=None)

    def land(self, reason='landed'):
        with self.lock:
            self.manual.clear()
            self._end(reason)
            self.pending = None
            again = self.link.telemetry().state == 'landing'
            self.link.force_land() if again else self.link.land()
        self.hub.emit('approval', pending=None)

    def check_ready(self):
        t = self.link.telemetry()
        if not self.link.can_fly:
            raise ValueError('Connect a drone or the simulator first.')
        if t.airborne:
            raise ValueError('Already in the air.')
        if t.state != 'ready':
            raise ValueError('The drone is not ready yet.')
        if self.link.kind == 'neo2' and not self.settings['real_flight']:
            raise ValueError('Real flight is locked. Go through the safety checklist first.')
        if problem := self.link.problem():
            raise ValueError(problem)

    def request_takeoff(self, who, why=''):
        """Used by Claude and by features. A person has to approve."""
        self.check_ready()
        with self.lock:
            self.pending = {'id': secrets.token_hex(4), 'who': who, 'why': why, 'expires': time.time() + 45}
        self.hub.emit('approval', pending=self.pending)
        return self.pending['id']

    def approve(self, identifier):
        with self.lock:
            pending = self.pending
            if not pending or pending['id'] != identifier or time.time() > pending['expires']:
                raise ValueError('That request has expired. Ask again.')
            self.pending = None
        self.hub.emit('approval', pending=None)
        self.takeoff()

    def decline(self):
        with self.lock:
            self.pending = None
        self.hub.emit('approval', pending=None)

    def takeoff(self):
        """Only called for a person's own press or approval."""
        self.check_ready()
        with self.lock:
            self.page_at = time.monotonic()
            self.link.takeoff()

    # ------------------------------------------------------------ programs
    def run(self, program):
        """Starts a program; its `done` event is set when it ends and `result` says why."""
        with self.lock:
            t = self.link.telemetry()
            if t.state != 'flying' and not program.on_ground:
                raise ValueError('Take off first.')
            self._end('replaced')
            if t.airborne and t.battery is not None and t.battery <= LOW and program.name not in ('home', 'move'):
                raise ValueError('The battery is too low for that. Come back and land.')
            program.begin(self, t)
            self.stuck = 0.
            self.program, self.program_at = program, time.monotonic()
        self.hub.emit('program', name=program.name, title=program.title, progress=0)
        return program

    def _end(self, result):
        program, self.program = self.program, None
        if program:
            program.finish(result)
            self.hub.emit('program', name=None, title=program.title, result=result)

    def _run(self):
        urgent()
        last = time.monotonic()
        while self.running.is_set():
            now = time.monotonic()
            try:
                self.tick(now, now - last)
            except Exception as error:      # the loop must survive anything; neutral sticks are the safe answer
                self.hub.warn(f'Autopilot stopped: {error}')
                with self.lock:
                    self._end('failed')
                    self.link.sticks(*NEUTRAL)
            last = now
            time.sleep(max(.002, 1 / self.RATE - (time.monotonic() - now)))

    def tick(self, now, dt):
        with self.lock:
            link, t = self.link, self.link.telemetry()
            link.alive()
            if self.pending and time.time() > self.pending['expires']:
                self.pending = None
                self.hub.emit('approval', pending=None)
            if t.state != self.state:
                self.state = t.state
                self.hub.emit('flight', state=t.state)
            if not t.airborne:
                if self.program and not self.program.on_ground:
                    self._end('landed')
                self.sent = NEUTRAL
                self.low_at, self.emptied = None, False
                if self.program is None:
                    return
            if t.airborne and self.watch(now, t):
                return
            away = now - self.page_at
            if away > PAGE_HOVER and t.airborne:
                if self.program or self.manual:
                    self.hub.warn('No control page is open. Hovering.')
                    self.manual.clear()
                    self._end('no_page')
                if away > PAGE_LAND and t.state == 'flying':
                    self.hub.warn('Still no control page. Landing.')
                    link.land()
                    return
            fresh = [s for s, at in self.manual.values() if now - at <= MANUAL_AGE]
            person = max(fresh, key=lambda s: sum(map(abs, s)), default=None)
            sticks = person or NEUTRAL
            if self.program:
                command = self.program.step(dt, t, person or NEUTRAL)
                sticks = command.sticks
                if command.gimbal is not None:
                    link.gimbal(command.gimbal)
                if command.end:
                    self._end(command.end)
                    sticks = NEUTRAL
            if t.state == 'flying':
                sticks = self.fence(self.beware(sticks, now), t)
                if self.program:        # the drone brakes by itself in front of obstacles; then there is no point in pushing on
                    pushing = math.hypot(self.sent[0], self.sent[1]) > .25 and (t.speed or 0) < .1 and not self.fenced
                    self.stuck = self.stuck + dt if pushing else 0.
                    if self.stuck > 2.5:
                        self.hub.warn('Something is in the way, so I stopped.')
                        self._end('blocked')
                        sticks = NEUTRAL
                self.response.observe(self.sent, t, dt)
                link.sticks(*sticks)
                self.sent = sticks

    def watch(self, now, t):
        """Connection and battery. True when nothing else may steer this time."""
        if self.link.kind == 'neo2' and now - t.at > DATA_AGE:
            if not self.stale:
                self.hub.warn('The flight data stopped. Hovering until it is back.')
            self.stale = True
            self._end('no_data')
            self.sent = NEUTRAL
            self.link.sticks(*NEUTRAL)
            return True
        self.stale = False
        if t.battery is None or t.state != 'flying':
            return False
        if t.battery <= EMPTY and not self.emptied:
            self.emptied = True
            self.hub.emit('say', id=f'{time.time():.3f}', text='The battery is nearly empty. Landing now.', who='wingman')
            self._end('battery')
            self.link.land()
            return True
        if t.battery <= LOW and self.low_at is None:
            self.low_at = now
            far = t.distance > 3
            self._end('battery')
            self.hub.emit('say', id=f'{time.time():.3f}', text='Battery at 20%. ' + ('I am coming back in ten seconds. Say stop if you want to fly it yourself.' if far else 'Please land soon.'), who='wingman')
            if not far:
                self.low_at = math.inf
        if self.low_at not in (None, math.inf) and now - self.low_at > LOW_WAIT:
            self.low_at = math.inf      # once; after that the person decides, until the battery is empty
            if not self.program and all(now - at > 1 for _, at in self.manual.values()):
                from .shots import Goto
                home = Goto([(0, 0, max(2., t.altitude or 0))], title='Coming back')
                home.name = 'home'
                try:
                    self.run(home)
                except ValueError as error:
                    self.hub.warn(f'I cannot find the way back by myself. {error} Please fly it back.')
        return False

    def beware(self, sticks, now):
        """Never forward into a person who is already close."""
        right, forward, up, turn = sticks
        if forward > 0 and (near := self.nearest()) is not None and near < NEAR_PERSON:
            if self.close_at is None or now - self.close_at > 6:
                self.hub.warn('Someone is right in front of me. I will not go closer.')
            self.close_at = now
            forward = 0.
        return right, forward, up, turn

    def fence(self, sticks, t):
        """Removes only the part of the input that leads further out, so the way back is always open."""
        right, forward, up, turn = (max(-1., min(1., v)) for v in sticks)
        reason = None
        if up > 0 and t.altitude is not None and t.altitude >= self.settings['max_altitude'] - .3:
            up, reason = 0., 'height'
        limit = self.settings['max_distance']
        if t.distance > limit - 1.5 and t.yaw is not None and (right or forward):
            a = math.radians(t.yaw)
            east, north = math.sin(a) * forward + math.cos(a) * right, math.cos(a) * forward - math.sin(a) * right
            ox, oy = t.x / t.distance, t.y / t.distance
            out = east * ox + north * oy
            if out > 0:
                east, north, reason = east - out * ox, north - out * oy, 'distance'
                forward, right = math.sin(a) * east + math.cos(a) * north, math.cos(a) * east - math.sin(a) * north
        if reason and reason != self.fenced:
            self.hub.warn('Height limit reached.' if reason == 'height' else 'Distance limit reached. You can still fly back.')
        self.fenced = reason
        return right, forward, up, turn
