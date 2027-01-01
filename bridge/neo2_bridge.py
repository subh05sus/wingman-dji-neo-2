#!/usr/bin/env python3
"""farchonDrone's helper for the DJI Neo 2 Wi-Fi link.

The app talks to it over stdin/stdout with one JSON object per line and
receives the camera's HEVC stream on a private Unix socket. The protocol work
is done by the MIT-licensed neo2_control package next to this file; only its
video consumer is replaced, so nothing is decoded or re-encoded in Python.

Three modes, chosen at connect time:
  view    registration, credential reads and live-view selection only; the
          package's preview policy rejects every other packet
  camera  view, plus gimbal, photo and on-board recording
  fly     camera, plus take-off, landing and sticks through FlightDeck
Firmware commands do not exist here.
"""
import argparse
import asyncio
from collections import deque
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from flight_deck import DeckChannel, FlightDeck
from neo2_control import camera as neo_camera
from neo2_control import session as neo_session
from neo2_control.ble import DJI_CANDIDATE_SERVICE, scan_sync
from neo2_control.camera_console import CameraConfig, CameraConsole
from neo2_control.duml_stream import DumlStreamDecoder
from neo2_control.hevc import HevcAnnexBFilter
from neo2_control.macos_wifi import aircraft_ipv4_ready
from neo2_control.wifi_link import DRONE_HOST

_out = threading.Lock()


def emit(event, **detail):
    with _out:
        sys.stdout.write(json.dumps({'event': event, **detail}) + '\n')
        sys.stdout.flush()


class CameraStream(HevcAnnexBFilter):
    """Applies new parameter sets only where a decoder can take them: at a key frame.

    The Neo 2 lowers its frame rate in dim light (30 to 15) and announces it
    with fresh VPS/SPS/PPS between two ordinary frames. Only the clock differs,
    but a decoder starts over, loses its reference picture and shows grey until
    a key frame that may never come.
    """

    def __init__(self):
        super().__init__(wait_for_bootstrap=True, strip_sei=True)
        self.waiting = {}
        self.deferred_sets = 0

    def _unit(self, raw, prefix_length):
        ready = self.bootstrap_ready
        out = super()._unit(raw, prefix_length)
        if not ready or not out:
            return out
        kind = (raw[prefix_length] >> 1) & 63
        if kind in (32, 33, 34):
            self.waiting[kind] = raw
            self.deferred_sets += 1
            return b''
        if 16 <= kind <= 23 and self.waiting:
            out = b''.join(self.waiting[k] for k in sorted(self.waiting)) + out
            self.waiting.clear()
        return out


class SocketVideo:
    """Same interface as neo2_control.video.HlsVideo, but forwards the stream."""
    target = None
    maximum = 4 * 1024 * 1024

    def __init__(self, directory, **_):
        self.hevc_filter = CameraStream()
        self.queue, self.queued = deque(), 0
        self.condition = threading.Condition()
        self.input_bytes = self.sent_bytes = 0
        self.last = self.error = None
        self.closing = False
        self.thread = None

    def __enter__(self):
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.connect(self.target)
        self.thread = threading.Thread(target=self._run, name='farchon-video', daemon=True)
        self.thread.start()
        return self

    def feed(self, data):
        with self.condition:
            if self.error or self.closing:
                return False
            self.input_bytes += len(data)
            if self.queued + len(data) > self.maximum:
                self.error = 'video_input_queue_full'
                self.condition.notify()
                return False
            self.queue.append(data)
            self.queued += len(data)
            self.condition.notify()
        return True

    def _run(self):
        try:
            while True:
                with self.condition:
                    while not self.queue and not self.closing and not self.error:
                        self.condition.wait(.5)
                    if self.error or (self.closing and not self.queue):
                        return
                    data = self.queue.popleft()
                    self.queued -= len(data)
                filtered = self.hevc_filter.feed(data)
                if filtered:
                    self.socket.sendall(filtered)
                    self.sent_bytes += len(filtered)
                    self.last = time.monotonic()
        except (OSError, ValueError) as error:
            self.error = self.error or type(error).__name__

    def close(self):
        with self.condition:
            self.closing = True
            self.condition.notify()
        if self.thread is not None:
            self.thread.join(3)
        self.socket.close()
        return self.snapshot()

    def snapshot(self, now=None):
        now = time.monotonic() if now is None else now
        return {'enabled': True, 'input_bytes': self.input_bytes, 'sent_bytes': self.sent_bytes, 'error': self.error,
                'cleanup_verified': self.thread is None or not self.thread.is_alive(),
                'live': self.last is not None and now - self.last < 2}


class NullRecorder:
    """The package journals every raw UDP packet; here that is optional (--packets).

    The Bluetooth exchange, which carries the Wi-Fi password, never comes through here.
    """
    target = None

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def record(self, *, direction, raw, note='', **_):
        if self.target is not None:
            self.target.write(json.dumps({'time': time.time(), 'dir': direction, 'size': len(raw), 'note': note,
                                          'hex': raw.hex()}, separators=(',', ':')) + '\n')


def local_network_open(host, *, seconds=60, stop=lambda: False, send=None):
    """Waits until macOS lets this app reach devices on the local network.

    The first packet makes macOS ask the user; until they allow it every send
    fails with "no route to host", which would end a session at once. One byte
    to the discard port is enough and means nothing to the receiver.
    """
    def one_byte():
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.sendto(b'\0', (host, 9))
    started = time.monotonic()
    deadline, reported = started + seconds, None
    while True:
        try:
            (send or one_byte)()
            emit('local_network', allowed=True, host=host)
            return True
        except OSError as error:
            # A fresh Wi-Fi link refuses the first packets too; only a lasting refusal is worth a warning.
            lasting = time.monotonic() - started >= 3
            if (error.errno, lasting) != reported:
                reported = error.errno, lasting
                emit('local_network', allowed=False, lasting=lasting, host=host, errno=error.errno, message=error.strerror)
        if stop() or time.monotonic() >= deadline:
            return False
        time.sleep(.5)


def router(interface):
    result = subprocess.run(['/usr/sbin/ipconfig', 'getoption', interface, 'router'], capture_output=True, text=True, timeout=2)
    return result.stdout.strip() or None


class AppWifiLink:
    """The app joins the aircraft's network; this waits for it and keeps checking."""
    joined = threading.Event()

    def __init__(self, credentials, interface, *, stop_event=None):
        self.credentials, self.interface, self.stop_event = credentials, interface, stop_event
        self.checked = None
        self.stopping = threading.Event()
        self.thread = None

    async def __aenter__(self):
        self.joined.clear()
        emit('join_wifi', ssid=self.credentials.ssid.decode('utf-8'),
             password=self.credentials.passphrase.decode('utf-8'))
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if self.stop_event is not None and self.stop_event.is_set():
                raise asyncio.CancelledError
            if self.joined.is_set() and await asyncio.to_thread(aircraft_ipv4_ready, self.interface):
                stopped = self.stop_event.is_set if self.stop_event is not None else lambda: False
                if not await asyncio.to_thread(local_network_open, DRONE_HOST, stop=stopped):
                    raise RuntimeError('local_network_denied')
                self.checked = time.monotonic()
                self.thread = threading.Thread(target=self._watch, name='farchon-wifi', daemon=True)
                self.thread.start()
                emit('wifi_ready')
                return self
            await asyncio.sleep(.25)
        raise RuntimeError('manually_join_aircraft_wifi_before_session')

    def _watch(self):
        while not self.stopping.wait(.5):
            started = time.monotonic()
            if aircraft_ipv4_ready(self.interface):
                self.checked = started

    async def __aexit__(self, *args):
        self.stopping.set()
        if self.thread is not None:
            await asyncio.to_thread(self.thread.join, 5)

    def ready(self):
        return self.checked is not None and time.monotonic() - self.checked <= 3

    def snapshot(self):
        return {'cleanup_verified': self.thread is None or not self.thread.is_alive()}


def _valid(field):
    return field.get('value') if isinstance(field, dict) and field.get('valid') else None


def telemetry(latest, camera):
    result = {}
    fields = (latest.get('telemetry') or {}).get('fields') or {}
    result['altitude'] = _valid(fields.get('altitude'))
    velocity = _valid(fields.get('velocity'))
    if velocity:
        result['speed'] = sum(v * v for v in velocity[:2]) ** .5
        result['velocity'] = list(velocity)
    attitude = _valid(fields.get('attitude'))
    if attitude:
        result['pitch'], result['roll'], result['yaw'] = attitude
    result['satellites'] = _valid(fields.get('satellite_count'))
    location = _valid(fields.get('location'))
    if location:
        result['latitude'], result['longitude'] = location
    for sample in (latest.get('battery') or {}).get('observations') or []:
        if sample.get('fresh'):
            result['battery'] = _valid(sample['fields'].get('percent'))
            result['voltage'] = _valid(sample['fields'].get('voltage'))
    result['recording'] = camera.get('recording')
    result['camera_ready'] = camera.get('ready') is True
    return {k: v for k, v in result.items() if v is not None}


def video_route(latest):
    """Which radio the aircraft sends its picture to, and whether it accepted Wi-Fi."""
    follow = latest.get('wlm_mode_follow') or {}
    switch = follow.get('service_switch') or {}
    return {'liveview': (follow.get('modes') or {}).get('liveview'), 'switch': switch.get('state'), 'reason': switch.get('reason'),
            'queries': follow.get('capability_queries_sent') or 0, 'abilities': (follow.get('capability_read') or {}).get('state'),
            'video_bytes': (latest.get('video') or {}).get('input_bytes') or 0}


class PatientLink(neo_session.WlmWifiLink):
    """Keeps asking until the aircraft hands over control.

    The package asks for the aircraft's abilities three times and then stays silent for the rest of the
    session: picture, but no take-off (24 December 2026, 19:10). Real sessions often ignore the first
    question. Only the package's own measured packets are repeated, nothing new is sent.
    """
    QUERIES, SWITCHES = 60, 4

    def __init__(self, *arguments, **options):
        super().__init__(*arguments, **options)
        if self.flight_channel is not None or self.camera_channel is not None:
            self.query_attempt_limit = self.QUERIES
            # The slowest recorded answer took 2.06 s.
            self.query_timeout = min(2.5, self.maximum_age)
        self.switches_failed, self.switch_retry_at = 0, None
        self.settings = DumlStreamDecoder()

    def feed(self, data, now):
        super().feed(data, now)
        channel = self.flight_channel
        if getattr(channel, 'avoidance', None) is None or channel.avoidance.current is None or not isinstance(data, bytes):
            return
        # Answers about settings may come straight from the flight controller; the package drops those.
        for offset in range(0, len(data), 1024):
            for packet, _ in self.settings.feed(data[offset:offset + 1024]):
                if packet.cmd_set == 3 and packet.cmd_id in (0xf8, 0xf9):
                    channel.receive(packet, now)

    def _start_switch(self):
        switch = self.service_switch
        if switch is not None and switch.state == 'failed' and not switch.committed and self.switches_failed < self.SWITCHES:
            if self.switch_retry_at is None:
                self.switch_retry_at = self.last_time + 1.5
            elif self.last_time >= self.switch_retry_at:
                self.switches_failed += 1
                self.service_switch = self.switch_retry_at = None
        super()._start_switch()


class Bridge:
    def __init__(self, options):
        self.options = options
        self.console = self.deck = None

    def scan(self):
        # Ask for the local network permission now, while the Mac is still on its usual Wi-Fi.
        try:
            gateway = router(self.options.interface)
        except (OSError, subprocess.SubprocessError):
            gateway = None
        if gateway:
            local_network_open(gateway, seconds=getattr(self.options, 'permission_seconds', 45))
        found = [{'id': d.address, 'name': d.name} for d in scan_sync(self.options.scan_seconds)
                 if re.search(r'NEO[ _-]?2', (d.name or '').upper()) and DJI_CANDIDATE_SERVICE in d.service_uuids]
        emit('devices', devices=found)

    def connect(self, message):
        if self.console is not None and self.console.thread is not None and self.console.thread.is_alive():
            return emit('error', reason='camera_session_already_running')
        private = Path(self.options.private)
        private.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.sessions = Path(tempfile.mkdtemp(prefix='farchon-neo2-'))
        mode = message.get('mode', 'view')
        if mode not in ('view', 'camera', 'fly'):
            raise ValueError('unknown_mode')
        controls = mode != 'view'
        config = CameraConfig(self.options.interface, private / 'wlm-identity.json', private / 'ble-identity.json',
                              ble_address=message['id'], duration=600, capture_directory=self.sessions,
                              preview_only=not controls, startup_keyframe_refresh=not controls)
        # The package caps one session at 11 minutes for bench trials; a full
        # battery lasts longer. Everything else about the session is unchanged.
        object.__setattr__(config, 'duration', 3600)
        SocketVideo.target = message['socket']
        # manual_macos_wifi would demand Location access for this process; the
        # app performs and verifies the join itself instead.
        self.console = CameraConsole(config, wifi_factory=AppWifiLink, route_guard=lambda *a, **k: None,
                                     session_runner=self._session)
        self.deck = None
        if mode == 'fly':
            self.deck = FlightDeck(DeckChannel(), emit)
            self.deck.set_profile(message.get('profile', 'free'))
            self.deck.start()
        original = self.console._ble_event

        def ble_event(name, *, generation=None, **detail):
            # Names, stages and counters only; payloads stay inside the package.
            emit('ble', step=name, **{k: v for k, v in detail.items() if isinstance(v, (str, int, float, bool)) and k != 'raw'})
            original(name, generation=generation, **detail)
        self.console._ble_event = ble_event
        self.console.connect()
        threading.Thread(target=self._report, args=(self.console, self.sessions), daemon=True).start()

    def _session(self, **arguments):
        if self.deck is not None:
            arguments['flight_channel'] = self.deck.channel
        return neo_session.run_session(**arguments)

    def _report(self, console, sessions):
        verification = route = None
        while True:
            alive = console.thread.is_alive()
            with console.lock:
                pending, state, error, latest = console.verification_pending, console.state, console.error, console.latest
            if pending != verification:
                verification = pending
                emit('confirm', pending=pending)
            emit('state', state=state, error=error)
            if latest:
                emit('telemetry', **telemetry(latest, console.channel.snapshot()))
                found = video_route(latest)
                shown = found['liveview'], found['switch'], found['video_bytes'] > 0, found['queries'], found['abilities']
                if shown != route:
                    route = shown
                    emit('video_route', **found)
            if self.deck is not None:
                emit('flight', **self.deck.status())
            if not alive:
                break
            time.sleep(.2)
        for name in ('ble-result.json', 'console-result.json', 'wifi-result.json'):
            for path in sessions.glob('*/' + name):
                try:
                    emit('result', file=name, value=json.loads(path.read_text()))
                except (OSError, ValueError):
                    pass
        # Holds the aircraft's Wi-Fi password, so it must not outlive the session.
        shutil.rmtree(sessions, ignore_errors=True)
        if self.deck is not None:
            self.deck.stopping.set()
        emit('ended', error=console.error)

    def handle(self, message):
        command = message.get('command')
        if command == 'scan':
            threading.Thread(target=self._guard, args=(self.scan,), daemon=True).start()
        elif command == 'connect':
            self.connect(message)
        elif command == 'wifi_joined':
            AppWifiLink.joined.set()
        elif command == 'disconnect' and self.console is not None:
            threading.Thread(target=self._guard, args=(self.release,), daemon=True).start()
        elif command == 'alive' and self.deck is not None:
            self.deck.alive()
        elif command == 'sticks' and self.deck is not None:
            self.deck.set_sticks(message['channels'])
        elif command == 'flight' and self.deck is not None:
            action = message.get('action')
            if action == 'takeoff':
                self.deck.takeoff(message.get('confirmed'))
            elif action == 'profile':
                self.deck.set_profile(message['profile'])
            elif action == 'fast':
                self.deck.set_fast(message.get('enabled'))
            elif action == 'avoidance':
                self.deck.set_avoidance(message.get('enabled'))
            elif action in ('land', 'force_land', 'stop'):
                getattr(self.deck, action)()
        elif command == 'camera' and self.console is not None:
            emit('camera_result', **self.console.command(message['action'], message.get('parameters', {})))

    def release(self):
        """Drops the link, but never while the aircraft may still be flying."""
        if self.deck is not None and not self.deck.shutdown():
            emit('flight_warning', code='released_while_possibly_airborne')
        self.console.disconnect()

    @staticmethod
    def _guard(action):
        try:
            action()
        except Exception as error:
            emit('error', reason=str(error) or type(error).__name__)

    def run(self):
        neo_session.HlsVideo = SocketVideo
        neo_session.WlmWifiLink = PatientLink
        neo_session.CaptureRecorder = NullRecorder
        if self.options.packets:
            NullRecorder.target = os.fdopen(os.open(self.options.packets, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600), 'w')
        neo_camera.PITCH_MINIMUM = -90  # The package limits first trials to -30.
        # A closed terminal or a killed app must not cut the link mid-flight:
        # stdin closes as well, and that path lands first.
        for name in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            signal.signal(name, signal.SIG_IGN)
        emit('ready')
        # When the app quits, stdin closes and the session is shut down cleanly.
        for line in sys.stdin:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            self._guard(lambda: self.handle(message))
        if self.console is not None and self.console.thread is not None:
            self.release()
            self.console.thread.join(12)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--private', required=True, help='directory for this Mac\'s generated client identity')
    parser.add_argument('--interface', default='en0')
    parser.add_argument('--packets', help='append every raw UDP packet to this file')
    parser.add_argument('--scan-seconds', type=float, default=6)
    Bridge(parser.parse_args()).run()


if __name__ == '__main__':
    main()
