"""The practice world: drawn by Python for the detector, and by the browser for the person."""
import json
import struct
import time

import numpy as np

from app.core import Frames, Hub
from app.links import SimLink
from app.world import World


def test_the_packed_scene_is_complete():
    for scene in ('town', 'room'):
        world = World(scene)
        data = world.packed()
        length = struct.unpack('<I', data[:4])[0]
        about = json.loads(data[4:4 + length])
        assert len(about['planes']) == len(world.planes) and len(about['cutouts']) == len(world.cutouts)
        assert sum(t['size'] for t in about['textures']) == len(data) - 4 - length
        used = {p['texture'] for p in about['planes']} | {t for c in about['cutouts'] for t in c['textures']} | {about['shadow']}
        assert max(used) < len(about['textures'])


def test_skipping_what_is_out_of_view_changes_nothing():
    world = World('town', 320, 180)
    everything = lambda position, R: ((position - world._corners[:, 0]) * world._normals).sum(1) > 0
    for yaw, pitch in ((0, -4), (130, -30), (-60, 5), (200, -80)):
        quick = world.render((3, -9, 4), yaw, pitch)
        seen, world._visible = world._visible, everything
        assert np.array_equal(quick, world.render((3, -9, 4), yaw, pitch))
        world._visible = seen


def test_the_simulated_camera_speeds_up_only_when_asked():
    frames = Frames()
    link = SimLink(frames, Hub(), 'room', (160, 90))
    link.start()
    try:
        time.sleep(.3)
        a = frames.number
        time.sleep(1)
        slow = frames.number - a
        frames.want(40, 5)
        time.sleep(.3)
        a = frames.number
        time.sleep(1)
        fast = frames.number - a
    finally:
        link.close()
    assert slow <= 11 and fast > slow * 1.5
    number = frames.number
    time.sleep(.2)
    assert frames.number == number      # nothing is drawn after closing


def test_position_and_time_belong_together():
    link = SimLink(Frames(), Hub(), 'town', (160, 90))
    t, x, y, z, yaw, pitch = link.view()
    assert (x, y, yaw) == (0., -17., 0.) and z >= .12 and t >= 0
