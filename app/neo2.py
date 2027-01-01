"""The real DJI Neo 2, through the bridge process in bridge/ (see bridge/neo2_bridge.py).

The bridge has its own safety rules and keeps them even if Wingman freezes: no stick message for 250 ms means
hover, no sign of life for 3 s means land, and when its input closes it lands before it lets go of the drone.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import replace
from pathlib import Path

import numpy as np

from .config import PRIVATE, ROOT
from .core import Telemetry, urgent
from .links import Link, from_gps

WARNINGS = {
    'battery_low': 'Drone battery is at 20%. Head back.', 'altitude_limit': 'Height limit reached.', 'far_from_home': 'The drone is over 60 m away. Wi-Fi may drop.',
    'aircraft_landing_itself': 'The drone is landing by itself. Press Stop to cancel.', 'aircraft_landing_battery': 'The drone is landing because its battery is empty.',
    'aircraft_landing_zone': 'The drone is landing because it is in a no-fly zone.', 'landing_stalled_descending_with_sticks': 'It ignored Land, so I am pushing it down.',
    'landing_needs_second_command': 'It hangs just above the ground. If it is clear below, press Land again.', 'landing_cancel_refused': 'The drone would not cancel its landing.',
    'already_on_ground': 'Already on the ground.', 'takeoff_refused': 'The drone refused to take off. Check the battery, propellers and no-fly zones.',
    'released_while_possibly_airborne': 'The link closed while the drone may still be flying. Watch it and use DJI Fly if needed.',
    'local_network_denied': 'macOS is blocking the local network. Allow your terminal app in System Settings, Privacy & Security, Local Network.',
}


def _run(arguments, text=None, timeout=20):
    try:
        done = subprocess.run(arguments, input=text, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return False, ''
    out = done.stdout + done.stderr
    return done.returncode == 0 and not any(w in out for w in ('Could not', 'Failed', 'Error')), out


def wifi_interface():
    _, out = _run(['/usr/sbin/networksetup', '-listallhardwareports'])
    found = re.search(r'Hardware Port: Wi-Fi\s+Device: (\w+)', out)
    return found.group(1) if found else 'en0'


def network_check():
    """Joining the drone's Wi-Fi takes this Mac off your own, so Claude needs another way to the internet."""
    wifi = wifi_interface()
    _, out = _run(['/sbin/route', '-n', 'get', 'default'])
    found = re.search(r'interface: (\w+)', out)
    route = found.group(1) if found else None
    return {'wifi': wifi, 'internet': route, 'stays_online': bool(route and route != wifi)}


class Wifi:
    """Joins the drone's network and brings the old one back afterwards."""

    def __init__(self, interface):
        self.interface, self.joined = interface, None

    def join(self, name, password):
        self.joined = name
        for _ in range(4):
            # Through stdin, so the password never shows up in the process list.
            if _run(['/usr/sbin/networksetup', '-setairportnetwork', self.interface, name, '-'], password + '\n')[0]:
                return True
            time.sleep(1.5)
        return False

    def restore(self):
        if self.joined is None:
            return
        _run(['/usr/sbin/networksetup', '-removepreferredwirelessnetwork', self.interface, self.joined])
        self.joined = None
        _run(['/usr/sbin/networksetup', '-setairportpower', self.interface, 'off'])   # macOS then rejoins your usual network
        time.sleep(1)
        _run(['/usr/sbin/networksetup', '-setairportpower', self.interface, 'on'])


class Neo2Link(Link):
    kind, title, has_gps = 'neo2', 'DJI Neo 2', True
    SIZE = 1280, 720
    LIMITS = 600, 600, 400, 600     # the range that has been flown on a real Neo 2, of 1000

    def __init__(self, frames, hub, mode='view', bridge=None, wifi=None):
        super().__init__(frames, hub)
        if mode not in ('view', 'camera', 'fly'):
            raise ValueError('Unknown mode')
        self.mode, self.can_fly = mode, mode == 'fly'
        self.command_line = bridge or [sys.executable, '-B', '-W', 'ignore', str(ROOT / 'bridge' / 'neo2_bridge.py')]
        self.wifi = wifi or Wifi(wifi_interface())
        self.process = self.decoder = None
        self.write_lock = threading.Lock()
        self.now = Telemetry(state='connecting', message='Looking for your Neo 2 over Bluetooth…')
        self.home = None
        self.moved_at = None
        self.camera_angle = 0.
        self.folder = None
        self.connected = self.ended = False
        self.brake, self.brake_tries, self.trusted = None, 0, False

    # ------------------------------------------------------------- process
    def start(self):
        identity = PRIVATE / 'neo2'
        identity.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Its own process group: Ctrl-C in the terminal must not reach a bridge that may be flying.
        self.process = subprocess.Popen([*self.command_line, '--private', str(identity), '--interface', self.wifi.interface],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        threading.Thread(target=self._read, name='neo2-events', daemon=True).start()
        threading.Thread(target=self._errors, name='neo2-errors', daemon=True).start()
        self._send(command='scan')

    def _errors(self):
        tail = []
        for line in self.process.stderr:
            tail = (tail + [line.strip()])[-4:]
        if tail and not self.connected and not self.closing.is_set():
            if any('bluetooth' in line.lower() or 'not authorized' in line.lower() for line in tail):
                self._fail('Bluetooth is not allowed. Turn it on for your terminal app in System Settings, Privacy & Security, Bluetooth.')

    def _send(self, **message):
        with self.write_lock:
            try:
                self.process.stdin.write(json.dumps(message) + '\n')
                self.process.stdin.flush()
            except (OSError, ValueError, AttributeError):
                pass

    def _say(self, text, **changes):
        with self.lock:
            self.now = replace(self.now, message=text, **changes)
        self.hub.emit('link', message=text)

    def _fail(self, text):
        self._say(text, state='offline')
        self.hub.warn(text)

    def _read(self):
        for line in self.process.stdout:
            try:
                event = json.loads(line)
                self._handle(event.pop('event', ''), event)
            except Exception as error:
                self.hub.warn(f'Neo 2 link: {error}')
        self._finished()

    def _finished(self):
        if self.ended:
            return
        self.ended = True
        self._close_video()
        self.wifi.restore()
        with self.lock:
            self.now = replace(self.now, state='offline', airborne=False, message=self.now.message if not self.connected else 'Disconnected.')
        self.hub.emit('link', message=self.now.message)

    def choose(self, identifier):
        self._open_video()
        self._say('Found it. Connecting…')
        self._send(command='connect', id=identifier, socket=str(self.folder / 'v'), mode=self.mode, profile='outdoor')      # the bridge's own limits: 30 m high, 60 m away, 15 minutes

    # -------------------------------------------------------------- events
    def _handle(self, event, m):
        if event == 'devices':
            found = m.get('devices') or []
            if len(found) == 1:
                self.choose(found[0]['id'])
            elif found:
                self.hub.emit('choose_drone', devices=found)
            else:
                self._fail('No Neo 2 found. Turn it on, close DJI Fly, and try again.')
        elif event == 'confirm':
            if m.get('pending'):
                self._say('Hold the drone\'s power button for 3 seconds to approve this Mac.')
                self.hub.emit('say', text='Hold the power button on the drone for three seconds.', who='wingman')
        elif event == 'join_wifi':
            self._say('Joining the drone\'s Wi-Fi…')
            threading.Thread(target=self._join, args=(m['ssid'], m['password']), daemon=True).start()
        elif event == 'wifi_ready':
            self._say('On the drone\'s Wi-Fi. Waiting for the picture…')
        elif event == 'state' and m.get('state') == 'connected' and not self.connected:
            self.connected = True
            self._say('Connected.', **({} if self.mode == 'fly' else {'state': 'watching'}))
        elif event == 'telemetry':
            self._telemetry(m)
        elif event == 'flight':
            with self.lock:
                was = self.now.airborne
                self.now = replace(self.now, state=m.get('state', 'offline'), airborne=bool(m.get('airborne')), flight_seconds=m.get('flight_seconds') or 0.)
                if self.now.airborne and not was:
                    self.home, self.moved_at = self._fix(), None
                    self.now = replace(self.now, x=0., y=0.)
            if self.mode == 'fly':
                if m.get('airborne'):
                    self.brake_tries = 0
                elif m.get('state') == 'ready' and self.brake_tries == 0:     # before the first take-off, and again after every landing
                    self._check_brake()
        elif event == 'avoidance_result':
            result = m.get('result')
            if result == 'on':
                self._brake('on')
            elif self.brake_tries < 3:
                self._check_brake()
            else:
                self._brake('off' if result == 'off' else 'unknown')
                self.hub.warn(self.problem() or '')
        elif event == 'video_route' and m.get('switch') == 'failed' and not m.get('video_bytes'):
            self.hub.warn('The drone is not sending its picture to Wi-Fi. Turn the goggles and controller off, restart the drone, and reconnect.')
        elif event == 'local_network' and m.get('allowed') is False and m.get('lasting'):
            self.hub.warn(WARNINGS['local_network_denied'])
        elif event in ('flight_warning', 'error'):
            code = m.get('code') or m.get('reason') or '?'
            self.hub.warn(WARNINGS.get(code, f'Drone: {code.replace("_", " ")}'))
        elif event == 'ended':
            if m.get('error'):
                self._fail(WARNINGS.get(m['error'], f'The connection ended: {m["error"].replace("_", " ")}'))
            threading.Thread(target=self._finished, daemon=True).start()

    # -------------------------------------------------------------- safety
    def _brake(self, value):
        self.brake = value
        with self.lock:
            self.now = replace(self.now, braking=value)

    def _check_brake(self):
        """Switches the drone's own obstacle braking on and reads it back. Wingman has no way to switch it off."""
        self.brake_tries += 1
        self._brake('checking')
        self._send(command='flight', action='avoidance', enabled=True)

    def problem(self):
        if self.brake in (None, 'checking'):
            return 'Checking the obstacle braking. One moment.'
        if self.brake == 'off':
            return 'Obstacle braking is off and did not switch on. Turn it on in DJI Fly, then reconnect.'
        if self.brake == 'unknown' and not self.trusted:
            return 'The drone did not confirm its obstacle braking. Check in DJI Fly that it is on, then confirm it here.'
        if (self.telemetry().battery or 0) < 25:
            return 'The battery is below 25%. Charge it first.'
        return None

    def trust_brake(self):
        """A person has checked the setting in DJI Fly. Only accepted when the drone gave no answer, never when it said off."""
        if self.brake != 'unknown':
            raise ValueError('There is nothing to confirm.')
        self.trusted = True

    def _join(self, name, password):
        if not self.wifi.join(name, password):
            self._say(f'Could not join by itself. Choose "{name}" in the Wi-Fi menu.')
        self._send(command='wifi_joined')   # the bridge checks the address itself

    def _fix(self):
        t = self.now
        return (t.latitude, t.longitude) if t.latitude and (t.satellites or 0) >= 10 else None

    def _telemetry(self, m):
        now = time.monotonic()
        with self.lock:
            t = self.now
            north, east, down = (m.get('velocity') or (0., 0., 0.))
            changes = {k: m[k] for k in ('battery', 'altitude', 'speed', 'yaw', 'pitch', 'roll', 'satellites', 'latitude', 'longitude') if k in m}
            x, y = t.x, t.y
            if t.airborne and self.moved_at is not None:
                dt = min(.5, now - self.moved_at)
                x, y = x + east * dt, y + north * dt
                lat, lon = changes.get('latitude'), changes.get('longitude')
                if self.home and lat and (changes.get('satellites') or 0) >= 10:    # GPS slowly pulls the estimate straight
                    gx, gy = from_gps(lat, lon, self.home)
                    k = min(1, dt * .4)
                    x, y = x + (gx - x) * k, y + (gy - y) * k
            self.moved_at = now
            self.now = replace(t, **changes, vx=east, vy=north, vz=-down, x=x, y=y, gimbal=self.camera_angle, recording=bool(m.get('recording')), at=now)

    # --------------------------------------------------------------- video
    def _open_video(self):
        self._close_video()
        self.folder = Path(tempfile.mkdtemp(prefix='wm-', dir='/tmp'))
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(self.folder / 'v'))
        listener.listen(1)
        self.listener = listener
        threading.Thread(target=self._video, args=(listener,), name='neo2-video', daemon=True).start()

    def _close_video(self):
        if self.folder:
            try:
                self.listener.close()
            finally:
                shutil.rmtree(self.folder, ignore_errors=True)
                self.folder = None
        if self.decoder:
            self.decoder.terminate()
            self.decoder = None

    def _video(self, listener):
        try:
            client, _ = listener.accept()
        except OSError:
            return
        w, h = self.SIZE
        self.decoder = decoder = subprocess.Popen(
            ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-fflags', 'nobuffer', '-flags', 'low_delay', '-probesize', '65536', '-analyzeduration', '0',
             '-hwaccel', 'videotoolbox', '-f', 'hevc', '-i', 'pipe:0', '-an', '-vf', f'scale={w}:{h}', '-fps_mode', 'passthrough', '-pix_fmt', 'bgr24', '-f', 'rawvideo', 'pipe:1'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

        def pictures():
            urgent()
            size = w * h * 3
            while len(data := decoder.stdout.read(size)) == size:
                t = self.telemetry()
                pose = (t.x, t.y, t.altitude or 0., t.yaw or 0., t.gimbal)
                self.frames.put(np.frombuffer(data, np.uint8).reshape(h, w, 3), pose=pose)
        threading.Thread(target=pictures, name='neo2-pictures', daemon=True).start()
        try:
            while chunk := client.recv(262144):
                decoder.stdin.write(chunk)
                decoder.stdin.flush()
        except OSError:
            pass
        finally:
            client.close()
            try:
                decoder.stdin.close()
            except OSError:
                pass

    # -------------------------------------------------------------- flight
    def telemetry(self):
        with self.lock:
            return self.now

    def alive(self):
        self._send(command='alive')

    def sticks(self, *values):
        self._send(command='sticks', channels=[round(v * limit) for v, limit in zip(values, self.LIMITS)])

    def takeoff(self):
        self._send(command='flight', action='takeoff', confirmed=True)

    def land(self): self._send(command='flight', action='land')
    def force_land(self): self._send(command='flight', action='force_land')
    def stop(self): self._send(command='flight', action='stop')

    def gimbal(self, pitch):
        self.camera_angle = max(-90., min(0., float(pitch)))
        self._send(command='camera', action='pitch', parameters={'degrees': self.camera_angle})

    def photo(self): self._send(command='camera', action='photo')
    def record(self, on): self._send(command='camera', action='record' if on else 'stop_record')

    def close(self):
        """Closes the bridge's input. It lands first if it has to, then restores your Wi-Fi."""
        super().close()
        if self.process and self.process.poll() is None:
            self._send(command='disconnect')
            with self.write_lock:
                try:
                    self.process.stdin.close()
                except OSError:
                    pass
