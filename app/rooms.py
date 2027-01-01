"""Room to 3D: collecting pictures, building the model in the background, and the library of finished rooms."""
import json
import re
import shutil
import struct
import threading
import time
from datetime import datetime

import cv2
import numpy as np

from .config import SCANS
from .recon import Scan, Views, key_pictures, write_glb, write_ply
from .shots import ScanPath


def pack(cloud):
    """What the 3D viewer reads: count, path length, points, colours, path."""
    p, c, path = cloud['points'], cloud['colors'], cloud['path']
    return struct.pack('<II', len(p), len(path)) + p.astype('<f4').tobytes() + path.astype('<f4').tobytes() + c.tobytes()


class Picker:
    """Chooses pictures from a live camera: a new one once the view has moved enough, and only if it is sharp."""

    def __init__(self, step=26):
        self.step, self.last, self.best = step, None, None

    def feed(self, image):
        gray = cv2.cvtColor(cv2.resize(image, (320, round(320 * image.shape[0] / image.shape[1]))), cv2.COLOR_BGR2GRAY)
        sharp = cv2.Laplacian(gray, cv2.CV_64F).var()
        if self.best is None or sharp > self.best[0]:
            self.best = sharp, image, gray
        if self.last is None:
            moved = 99
        else:
            corners = cv2.goodFeaturesToTrack(self.last, 120, .01, 8)
            if corners is None:
                return None
            there, ok, _ = cv2.calcOpticalFlowPyrLK(self.last, gray, corners, None)
            good = ok.ravel() == 1
            moved = float(np.median(np.linalg.norm((there - corners).reshape(-1, 2)[good], axis=1))) if good.sum() > 15 else 99
        if moved < self.step:
            return None
        chosen, self.best = self.best[1], None
        self.last = gray
        return chosen


class Rooms:
    MOST = 60

    def __init__(self, frames, hub, pilot):
        self.frames, self.hub, self.pilot = frames, hub, pilot
        self.scan = None
        self.state = {'state': 'idle'}
        self.live = b''
        self.lock = threading.Lock()
        self.ending = threading.Event()
        self.cancelled = False
        self.taken = 0

    def tell(self, state, **more):
        self.state = {'state': state, 'views': self.taken, **more}
        self.hub.emit('scan', **self.state)

    def _begin(self, name):
        with self.lock:
            if self.state['state'] in ('collecting', 'building'):
                raise ValueError('A scan is already running.')
            self.scan, self.taken, self.live, self.cancelled = Scan(), 0, b'', False
            self.name = name or datetime.now().strftime('Room %d %b %H:%M')
            self.ending.clear()
            self.tell('collecting', name=self.name)

    # --------------------------------------------------------------- input
    def start(self, name='', manual=False):
        """With a flying drone it flies the scan itself. Otherwise you walk the camera around."""
        image, _, _ = self.frames.latest()
        if image is None:
            raise ValueError('There is no picture yet.')
        self._begin(name)
        flying = self.pilot.link.telemetry().state == 'flying' and not manual
        if flying:
            radius = .5 if self.pilot.link.kind != 'sim' else .7

            def view(t):
                self.frames.want(24)
                shot, _, pose = self.frames.latest()
                if shot is not None:
                    self._take(shot.copy(), pose)
            try:
                program = self.pilot.run(ScanPath(view, radius=radius))
            except ValueError:
                self.tell('idle')
                raise
            threading.Thread(target=lambda: (program.done.wait(), self.ending.set()), daemon=True).start()
        else:
            threading.Thread(target=self._watch, daemon=True).start()
        threading.Thread(target=self._work, name='scan', daemon=True).start()
        return 'Flying a slow scan. It takes about a minute.' if flying else 'Walk the camera slowly around the room, sideways as well as turning. Press Finish when you have seen it all.'

    def _take(self, image, pose=None):
        k = 960 / max(image.shape[:2])
        self.scan.add(cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else image, pose)
        self.taken += 1
        if self.state['state'] == 'collecting':
            self.tell('collecting', name=self.name)

    def _watch(self):
        picker, number = Picker(), 0
        while not self.ending.is_set() and self.taken < self.MOST:
            self.frames.want(24)
            image, number, pose = self.frames.wait(number)
            if image is not None and (chosen := picker.feed(image)) is not None:
                self._take(chosen, pose if chosen is image and self.pilot.link.telemetry().airborne else None)
            self.ending.wait(.12)
        self.ending.set()

    def import_video(self, path, name=''):
        self._begin(name)

        def work():
            try:
                for image in key_pictures(path):
                    self._take(image)
            except ValueError as error:
                self.hub.warn(str(error))
            finally:
                path.unlink(missing_ok=True)
                self.ending.set()
        threading.Thread(target=work, daemon=True).start()
        threading.Thread(target=self._work, name='scan', daemon=True).start()

    def import_pictures(self, images, name=''):
        self._begin(name)
        for image in images:
            self._take(image)
        self.ending.set()
        threading.Thread(target=self._work, name='scan', daemon=True).start()

    def finish(self):
        if self.state['state'] != 'collecting':
            raise ValueError('No scan is running.')
        self.ending.set()
        if self.pilot.program and self.pilot.program.name == 'scan':
            self.pilot.stop('finished')

    def cancel(self):
        self.cancelled = True
        self.ending.set()

    # ------------------------------------------------------------ building
    def _work(self):
        scan = self.scan
        try:
            while not self.ending.wait(.4):
                if scan.process():
                    self._show(scan)
            if self.cancelled:
                return self.tell('idle')
            self.tell('building', step='Measuring depth', progress=.1)
            scan.process(finish=True)
            if len(scan.views) < 2:
                raise ValueError('I need more of the room. Move the camera sideways while you turn.')
            self._show(scan)
            self.tell('building', step='Lining everything up', progress=.35)
            scan.align(lambda share: self.tell('building', step='Lining everything up', progress=.35 + share * .3))
            self.tell('building', step='Colouring the points', progress=.7)
            cloud = scan.cloud()
            if len(cloud['points']) < 500:
                raise ValueError('That did not give a usable 3D picture. Try more light and slower movement.')
            self.tell('building', step='Building the surface', progress=.8)
            try:
                surface = scan.surface()
            except ValueError:
                surface = None
            self.tell('ready', id=self._save(scan, cloud, surface), name=self.name)
        except Exception as error:
            self.hub.warn(f'Room scan: {error}')
            self.tell('idle', error=str(error))

    def _show(self, scan):
        try:
            self.live = pack(scan.cloud(140_000))
            self.hub.emit('scan_live', points=struct.unpack('<I', self.live[:4])[0], views=len(scan.views))
        except Exception:
            pass    # the live preview is only a preview

    def _save(self, scan, cloud, surface):
        identifier = datetime.now().strftime('%Y%m%d-%H%M%S')
        folder = SCANS / identifier
        folder.mkdir(parents=True)
        write_ply(folder / 'room.ply', cloud['points'], cloud['colors'])
        (folder / 'room.bin').write_bytes(pack(cloud))
        if surface:
            write_glb(folder / 'room.glb', *surface)
        low, high = np.percentile(cloud['points'], 2, 0), np.percentile(cloud['points'], 98, 0)
        cv2.imwrite(str(folder / 'cover.jpg'), cv2.resize(scan.views[0]['image'], (480, round(480 * scan.views[0]['image'].shape[0] / scan.views[0]['image'].shape[1]))))
        (folder / 'room.json').write_text(json.dumps({'id': identifier, 'name': self.name, 'time': time.time(), 'views': len(scan.views), 'points': len(cloud['points']),
                                                      'size': [round(float(v), 1) for v in high - low], 'measured': cloud['measured'], 'model': surface is not None}))
        return identifier

    def relief(self, image, name=''):
        """One picture turned into a 3D relief. Quick, and a good party trick."""
        rgb, depth, sure, pose, K = Views.look([image], 518)
        scan = Scan()
        scan.views = [{'image': image, 'rgb': rgb[0], 'depth': depth[0].astype(float), 'sure': sure[0], 'R': np.eye(3), 't': np.zeros(3), 'K': K[0].astype(float), 'pose': None}]
        self.name = name or datetime.now().strftime('Picture %d %b %H:%M')
        d = scan.views[0]['depth']
        points = Scan.points(scan.views[0])
        edge = np.maximum(np.abs(cv2.Sobel(d, cv2.CV_64F, 1, 0)), np.abs(cv2.Sobel(d, cv2.CV_64F, 0, 1))) / np.maximum(d, 1e-6)
        good = (edge < .4).ravel()
        points = points[:, [0, 2, 1]] * (1, 1, -1) * (2.5 / np.median(d))
        points[:, 2] += 1.5
        cloud = {'points': points[good].astype(np.float32), 'colors': rgb[0].reshape(-1, 3)[good], 'path': np.array([[0, 0, 1.5]], np.float32), 'measured': False}
        return self._save(scan, cloud, None)

    # ------------------------------------------------------------- library
    def all(self):
        if not SCANS.exists():
            return []
        rooms = []
        for path in sorted(SCANS.glob('*/room.json'), reverse=True):
            try:
                rooms.append(json.loads(path.read_text()))
            except ValueError:
                continue
        return rooms

    def file(self, identifier, name):
        if not re.fullmatch(r'\d{8}-\d{6}', identifier) or name not in ('room.ply', 'room.glb', 'room.bin', 'cover.jpg'):
            raise ValueError('There is no such room.')
        path = SCANS / identifier / name
        if not path.is_file():
            raise ValueError('There is no such room.')
        return path

    def delete(self, identifier):
        shutil.rmtree(self.file(identifier, 'room.bin').parent)
