"""The geometry behind Room to 3D. The neural network itself is not needed here."""
import math
import struct

import numpy as np

from app.recon import Scan, similarity, write_glb, write_ply
from app.world import rotation


def test_similarity_recovers_scale_turn_and_shift():
    r = np.random.default_rng(1)
    a = r.normal(size=(300, 3))
    R, t = rotation(40, -20), np.array([1., -2, 3])
    s, R2, t2 = similarity(a, a @ R.T * 1.7 + t)
    assert abs(s - 1.7) < 1e-6 and np.allclose(R, R2, atol=1e-6) and np.allclose(t, t2, atol=1e-6)


def box_view(x, y, z, yaw, pitch, scale=1., h=40, w=64):
    """What a perfect depth network would say inside a 6 x 6 x 3 m box, in units of its own."""
    R = rotation(yaw, pitch)
    f = w / 2 / math.tan(math.radians(40))
    v, u = np.mgrid[0:h, 0:w]
    rays = np.stack([(u - w / 2) / f, (v - h / 2) / f, np.ones_like(u, float)], -1) @ R
    low, high = np.array([-3., -3, 0]), np.array([3., 3, 3])
    at = np.array([x, y, z])
    with np.errstate(divide='ignore', invalid='ignore'):
        depth = np.where(rays > 0, (high - at) / rays, np.where(rays < 0, (low - at) / rays, np.inf)).min(-1)
    K = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]])
    return {'depth': depth * scale, 'sure': np.random.default_rng(0).uniform(1, 2, (h, w)), 'R': R, 't': -R @ at * scale, 'K': K, 'rgb': np.full((h, w, 3), 90, np.uint8), 'pose': (x, y, z, yaw, pitch), 'image': None}


def ring(scale=.4, pitch=-25):
    return [box_view(.5 * math.sin(math.radians(a)), .5 * math.cos(math.radians(a)), 1.5, a, pitch, scale) for a in range(0, 360, 24)]


def test_a_room_comes_out_in_real_metres():
    scan = Scan()
    scan.views = ring()
    scale, _, _, measured = scan.frame()
    assert measured and abs(scale - 1 / .4) < .12
    p = scan.cloud()['points']
    size = np.percentile(p, 99, 0) - np.percentile(p, 1, 0)
    assert np.allclose(size[:2], 6, atol=.3) and abs(np.percentile(p[:, 2], 2)) < .1


def test_the_height_corrects_a_wrong_flight_circle():
    scan = Scan()
    scan.views = ring()
    for v in scan.views:        # the position estimate says the circle was 40 % larger than it was
        x, y, z, yaw, pitch = v['pose']
        v['pose'] = x * 1.4, y * 1.4, z, yaw, pitch
    assert abs(scan.frame()[0] - 1 / .4) < .12


def test_a_picture_facing_the_wrong_way_is_left_out():
    scan = Scan()
    scan.views = ring()
    scan.views[4]['R'] = rotation(50, 0) @ scan.views[4]['R']
    scan._drop_strays()
    assert len(scan.views) == 14 and scan.strays == 1


def as_group(views, numbers, scale, yaw):
    """The same views in the units and the direction of one look by the network."""
    turn, shift = rotation(yaw, 10), np.array([3., -1, 2])
    group = []
    for i in numbers:
        v = dict(views[i])
        at = (-v['R'].T @ v['t']) @ turn.T * scale + shift
        v.update(depth=v['depth'] * scale, R=v['R'] @ turn.T)
        group.append({**v, 't': -v['R'] @ at})
    return numbers, group


def test_flight_data_keeps_a_long_scan_from_drifting():
    scan = Scan()
    true = ring(1.)
    scan.groups = [as_group(true, list(range(a, a + 6)), k, yaw) for a, k, yaw in ((0, .4, 30), (3, .9, 200), (6, .25, -70), (9, 1.6, 120))]
    scan.views = [dict(v, R=rotation(77, 3) @ v['R'], t=v['t'] * .3) for v in true]       # badly drifted
    assert scan._by_flight()
    for mine, real in zip(scan.views, true):
        assert np.allclose(mine['R'], real['R'], atol=1e-6)
        assert np.linalg.norm(mine['R'].T @ mine['t'] - real['R'].T @ real['t']) < .05
        assert np.allclose(mine['depth'], real['depth'], rtol=.04)


def test_a_phone_video_does_not_need_flight_data():
    scan = Scan()
    scan.views = [dict(v, pose=None) for v in ring()]
    assert not scan._by_flight()


def test_files_can_be_opened_elsewhere(tmp_path):
    corners = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
    colors = np.array([[255, 0, 0]] * 3, np.uint8)
    write_ply(tmp_path / 'a.ply', corners, colors)
    write_glb(tmp_path / 'a.glb', corners, np.array([[0, 1, 2]], np.uint32), colors)
    assert (tmp_path / 'a.ply').read_bytes().startswith(b'ply\nformat binary_little_endian')
    data = (tmp_path / 'a.glb').read_bytes()
    magic, version, length = struct.unpack_from('<4sII', data)
    assert (magic, version, length) == (b'glTF', 2, len(data))
