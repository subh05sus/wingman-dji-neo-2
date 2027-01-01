"""Shots and moves, flown against an ideal camera in made-up time."""
import math

import pytest

from app.core import wrap
from app.shots import SHOTS, Dance, Goto, Move, ScanPath, Shot, Spin
from app.world import project


class Eye:
    """Sees a ball at a known place, without any neural network."""
    aspect = 16 / 9

    def __init__(self, flight, at=(0, 8, .5), size=.6):
        self.flight, self.at, self.size, self.hidden = flight, at, size, False

    def target(self):
        m = self.flight.model
        q, z = project([self.at], (m.x, m.y, m.z), m.yaw, m.camera, 1280, 720)
        r = self.size * 762.7 / z[0] / 2 if z[0] > .2 else 0
        x, y = q[0]
        return None if self.hidden or not r or not (-r < x < 1280 + r and -r < y < 720 + r) else ((x - r) / 1280, (y - r) / 720, 2 * r / 1280, 2 * r / 720)

    def distance(self, t): return self.away
    @property
    def away(self): return math.hypot(self.flight.model.x - self.at[0], self.flight.model.y - self.at[1])


def start(flight, kind, **options):
    flight.fly(1.5)
    flight.link.fov = 80
    eye = Eye(flight)
    shot = flight.pilot.run(Shot(kind, eye, **options))
    return eye, shot


@pytest.mark.parametrize('kind', ['circle', 'helix', 'boomerang', 'orbit_half'])
def test_round_shots_go_all_the_way_round(flight, kind):
    eye, shot = start(flight, kind, speed=2)
    near = []
    flight.run(90, shot.done.is_set, lambda: near.append(eye.away))
    assert shot.result == 'finished'
    assert abs(shot.turned) >= (174 if kind == 'orbit_half' else 352)
    if kind in ('circle', 'orbit_half'):
        assert min(near) > 6 and max(near) < 10.5
    else:
        assert max(near) > 9


def test_dronie_pulls_back_and_up(flight):
    eye, shot = start(flight, 'dronie', travel=8, climb=5, speed=2)
    flight.run(60, shot.done.is_set)
    assert shot.result == 'finished' and eye.away > 13 and flight.model.z > 5.5


@pytest.mark.parametrize('kind', ['rocket', 'reveal'])
def test_rocket_climbs_on_the_spot(flight, kind):
    eye, shot = start(flight, kind, climb=6, speed=1.5)
    flight.run(60, shot.done.is_set)
    assert shot.result == 'finished' and flight.model.z > 6.5 and abs(eye.away - 8) < 1.2


def test_follow_keeps_its_distance(flight):
    eye, shot = start(flight, 'follow', seconds=14)

    def walk(): eye.at = (eye.at[0] + .03, eye.at[1] + .05, .5)     # 1.2 m/s
    flight.run(20, shot.done.is_set, walk)
    assert shot.result == 'finished' and 5 < eye.away < 12


def test_a_lost_target_ends_the_shot(flight):
    eye, shot = start(flight, 'dronie')
    flight.run(1)
    eye.hidden = True
    flight.run(4, shot.done.is_set)
    assert shot.result == 'lost_target'


def test_round_shots_bridge_a_short_gap(flight):
    eye, shot = start(flight, 'circle', speed=2)
    flight.run(5)
    eye.hidden = True
    flight.run(2)
    eye.hidden = False
    flight.run(80, shot.done.is_set)
    assert shot.result == 'finished'


def test_shots_need_a_target(flight):
    flight.fly()
    eye = Eye(flight)
    eye.hidden = True
    with pytest.raises(ValueError, match='Lock'):
        flight.pilot.run(Shot('circle', eye))


def test_moves_are_exact(flight):
    flight.fly()
    move = flight.pilot.run(Move(forward=3, right=2, up=1, turn=90))
    flight.run(30, move.done.is_set)
    m = flight.model
    assert move.result == 'finished' and abs(m.y - 3) < .4 and abs(m.x - 2) < .4 and abs(wrap(m.yaw - 90)) < 5


def test_goto_visits_every_pin(flight):
    flight.fly()
    seen = []
    go = flight.pilot.run(Goto([(5, 0, 2), (5, 8, 3), (0, 0, 2)]))
    flight.run(90, go.done.is_set, lambda: seen.append((flight.model.x, flight.model.y)))
    assert go.result == 'finished' and flight.away < .7 and min(math.dist(p, (5, 8)) for p in seen) < 1.1


def test_looking_around_takes_every_picture(flight):
    flight.fly()
    views = []
    spin = flight.pilot.run(Spin(steps=8, on_view=lambda i, t: views.append(t.yaw)))
    flight.run(40, spin.done.is_set)
    assert spin.result == 'finished' and len(views) == 8 and flight.away < .5


def test_the_scan_moves_sideways_while_it_turns(flight):
    flight.fly()
    places = []
    scan = flight.pilot.run(ScanPath(lambda t: places.append((t.x, t.y)), radius=.7))
    flight.run(120, scan.done.is_set)
    assert scan.result == 'finished' and len(places) >= 40
    assert max(math.dist(a, b) for a in places for b in places) > 1 and max(math.hypot(*p) for p in places) < 1.4


def test_dancing_stays_in_its_spot(flight):
    flight.fly()
    far = []
    dance = flight.pilot.run(Dance([i * .5 for i in range(60)], flight.clock.now))
    flight.pilot.program.started = flight.clock.now

    import app.shots
    real = app.shots.time
    app.shots.time = flight.clock
    try:
        flight.run(40, dance.done.is_set, lambda: far.append(flight.away))
    finally:
        app.shots.time = real
    assert dance.result == 'finished' and .15 < max(far) < 1.6


def test_every_shot_has_words():
    assert all(title and about for title, about in SHOTS.values())
