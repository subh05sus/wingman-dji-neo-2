"""Offline checks: no Bluetooth, no Wi-Fi changes, no aircraft."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import neo2_bridge as bridge
from neo2_control.ble_bootstrap import WifiCredentials


def hevc():
    return subprocess.run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=1280x720:r=30', '-frames:v', '60',
        '-pix_fmt', 'yuv420p', '-c:v', 'libx265', '-preset', 'ultrafast', '-tune', 'zerolatency', '-x265-params',
        'keyint=15:repeat-headers=1:log-level=none', '-f', 'hevc', '-'], stdout=subprocess.PIPE, check=True).stdout


def bridge_hash(device_id):
    from neo2_control.wlm_query import _peer_hash
    return _peer_hash(device_id)


class Collector:
    """The app's side of the video socket."""
    def __init__(self):
        self.folder = tempfile.mkdtemp()
        self.path = os.path.join(self.folder, 'v')
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(self.path)
        self.server.listen(1)
        self.data = b''
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        client, _ = self.server.accept()
        while chunk := client.recv(65536):
            self.data += chunk
        client.close()

    def finish(self):
        self.thread.join(5)
        self.server.close()
        shutil.rmtree(self.folder)
        return self.data


def frames(data):
    out = subprocess.run(['ffprobe', '-v', 'error', '-f', 'hevc', '-count_frames', '-show_entries', 'stream=nb_read_frames',
                          '-of', 'csv=p=0', '-'], input=data, stdout=subprocess.PIPE).stdout
    return int(out.split()[0])


class BridgeTests(unittest.TestCase):
    def test_stream_reaches_the_app_intact(self):
        app = Collector()
        bridge.SocketVideo.target = app.path
        video, data = bridge.SocketVideo('unused'), hevc()
        video.__enter__()
        for at in range(0, len(data), 1111):
            self.assertTrue(video.feed(data[at:at + 1111]))
        self.assertTrue(video.close()['cleanup_verified'])
        self.assertGreaterEqual(frames(app.finish()), 59)

    def test_frame_rate_change_does_not_restart_the_decoder(self):
        # Parameter sets recorded from the real Neo 2: 30, then 15 frames per second.
        fast = [bytes.fromhex(x) for x in ('40010c01ffff21600000030000030000030000030096ac0c0000030004000003007940',
                '42010121600000030000030000030000030096a00280802d1ffaeedc9ae5d4d404040410000003001000000301e080', '4401c17312240890')]
        slow = [fast[0][:-2] + bytes.fromhex('3d40'), fast[1][:-3] + bytes.fromhex('f080'), fast[2]]
        idr, frame = bytes.fromhex('2801aabbcc'), bytes.fromhex('0201ddeeff')
        join = lambda units: b''.join(b'\0\0\0\1' + u for u in units)
        stream = bridge.CameraStream()
        out = stream.feed(join(fast + [idr, frame] + slow + [frame, frame, idr, frame, frame]))
        self.assertEqual(out, join(fast + [idr, frame, frame, frame] + slow + [idr, frame]))  # the last unit is still open
        self.assertEqual(stream.deferred_sets, 3)

    def test_slow_app_is_reported_not_buffered_forever(self):
        app = Collector()
        bridge.SocketVideo.target = app.path
        video = bridge.SocketVideo('unused')
        video.__enter__()
        video.hevc_filter.feed = lambda d: time.sleep(1) or b''
        results = [video.feed(bytes(65536)) for _ in range(80)]
        self.assertFalse(results[-1])
        self.assertEqual(video.snapshot()['error'], 'video_input_queue_full')
        video.close()
        app.finish()

    def test_whole_session_with_a_simulated_aircraft(self):
        events, app, data = [], Collector(), hevc()
        original, bridge.emit = bridge.emit, lambda event, **d: events.append((event, d))
        ready, bridge.aircraft_ipv4_ready = bridge.aircraft_ipv4_ready, lambda interface: True
        opened, bridge.local_network_open = bridge.local_network_open, lambda host, **_: True
        private = tempfile.mkdtemp()

        async def ble(*, credentials_path, while_connected, event_sink, **_):
            event_sink('verification_requested')
            await asyncio.sleep(.4)
            event_sink('verification_push')
            WifiCredentials(b'\1' * 6, b'DJI-NEO2-TEST', b'secret-pass').save_new(credentials_path)
            await while_connected()
            event_sink('ble_cleanup_result', cleanup_verified=True)

            class Result:
                connection_cleanup_verified, state, reason = True, 'complete', 'done'
                def as_dict(self):
                    return {}
            return Result()

        def session(*, hls_directory, video_cleanup_sink, network_guard=None, **_):
            with_video = bridge.SocketVideo(hls_directory)
            with_video.__enter__()
            for at in range(0, len(data), 1400):
                with_video.feed(data[at:at + 1400])
            video_cleanup_sink(with_video.close())

            class Result:
                state, reason = 'closed', 'requested'
                def as_dict(self):
                    return {}
            return Result()

        try:
            options = type('O', (), {'private': private, 'interface': 'en0', 'scan_seconds': 1})
            b = bridge.Bridge(options)
            b._session = session
            console_class = bridge.CameraConsole
            bridge.CameraConsole = lambda config, **k: console_class(config, ble_runner=ble, **k)
            b.handle({'command': 'connect', 'id': '02:00:00:00:00:01', 'socket': app.path})
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline and not any(e == 'join_wifi' for e, _ in events):
                time.sleep(.05)
            b.handle({'command': 'wifi_joined'})
            while time.monotonic() < deadline and not any(e == 'ended' for e, _ in events):
                time.sleep(.05)
        finally:
            bridge.emit, bridge.aircraft_ipv4_ready, bridge.CameraConsole = original, ready, console_class
            bridge.local_network_open = opened
            shutil.rmtree(private)
        names = [e for e, _ in events]
        self.assertIn(('confirm', {'pending': True}), events)
        self.assertIn('wifi_ready', names)
        self.assertEqual(events[-1], ('ended', {'error': None}))
        self.assertGreaterEqual(frames(app.finish()), 59)
        self.assertFalse(b.sessions.exists(), 'the aircraft password must not stay on disk')

    def test_control_is_asked_for_until_the_aircraft_answers(self):
        """The first three questions stay unanswered; the package alone would never ask again."""
        from neo2_control.identity import WlmIdentity
        from neo2_control.wlm_discovery import WlmBeacon
        body = bytearray(55)
        body[0], body[1:4], body[4:24] = 5, bytes((0, 0, 36)), b'TESTNEO2'.ljust(20, b'\0')
        body[24:27], body[49:51], body[51], body[52:54] = bytes((5, 4, 4)), b'\x07\0', 0x40, bytes((2, 1))
        asked = {}
        for kind in (bridge.neo_session.WlmWifiLink, bridge.PatientLink):
            count = iter(range(1, 60000))
            channel = bridge.DeckChannel()
            link = kind(WlmIdentity('test-client'), lambda: next(count), maximum_age=5, switch_wifi_service=True,
                        prepare_wifi=lambda modes: True, flight_channel=channel)
            now = 100.
            for _ in range(1200):
                now += .05
                link.on_beacon(WlmBeacon(bytes(body), bridge_hash(bytes(body[1:24])), 0xffffffff), now)
                sent = link.next_packet(now)
                if sent is not None:
                    link.sent(sent.kind, now)
            asked[kind] = link.queries_sent
        base, patient = asked.values()
        self.assertLessEqual(base, 3)
        self.assertGreater(patient, 12)

    def test_waits_for_the_local_network_permission(self):
        events, answers = [], [OSError(65, 'No route to host'), OSError(65, 'No route to host'), None]
        original, bridge.emit = bridge.emit, lambda event, **d: events.append((event, d))

        def send():
            answer = answers.pop(0)
            if answer:
                raise answer
        try:
            self.assertTrue(bridge.local_network_open('192.0.2.1', send=send))
            answers[:] = [OSError(65, 'No route to host')] * 9
            self.assertFalse(bridge.local_network_open('192.0.2.1', seconds=.6, send=send))
        finally:
            bridge.emit = original
        self.assertEqual([d['allowed'] for _, d in events], [False, True, False])  # reported once each
        self.assertEqual(events[0][1]['errno'], 65)

    def test_says_when_the_picture_stays_with_the_goggles(self):
        # Values from the first session with the real Neo 2, 24 December 2026.
        latest = {'wlm_mode_follow': {'modes': {'liveview': 'SDR_ONLY'}, 'service_switch': {'state': 'failed', 'reason': 'switch_timeout'}}}
        self.assertEqual(bridge.video_route(latest), {'liveview': 'SDR_ONLY', 'switch': 'failed', 'reason': 'switch_timeout', 'queries': 0, 'abilities': None, 'video_bytes': 0})
        self.assertEqual(bridge.video_route({})['switch'], None)

    def test_default_mode_cannot_send_camera_commands(self):
        config = bridge.CameraConfig('en0', 'a', 'b', preview_only=True)
        with self.assertRaisesRegex(RuntimeError, 'preview_only'):
            bridge.CameraConsole(config).command('photo', {})

    def test_process_speaks_json_and_exits_with_the_app(self):
        private = tempfile.mkdtemp()
        r = subprocess.run([sys.executable, bridge.__file__, '--private', private], input=b'garbage\n{"command":"x"}\n',
                           stdout=subprocess.PIPE, timeout=20)
        shutil.rmtree(private)
        self.assertEqual(json.loads(r.stdout.splitlines()[0]), {'event': 'ready'})
        self.assertEqual(r.returncode, 0)


if __name__ == '__main__':
    unittest.main()
