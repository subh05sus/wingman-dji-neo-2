"""What Wingman sees without Claude: objects, people, the lock on a target, and depth. All on this Mac."""
import math
import threading
import time

import cv2
import numpy as np
import onnxruntime as ort

from .config import MODELS

COCO = ('person bicycle car motorcycle airplane bus train truck boat|traffic light|fire hydrant|stop sign|parking meter|bench bird cat dog horse sheep cow '
        'elephant bear zebra giraffe backpack umbrella handbag tie suitcase frisbee skis snowboard|sports ball|kite|baseball bat|baseball glove|skateboard '
        'surfboard|tennis racket|bottle|wine glass|cup fork knife spoon bowl banana apple sandwich orange broccoli carrot|hot dog|pizza donut cake chair couch|'
        'potted plant|bed|dining table|toilet tv laptop mouse remote keyboard|cell phone|microwave oven toaster sink refrigerator book clock vase scissors|teddy bear|hair drier|toothbrush')
SINGLE = {'traffic light', 'fire hydrant', 'stop sign', 'parking meter', 'sports ball', 'baseball bat', 'baseball glove', 'tennis racket', 'wine glass', 'hot dog',
          'potted plant', 'dining table', 'cell phone', 'teddy bear', 'hair drier'}
LABELS = [w for part in COCO.split('|') for w in ([part] if part in SINGLE else part.split())]
assert len(LABELS) == 80
HEIGHTS = {'person': 1.7, 'car': 1.5, 'bottle': .26, 'chair': .9, 'bicycle': 1.05, 'dog': .5, 'cat': .3, 'bus': 3., 'truck': 3., 'sports ball': .24,
           'umbrella': .9, 'potted plant': .7, 'tv': .6, 'cup': .1, 'bench': .8, 'couch': .85}
ALIASES = {'man': 'person', 'woman': 'person', 'me': 'person', 'him': 'person', 'her': 'person', 'them': 'person', 'guy': 'person', 'people': 'person', 'kid': 'person',
           'someone': 'person', 'somebody': 'person', 'face': 'person', 'phone': 'cell phone', 'mobile': 'cell phone', 'plant': 'potted plant', 'ball': 'sports ball',
           'sofa': 'couch', 'television': 'tv', 'screen': 'tv', 'table': 'dining table', 'bike': 'bicycle', 'motorbike': 'motorcycle', 'vehicle': 'car'}


def label_of(words):
    """The detector's own name for a thing, or None when only Claude can find it."""
    words = words.lower().strip().strip('.!?')
    for lead in ('the ', 'a ', 'an ', 'my ', 'that ', 'this '):
        words = words.removeprefix(lead)
    for form in (words, words.removesuffix('s')):
        if form in LABELS:
            return form
        if form in ALIASES:
            return ALIASES[form]
    return None


def session(path, threads=3, coreml=False):
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.log_severity_level = 3
    providers = ['CPUExecutionProvider']
    if coreml and 'CoreMLExecutionProvider' in ort.get_available_providers():
        providers.insert(0, ('CoreMLExecutionProvider', {'ModelFormat': 'MLProgram', 'MLComputeUnits': 'ALL'}))
    return ort.InferenceSession(str(path), options, providers=providers)


class Detector:
    SIZE = 640

    def __init__(self):
        self.net = session(MODELS / 'yolox_s.onnx', coreml=True)
        cells = [(np.stack(np.meshgrid(np.arange(self.SIZE // s), np.arange(self.SIZE // s)), 2).reshape(-1, 2), s) for s in (8, 16, 32)]
        self.grid = np.concatenate([g for g, _ in cells]).astype(np.float32)
        self.stride = np.concatenate([np.full((len(g), 1), s) for g, s in cells]).astype(np.float32)

    def __call__(self, image, minimum=.38):
        """[(label, score, x, y, w, h)] with sizes as shares of the picture."""
        h, w = image.shape[:2]
        k = self.SIZE / max(h, w)
        pad = np.full((self.SIZE, self.SIZE, 3), 114, np.uint8)
        small = cv2.resize(image, (round(w * k), round(h * k)))
        pad[:small.shape[0], :small.shape[1]] = small
        out = self.net.run(None, {'images': pad.transpose(2, 0, 1)[None].astype(np.float32)})[0][0]
        scores = out[:, 4:5] * out[:, 5:]
        kind = scores.argmax(1)
        best = scores[np.arange(len(kind)), kind]
        keep = best > minimum
        if not keep.any():
            return []
        center = (out[keep, :2] + self.grid[keep]) * self.stride[keep] / k
        size = np.exp(out[keep, 2:4]) * self.stride[keep] / k
        boxes = np.concatenate([center - size / 2, size], 1)
        kind, best = kind[keep], best[keep]
        chosen = cv2.dnn.NMSBoxesBatched(boxes.tolist(), best.tolist(), kind.tolist(), minimum, .5)
        result = []
        for i in np.array(chosen).reshape(-1):
            x, y, bw, bh = boxes[i]
            x0, y0, x1, y1 = max(0, x), max(0, y), min(w, x + bw), min(h, y + bh)
            if x1 - x0 > 2 and y1 - y0 > 2:
                result.append((LABELS[kind[i]], float(best[i]), x0 / w, y0 / h, (x1 - x0) / w, (y1 - y0) / h))
        return result


def overlap(a, b):
    x, y = max(a[0], b[0]), max(a[1], b[1])
    inter = max(0, min(a[0] + a[2], b[0] + b[2]) - x) * max(0, min(a[1] + a[3], b[1] + b[3]) - y)
    return inter / max(1e-9, a[2] * a[3] + b[2] * b[3] - inter)


def looks(image, box, person=False):
    """A colour fingerprint, to tell one thing from another: for people the shirt only, because it says the most."""
    h, w = image.shape[:2]
    x, y, bw, bh = box
    x0, x1, y0, y1 = (.3, .7, .18, .5) if person else (.2, .8, .15, .85)
    part = image[max(0, int((y + bh * y0) * h)):int((y + bh * y1) * h) + 1, max(0, int((x + bw * x0) * w)):int((x + bw * x1) * w) + 1]
    if part.shape[0] * part.shape[1] < 10:
        return None
    hist = cv2.calcHist([cv2.cvtColor(cv2.GaussianBlur(part, (3, 3), 0), cv2.COLOR_BGR2HSV)], [0, 1], None, [9, 4], [0, 180, 0, 256])
    return cv2.normalize(hist, hist, 1, 0, cv2.NORM_L1)


def alike(a, b):
    return 0. if a is None or b is None else 1 - cv2.compareHist(a, b, cv2.HISTCMP_BHATTACHARYYA)


class Lock:
    """Keeps hold of one target: a fast tracker on every picture, corrected by the detector, and a search when it is lost."""

    def __init__(self, image, box, label, known):
        params = cv2.TrackerVit_Params()
        params.net = str(MODELS / 'vittrack.onnx')
        self.tracker = cv2.TrackerVit_create(params)
        self.label, self.known = label, known   # known: the detector can name it
        self.state, self.score, self.lost_at = 'locked', 1., None
        self.weak = self.doubt = 0      # poor pictures in a row, and looks that did not fit
        self.print = None
        self.speed = (0., 0.)
        self.tall = box[3]
        self._set(image, box)
        self.print = self._looks(image, box)

    def _set(self, image, box):
        h, w = image.shape[:2]
        x, y, bw, bh = box
        x, y = max(0., min(.98, x)), max(0., min(.98, y))
        bw, bh = max(.012, min(1 - x, bw)), max(.012, min(1 - y, bh))
        self.box = (x, y, bw, bh)
        self.tracker.init(image, (int(x * w), int(y * h), max(8, int(bw * w)), max(8, int(bh * h))))

    def follow(self, image):
        h, w = image.shape[:2]
        ok, (x, y, bw, bh) = self.tracker.update(image)
        self.score = float(self.tracker.getTrackingScore())
        box = (x / w, y / h, bw / w, bh / h)
        if self.state == 'lost':    # it may come out from behind whatever hides it
            if ok and self.score > .42 and alike(self._looks(image, box), self.print) > .4:
                self.box, self.state, self.lost_at, self.weak, self.doubt = box, 'locked', None, 0, 0
            return
        cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
        if not (-.02 < cx < 1.02 and -.02 < cy < 1.02):
            self._lose()
        elif not ok or self.score < .28 or not .6 < box[3] / self.tall < 1.7:        # small things often have a bad moment: glide on for a few pictures
            self.weak += 1
            self.box = (self.box[0] + self.speed[0], self.box[1] + self.speed[1], *self.box[2:])
            if self.weak > 6:
                self._lose()
        else:
            old, self.weak = self.box, 0
            self.speed = tuple(.8 * s + .2 * (n - o) for s, n, o in zip(self.speed, (cx, cy), (old[0] + old[2] / 2, old[1] + old[3] / 2)))
            self.box = box
            self.tall += (box[3] - self.tall) * .1

    def _looks(self, image, box):
        return looks(image, box, self.label == 'person')

    def _lose(self):
        self.state, self.lost_at = 'lost', time.monotonic()

    def window(self, image):
        """The part of the picture to look at closely: a quarter of it around a small target, wider the longer it is lost. None if the whole picture is better."""
        if not self.known or self.box[3] > .3:
            return None
        share = .5 if self.lost_at is None else .5 + .12 * (time.monotonic() - self.lost_at)
        if share > .8:
            return None
        h, w = image.shape[:2]
        cx, cy = self.box[0] + self.box[2] / 2, self.box[1] + self.box[3] / 2
        x, y = (max(0., min(1 - share, c - share / 2)) for c in (cx, cy))
        return int(x * w), int(y * h), int(share * w), int(share * h)

    def correct(self, image, found):
        """The detector's boxes keep the size right, which is what distance control depends on."""
        same = [f for f in found if f[0] == self.label] if self.known else []
        if self.state == 'locked':
            def near(f):        # overlap says little about thin, small boxes
                x, y, w, h = self.box
                return overlap(f[2:], self.box) - (0 if .6 < f[5] / self.tall < 1.7 else 1) - .3 * max(abs(f[2] + f[4] / 2 - x - w / 2) / (w + .01), abs(f[3] + f[5] / 2 - y - h / 2) / (h + .01))
            best = max(same, key=near, default=None)
            if best and near(best) > (-.25 if self.weak else .2):
                fresh = self._looks(image, best[2:])
                if fresh is not None and self.print is not None:
                    if alike(fresh, self.print) < .22:       # somebody else walked in front
                        self.doubt += 1
                        if self.doubt > 2:
                            self._lose()
                        return
                    self.print = self.print * .95 + fresh * .05
                self.doubt = 0
                if self.weak or overlap(best[2:], self.box) < .8:
                    self._set(image, best[2:])
                    self.weak = 0
            return
        at = self.box[0] + self.box[2] / 2, self.box[1] + self.box[3] / 2
        reach = .35 / (1 + time.monotonic() - self.lost_at) if self.lost_at is not None else .35      # the longer it is gone, the further it may have moved
        scored = [(alike(self._looks(image, f[2:]), self.print) - reach * math.dist((f[2] + f[4] / 2, f[3] + f[5] / 2), at), f) for f in same]
        if scored and (best := max(scored, key=lambda s: s[0]))[0] > .32:
            self._set(image, best[1][2:])
            self.tall = best[1][5]
            self.state, self.lost_at, self.weak, self.doubt = 'locked', None, 0, 0


def ahead(track, now):
    """Where a moving thing should be by now."""
    x, y, w, h = track['box']
    dt = min(.5, now - track['at'])
    return [x + track['speed'][0] * dt, y + track['speed'][1] * dt, w, h]


def same(a, b):
    """How likely two boxes are the same thing, 0 for no. A thin walker can step clear of their last box, so a near one of the same height counts too."""
    share = overlap(a, b)
    if share > .2:
        return 1 + share
    dx, dy = abs(a[0] + a[2] / 2 - b[0] - b[2] / 2), abs(a[1] + a[3] / 2 - b[1] - b[3] / 2)
    return max(0., .5 - dx / b[2] / 3) if dx < b[2] * 1.5 and dy < b[3] * .15 and .75 < a[3] / b[3] < 1.33 else 0.


class Vision:
    """One thread that looks at new pictures. Work is only done while something needs it."""

    def __init__(self, frames, hub):
        self.frames, self.hub = frames, hub
        self.lock = threading.RLock()
        self.labels_on = True
        self.depth_on = False
        self.detector = self.depth = None
        self.tracks, self.next_id = [], 1
        self.seen = {}              # label -> ids, for counting
        self.target_lock = None
        self.aspect = 16 / 9
        self.depth_picture = (0, b'')
        self.depth_map = None
        self.running = threading.Event()
        self.threads = []
        self.fov = 80.
        self.detected_at, self.turn = 0., 0
        self.taken = 0.     # when the picture being looked at was made
        self.flying = lambda: False     # the detector also works for safety while flying

    def start(self):
        self.running.set()
        self.threads = [threading.Thread(target=self._guarded, args=(f,), name=f.__name__, daemon=True) for f in (self._watch, self._measure)]
        for thread in self.threads:
            thread.start()

    def close(self):
        self.running.clear()
        for thread in self.threads:
            thread.join(2)

    def _guarded(self, work):
        while self.running.is_set():
            try:
                work()
            except Exception as error:
                self.hub.warn(f'Vision restarted: {error}')
                time.sleep(1)

    # ------------------------------------------------------------- targets
    def snapshot(self):
        """The picture and the boxes of this moment, for an answer that takes seconds to arrive."""
        with self.lock:
            return self.frames.latest()[0], {t['id']: (t['label'], t['box']) for t in self.tracks if t['hits'] > 1}

    def catch_up(self, box, then, number=None):
        """Where the thing in an old box is now, if the detector kept following it. Otherwise None."""
        if number not in then:
            def off(i):
                x, y, w, h = then[i][1]
                return max(abs(x + w / 2 - box[0] - box[2] / 2) / (w + .02), abs(y + h / 2 - box[1] - box[3] / 2) / (h + .02), abs(math.log(h * w / (box[2] * box[3]))) / 1.6)
            number = min(then, key=off, default=None)
            if number is None or off(number) > .75:
                return None
        with self.lock:
            return next((t['box'] for t in self.tracks if t['id'] == number), None)

    def lock_box(self, box, label='target', image=None):
        """image: the older picture the box was drawn on; the tracker then starts there."""
        old = image is not None
        image = image if old else self.frames.latest()[0]
        if image is None:
            raise ValueError('There is no picture yet.')
        x, y, w, h = map(float, box)
        if not (0 <= x < 1 and 0 <= y < 1 and .004 < w <= 1 and .004 < h <= 1):
            raise ValueError('That box is outside the picture.')
        with self.lock:
            hit = max(self.tracks, key=lambda t: overlap(t['box'], (x, y, w, h)), default=None)
            known = not old and hit is not None and overlap(hit['box'], (x, y, w, h)) > .45
            if known and label == 'target':
                label = hit['label']
            kind = hit['label'] if known else label_of(label) or ('person' if any(label_of(word) == 'person' for word in label.split()) else None)
            self.target_lock = Lock(image, hit['box'] if known else (x, y, w, h), kind or label, kind is not None)
            self.target_lock.title = label
        self.hub.emit('locked', label=label)
        return label

    def lock_point(self, x, y):
        """A click: the smallest labelled box under it, or a patch around it."""
        with self.lock:
            under = [t for t in self.tracks if t['box'][0] <= x <= t['box'][0] + t['box'][2] and t['box'][1] <= y <= t['box'][1] + t['box'][3]]
        if under:
            best = min(under, key=lambda t: t['box'][2] * t['box'][3])
            return self.lock_box(best['box'], best['label'])
        return self.lock_box((max(0, x - .05), max(0, y - .08), .1, .16))

    def lock_label(self, label):
        """The most prominent thing of that kind."""
        deadline = time.monotonic() + 1.5
        while True:
            with self.lock:
                same = [t for t in self.tracks if t['label'] == label]
            if same:
                best = max(same, key=lambda t: t['box'][2] * t['box'][3] * (1.2 - abs(t['box'][0] + t['box'][2] / 2 - .5)))
                return self.lock_box(best['box'], label)
            if time.monotonic() > deadline:
                return None
            time.sleep(.1)

    def release(self):
        with self.lock:
            self.target_lock = None
        self.hub.emit('locked', label=None)

    def target(self):
        with self.lock:
            lock = self.target_lock
            return lock.box if lock and lock.state == 'locked' else None

    def distance(self, t):
        """A guess in metres: from the usual size of the thing, or from height and camera angle. One camera cannot measure it."""
        with self.lock:
            lock = self.target_lock
        if lock is None:
            return None
        x, y, w, h = lock.box
        half = math.tan(math.radians(self.fov) / 2)
        tall = HEIGHTS.get(lock.label)
        by_size = tall / (h * 2 * half / self.aspect) if tall and y > .01 and y + h < .99 else None
        if t.altitude and t.altitude > .8 and y + h < .99:      # most things stand on the ground
            down = math.degrees(math.atan((y + h - .5) * 2 * half / self.aspect)) - t.gimbal
            if down > 6:
                by_ground = t.altitude / math.tan(math.radians(down))
                return by_size if by_size and by_ground > by_size * 4 else by_ground
        return by_size

    def person_ahead(self):
        """Rough metres to the nearest person in the middle of the picture, from their height in it."""
        half, near = math.tan(math.radians(self.fov) / 2), None
        with self.lock:
            for t in self.tracks:
                x, y, w, h = t['box']
                if t['label'] == 'person' and t['hits'] > 1 and t['score'] > .5 and x < .66 and x + w > .34:
                    far = 1.7 / (h * 2 * half / self.aspect)
                    near = far if near is None else min(near, far)
        return near

    def count(self, label):
        with self.lock:
            now = sum(t['label'] == label for t in self.tracks)
            return now, len(self.seen.get(label, ()))

    def reset_count(self):
        with self.lock:
            self.seen = {}

    # ---------------------------------------------------------------- work
    def _watch(self):
        number = 0
        while self.running.is_set():
            if self.target_lock is not None:
                self.frames.want(24)
            image, number, pose = self.frames.wait(number)
            if image is None:
                continue
            began, self.taken = time.monotonic(), self.frames.at
            self.step(image, pose)
            if self.target_lock is None:
                time.sleep(max(0, .1 - (time.monotonic() - began)))

    def step(self, image, pose=None):
        now = time.monotonic()
        self.aspect = image.shape[1] / image.shape[0]
        with self.lock:
            lock = self.target_lock
        if lock:
            lock.follow(image)
        wanted = self.labels_on or (lock and lock.known) or self.flying()
        if wanted and now - self.detected_at > (.16 if lock else .2):
            self.detected_at, self.turn = now, self.turn + 1
            if self.detector is None:
                self.detector = Detector()
            close = lock.window(image) if lock and self.turn % 3 else None      # two looks close up, then one at everything
            if close:
                x, y, w, h = close
                H, W = image.shape[:2]
                lock.correct(image, [(label, score, (bx * w + x) / W, (by * h + y) / H, bw * w / W, bh * h / H) for label, score, bx, by, bw, bh in self.detector(image[y:y + h, x:x + w])])
            else:
                found = self.detector(image)
                with self.lock:
                    self._associate(found)
                if lock:
                    lock.correct(image, found)
        elif not wanted:
            with self.lock:
                self.tracks = []
        self._publish(lock, pose)

    def _associate(self, found):
        tracks, used = [], set()
        now = time.monotonic()
        for label, score, *box in sorted(found, key=lambda f: -f[1]):
            best = max((t for t in self.tracks if t['label'] == label and t['id'] not in used), key=lambda t: same(ahead(t, now), box), default=None)
            if best and same(ahead(best, now), box) > 0:
                used.add(best['id'])
                old, dt = best['box'], max(.03, now - best['at'])
                new = [o * .35 + n * .65 for o, n in zip(ahead(best, now), box)]
                speed = [max(-1.5, min(1.5, v * .5 + (new[i] + new[i + 2] / 2 - old[i] - old[i + 2] / 2) / dt * .5)) for i, v in enumerate(best['speed'])]
                best = {**best, 'score': score, 'at': now, 'hits': best['hits'] + 1, 'box': new, 'speed': speed}
            else:
                best = {'id': self.next_id, 'label': label, 'score': score, 'box': list(box), 'at': now, 'hits': 1, 'speed': [0., 0.]}
                self.next_id += 1
                used.add(best['id'])
            if best['hits'] == 4:
                self.seen.setdefault(label, set()).add(best['id'])
            tracks.append(best)
        tracks += [t for t in self.tracks if t['id'] not in used and now - t['at'] < .8]
        self.tracks = tracks

    def _publish(self, lock, pose=None):
        with self.lock:
            boxes = [{'id': t['id'], 'label': t['label'], 'score': round(t['score'], 2), 'box': [round(float(v), 4) for v in t['box']]} for t in self.tracks if t['hits'] > 1] if self.labels_on else []
            mine = None
            if self.target_lock:
                k = self.target_lock
                mine = {'label': getattr(k, 'title', k.label), 'state': k.state, 'score': round(k.score, 2), 'box': [round(float(v), 4) for v in k.box]}
        self.hub.emit('vision', boxes=boxes, lock=mine, seen=pose and [round(float(v), 3) for v in pose[3:5]], age=round(min(1., time.monotonic() - self.taken), 3))

    # --------------------------------------------------------------- depth
    def estimate_depth(self, image, width=392):
        """Nearness for every pixel (larger is nearer), as a small float image."""
        with self.lock:
            if self.depth is None:
                self.depth = session(MODELS / 'depth_v2_small.onnx', threads=4)
        h, w = image.shape[:2]
        width -= width % 14
        height = max(14, round(width * h / w / 14) * 14)
        x = cv2.cvtColor(cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB).astype(np.float32) / 255
        x = (x - (.485, .456, .406)) / (.229, .224, .225)
        return self.depth.run(None, {'pixel_values': x.transpose(2, 0, 1)[None].astype(np.float32)})[0][0]

    def _measure(self):
        number = 0
        while self.running.is_set():
            if not self.depth_on:
                time.sleep(.15)
                continue
            image, number, _ = self.frames.wait(number)
            if image is None:
                continue
            began = time.monotonic()
            d = self.estimate_depth(image, 322)
            low, high = np.percentile(d, 2), np.percentile(d, 98)
            gray = (np.clip((d - low) / max(1e-6, high - low), 0, 1) * 255).astype(np.uint8)
            self.depth_picture = number, cv2.imencode('.jpg', gray, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()
            time.sleep(max(.02, .22 - (time.monotonic() - began)))
