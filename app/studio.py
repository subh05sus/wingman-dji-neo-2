"""Everything Wingman can do, in one list of actions. The HUD, the phone, voice, Claude and Claude Code all go through `Wingman.act`."""
import asyncio
import inspect
import json
import math
import random
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from . import media
from .brain import PERSONAS, Brain, Eyes, picture
from .commands import understand
from .config import DATA, MEDIA, Settings
from .core import Frames, Hub, wrap
from .links import Link, SimLink, WebcamLink
from .pilot import Pilot
from .rooms import Rooms
from .shots import SHOTS, Dance, Goto, Move, Shot, Spin
from .vision import Vision, label_of

ACTIONS = {}
TYPES = {'number': {'type': 'number'}, 'text': {'type': 'string'}, 'yes': {'type': 'boolean'}}


@dataclass
class Action:
    name: str
    description: str
    schema: dict
    claude: bool
    person: bool
    run: object = field(repr=False, default=None)


def action(description, claude=True, person=True, required=(), **fields):
    """fields: name='number: what it means' or name=[choices]."""
    def wrap_it(function):
        properties = {}
        for name, about in fields.items():
            if isinstance(about, (list, tuple)):
                properties[name] = {'type': 'string', 'enum': list(about)}
            else:
                kind, _, text = about.partition(': ')
                properties[name] = {**TYPES[kind], 'description': text}
        schema = {'type': 'object', 'properties': properties, 'required': list(required), 'additionalProperties': False}
        ACTIONS[function.__name__] = Action(function.__name__, description, schema, claude, person, function)
        return function
    return wrap_it


def checked(item, arguments):
    """Claude, the phone and the page all send loose JSON. Only known names of the right type get through."""
    clean = {}
    for name, value in (arguments or {}).items():
        rule = item.schema['properties'].get(name)
        if rule is None:
            raise ValueError(f'{item.name} has no "{name}".')
        if value is None:
            continue
        if rule['type'] == 'number':
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f'"{name}" must be a number.')
        elif rule['type'] == 'boolean':
            if not isinstance(value, bool):
                raise ValueError(f'"{name}" must be true or false.')
        else:
            if not isinstance(value, str) or len(value) > 2000:
                raise ValueError(f'"{name}" must be text.')
            if 'enum' in rule and value not in rule['enum']:
                raise ValueError(f'"{name}" must be one of: {", ".join(rule["enum"])}.')
        clean[name] = value
    for name in item.schema['required']:
        if name not in clean:
            raise ValueError(f'"{name}" is missing.')
    return clean


ENDINGS = {'finished': 'Done.', 'stopped': 'Stopped by the person.', 'taken_over': 'The person took the controls.', 'lost_target': 'Lost sight of the target.', 'timeout': 'It took too long, so I stopped.',
           'blocked': 'Something is in the way.', 'landed': 'Landing.', 'battery': 'The battery is low, so I stopped.', 'no_data': 'The connection dropped out, so I stopped.', 'replaced': 'Another move took over.', 'no_page': 'The control page closed.', 'found': 'Found it.'}


class Wingman:
    def __init__(self):
        for folder in (DATA, MEDIA):
            folder.mkdir(parents=True, exist_ok=True)
        self.settings = Settings()
        self.hub, self.frames = Hub(), Frames()
        self.pilot = Pilot(self.settings, self.hub, self.frames)
        self.vision = Vision(self.frames, self.hub)
        self.pilot.nearest = self.vision.person_ahead
        self.vision.flying = lambda: self.pilot.state == 'flying'
        self.recorder = media.Recorder(self.frames, self.hub)
        self.rooms = Rooms(self.frames, self.hub, self.pilot)
        self.eyes = Eyes(self.settings)
        self.brain = Brain(self.settings, self.hub, ACTIONS, self.act, self.status_line)
        self.mode = 'normal'
        self.jobs = {}          # name -> asyncio task: guard, narrate, hunt, game, film
        self.hunt = self.film = self.game = None
        self.track = None
        self.loop = None

    # ----------------------------------------------------------- lifecycle
    async def start(self):
        self.loop = asyncio.get_running_loop()
        self.pilot.start()
        self.vision.start()
        self.later(self.brain.warm())

    async def close(self):
        for name in list(self.jobs):
            self.cancel(name)
        link = self.pilot.link
        if link.telemetry().airborne:
            self.pilot.land()
            for _ in range(80 if link.kind == 'neo2' else 10):
                if not link.telemetry().airborne:
                    break
                self.pilot.heartbeat()
                await asyncio.sleep(.25)
        if self.recorder.active:
            await asyncio.to_thread(self.recorder.stop)
        await self.brain.interrupt()
        await asyncio.gather(self.brain.close(), self.eyes.close(), return_exceptions=True)
        await asyncio.to_thread(self.pilot.close)
        await asyncio.to_thread(self.vision.close)

    def later(self, work):
        task = asyncio.ensure_future(work)
        self._tasks = getattr(self, '_tasks', set())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def job(self, name, work):
        """One of each kind runs at a time. A failure is told, not hidden."""
        self.cancel(name)

        async def guarded():
            try:
                await work
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.hub.warn(str(error) or type(error).__name__)
            finally:
                if self.jobs.get(name) is task:
                    self.jobs.pop(name, None)
                    self.hub.emit('job', name=name, on=False)
        task = self.jobs[name] = asyncio.ensure_future(guarded())
        self.hub.emit('job', name=name, on=True)
        return task

    def cancel(self, name):
        task = self.jobs.pop(name, None)
        if task and not task.done():
            task.cancel()
            self.hub.emit('job', name=name, on=False)
            return True
        return False

    # ------------------------------------------------------------- talking
    def speak(self, text, who='wingman', **more):
        if text:
            self.hub.emit('say', id=f'{time.time():.3f}', text=text, who=who, **more)

    async def hear(self, text, by='person'):
        """Words from voice, the command bar or the phone."""
        text = text.strip()[:1000]
        if not text:
            return
        self.hub.emit('say', id=f'{time.time():.3f}', text=text, who='you')
        known = understand(text)
        if known and known[0] in ('hunt_check', 'hunt_hint') and not self.hunt:
            known = None
        if not known:
            await self.brain.say(text)
            return
        name, arguments, answer = known
        if name in ('stop', 'land', 'quiet'):
            self.later(self.brain.interrupt())
        if name == 'quiet':
            return
        try:
            result = await self.act(name, arguments, by)
            self.speak(answer or (result if isinstance(result, str) else None))
        except ValueError as error:
            self.speak(str(error), error=True)

    async def act(self, name, arguments=None, by='person'):
        item = ACTIONS.get(name)
        if not item or (by == 'claude' and not item.claude) or (by == 'person' and not item.person):
            raise ValueError(f'There is no action "{name}".')
        arguments = checked(item, arguments)
        self.hub.emit('action', name=name, arguments=dict(arguments), by=by)
        if 'by' in inspect.signature(item.run).parameters:
            arguments['by'] = by
        result = item.run(self, **arguments)
        return await result if inspect.isawaitable(result) else result

    def status_line(self):
        t, p = self.pilot.link.telemetry(), self.pilot
        parts = [f'source: {p.link.title}', f'state: {t.state.replace("_", " ")}']
        if t.airborne:
            parts += [f'height {t.altitude or 0:.1f} m', f'{t.distance:.0f} m from take-off', f'heading {(t.yaw or 0) % 360:.0f}', f'camera {t.gimbal:.0f}', f'battery {t.battery}%']
        elif t.battery is not None:
            parts.append(f'battery {t.battery}%')
        with self.vision.lock:
            seen = sorted({k['label'] for k in self.vision.tracks})
            lock = self.vision.target_lock
        if seen:
            parts.append('detector sees: ' + ', '.join(seen))
        if lock:
            parts.append(f'locked on {getattr(lock, "title", lock.label)} ({lock.state})')
        if p.program:
            parts.append(f'running: {p.program.title}')
        parts += [f'{k} on' for k in self.jobs]
        if t.braking:
            parts.append(f'obstacle braking {t.braking}')
        parts.append(f'limits: {self.settings["max_altitude"]:.0f} m high, {self.settings["max_distance"]:.0f} m away')
        return '; '.join(parts)

    def snapshot(self):
        """Everything a page needs when it opens."""
        link = self.pilot.link
        return {'type': 'hello', 'source': link.kind, 'title': link.title, 'fov': link.fov, 'mode': self.mode, 'settings': dict(self.settings.values), 'personas': {k: v[0] for k, v in PERSONAS.items()},
                'shots': {k: {'title': v[0], 'about': v[1]} for k, v in SHOTS.items()}, 'pending': self.pilot.pending, 'jobs': list(self.jobs), 'recording': self.recorder.active,
                'scan': self.rooms.state, 'hunt': self.hunt_public(), 'film': self.film_public(), 'game': self.game, 'track': self.track_public(), 'log': self.hub.log[-40:],
                'link_mode': getattr(link, 'mode', None), 'scene': self.settings['scene'], 'labels': self.vision.labels_on}

    def image(self):
        image, _, _ = self.frames.latest()
        if image is None:
            raise ValueError('There is no picture yet. Start the simulator, the webcam or the drone first.')
        return image

    async def finish(self, program, longest=180):
        """Waits for a move without blocking anything else."""
        began = time.monotonic()
        while not program.done.is_set() and time.monotonic() - began < longest:
            await asyncio.sleep(.1)
        return ENDINGS.get(program.result, program.result or 'Still going.')

    # ============================================================ actions
    @action('Current state of the drone, the picture and running features.')
    def status(self):
        return self.status_line()

    @action('Look at the newest camera picture. Returns the picture.', person=False)
    def look(self):
        return {'images': [self.image()], 'state': self.status_line()}

    @action('Chooses where the picture comes from.', claude=False, source=['sim', 'webcam', 'neo2', 'off'], scene=['town', 'room'], mode=['view', 'camera', 'fly'], required=('source',))
    async def connect(self, source, scene=None, mode='view'):
        for name in list(self.jobs):
            self.cancel(name)
        self.hunt_stop()
        self.vision.release()
        if scene:
            self.settings.update({'scene': scene})
        if source == 'neo2':
            from .neo2 import Neo2Link
            if mode == 'fly' and not self.settings['real_flight']:
                raise ValueError('Go through the safety checklist first.')
            link = Neo2Link(self.frames, self.hub, mode)
        elif source == 'sim':
            link = await asyncio.to_thread(SimLink, self.frames, self.hub, self.settings['scene'])
        else:
            link = WebcamLink(self.frames, self.hub) if source == 'webcam' else Link(self.frames, self.hub)
        await asyncio.to_thread(self.pilot.use, link)
        self.vision.fov = link.fov
        self.hub.emit('source', source=link.kind, title=link.title, fov=link.fov, mode=mode if source == 'neo2' else None, scene=self.settings['scene'])
        return f'{link.title} is on.' if source != 'off' else 'Disconnected.'

    @action('Which drone to use when several were found.', claude=False, id='text: the drone', required=('id',))
    def choose_drone(self, id):
        if self.pilot.link.kind == 'neo2':
            self.pilot.link.choose(id)

    # ------------------------------------------------------------- flying
    @action('Stops every movement at once and hovers. Always allowed.')
    def stop(self):
        self.pilot.stop()
        for name in ('film', 'game', 'dance'):
            self.cancel(name)
        self.game_over()
        return 'Holding position.'

    @action('Lands where the drone is. Always allowed.')
    def land(self):
        self.pilot.land()
        for name in ('film', 'game', 'dance'):
            self.cancel(name)
        self.game_over()
        return 'Landing.'

    @action('Asks the person to approve take-off. Shows them a button; only they can press it. Waits up to 45 seconds for the answer.', why='text: a few words on why flying is needed')
    async def request_takeoff(self, why='', by='person'):
        identifier = self.pilot.request_takeoff('Wingman' if by == 'claude' else 'You', why[:120])
        if by == 'person':
            return 'Hold the button to confirm take-off.'
        for _ in range(450):
            await asyncio.sleep(.1)
            if self.pilot.pending is None or self.pilot.pending['id'] != identifier:
                break
        for _ in range(80):
            state = self.pilot.link.telemetry().state
            if state == 'flying':
                return 'Approved. The drone is hovering at about one metre.'
            if state == 'ready':
                return 'The person did not approve. Do not ask again unless they bring it up.'
            await asyncio.sleep(.1)
        return 'Taking off.'

    @action('Takes off at once. For a person\'s own held button only.', claude=False)
    def takeoff(self):
        self.pilot.decline()
        self.pilot.takeoff()
        return 'Taking off.'

    @action('Approves the waiting take-off.', claude=False, id='text: the request', required=('id',))
    def approve(self, id):
        self.pilot.approve(id)
        return 'Taking off.'

    @action('Declines the waiting take-off.', claude=False)
    def decline(self):
        self.pilot.decline()
        return 'Staying on the ground.'

    @action('Moves relative to where the drone is and faces now. Metres and degrees; negative goes back, left, down or turns left.',
            forward='number: metres', right='number: metres', up='number: metres', turn='number: degrees, positive is clockwise')
    async def move(self, forward=0, right=0, up=0, turn=0):
        if not any((forward, right, up, turn)):
            raise ValueError('Say how far to move.')
        words = [f'{w} {abs(v):g}' for v, w in ((forward, 'forward' if forward > 0 else 'back'), (right, 'right' if right > 0 else 'left'), (up, 'up' if up > 0 else 'down'), (turn, 'turn right' if turn > 0 else 'turn left')) if v]
        program = self.pilot.run(Move(forward, right, up, turn, title=', '.join(words).capitalize()))
        result = await self.finish(program, 90)
        return None if result == 'Done.' else result

    @action('Flies to a spot given in metres east and north of take-off.', east='number: metres east of take-off', north='number: metres north of take-off', height='number: metres above take-off', required=('east', 'north'))
    async def go_to(self, east, north, height=None):
        t = self.pilot.link.telemetry()
        program = self.pilot.run(Goto([(east, north, height if height is not None else max(1.5, t.altitude or 0))], speed=1 + 3 * self.settings['speed']))
        return await self.finish(program)

    @action('Flies back to above the take-off spot and hovers there.')
    async def come_back(self):
        t = self.pilot.link.telemetry()
        program = self.pilot.run(self.homeward(t))
        return await self.finish(program)

    @action('Confirms that obstacle avoidance was checked in DJI Fly, when the drone itself gave no answer.', claude=False)
    def trust_brake(self):
        if self.pilot.link.kind != 'neo2':
            raise ValueError('There is nothing to confirm.')
        self.pilot.link.trust_brake()
        return 'Noted. Keep a wide berth all the same.'

    def homeward(self, t):
        home = Goto([(0, 0, max(1.8, t.altitude or 0))], speed=1 + 3 * self.settings['speed'], title='Coming back')
        home.name = 'home'      # allowed even with a low battery
        return home

    @action('Tilts the camera.', pitch='number: 0 is level, -90 is straight down', change='number: or a change in degrees')
    def camera(self, pitch=None, change=None):
        now = self.pilot.link.telemetry().gimbal
        self.pilot.link.gimbal(max(-90, min(0, pitch if pitch is not None else now + (change or 0))))

    # ------------------------------------------------------------- targets
    async def locate(self, thing):
        """Something described in words: first the fast detector, then Claude. Returns its box, its name, and the picture the box belongs to if that is an old one."""
        label = label_of(thing) if thing else None
        if label:
            with self.vision.lock:
                same = [t for t in self.vision.tracks if t['label'] == label]
            if same and (len(same) == 1 or thing in ('me', 'him', 'her', 'them', 'it')):
                return max(same, key=lambda t: t['box'][2] * t['box'][3])['box'], thing, None
        image, then = self.vision.snapshot()
        if image is None:
            self.image()        # says what is missing
        seen = '; '.join(f'number {i} is a {label} at [{x * 1000:.0f}, {y * 1000:.0f}, {(x + w) * 1000:.0f}, {(y + h) * 1000:.0f}]' for i, (label, (x, y, w, h)) in then.items())
        answer = await self.eyes.ask((f'Already detected in this picture: {seen}. If the thing is one of these, also answer "number". ' if seen else '') + f'Find this in the picture: "{thing}". Answer {{"found": true or false, "name": "two or three words", "box": [left, top, right, bottom]}} with box numbers from 0 to 1000 '
                                     'across the width and height, drawn tightly around it. If several match, take the most prominent.', [image])
        box, number = answer.get('box'), answer.get('number')
        if answer.get('found') and number in then and not isinstance(box, list):
            x, y, w, h = then[number][1]
            box = [x * 1000, y * 1000, (x + w) * 1000, (y + h) * 1000]
        if not answer.get('found') or not isinstance(box, list) or len(box) != 4:
            return None, thing, None
        x0, y0, x1, y1 = (max(0., min(1., float(v) / 1000)) for v in box)
        if x1 - x0 < .005 or y1 - y0 < .005:
            return None, thing, None
        box, name = (x0, y0, x1 - x0, y1 - y0), str(answer.get('name') or thing)[:40]
        now = self.vision.catch_up(box, then, number)       # it may have walked on while Claude was looking
        return (now, name, None) if now else (box, name, image)

    @action('Finds something in the picture and keeps the lock on it. Describe it in a few words, such as "the red car" or "person in green".', thing='text: what to lock onto', required=('thing',))
    async def lock_on(self, thing):
        box, name, image = await self.locate(thing)
        if box is None:
            return f'I cannot see {thing} right now.'
        self.vision.lock_box(box, name if name not in ('me', 'it') else 'person', image)
        meters = self.vision.distance(self.pilot.link.telemetry())
        return f'Locked on {"you" if thing == "me" else name}' + (f', about {meters:.0f} metres away.' if meters else '.')

    @action('Locks onto the point that was clicked.', claude=False, x='number: 0 to 1', y='number: 0 to 1', required=('x', 'y'))
    def lock_at(self, x, y):
        self.vision.lock_point(x, y)

    @action('Locks onto a drawn box.', claude=False, x='number: 0 to 1', y='number: 0 to 1', w='number: 0 to 1', h='number: 0 to 1', required=('x', 'y', 'w', 'h'))
    def lock_box(self, x, y, w, h):
        self.vision.lock_box((x, y, w, h))

    @action('Lets go of the target.')
    def release(self):
        self.vision.release()

    @action('Flies a camera shot around the locked target. ' + '; '.join(f'{k}: {v[1]}' for k, v in SHOTS.items()), kind=list(SHOTS), thing='text: lock onto this first', distance='number: metres to the target if known',
            travel='number: metres to pull away', climb='number: metres to climb', speed='number: metres per second, 0.5 to 3', clockwise='yes: direction of a circle', seconds='number: how long to follow', required=('kind',))
    async def shot(self, kind, thing=None, by='person', **options):
        if thing:
            answer = await self.lock_on(thing)
            if not answer.startswith('Locked'):
                return answer
            await asyncio.sleep(.2)
        program = self.pilot.run(Shot(kind, self.vision, **options))
        if kind in ('follow', 'spotlight') and by == 'person':
            return 'On it.'
        result = await self.finish(program, 60 if kind in ('follow', 'spotlight') else 150)
        return result

    @action('Turns once around on the spot and returns pictures of every direction.')
    async def look_around(self, by='person'):
        views, program = await self.sweep()
        if not views:
            raise ValueError('I could not look around.')
        names = ', '.join(f'picture {i + 1}: heading {h % 360:.0f}' for i, (_, h) in enumerate(views))
        if by == 'claude':
            return {'images': [v for v, _ in views], 'directions': names}
        answer = await self.eyes.ask('These pictures show a full turn on the spot. Answer {"summary": "two lively spoken sentences about this place"}', [v for v, _ in views])
        return str(answer.get('summary', ''))[:500]

    async def sweep(self, steps=6, until=None):
        views = []

        def view(_, t):
            image, _, _ = self.frames.latest()
            if image is not None:
                views.append((image.copy(), t.yaw))
        if self.pilot.link.telemetry().state != 'flying':
            return [(self.image().copy(), 0.)], None
        program = self.pilot.run(Spin(steps=steps, on_view=view, until=until))
        await self.finish(program, 60)
        return views, program

    # -------------------------------------------------------------- camera
    @action('Takes a photo and saves it.', note='text: a caption')
    def photo(self, note=''):
        self.pilot.link.photo()
        path = media.save_photo(self.image(), note=note)
        self.hub.emit('media', name=path.name)
        return 'Photo saved.'

    @action('Starts or stops recording a clip.', on='yes: true starts, false stops', required=('on',))
    async def record(self, on):
        if on:
            self.recorder.start()
            self.pilot.link.record(True)
            return 'Recording.'
        self.pilot.link.record(False)
        path = await asyncio.to_thread(self.recorder.stop)
        return 'Clip saved.' if path else 'Nothing was recording.'

    @action('Changes how the picture is drawn on the display. heat is a colour effect, not a real thermal camera.', mode=['normal', 'night', 'edges', 'depth', 'heat'], required=('mode',))
    def view(self, mode):
        self.mode = mode
        self.vision.depth_on = mode == 'depth'
        self.hub.emit('mode', mode=mode)

    @action('Shows or hides the boxes around things.', on='yes: show them', required=('on',))
    def labels(self, on):
        self.vision.labels_on = on
        self.hub.emit('labels', on=on)

    # ------------------------------------------------------------- finding
    @action('Counts something in view, such as people or red chairs.', thing='text: what to count', required=('thing',))
    async def count(self, thing):
        label = label_of(thing)
        if label and label != 'dining table':
            now, ever = self.vision.count(label)
            if now:
                many = 'people' if label == 'person' else label + 's'
                return f'I see {now} {label if now == 1 else many} now' + (f', and {ever} different ones since I started watching.' if ever > now else '.')
        answer = await self.eyes.ask(f'Count every "{thing}" in the picture. Answer {{"count": number, "note": "at most ten words"}}', [self.image()])
        return f'I count {int(answer.get("count", 0))}. {str(answer.get("note", ""))[:100]}'

    @action('Searches for something, turning around if the drone is flying, then locks onto it.', thing='text: what to find, for example "my blue water bottle"', required=('thing',))
    async def find(self, thing):
        box, name, image = await self.locate(thing)
        if box is None and self.pilot.link.telemetry().state == 'flying':
            views, _ = await self.sweep(8)
            answer = await self.eyes.ask(f'These pictures show a full turn on the spot. In which one is "{thing}" best visible? Answer {{"picture": its number from 1, or 0 if it is in none, "where": "a few words"}}', [v for v, _ in views])
            number = int(answer.get('picture') or 0)
            if 1 <= number <= len(views):
                turn = wrap(views[number - 1][1] - self.pilot.link.telemetry().yaw)
                await self.finish(self.pilot.run(Move(turn=turn, title='Turning to it')), 30)
                box, name, image = await self.locate(thing)
        if box is None:
            return f'No sign of {thing} from here. Move me and ask again.'
        self.vision.lock_box(box, name, image)
        side = box[0] + box[2] / 2
        return f'Found it: {name}, {"on the left" if side < .36 else "on the right" if side > .64 else "straight ahead"}.'

    @action('Reads signs and text in view.')
    async def read(self):
        answer = await self.eyes.ask('Read the text in this picture. Answer {"text": "the text, translated to English if needed, at most 40 words", "language": "original language"}', [self.image()])
        text = str(answer.get('text', '')).strip()
        return f'It says: {text}' if text else 'I see nothing to read.'

    # ------------------------------------------------- guard and narrator
    @action('Guard mode: watches from where the camera is and raises an alert with a photo when a person appears. Works parked on a shelf; the drone does not fly.', on='yes: on or off', required=('on',))
    def guard(self, on):
        if not on:
            return 'Guard mode off.' if self.cancel('guard') else 'Guard mode was not on.'
        self.image()
        self.job('guard', self._guard())
        return 'Guard mode on. You have ten seconds to leave the picture.'

    async def _guard(self):
        await asyncio.sleep(10)
        self.hub.emit('event', text='Guard armed')
        self.vision.labels_on = True
        since, quiet_until = 0, 0
        while True:
            await asyncio.sleep(.3)
            with self.vision.lock:
                people = [t for t in self.vision.tracks if t['label'] == 'person' and t['score'] > .5 and t['hits'] > 2]
            since = since + 1 if people else 0
            if since < 2 or time.monotonic() < quiet_until:
                continue
            quiet_until = time.monotonic() + 45
            image, _, _ = self.frames.latest()
            if image is None:
                continue
            path = media.save_photo(image, 'guard', f'{len(people)} in view')
            self.hub.emit('alert', text=f'Someone is there: {len(people)} in view.', photo=path.name)
            if self.settings['voice_replies']:
                self.speak('Hello there. You are on camera.')
            if self.settings['notify_topic']:
                self.later(asyncio.to_thread(self._notify, 'Someone is in view.', path if self.settings['notify_photos'] else None))

    def _notify(self, text, path):
        """Optional phone push through ntfy.sh. Off until you enter a topic; photos need a second switch."""
        request = urllib.request.Request(f'https://ntfy.sh/{self.settings["notify_topic"]}', data=path.read_bytes() if path else text.encode(), method='PUT' if path else 'POST',
                                         headers={'Title': 'Wingman guard', 'User-Agent': 'wingman', **({'Filename': 'guard.jpg', 'Message': text} if path else {})})
        try:
            urllib.request.urlopen(request, timeout=10).close()
        except OSError:
            self.hub.warn('The phone alert could not be sent.')

    @action('Narrates what the camera sees, every quarter minute, for up to five minutes.', on='yes: on or off', required=('on',))
    def narrate(self, on):
        if not on:
            return 'Narration off.' if self.cancel('narrate') else 'I was not narrating.'
        self.image()
        self.job('narrate', self._narrate())
        return None

    async def _narrate(self):
        said = []
        manner = PERSONAS['nature' if self.settings['persona'] == 'calm' else self.settings['persona']][1]
        for _ in range(20):
            began = time.monotonic()
            answer = await self.eyes.ask(f'{manner} Narrate this moment for a nature documentary. Be funny and kind, never mean about looks. Answer {{"line": "one sentence, at most 24 words"}}. Do not repeat: {json.dumps(said[-4:])}', [self.image()])
            line = str(answer.get('line', '')).strip()[:240]
            if line:
                said.append(line)
                self.speak(line, narrator=True)
            await asyncio.sleep(max(5, 15 - (time.monotonic() - began)))

    @action('Changes the voice and manner of Wingman.', name=list(PERSONAS), required=('name',))
    def persona(self, name):
        self.settings.update({'persona': name})
        self.hub.emit('settings', settings=dict(self.settings.values))
        return f'{PERSONAS[name][0]} it is.'

    # --------------------------------------------------------------- games
    def game_over(self):
        if self.game:
            self.game = None
            self.hub.emit('game', game=None)

    def set_game(self, **state):
        self.game = state
        self.hub.emit('game', game=state)

    @action('Hide and seek: counts down while everyone hides, then looks for people.')
    def hide_and_seek(self):
        self.image()
        self.job('game', self._seek())
        return 'Twenty seconds. Go and hide!'

    async def _seek(self):
        for left in range(20, 0, -1):
            self.set_game(kind='seek', phase='hiding', left=left)
            if left in (10, 5, 3, 2, 1):
                self.speak(str(left))
            await asyncio.sleep(1)
        self.speak('Ready or not, here I come.')
        began = time.monotonic()
        flying = self.pilot.link.telemetry().state == 'flying'

        def seen():
            with self.vision.lock:
                return any(t['label'] == 'person' and t['hits'] > 3 and t['score'] > .5 for t in self.vision.tracks)
        found = False
        for turn in range(3 if flying else 1):
            self.set_game(kind='seek', phase='seeking', left=None)
            if flying:
                program = self.pilot.run(Spin(degrees=370 if turn % 2 == 0 else -370, rate=26, until=seen, title='Seeking'))
                await self.finish(program, 70)
                found = program.result == 'found'
                if program.result not in ('found', 'finished'):
                    return self.game_over()
                if not found and turn < 2:
                    await self.finish(self.pilot.run(Move(up=.6, title='A better view')), 20)
            else:
                while time.monotonic() - began < 30 and not (found := seen()):
                    await asyncio.sleep(.2)
            if found:
                break
        seconds = round(time.monotonic() - began)
        if found:
            self.vision.lock_label('person')
            path = media.save_photo(self.image(), 'found', f'Found after {seconds} seconds')
            self.hub.emit('media', name=path.name)
            self.speak(f'Found you! That took {seconds} seconds.')
        else:
            self.speak('I give up. You win this round.')
        self.set_game(kind='seek', phase='found' if found else 'lost', seconds=seconds)
        await asyncio.sleep(6)
        self.game_over()

    @action('Ring run: floating rings appear in the live picture and you fly through them against the clock.', rings='number: how many, 4 to 12')
    def ring_run(self, rings=7):
        t = self.pilot.link.telemetry()
        if t.state != 'flying':
            raise ValueError('Take off first, then the rings appear.')
        self.job('game', self._rings(int(max(4, min(12, rings))), t))
        return 'Fly through the rings. The clock starts at the first one.'

    async def _rings(self, count, t):
        rng, room = random.Random(), self.settings['scene'] == 'room' and self.pilot.link.kind == 'sim'
        reach = min(self.settings['max_distance'] * .6, 2. if room else 16)
        x, y, z, yaw, rings = t.x, t.y, t.altitude, t.yaw, []
        blocked = self.pilot.link.world.blocked if self.pilot.link.kind == 'sim' else None
        ox, oy = self.pilot.link.model.home if blocked else (0, 0)
        for _ in range(count):
            for attempt in range(60):
                turn, far = rng.uniform(-60, 60) * (1 + attempt / 15), rng.uniform(1., 1.8) if room else rng.uniform(3.5, 6.5)
                a = math.radians(yaw + turn)
                nx, ny, nz = x + math.sin(a) * far, y + math.cos(a) * far, max(1.1, min(2. if room else 5., self.settings['max_altitude'] - 1, z + rng.uniform(-.8, 1.)))
                if math.hypot(nx, ny) < reach and not (blocked and any(blocked(ox + x + (nx - x) * u, oy + y + (ny - y) * u, nz, .6) for u in (.25, .5, .75, 1.))):
                    break
            x, y, z, yaw = nx, ny, nz, yaw + turn
            rings.append([round(x, 2), round(y, 2), round(z, 2), round(yaw % 360, 1)])
        size, began, previous = .45 if room else 1.1, None, (t.x, t.y, t.altitude)
        for i, ring in enumerate(rings):
            self.set_game(kind='rings', rings=rings, next=i, size=size, began=began and time.time() - (time.monotonic() - began), total=count)
            started = time.monotonic()
            while True:
                await asyncio.sleep(.05)
                t = self.pilot.link.telemetry()
                if not t.airborne or time.monotonic() - started > 90:
                    self.speak('Ring run over.')
                    return self.game_over()
                a = math.radians(ring[3])
                normal = math.sin(a), math.cos(a)
                side = lambda p: (p[0] - ring[0]) * normal[0] + (p[1] - ring[1]) * normal[1]
                now = (t.x, t.y, t.altitude)
                last, previous = previous, now
                before, after = side(last), side(now)
                if before * after <= 0 and abs(before - after) > 1e-6:
                    k = before / (before - after)
                    hit = [b + (n - b) * k for b, n in zip(last, now)]
                    if math.dist(now, ring[:3]) < size * 1.15 or math.dist(hit, ring[:3]) < size * 1.1:
                        break
                elif math.dist(now, ring[:3]) < size * .55:
                    break
            if began is None:
                began = time.monotonic()
            self.hub.emit('ring', number=i)
        seconds = round(time.monotonic() - began, 1)
        best_path = DATA / 'scores.json'
        try:
            scores = json.loads(best_path.read_text())
        except (OSError, ValueError):
            scores = {}
        best = scores.get(f'rings-{count}')
        if best is None or seconds < best:
            best_path.write_text(json.dumps({**scores, f'rings-{count}': seconds}))
        self.set_game(kind='rings', rings=[], next=count, total=count, size=size, seconds=seconds, best=min(seconds, best or seconds))
        self.speak(f'All {count} rings in {seconds:g} seconds.' + (' A new record!' if best is None or seconds < best else ''))
        await asyncio.sleep(8)
        self.game_over()

    # ------------------------------------------------------- treasure hunt
    def hunt_public(self):
        """What the players may see. The answers stay here."""
        h = self.hunt
        if not h:
            return None
        rounds = [{'found': r.get('found', False), 'skipped': r.get('skipped', False), 'points': r.get('points', 0), 'seconds': r.get('seconds'), 'photo': r.get('photo'),
                   'name': r['name'] if r.get('found') or r.get('skipped') else None} for r in h['rounds']]
        now = h['rounds'][h['at']] if h['phase'] == 'playing' else None
        return {'phase': h['phase'], 'rounds': rounds, 'at': h['at'], 'score': sum(r['points'] for r in rounds), 'story': h.get('story', ''), 'riddle': now and now['riddle'], 'hints': now['hints'][:now['used']] if now else [],
                'hints_left': len(now['hints']) - now['used'] if now else 0, 'warmth': h.get('warmth'), 'began': h.get('began'), 'looks': h.get('looks', 0), 'busy': h.get('busy', False), 'verdict': h.get('verdict')}

    def tell_hunt(self):
        self.hub.emit('hunt', hunt=self.hunt_public())

    @action('Starts a treasure hunt: Claude looks around, secretly picks real objects and gives riddles for them. Works with the webcam, the phone, the simulator or the drone.', rounds='number: 2 to 6', level=['easy', 'normal', 'hard'])
    def hunt_start(self, rounds=4, level='normal'):
        self.image()
        self.begin_hunt(rounds, level)
        if self.pilot.link.telemetry().state == 'flying':
            return 'Let me scout the area.'
        return 'Show me around slowly for fifteen seconds. I am choosing where the treasure is.' if self.pilot.link.kind != 'sim' else 'Give me a moment to choose.'

    def begin_hunt(self, rounds, level, images=None):
        """images: pictures of the place taken beforehand, for example with a phone."""
        self.hunt = {'phase': 'scouting', 'rounds': [], 'at': 0, 'looks': 0, 'level': level}
        self.job('hunt', self._hunt(int(max(2, min(6, rounds))), level, images))
        self.tell_hunt()

    async def _hunt(self, rounds, level, images):
        try:
            if images:
                pass
            elif self.pilot.link.telemetry().state == 'flying':
                images = [v for v, _ in (await self.sweep(7))[0]]
            elif self.pilot.link.kind == 'sim':
                images = [self.image().copy()]
            else:
                images = []
                for i in range(7):
                    self.hunt['looks'] = i + 1
                    self.tell_hunt()
                    images.append(self.image().copy())
                    await asyncio.sleep(2.1)
            self.hunt['phase'] = 'choosing'
            self.tell_hunt()
            tone = {'easy': 'for a six-year-old: short, rhyming and quite obvious', 'normal': 'clever but solvable within a minute', 'hard': 'cryptic, for adults who like crosswords'}[level]
            answer = await self.eyes.ask(
                f'You are the game master of a treasure hunt. From these pictures choose {rounds} different fixed objects that are clearly visible, easy to tell apart, and safe to walk up to or point a camera at. '
                f'No people, no faces, nothing private such as documents or medicine, nothing sharp, hot or high up. Write a riddle for each, {tone}. Never name the object in the riddle or in the first hint. '
                'Answer {"story": "one sentence that sets a playful scene", "objects": [{"name": "two to four words", "look": "how to recognise it: colour, shape, place", "riddle": "at most 30 words", "hints": ["a gentle hint", "a strong hint"]}]}', images, 90)
            chosen = [o for o in answer.get('objects', []) if isinstance(o, dict) and o.get('name') and o.get('riddle')][:rounds]
            if len(chosen) < 2:
                raise ValueError('I need to see more things for a hunt. Point the camera at a fuller scene.')
            self.hunt.update(phase='playing', story=str(answer.get('story', ''))[:200], began=time.time(), rounds=[
                {'name': str(o['name'])[:60], 'look': str(o.get('look', ''))[:200], 'riddle': str(o['riddle'])[:300], 'hints': [str(h)[:200] for h in (o.get('hints') or [])][:2], 'used': 0} for o in chosen])
            self.tell_hunt()
            self.speak(f'{self.hunt["story"]} First riddle. {self.hunt["rounds"][0]["riddle"]}')
        except Exception:
            self.hunt = None
            self.tell_hunt()
            raise

    def _round(self):
        if not self.hunt or self.hunt['phase'] != 'playing':
            raise ValueError('No hunt is running.')
        return self.hunt['rounds'][self.hunt['at']]

    @action('Checks whether the camera now shows the object of the current riddle.')
    async def hunt_check(self):
        return await self.judge(self.image().copy())

    async def judge(self, image):
        now, hunt = self._round(), self.hunt
        if hunt.get('busy'):
            raise ValueError('Still checking the last one.')
        hunt['busy'] = True
        self.tell_hunt()
        try:
            answer = await self.eyes.ask(
                f'A treasure hunt. The secret object is "{now["name"]}" ({now["look"]}). The player points the camera at what they think it is. It counts when that object is clearly visible and near the middle or large in the picture. '
                'Answer {"match": true or false, "warmth": 0 to 100 for how close they are (100 found, 60 visible but not the focus, 30 right area, 0 wrong), "say": "one playful sentence that does not name the secret object unless it matches"}', [image])
        finally:
            hunt['busy'] = False
        if self.hunt is not hunt or hunt['phase'] != 'playing' or hunt['rounds'][hunt['at']] is not now:
            return None
        hunt['warmth'] = int(max(0, min(100, answer.get('warmth') or 0)))
        hunt['verdict'] = str(answer.get('say', ''))[:200]
        if not answer.get('match'):
            self.tell_hunt()
            return hunt['verdict'] or 'Not that one.'
        seconds = round(time.time() - hunt['began'] - sum(r.get('seconds') or 0 for r in hunt['rounds']))
        path = media.save_photo(image, 'treasure', now['name'])
        now.update(found=True, seconds=seconds, points=max(20, 100 - 20 * now['used'] - min(50, seconds // 4)), photo=path.name)
        return self._next(f'Yes! {now["name"].capitalize()}, {now["points"]} points.')

    def _next(self, words):
        hunt = self.hunt
        hunt['warmth'] = None
        if hunt['at'] + 1 < len(hunt['rounds']):
            hunt['at'] += 1
            words += ' Next riddle. ' + hunt['rounds'][hunt['at']]['riddle']
        else:
            hunt['phase'] = 'done'
            score = sum(r.get('points', 0) for r in hunt['rounds'])
            words += f' That was the last one. {score} points in total. The treasure is yours!'
        self.tell_hunt()
        return words

    @action('Gives the next hint for the current riddle. Costs 20 points.')
    def hunt_hint(self):
        now = self._round()
        if now['used'] >= len(now['hints']):
            return 'No hints left. You can skip this one.'
        now['used'] += 1
        self.tell_hunt()
        return now['hints'][now['used'] - 1]

    @action('Gives up on the current riddle and moves on.')
    def hunt_skip(self):
        now = self._round()
        now.update(skipped=True, points=0, seconds=round(time.time() - self.hunt['began'] - sum(r.get('seconds') or 0 for r in self.hunt['rounds'])))
        return self._next(f'It was the {now["name"]}.')

    @action('Ends the treasure hunt.')
    def hunt_stop(self):
        self.cancel('hunt')
        if self.hunt:
            self.hunt = None
            self.tell_hunt()
        return 'Hunt over.'

    # ---------------------------------------------------------- room to 3D
    @action('Room to 3D: scans the surroundings into a coloured 3D model. Flies the scan itself if the drone is in the air; otherwise the person walks the camera around.', name='text: a name for the room', manual='yes: the person flies and the map grows along the way')
    def scan_start(self, name='', manual=False):
        return self.rooms.start(name[:60], manual)

    @action('Finishes the scan and builds the 3D model.')
    def scan_finish(self):
        self.rooms.finish()
        return 'Building your room. This takes about half a minute.'

    @action('Throws the running scan away.', claude=False)
    def scan_cancel(self):
        self.rooms.cancel()

    @action('Turns the current picture into a 3D relief at once.')
    async def relief(self):
        identifier = await asyncio.to_thread(self.rooms.relief, self.image().copy())
        self.hub.emit('scan', state='ready', id=identifier, name='Picture in 3D', views=1)
        return 'There it is, in 3D.'

    @action('Deletes a finished room.', claude=False, id='text: the room', required=('id',))
    def room_delete(self, id):
        self.rooms.delete(id)

    # ---------------------------------------------------------------- film
    def film_public(self):
        f = self.film
        return f and {k: f.get(k) for k in ('title', 'subtitle', 'look', 'shots', 'phase', 'at', 'file', 'idea')}

    def tell_film(self):
        self.hub.emit('film', film=self.film_public())

    @action('Plans a short film as a list of shots, for example "film me like a hero intro". The person sees the plan and starts it.', idea='text: what the film should feel like', required=('idea',))
    async def film_plan(self, idea):
        if self.jobs.get('film'):
            raise ValueError('A film is being shot right now.')
        kinds = '; '.join(f'{k}: {v[1]}' for k, v in SHOTS.items() if k not in ('spotlight',))
        answer = await self.eyes.ask(
            f'You are a film director with a tiny camera drone. The picture shows the scene now. Plan a film for this idea: "{idea[:400]}". Shots you can use: {kinds}. Limits: {self.settings["max_altitude"]:.0f} m high, {self.settings["max_distance"]:.0f} m away. '
            'Answer {"title": "at most three words", "subtitle": "at most six words", "look": "epic, warm, noir or clean", "target": "who or what to film: at most six words on how it looks, such as person in red shirt; not where it is, because it may move", '
            '"shots": [3 to 5 of {"kind": "one of the shots", "seconds": 3 to 7 in the final film, "distance_factor": 0.6 to 1.6, "note": "what the person should do, at most eight words"}]}', [self.image()])
        shots = []
        for s in answer.get('shots') or []:
            if isinstance(s, dict) and s.get('kind') in SHOTS and s['kind'] != 'spotlight':
                shots.append({'kind': s['kind'], 'seconds': max(2.5, min(8, float(s.get('seconds') or 4))), 'factor': max(.6, min(1.6, float(s.get('distance_factor') or 1))), 'note': str(s.get('note', ''))[:80], 'state': 'waiting'})
        if not shots:
            raise ValueError('I could not plan that. Try describing it another way.')
        self.film = {'title': str(answer.get('title', 'Untitled'))[:40], 'subtitle': str(answer.get('subtitle', ''))[:60], 'look': answer.get('look') if answer.get('look') in media.LOOKS else 'clean',
                     'target': str(answer.get('target') or 'person')[:60], 'shots': shots[:5], 'phase': 'planned', 'at': 0, 'idea': idea[:200]}
        self.tell_film()
        names = ', '.join(SHOTS[s['kind']][0].lower() for s in self.film['shots'])
        return f'"{self.film["title"]}". {names}. Press Shoot when you are ready.'

    @action('Shoots the planned film. Only the person can start it.', claude=False)
    def film_start(self):
        if not self.film or self.film['phase'] not in ('planned', 'done'):
            raise ValueError('Plan a film first.')
        if self.pilot.link.telemetry().state != 'flying':
            raise ValueError('Take off first.')
        self.job('film', self._film())
        return 'Places, everyone.'

    async def _film(self):
        film, clips = self.film, []
        film.update(phase='shooting', file=None)
        for s in film['shots']:
            s['state'] = 'waiting'
        try:
            for i, s in enumerate(film['shots']):
                film['at'], s['state'] = i, 'now'
                self.tell_film()
                if s['note']:
                    self.speak(f'Shot {i + 1}. {s["note"]}.')
                await asyncio.sleep(1.2)
                for attempt in range(3):        # people wander off while they get ready
                    if self.vision.target() is not None:
                        break
                    await self.lock_on(film['target'] if attempt < 2 else 'person')
                    await asyncio.sleep(.3)
                else:
                    raise ValueError(f'I cannot see {film["target"]}. Get them in the picture and start again.')
                near = self.vision.distance(self.pilot.link.telemetry()) or 5
                room = near * s['factor']
                program = Shot(s['kind'], self.vision, travel=room, climb=max(1.2, room * .5), speed=max(1., min(3., room / 2.5)), seconds=s['seconds'] + 1 if s['kind'] == 'follow' else None)
                self.pilot.run(program)
                self.recorder.start('take')
                await self.finish(program, 70)
                path = await asyncio.to_thread(self.recorder.stop)
                good = program.result in ('finished', 'timeout', 'blocked', 'lost_target')
                s['state'] = 'done' if program.result == 'finished' else 'short'
                if path and good:
                    clips.append((path, s['seconds']))
                if not good:
                    film['phase'] = 'planned'
                    return
                if s['kind'] in ('dronie', 'helix', 'rocket', 'reveal') and i + 1 < len(film['shots']):   # back to where the shot began
                    down = program.climb
                    await self.finish(self.pilot.run(Move(forward=program.travel * .8 if s['kind'] == 'dronie' else 0, up=-down, title='Back to the mark')), 40)
            film['phase'] = 'cutting'
            self.tell_film()
            track = self.track
            path, seconds = await asyncio.to_thread(media.cut_film, clips, film['title'], film['subtitle'], film['look'], track and track['path'], track and track['beats'])
            film.update(phase='done', file=path.name)
            self.hub.emit('media', name=path.name)
            self.speak(f'That\'s a wrap. Your film is {seconds:.0f} seconds long.')
        finally:
            if self.recorder.active:
                await asyncio.to_thread(self.recorder.stop)
            if film['phase'] in ('shooting', 'cutting'):
                film['phase'] = 'planned'
            self.tell_film()

    @action('Cuts chosen clips from the library into one film.', claude=False, clips='text: file names separated by commas', title='text: title', look=list(media.LOOKS), required=('clips',))
    async def film_cut(self, clips, title='', look='clean'):
        chosen = [media.safe_name(n.strip()) for n in clips.split(',') if n.strip()][:12]
        t = self.track
        path, seconds = await asyncio.to_thread(media.cut_film, [(p, 5) for p in chosen], title, '', look, t and t['path'], t and t['beats'])
        self.hub.emit('media', name=path.name)
        return f'Your film is ready: {seconds:.0f} seconds.'

    # --------------------------------------------------------------- music
    def track_public(self):
        return self.track and {k: self.track[k] for k in ('name', 'bpm')} | {'beats': len(self.track['beats'])}

    async def set_track(self, path, name):
        beats, energy, bpm = await asyncio.to_thread(media.find_beats, path)
        self.track = {'path': path, 'name': name[:80], 'beats': beats, 'energy': energy, 'bpm': bpm}
        self.hub.emit('track', track=self.track_public())

    @action('Dances in the air to the loaded song. The page plays the music.', seconds='number: how long')
    async def dance(self, seconds=40):
        if not self.track:
            raise ValueError('Add a song first, in the Film panel.')
        if self.pilot.link.telemetry().state != 'flying':
            raise ValueError('Take off first.')
        started = time.monotonic() + 1.2
        self.hub.emit('music', play=True, at=time.time() + 1.2, seconds=seconds)
        beats = [b for b in self.track['beats'] if b <= seconds]
        program = self.pilot.run(Dance(beats, started, self.track['energy']))
        result = await self.finish(program, seconds + 5)
        self.hub.emit('music', play=False)
        return result

    # ------------------------------------------------------ build reaction
    @action('Films a reaction and comments on it. Used by "wingman watch" when a command fails or finally works.', claude=False, event=['failed', 'passed'], detail='text: what happened', required=('event',))
    async def reaction(self, event, detail=''):
        image = self.image()
        started = not self.recorder.active
        if started:
            self.recorder.start('reaction')
        try:
            await asyncio.sleep(1.5)
            answer = await self.eyes.ask(f'A programmer\'s command just {event}: "{detail[:200]}". Their webcam or drone shows this. Answer {{"line": "one dry, kind, funny spoken sentence about the moment, at most 22 words"}}', [self.image()])
            line = str(answer.get('line', ''))[:240] or 'We do not talk about this one.'
            self.speak(line)
            await asyncio.sleep(3)
        finally:
            if started:
                path = await asyncio.to_thread(self.recorder.stop)
                if path:
                    path.with_suffix('.txt').write_text(f'{detail[:100]} {event}. {line if "line" in locals() else ""}')
        return line

    # ------------------------------------------------------------ settings
    def change(self, changes):
        values = self.settings.update(changes)
        self.hub.emit('settings', settings=values)
        return values
