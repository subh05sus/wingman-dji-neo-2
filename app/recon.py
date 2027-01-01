"""Room to 3D: many pictures in, one coloured 3D model out.

Depth Anything 3 (small, Apache-2.0) looks at a group of pictures together and returns depth and camera positions.
Groups overlap by a few pictures; the shared pixels line the groups up. Everything is merged into one surface.
"""
import json
import math
import struct
import threading

import cv2
import numpy as np

from .config import MODELS
from .vision import session

MEAN, STD = np.array((.485, .456, .406), np.float32), np.array((.229, .224, .225), np.float32)


def similarity(a, b, weights=None):
    """Scale, rotation and shift that carry points a onto b (Umeyama), ignoring the worst matches."""
    keep = np.ones(len(a), bool)
    s, R, t = 1., np.eye(3), np.zeros(3)
    for _ in range(4):
        p, q = a[keep], b[keep]
        mp, mq = p.mean(0), q.mean(0)
        u, d, vt = np.linalg.svd((q - mq).T @ (p - mp) / len(p))
        sign = np.diag([1, 1, np.sign(np.linalg.det(u @ vt))])
        R = u @ sign @ vt
        s = (d * np.diag(sign)).sum() / max(1e-12, ((p - mp) ** 2).sum(1).mean())
        t = mq - s * R @ mp
        error = np.linalg.norm(a @ R.T * s + t - b, axis=1)
        keep = error <= np.percentile(error, 75)
    return s, R, t


def nearest_turn(m):
    """The rotation closest to a sum of rotations: their average."""
    u, _, vt = np.linalg.svd(m)
    return u @ np.diag([1, 1, np.linalg.det(u @ vt)]) @ vt


def angle(R):
    return math.degrees(math.acos(np.clip((np.trace(R) - 1) / 2, -1, 1)))


class Views:
    """The network, loaded once."""
    _net, _lock = None, threading.Lock()

    @classmethod
    def look(cls, images, width=392):
        with cls._lock:
            if cls._net is None:
                cls._net = session(MODELS / 'da3' / 'model.onnx', threads=6)
            h, w = images[0].shape[:2]
            if h > w:
                width = round(width * .72)
            width -= width % 14
            height = max(14, round(width * h / w / 14) * 14)
            small = [cv2.cvtColor(cv2.resize(i, (width, height), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB) for i in images]
            x = (np.stack(small).astype(np.float32) / 255 - MEAN) / STD
            depth, sure, pose, K = cls._net.run(None, {'pixel_values': x.transpose(0, 3, 1, 2)[None]})
        return np.stack(small), depth[0], sure[0], pose[0], K[0]


class Scan:
    GROUP, OVERLAP = 8, 3

    def __init__(self, fov=None):
        self.fov = fov
        self.views = []         # dicts: rgb, depth, sure, R, t (world to camera), K, pose
        self.groups = []        # (view numbers, what the network said about them), kept for the final alignment
        self.waiting = []
        self.strays = 0
        self.lock = threading.Lock()

    def add(self, image, pose=None):
        with self.lock:
            self.waiting.append((image, pose))
            return len(self.waiting)

    @staticmethod
    def points(view, step=1):
        h, w = view['depth'].shape
        v, u = np.mgrid[0:h:step, 0:w:step]
        z = view['depth'][::step, ::step]
        K = view['K']
        camera = np.stack([(u - K[0, 2]) / K[0, 0] * z, (v - K[1, 2]) / K[1, 1] * z, z], -1).reshape(-1, 3)
        return (camera - view['t']) @ view['R']     # R is world to camera, so this is R^T (c - t)

    def process(self, finish=False):
        """Works through waiting pictures in groups. Returns how many views were added."""
        added = 0
        while True:
            with self.lock:
                need = self.GROUP if not self.views else self.GROUP - self.OVERLAP
                if len(self.waiting) < (need if not finish else 1) or (not self.views and len(self.waiting) < 2):
                    return added
                batch, self.waiting = self.waiting[:need], self.waiting[need:]
            shared = self.views[-self.OVERLAP:]
            images = [v['image'] for v in shared] + [b[0] for b in batch]
            rgb, depth, sure, pose, K = Views.look(images)
            fresh = [{'image': image, 'rgb': rgb[i], 'depth': depth[i].astype(np.float64), 'sure': sure[i], 'R': pose[i, :3, :3].astype(float), 't': pose[i, :3, 3].astype(float),
                      'K': K[i].astype(float), 'pose': None} for i, image in enumerate(images)]
            first = len(self.views) - len(shared)
            self.groups.append((list(range(first, first + len(fresh))), [dict(v) for v in fresh]))
            if shared:
                old = np.concatenate([self.points(v, 4) for v in shared])
                new = np.concatenate([self.points(v, 4) for v in fresh[:len(shared)]])
                weight = np.concatenate([np.minimum(a['sure'][::4, ::4], b['sure'][::4, ::4]).ravel() for a, b in zip(shared, fresh)])
                good = weight >= np.percentile(weight, 40)
                self._move(fresh, *similarity(new[good], old[good]))
            for v, (_, known) in zip(fresh[len(shared):], batch):
                v['pose'] = known
                self.views.append(v)
                added += 1

    @staticmethod
    def _move(views, s, R, t):
        for v in views:
            v['depth'] = v['depth'] * s
            v['t'] = s * v['t'] - v['R'] @ R.T @ t
            v['R'] = v['R'] @ R.T

    def _revisits(self, most=5):
        """Places the camera saw twice, far apart in time: [(early view, late view)]."""
        n = len(self.views)
        look = np.array([v['R'][2] for v in self.views])
        place = np.array([-v['R'].T @ v['t'] for v in self.views])
        size = np.median([np.median(v['depth']) for v in self.views])
        down = np.array([v['R'][1] for v in self.views])
        pairs = [(float(min(look[i] @ look[j], down[i] @ down[j])) - .4 * float(np.linalg.norm(place[i] - place[j])) / size, i, j) for j in range(n) for i in range(j - self.GROUP)]
        chosen = []
        for score, i, j in sorted(pairs, reverse=True):
            if score < .8 or len(chosen) == most:
                break
            if all(abs(j - other) >= max(3, n // (most + 2)) for _, other in chosen):
                chosen.append((i, j))
        return chosen

    def align(self, tell=None):
        """Lining up group after group lets small errors add up. Looking at revisited places together ties the ends, and the error is spread over all groups."""
        n = len(self.views)
        if len(self.groups) < 2:
            return 0
        pairs = self._revisits()
        for k, (i, j) in enumerate(pairs):
            numbers = sorted({x for c in (i, j) for x in range(max(0, c - 1), min(n, c + 3))})
            _, depth, sure, pose, K = Views.look([self.views[x]['image'] for x in numbers])
            self.groups.append((numbers, [{**self.views[x], 'depth': depth[m].astype(float), 'sure': sure[m], 'R': pose[m, :3, :3].astype(float), 't': pose[m, :3, 3].astype(float),
                                           'K': K[m].astype(float)} for m, x in enumerate(numbers)]))
            if tell:
                tell((k + 1) / len(pairs))
        if self._by_flight():
            self._drop_strays()
            return len(pairs)
        # The same pixels of every view, as each group sees them in space.
        samples = []
        for numbers, raw in self.groups:
            samples.append([self.points(v, 16) for v in raw])
        weight = {i: np.zeros(len(samples[0][0]), np.float32) for i in range(n)}
        for (numbers, raw), _ in zip(self.groups, samples):
            for i, v in zip(numbers, raw):
                weight[i] += v['sure'][::16, ::16].ravel()
        good = {i: w >= np.percentile(w, 30) for i, w in weight.items()}
        now = {i: self.points(v, 16) for i, v in enumerate(self.views)}
        fits = [None] * len(self.groups)
        for _ in range(80):
            total, count = {i: 0. for i in range(n)}, {i: 0 for i in range(n)}
            for g, (numbers, _) in enumerate(self.groups):
                a = np.concatenate([samples[g][k][good[i]] for k, i in enumerate(numbers)])
                b = np.concatenate([now[i][good[i]] for i in numbers])
                s, R, t = fits[g] = similarity(a, b)
                for k, i in enumerate(numbers):
                    total[i] = total[i] + samples[g][k] @ R.T * s + t
                    count[i] += 1
            keep = 1 / fits[0][0]       # otherwise the whole scan slowly shrinks
            moved = {i: total[i] / count[i] * keep for i in range(n)}
            change = max(np.abs(moved[i] - now[i]).max() for i in range(n))
            now = moved
            if change < 1e-4:
                break
        best = {}
        for (numbers, raw), fit in zip(self.groups, fits):
            placed = [dict(v) for v in raw]
            self._move(placed, *fit)
            for k, i in enumerate(numbers):     # the middle of a group is its most reliable part
                off = abs(k - (len(numbers) - 1) / 2)
                if i not in best or off < best[i][0]:
                    best[i] = off, placed[k]
        for i, (_, v) in best.items():
            self.views[i] = {**v, 'pose': self.views[i]['pose']}
        self._drop_strays()
        return len(pairs)

    def _by_flight(self):
        """With flight data nothing can drift: each group is turned and placed the way the drone really flew, and only the scale comes from the pictures."""
        n = len(self.views)
        if n < 8 or any(v['pose'] is None for v in self.views):
            return False
        place = np.array([v['pose'][:3] for v in self.views], float)
        if np.linalg.norm(place - place.mean(0), axis=1).mean() < .12 or np.median(place[:, 2]) < .6:
            return False
        from .world import rotation
        facing = [rotation(v['pose'][3], v['pose'][4]) for v in self.views]
        turns, centers = [], []
        for numbers, raw in self.groups:
            each = np.array([facing[i].T @ v['R'] for i, v in zip(numbers, raw)])
            use = np.ones(len(each), bool)
            for _ in range(3):
                R = nearest_turn(each[use].sum(0))
                off = np.array([angle(e @ R.T) for e in each])
                use = off <= max(6., np.median(off) * 1.5)
            turns.append(R)
            centers.append(np.array([-v['R'].T @ v['t'] for v in raw]) @ R.T)
        # Groups that share a picture must agree on how far away things are.
        seen = {}
        for g, (numbers, raw) in enumerate(self.groups):
            for i, v in zip(numbers, raw):
                seen.setdefault(i, []).append((g, np.log(np.maximum(v['depth'][::8, ::8], 1e-6)), v['sure'][::8, ::8]))
        rows, values = [np.eye(len(self.groups))[0]], [0.]
        for looks in seen.values():
            for a in range(len(looks)):
                for b in range(a):
                    (g, da, wa), (h, db, wb) = looks[a], looks[b]
                    w = np.minimum(wa, wb)
                    row = np.zeros(len(self.groups))
                    row[g], row[h] = 1, -1
                    rows.append(row)
                    values.append(-float(np.median((da - db)[w >= np.percentile(w, 40)])))
        size = np.exp(np.linalg.lstsq(np.array(rows), np.array(values), rcond=None)[0])
        # One ruler for all: the floor lies exactly as far below each camera as the drone was high.
        below, moved, flown = [], 0., 0.
        for g, (numbers, raw) in enumerate(self.groups):
            a, b = size[g] * (centers[g] - centers[g].mean(0)), place[numbers] - place[numbers].mean(0)
            moved, flown = moved + (a * a).sum(), flown + (a * b).sum()
            for k, (i, v) in enumerate(zip(numbers, raw)):
                good = v['sure'][::6, ::6].ravel() > np.percentile(v['sure'], 50)
                below.append(size[g] * (centers[g][k][2] - (self.points(v, 6)[good] @ turns[g].T)[:, 2]) / max(.3, place[i][2]))
        scale = max(1e-6, flown / max(1e-12, moved))
        floor = self._floor(-np.concatenate(below), 0.)
        if floor is not None and .4 < -1 / (floor * scale) < 2.5:
            scale = -1 / floor
        best = {}
        for g, (numbers, raw) in enumerate(self.groups):
            for k, (i, v) in enumerate(zip(numbers, raw)):
                off = abs(k - (len(numbers) - 1) / 2)
                if i not in best or off < best[i][0]:
                    s = size[g] * scale
                    at = place[numbers].mean(0) + s * (centers[g][k] - centers[g].mean(0))
                    R = v['R'] @ turns[g].T
                    best[i] = off, {**v, 'depth': v['depth'] * s, 'R': R, 't': -R @ at}
        for i, (_, v) in best.items():
            self.views[i] = {**v, 'pose': self.views[i]['pose']}
        return True

    def _drop_strays(self, most=14.):
        """With flight data, a picture that ended up facing another way than the drone did is left out."""
        known = [i for i, v in enumerate(self.views) if v['pose'] is not None]
        if len(known) < 8:
            return
        from .world import rotation
        turns = {i: rotation(self.views[i]['pose'][3], self.views[i]['pose'][4]).T @ self.views[i]['R'] for i in known}
        good = known
        for _ in range(3):      # the strays must not bend the average
            R = nearest_turn(np.sum([turns[i] for i in good], 0))
            off = {i: angle(turns[i] @ R.T) for i in known}
            good = [i for i in known if off[i] <= max(most, np.median(list(off.values())) * 1.5)]
        self.strays = len(known) - len(good)
        if len(good) >= len(known) * .6:
            self.views = [v for i, v in enumerate(self.views) if i in good or v['pose'] is None]

    # ------------------------------------------------------------- upright
    def frame(self):
        """Scale, rotation, shift from scan space to metres with z up."""
        centers = np.array([-v['R'].T @ v['t'] for v in self.views])
        known = [i for i, v in enumerate(self.views) if v['pose'] is not None]
        if len(known) >= 4:
            true = np.array([self.views[i]['pose'][:3] for i in known], float)
            spread = np.linalg.norm(true - true.mean(0), axis=1).mean()
            if spread > .12:
                from .world import rotation
                turns = [rotation(self.views[i]['pose'][3], self.views[i]['pose'][4]).T @ self.views[i]['R'] for i in known]
                R = nearest_turn(np.sum(turns, 0))
                mine = centers[known] @ R.T
                a, b = mine - mine.mean(0), true - true.mean(0)
                s = max(1e-6, (a * b).sum() / max(1e-12, (a * a).sum()))
                # The height above the floor is a longer and steadier ruler than the small circle that was flown.
                heights = np.concatenate([(self.points(v, 6)[v['sure'][::6, ::6].ravel() > np.percentile(v['sure'], 50)] @ R.T)[:, 2] for v in self.views])
                floor = self._floor(heights, np.median(mine[:, 2]))
                if floor is not None and np.median(true[:, 2]) > .6:
                    ruler = np.median(true[:, 2]) / (np.median(mine[:, 2]) - floor)
                    if .5 < ruler / s < 2:
                        shift = true.mean(0) - ruler * mine.mean(0)
                        shift[2] = -ruler * floor
                        return ruler, R, shift, True
                return s, R, true.mean(0) - s * mine.mean(0), True
        # No flight data (a phone video): the cameras say roughly where up is, the floor says exactly.
        up = np.mean([-v['R'][1] for v in self.views], 0)
        up /= np.linalg.norm(up)
        cloud = np.concatenate([self.points(v, 6)[v['sure'][::6, ::6].ravel() > np.percentile(v['sure'], 50)] for v in self.views])
        low = cloud[cloud @ up < np.percentile(cloud @ up, 30)]
        r, best = np.random.default_rng(0), (0, up, np.percentile(cloud @ up, 3))
        size = np.linalg.norm(np.percentile(cloud, 95, 0) - np.percentile(cloud, 5, 0))
        for _ in range(300):
            p = low[r.choice(len(low), 3, replace=False)]
            n = np.cross(p[1] - p[0], p[2] - p[0])
            length = np.linalg.norm(n)
            if length < 1e-9:
                continue
            n = n / length * np.sign(n @ up or 1)
            if n @ up < .85:
                continue
            count = (np.abs(low @ n - p[0] @ n) < size * .008).sum()
            if count > best[0]:
                best = count, n, p[0] @ n
        _, up, floor = best
        forward = np.cross(up, np.cross(self.views[0]['R'][2], up))
        forward /= np.linalg.norm(forward)
        R = np.stack([np.cross(forward, up), forward, up])
        height = np.median(centers @ up) - floor
        s = 1.5 / height if height > 1e-6 else 1.     # a phone is usually held at about 1.5 m
        t = -s * R @ centers.mean(0)
        t[2] = -s * floor
        return s, R, t, False

    @staticmethod
    def _floor(heights, camera):
        """The lowest level where many points lie at the same height, or None."""
        below = heights[heights < camera]
        if len(below) < 400:
            return None
        low = np.percentile(below, 1)
        count, edges = np.histogram(below, 90, (low, camera))
        smooth = np.convolve(count, np.ones(3), 'same')
        peaks = np.flatnonzero(smooth > max(smooth.max() * .5, len(below) * .06))
        if not len(peaks) or peaks[0] > 45:
            return None
        best = peaks[0] + int(np.argmax(smooth[peaks[0]:peaks[0] + 4]))
        near = below[np.abs(below - (edges[best] + edges[best + 1]) / 2) < (edges[1] - edges[0]) * 1.5]
        return float(np.median(near))

    def cloud(self, most=450_000):
        """Coloured points in metres, one per small cube."""
        s, R, t, measured = self.frame()
        xyz, rgb, weight = [], [], []
        for v in self.views:
            d = v['depth']
            edge = np.maximum(np.abs(cv2.Sobel(d, cv2.CV_64F, 1, 0)), np.abs(cv2.Sobel(d, cv2.CV_64F, 0, 1))) / np.maximum(d, 1e-6)
            good = (v['sure'] >= np.percentile(v['sure'], 25)) & (edge < .35) & (d > 0)
            g = good.ravel()
            xyz.append(self.points(v)[g])
            rgb.append(v['rgb'].reshape(-1, 3)[g])
            weight.append(v['sure'].ravel()[g])
        xyz = np.concatenate(xyz) @ R.T * s + t
        rgb, weight = np.concatenate(rgb).astype(np.float32), np.concatenate(weight).astype(np.float32)
        low, high = np.percentile(xyz, .5, 0), np.percentile(xyz, 99.5, 0)
        keep = ((xyz >= low - .1) & (xyz <= high + .1)).all(1)
        xyz, rgb, weight = xyz[keep], rgb[keep], weight[keep]
        cell = max(.012, float(np.max(high - low)) / 420)
        while True:
            index = np.floor((xyz - low) / cell).astype(np.int64) + 2
            key = index[:, 0] * 4_000_037 + index[:, 1] * 2003 + index[:, 2]
            _, inverse, count = np.unique(key, return_inverse=True, return_counts=True)
            if len(count) <= most:
                break
            cell *= 1.2
        total = np.bincount(inverse, weight)
        p = np.stack([np.bincount(inverse, xyz[:, i] * weight) / total for i in range(3)], 1)
        c = np.stack([np.bincount(inverse, rgb[:, i] * weight) / total for i in range(3)], 1)
        solid = count >= (2 if len(self.views) > 6 else 1)
        return {'points': p[solid].astype(np.float32), 'colors': np.clip(c[solid], 0, 255).astype(np.uint8), 'cell': cell, 'measured': measured,
                'path': ((np.array([-v['R'].T @ v['t'] for v in self.views])) @ R.T * s + t).astype(np.float32)}

    def surface(self, cells=190):
        """One closed-up surface with colours: a signed distance field over all views, then marching cubes."""
        from skimage.measure import marching_cubes
        s, R, t, _ = self.frame()
        sample = np.concatenate([self.points(v, 5)[v['sure'][::5, ::5].ravel() >= np.percentile(v['sure'], 30)] for v in self.views]) @ R.T * s + t
        low, high = np.percentile(sample, 1, 0) - .12, np.percentile(sample, 99, 0) + .12
        cell = float(np.max(high - low)) / cells
        n = np.maximum(4, np.ceil((high - low) / cell).astype(int))
        grid = np.stack(np.meshgrid(*(np.arange(k) for k in n), indexing='ij'), -1).reshape(-1, 3).astype(np.float32) * cell + low
        field, weight = np.zeros(len(grid), np.float32), np.zeros(len(grid), np.float32)
        color, tinted = np.zeros((len(grid), 3), np.float32), np.zeros(len(grid), np.float32)
        band = cell * 3.5
        for v in self.views:
            Rv = (v['R'] @ R.T).astype(np.float32)
            tv = (s * v['t'] - v['R'] @ R.T @ t).astype(np.float32)
            p = grid @ Rv.T + tv
            z = p[:, 2]
            K, (h, w) = v['K'], v['depth'].shape
            front = np.flatnonzero(z > cell)
            u = np.rint(p[front, 0] / z[front] * K[0, 0] + K[0, 2]).astype(int)
            r = np.rint(p[front, 1] / z[front] * K[1, 1] + K[1, 2]).astype(int)
            inside = (u >= 0) & (u < w) & (r >= 0) & (r < h)
            front, u, r = front[inside], u[inside], r[inside]
            gap = (v['depth'][r, u] * s).astype(np.float32) - z[front]
            ok = (gap > -band) & (v['sure'][r, u] >= np.percentile(v['sure'], 15))
            front, u, r, gap = front[ok], u[ok], r[ok], gap[ok]
            k = 1 / (1 + z[front])
            field[front] += np.minimum(1, gap / band) * k
            weight[front] += k
            near = np.abs(gap) < band
            color[front[near]] += v['rgb'][r[near], u[near]] * k[near, None]
            tinted[front[near]] += k[near]
        filled = weight > 0
        volume = np.where(filled, field / np.maximum(weight, 1e-9), 1.).reshape(n).astype(np.float32)
        if not ((volume[filled.reshape(n)] < 0).any() and (volume[filled.reshape(n)] > 0).any()):
            raise ValueError('There is not enough overlap between the pictures for a surface.')
        corners, faces, _, _ = marching_cubes(volume, 0., mask=filled.reshape(n))
        index = np.minimum(np.rint(corners).astype(int), n - 1)
        flat = index[:, 0] * n[1] * n[2] + index[:, 1] * n[2] + index[:, 2]
        has = tinted[flat] > 0
        colors = np.full((len(flat), 3), 128, np.float32)
        colors[has] = color[flat[has]] / tinted[flat[has], None]
        if (~has).any() and has.any():
            from scipy.spatial import cKDTree
            colors[~has] = colors[has][cKDTree(corners[has]).query(corners[~has])[1]]
        corners, faces, colors = self._drop_crumbs(corners * cell + low, faces, colors)
        return corners.astype(np.float32), faces.astype(np.uint32), np.clip(colors, 0, 255).astype(np.uint8)

    @staticmethod
    def _drop_crumbs(corners, faces, colors, share=.004):
        """Removes small floating pieces."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        edges = np.concatenate([faces[:, :2], faces[:, 1:]])
        _, part = connected_components(coo_matrix((np.ones(len(edges), bool), (edges[:, 0], edges[:, 1])), (len(corners),) * 2), directed=False)
        big = np.bincount(part) >= max(60, len(corners) * share)
        keep = big[part]
        renumber = np.cumsum(keep) - 1
        return corners[keep], renumber[faces[keep[faces].all(1)]], colors[keep]


# ------------------------------------------------------------------- files
def write_ply(path, points, colors):
    data = np.empty(len(points), [('p', '<f4', 3), ('c', 'u1', 3)])
    data['p'], data['c'] = points, colors
    with open(path, 'wb') as out:
        out.write(f'ply\nformat binary_little_endian 1.0\ncomment Wingman, metres, z up\nelement vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\n'
                  'property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n'.encode())
        out.write(data.tobytes())


def write_glb(path, corners, faces, colors):
    """A model that opens in Blender, Unity, three.js and Quick Look. glTF is y up, so the axes are turned."""
    p = corners[:, [0, 2, 1]] * np.array((1, 1, -1), np.float32)
    linear = np.clip((colors / 255.) ** 2.2 * 255, 0, 255).astype(np.uint8)
    rgba = np.column_stack([linear, np.full(len(linear), 255, np.uint8)])
    parts = [p.astype('<f4').tobytes(), rgba.tobytes(), faces.astype('<u4').tobytes()]
    offsets = [0, len(parts[0]), len(parts[0]) + len(parts[1])]
    gltf = {'asset': {'version': '2.0', 'generator': 'Wingman'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0, 'name': 'Room'}],
            'materials': [{'pbrMetallicRoughness': {'metallicFactor': 0, 'roughnessFactor': 1}, 'doubleSided': True, 'extensions': {'KHR_materials_unlit': {}}}],
            'extensionsUsed': ['KHR_materials_unlit'],
            'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'COLOR_0': 1}, 'indices': 2, 'material': 0}]}],
            'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': len(p), 'type': 'VEC3', 'min': p.min(0).tolist(), 'max': p.max(0).tolist()},
                          {'bufferView': 1, 'componentType': 5121, 'normalized': True, 'count': len(p), 'type': 'VEC4'},
                          {'bufferView': 2, 'componentType': 5125, 'count': int(faces.size), 'type': 'SCALAR'}],
            'bufferViews': [{'buffer': 0, 'byteOffset': o, 'byteLength': len(b), 'target': 34963 if i == 2 else 34962} for i, (o, b) in enumerate(zip(offsets, parts))],
            'buffers': [{'byteLength': sum(map(len, parts))}]}
    text = json.dumps(gltf).encode()
    text += b' ' * (-len(text) % 4)
    body = b''.join(parts)
    body += b'\0' * (-len(body) % 4)
    with open(path, 'wb') as out:
        out.write(struct.pack('<III', 0x46546C67, 2, 28 + len(text) + len(body)))
        out.write(struct.pack('<II', len(text), 0x4E4F534A) + text + struct.pack('<II', len(body), 0x004E4942) + body)


def key_pictures(path, most=40):
    """Sharp pictures from a video, spaced by how much the view changed."""
    video = cv2.VideoCapture(str(path))
    if not video.isOpened():
        raise ValueError('That video could not be opened.')
    total, rate = int(video.get(cv2.CAP_PROP_FRAME_COUNT)), video.get(cv2.CAP_PROP_FPS) or 30
    step = max(1, int(rate / 6))
    kept, last, best = [], None, None
    for i in range(max(total, 1)):
        if not video.grab():
            break
        if i % step:
            continue
        ok, image = video.retrieve()
        if not ok:
            break
        k = 960 / max(image.shape[:2])
        image = cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else image
        gray = cv2.cvtColor(cv2.resize(image, (320, round(320 * image.shape[0] / image.shape[1]))), cv2.COLOR_BGR2GRAY)
        sharp = cv2.Laplacian(gray, cv2.CV_64F).var()
        if best is None or sharp > best[0]:
            best = sharp, image, gray
        if last is None:
            moved = 99
        else:
            corners = cv2.goodFeaturesToTrack(last, 120, .01, 8)
            if corners is None:
                moved = 99
            else:
                nxt, ok, _ = cv2.calcOpticalFlowPyrLK(last, gray, corners, None)
                good = ok.ravel() == 1
                moved = np.median(np.linalg.norm((nxt - corners).reshape(-1, 2)[good], axis=1)) if good.sum() > 15 else 99
        if moved > 26:
            kept.append(best[1])
            last, best = best[2], None
    video.release()
    if len(kept) > most:
        kept = [kept[round(i * (len(kept) - 1) / (most - 1))] for i in range(most)]
    return kept
