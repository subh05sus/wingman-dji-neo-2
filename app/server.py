"""The web side: the HUD on this Mac, the phone page, and the door for Claude Code.

This Mac's own pages are served on 127.0.0.1 only. The phone page is a second door on the local network that is closed
until you open it in the Phone panel, and it needs the secret from the QR code. Nothing is reachable from the internet.
"""
import asyncio
import hmac
import json
import os
import signal
import socket
import struct
import sys
import tempfile
import time
import webbrowser
from contextlib import suppress
from pathlib import Path

import cv2
import numpy as np
from aiohttp import WSMsgType, web

from . import media
from .brain import picture
from .config import DATA, PRIVATE, ROOT, token
from .core import urgent
from .links import WebcamLink
from .studio import ACTIONS, Wingman

PORT = int(os.environ.get('WINGMAN_PORT', 4817))
PHONE_PORT = PORT + 1
DIST = ROOT / 'web' / 'dist'
COOKIE = 'wingman'
# What a phone may do. Connecting, settings and deleting stay on the Mac.
PHONE = {'stop', 'land', 'takeoff', 'approve', 'decline', 'move', 'come_back', 'camera', 'lock_at', 'release', 'shot', 'photo', 'record', 'guard', 'narrate', 'hide_and_seek',
         'hunt_start', 'hunt_check', 'hunt_hint', 'hunt_skip', 'hunt_stop', 'scan_start', 'scan_finish', 'film_start', 'view', 'persona', 'look_around'}


def lan_address():
    if chosen := os.environ.get('WINGMAN_ADDRESS'):     # for example a Tailscale address; the phone page opens on this one only
        return chosen
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(('192.0.2.1', 9))     # nothing is sent; this only asks which address would be used
            return probe.getsockname()[0]
        except OSError:
            return None


def fail(text, status=400):
    return web.json_response({'error': text}, status=status)


@web.middleware
async def errors(request, handler):
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except (ValueError, KeyError, TypeError) as error:
        return fail(str(error) or 'That did not work.')


@web.middleware
async def this_mac_only(request, handler):
    """Stops other websites in your browser from steering Wingman: right Host, right Origin, and a secret for scripts."""
    host = request.headers.get('Host', '')
    if host not in (f'127.0.0.1:{PORT}', f'localhost:{PORT}'):
        return fail('Open Wingman at http://localhost:%d' % PORT, 403)
    origin = request.headers.get('Origin')
    if origin is not None and origin not in (f'http://{host}',) and not (os.environ.get('WINGMAN_DEV') and origin in ('http://localhost:5173', 'http://127.0.0.1:5173')):
        return fail('Not allowed.', 403)
    if origin is None and request.method != 'GET' and not secret_ok(request.headers.get('Authorization', '').removeprefix('Bearer ')):
        return fail('Not allowed.', 403)
    response = await handler(request)
    if not response.prepared:
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'DENY')
        response.headers.setdefault('Cross-Origin-Resource-Policy', 'same-origin')
    return response


def secret_ok(value):
    return hmac.compare_digest((value or '').encode(), token().encode())


class Server:
    def __init__(self):
        self.man = Wingman()
        self.pages = set()
        self.phone_runner = None
        self.phone_seen = 0.
        self.phone_events = []
        self.phone_number = 0

    # ---------------------------------------------------------- HUD socket
    async def socket(self, request):
        ws = web.WebSocketResponse(heartbeat=15, max_msg_size=12 << 20, compress=False)
        await ws.prepare(request)
        queue, loop = asyncio.Queue(600), asyncio.get_running_loop()
        latest = {}         # telemetry and boxes: only the newest matters
        wake = asyncio.Event()

        def put(event):
            if event['type'] == 'source':
                state['want'] = 'jpeg'      # until the page has loaded the new scene
            if event['type'] in ('vision', 'speaking'):
                latest[event['type']] = event
            elif not queue.full():
                queue.put_nowait(event)
            wake.set()

        def listen(event):
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(put, event)
        self.man.hub.listeners.add(listen)
        state = {'shown': True, 'ready': True, 'want': 'jpeg'}
        self.pages.add(ws)
        self.man.pilot.heartbeat()

        async def send_events():
            await ws.send_json(self.man.snapshot())
            while True:
                await wake.wait()
                wake.clear()
                while not queue.empty():
                    event = queue.get_nowait()
                    if event['type'] == 'say':
                        latest.pop('speaking', None)
                    await ws.send_json(event)
                for kind in list(latest):
                    await ws.send_json(latest.pop(kind))

        async def send_state():
            while True:
                link = self.man.pilot.link
                program = self.man.pilot.program
                await ws.send_json({'type': 'telemetry', **link.telemetry().public(), 'program': program and program.title, 'progress': program and round(program.progress, 3), 'fps': round(self.man.frames.rate)})
                await asyncio.sleep(.1)

        async def send_pictures():
            sent = depth = 0
            while True:
                frames, link = self.man.frames, self.man.pilot.link
                if state['want'] == 'pose' and link.kind == 'sim':      # the page draws the scene itself and only needs to know where the camera is
                    if state['shown']:
                        t, x, y, z, yaw, pitch = link.view()
                        await ws.send_bytes(b'\3' + struct.pack('<d7f', t, x, y, z, yaw, pitch, *link.model.home))
                        if self.man.mode == 'depth' and self.man.vision.depth_picture[0] != depth:
                            depth, data = self.man.vision.depth_picture
                            await ws.send_bytes(b'\2' + data)
                    await asyncio.sleep(1 / 60 if state['shown'] else .2)
                    continue
                frames.want(24)
                if not state['shown'] or not state['ready'] or frames.number == sent or self.man.pilot.link.kind == 'webcam' and self.man.mode != 'depth':
                    await asyncio.sleep(.012)
                    continue
                if self.man.pilot.link.kind != 'webcam':
                    sent, data = await asyncio.to_thread(frames.jpeg)
                    if data:
                        state['ready'] = False      # the page says when it has drawn this one
                        await ws.send_bytes(b'\1' + self.pose() + data)
                else:
                    await asyncio.sleep(.1)
                if self.man.mode == 'depth' and self.man.vision.depth_picture[0] != depth:
                    depth, data = self.man.vision.depth_picture
                    await ws.send_bytes(b'\2' + data)
        tasks = [asyncio.create_task(t()) for t in (send_events, send_state, send_pictures)]
        try:
            async for message in ws:
                if message.type == WSMsgType.BINARY:
                    if isinstance(self.man.pilot.link, WebcamLink) and message.data[:1] == b'\1':
                        image = await asyncio.to_thread(cv2.imdecode, np.frombuffer(message.data, np.uint8, offset=1), cv2.IMREAD_COLOR)
                        if image is not None and max(image.shape) <= 2000:
                            self.man.frames.put(image, jpeg=message.data[1:])
                    continue
                if message.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(message.data)
                    kind = data.get('type')
                    if kind == 'drawn':
                        state['ready'] = True
                    elif kind == 'want':
                        state['want'] = 'pose' if data.get('what') == 'pose' else 'jpeg'
                    elif kind == 'alive':
                        state['shown'] = bool(data.get('shown', True))
                        self.man.pilot.heartbeat()
                    elif kind == 'sticks':
                        self.man.pilot.steer(data.get('from', 'keys'), data['value'])
                    elif kind == 'act':
                        self.man.later(self.answer(ws, data))
                    elif kind == 'hear':
                        self.man.later(self.man.hear(str(data.get('text', ''))))
                except (ValueError, KeyError, TypeError) as error:
                    await ws.send_json({'type': 'warning', 'text': str(error)})
        finally:
            self.man.hub.listeners.discard(listen)
            self.pages.discard(ws)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        return ws

    def pose(self):
        """Camera position from take-off, sent with each picture so that drawn rings and markers stick to the world."""
        x, y, z, yaw, pitch = self.man.frames.pose or (0, 0, 0, 0, 0)
        ox, oy = self.man.pilot.link.model.home if self.man.pilot.link.kind == 'sim' else (0, 0)
        return struct.pack('<5f', x - ox, y - oy, z, yaw, pitch)

    async def answer(self, ws, data):
        try:
            result = await self.man.act(data.get('name'), data.get('arguments'))
            reply = {'type': 'result', 'id': data.get('id'), 'ok': True, 'text': result if isinstance(result, str) else None}
        except ValueError as error:
            reply = {'type': 'result', 'id': data.get('id'), 'ok': False, 'text': str(error)}
        with suppress(ConnectionError, RuntimeError):
            await ws.send_json(reply)

    # ------------------------------------------------------- this Mac's API
    async def act(self, request):
        """For scripts on this Mac (Claude Code, `wingman watch`). They count as Claude unless the action is the build reaction."""
        data = await request.json()
        name = data.get('name')
        result = await self.man.act(name, data.get('arguments'), 'person' if name == 'reaction' else 'claude')
        images = [picture(i, 1024) for i in result.pop('images')] if isinstance(result, dict) and 'images' in result else []
        return web.json_response({'result': result, 'images': images})

    async def actions(self, request):
        return web.json_response([{'name': a.name, 'description': a.description, 'schema': a.schema} for a in ACTIONS.values() if a.claude])

    async def settings(self, request):
        return web.json_response(self.man.change(await request.json()))

    async def network(self, request):
        from .neo2 import network_check
        return web.json_response(await asyncio.to_thread(network_check))

    async def library(self, request):
        return web.json_response({'media': await asyncio.to_thread(media.library), 'rooms': await asyncio.to_thread(self.man.rooms.all)})

    async def media_file(self, request):
        return web.FileResponse(media.safe_name(request.match_info['name']))

    async def media_delete(self, request):
        path = media.safe_name(request.match_info['name'])
        path.unlink()
        path.with_suffix('.txt').unlink(missing_ok=True)
        return web.json_response({})

    async def room_file(self, request):
        return web.FileResponse(self.man.rooms.file(request.match_info['id'], request.match_info['name']))

    async def scan_live(self, request):
        return web.Response(body=self.man.rooms.live, content_type='application/octet-stream')

    async def _upload(self, request, limit):
        """Streams one uploaded file to a private temporary file."""
        reader = await request.multipart()
        part = await reader.next()
        while part is not None and part.name != 'file':
            part = await reader.next()
        if part is None:
            raise ValueError('No file arrived.')
        folder = DATA / 'uploads'
        folder.mkdir(parents=True, exist_ok=True)
        handle, path = tempfile.mkstemp(dir=folder, suffix=Path(part.filename or '').suffix[:6] if (part.filename or '').rsplit('.', 1)[-1].isalnum() else '')
        size = 0
        with os.fdopen(handle, 'wb') as out:
            while chunk := await part.read_chunk(1 << 18):
                size += len(chunk)
                if size > limit:
                    out.close()
                    os.unlink(path)
                    raise ValueError(f'That file is larger than {limit >> 20} MB.')
                await asyncio.to_thread(out.write, chunk)
        return Path(path), part.filename or 'file'

    async def scan_upload(self, request):
        path, name = await self._upload(request, 900 << 20)
        try:
            self.man.rooms.import_video(path, Path(name).stem[:40] if not name.lower().startswith(('img', 'trim', 'copy', 'video', 'image')) else '')
        except ValueError:
            path.unlink(missing_ok=True)
            raise
        return web.json_response({})

    async def track_upload(self, request):
        path, name = await self._upload(request, 60 << 20)
        try:
            await self.man.set_track(path, Path(name).stem)
        except ValueError:
            path.unlink(missing_ok=True)
            raise
        return web.json_response(self.man.track_public())

    async def track_file(self, request):
        if not self.man.track:
            raise web.HTTPNotFound
        return web.FileResponse(self.man.track['path'])

    # -------------------------------------------------------------- phone
    async def phone_switch(self, request):
        """Opens or closes the phone door."""
        on = (await request.json()).get('on')
        if on and not self.phone_runner:
            address = lan_address()
            if not address:
                raise ValueError('This Mac is not on a network.')
            app = web.Application(middlewares=[errors, self.phone_guard], client_max_size=64 << 20)
            app.add_routes([web.get('/', self.phone_page), web.get('/p/{secret}', self.phone_enter), web.get('/state', self.phone_state), web.get('/stream', self.phone_stream), web.post('/act', self.phone_act),
                            web.post('/say', self.phone_say), web.post('/picture', self.phone_picture), web.post('/hunt', self.phone_hunt), web.post('/scan', self.scan_upload), web.get('/media/{name}', self.media_file)])
            runner = web.AppRunner(app, access_log=None)
            await runner.setup()
            try:
                await web.TCPSite(runner, address, PHONE_PORT).start()
            except OSError:
                await runner.cleanup()
                raise ValueError(f'Another program uses port {PHONE_PORT} on this Mac. Quit it, or start Wingman with another WINGMAN_PORT.') from None
            self.phone_runner, self.phone_address = runner, address
        elif not on and self.phone_runner:
            runner, self.phone_runner = self.phone_runner, None
            await runner.cleanup()
        return web.json_response(self.phone_public())

    def phone_public(self):
        if not self.phone_runner:
            return {'on': False}
        import segno
        url = f'http://{self.phone_address}:{PHONE_PORT}/p/{token()}'
        return {'on': True, 'url': url, 'qr': segno.make(url, error='m').svg_data_uri(border=0, scale=8, dark='#0b1016', light='#ffffff'), 'seen': time.monotonic() - self.phone_seen < 4}

    async def phone_info(self, request):
        return web.json_response(self.phone_public())

    @web.middleware
    async def phone_guard(self, request, handler):
        if not request.path.startswith('/p/'):
            if not secret_ok(request.cookies.get(COOKIE)):
                return web.Response(status=403, text='Scan the code in Wingman again.')
            if request.method != 'GET' and request.headers.get('Origin') not in (None, f'http://{request.headers.get("Host")}'):
                return fail('Not allowed.', 403)
        response = await handler(request)
        if not response.prepared:
            response.headers.setdefault('X-Frame-Options', 'DENY')
            response.headers.setdefault('Referrer-Policy', 'no-referrer')
        return response

    async def phone_enter(self, request):
        if not secret_ok(request.match_info['secret']):
            await asyncio.sleep(1)
            return web.Response(status=403, text='Scan the code in Wingman again.')
        response = web.HTTPFound('/')
        response.set_cookie(COOKIE, token(), httponly=True, samesite='Strict', max_age=86400 * 30)
        raise response

    async def phone_page(self, request):
        return web.FileResponse(ROOT / 'app' / 'phone.html')

    def _phone_listen(self, event):
        if event['type'] in ('say', 'note', 'warning', 'alert', 'media'):
            self.phone_number += 1
            self.phone_events = (self.phone_events + [{**event, 'n': self.phone_number}])[-40:]

    async def phone_state(self, request):
        self.phone_seen = time.monotonic()
        self.man.pilot.heartbeat()
        after = int(request.query.get('after', 0))
        link, program = self.man.pilot.link, self.man.pilot.program
        return web.json_response({**link.telemetry().public(), 'source': link.kind, 'title': link.title, 'program': program and program.title, 'pending': self.man.pilot.pending, 'jobs': list(self.man.jobs),
                                  'recorder': self.man.recorder.active, 'hunt': self.man.hunt_public(), 'scan': self.man.rooms.state, 'film': self.man.film_public(), 'number': self.phone_number,
                                  'events': [e for e in self.phone_events if e['n'] > after]})

    async def phone_stream(self, request):
        """Motion JPEG, because every phone can show it in a plain image."""
        response = web.StreamResponse(headers={'Content-Type': 'multipart/x-mixed-replace; boundary=f', 'Cache-Control': 'no-store'})
        await response.prepare(request)
        sent = 0
        with suppress(ConnectionError, asyncio.CancelledError):
            while True:
                self.man.frames.want(20)
                if self.man.frames.number == sent:
                    await asyncio.sleep(.02)
                    continue
                sent, data = await asyncio.to_thread(self.man.frames.jpeg)
                if data:
                    await response.write(b'--f\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n' % len(data) + data + b'\r\n')
                await asyncio.sleep(.05)
        return response

    async def phone_act(self, request):
        data = await request.json()
        if data.get('name') not in PHONE:
            raise ValueError('That is only possible on the Mac.')
        result = await self.man.act(data['name'], data.get('arguments'))
        return web.json_response({'text': result if isinstance(result, str) else None})

    async def phone_say(self, request):
        self.man.later(self.man.hear(str((await request.json()).get('text', ''))))
        return web.json_response({})

    async def _pictures(self, request, most):
        reader, images = await request.multipart(), []
        while len(images) < most and (part := await reader.next()) is not None:
            data = await part.read(decode=False)
            image = await asyncio.to_thread(cv2.imdecode, np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
            if image is None:
                raise ValueError('That picture could not be read.')
            k = 1280 / max(image.shape[:2])
            images.append(cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else image)
        if not images:
            raise ValueError('No picture arrived.')
        return images

    async def phone_picture(self, request):
        """A photo taken with the phone as the answer to a riddle."""
        result = await self.man.judge((await self._pictures(request, 1))[0])
        self.man.speak(result)
        return web.json_response({'text': result})

    async def phone_hunt(self, request):
        """A treasure hunt from a few phone photos of the place. Needs no drone, webcam or simulator."""
        self.man.begin_hunt(4, 'normal', await self._pictures(request, 8))
        return web.json_response({'text': 'Choosing the treasure.'})

    # ----------------------------------------------------------------- run
    def app(self):
        app = web.Application(middlewares=[errors, this_mac_only], client_max_size=16 << 20)
        app.add_routes([
            web.get('/ws', self.socket), web.post('/api/act', self.act), web.get('/api/actions', self.actions), web.post('/api/settings', self.settings), web.get('/api/network', self.network), web.get('/api/scene/{name}', self.scene), web.get('/api/library', self.library),
            web.get('/media/{name}', self.media_file), web.delete('/media/{name}', self.media_delete), web.get('/rooms/{id}/{name}', self.room_file), web.get('/api/scan/live', self.scan_live), web.post('/api/scan/upload', self.scan_upload),
            web.post('/api/track', self.track_upload), web.get('/api/track', self.track_file), web.get('/api/phone', self.phone_info), web.post('/api/phone', self.phone_switch), web.get('/', self.page), web.get('/{name:.+}', self.page)])
        return app

    async def scene(self, request):
        """The practice world for the HUD, which draws it with the graphics chip."""
        world = getattr(self.man.pilot.link, 'world', None)
        if world is None or world.scene != request.match_info['name']:
            raise web.HTTPNotFound
        return web.Response(body=await asyncio.to_thread(world.packed), content_type='application/octet-stream', headers={'Cache-Control': 'no-cache'})

    async def page(self, request):
        name = request.match_info.get('name') or 'index.html'
        path = (DIST / name).resolve()
        if not path.is_relative_to(DIST) or not path.is_file():
            if '.' in name.rsplit('/', 1)[-1] and name != 'index.html':
                raise web.HTTPNotFound
            path = DIST / 'index.html'
            if not path.is_file():
                return web.Response(text='The HUD is not built yet. Run ./setup.sh once.')
        return web.FileResponse(path, headers={'Cache-Control': 'no-cache' if path.name == 'index.html' else 'max-age=86400'})

    async def run(self, browser=True):
        urgent()
        self.man.hub.listeners.add(self._phone_listen)
        runner = web.AppRunner(self.app(), access_log=None)
        await runner.setup()
        try:
            await web.TCPSite(runner, '127.0.0.1', PORT).start()
        except OSError:
            await runner.cleanup()
            print(f'Wingman is already running: http://localhost:{PORT}')
            if browser:
                webbrowser.open(f'http://localhost:{PORT}')
            return
        token()
        await self.man.start()
        uploads = DATA / 'uploads'
        for old in uploads.glob('*') if uploads.exists() else ():
            old.unlink(missing_ok=True)     # leftovers from our own earlier uploads
        print(f'Wingman is running: http://localhost:{PORT}\nPress Ctrl-C to quit. A flying drone lands first.', flush=True)
        if browser:
            webbrowser.open(f'http://localhost:{PORT}')
        done = asyncio.Event()
        for sign in (signal.SIGINT, signal.SIGTERM):
            asyncio.get_running_loop().add_signal_handler(sign, done.set)
        await done.wait()
        print('Closing.', flush=True)
        await self.man.close()
        for page in list(self.pages):
            await page.close()
        if self.phone_runner:
            await self.phone_runner.cleanup()
        await runner.cleanup()


def main():
    asyncio.run(Server().run('--no-browser' not in sys.argv))
