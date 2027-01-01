"""The promises in docs/SAFETY.md, one test each."""
import math
import threading

import pytest

from app.neo2 import Neo2Link
from app.pilot import EMPTY, LOW
from app.shots import Goto, Move, Spin
from app.studio import ACTIONS


# ---- only a person can start the motors
def test_claude_has_no_action_that_takes_off_or_confirms():
    claude = {a.name for a in ACTIONS.values() if a.claude}
    assert not claude & {'takeoff', 'approve', 'trust_brake', 'connect', 'film_start', 'choose_drone'}
    assert {'stop', 'land', 'request_takeoff'} <= claude


def test_a_request_alone_does_not_start_the_motors(flight):
    flight.pilot.request_takeoff('Wingman', 'to film')
    flight.run(3)
    assert flight.link.calls == [] and flight.model.z == 0


def test_an_approval_works_once_and_expires(flight):
    first = flight.pilot.request_takeoff('Wingman')
    flight.clock.now += 60
    with pytest.raises(ValueError):
        flight.pilot.approve(first)
    second = flight.pilot.request_takeoff('Wingman')
    flight.pilot.approve(second)
    assert flight.link.calls == ['takeoff']
    with pytest.raises(ValueError):
        flight.pilot.approve(second)


def test_stop_cancels_a_waiting_request(flight):
    request = flight.pilot.request_takeoff('Wingman')
    flight.pilot.stop()
    with pytest.raises(ValueError):
        flight.pilot.approve(request)


# ---- the real drone
def test_real_flight_is_locked_until_the_checklist(real):
    with pytest.raises(ValueError, match='locked'):
        real.pilot.takeoff()
    real.settings['real_flight'] = True
    real.pilot.takeoff()
    assert real.link.calls == ['takeoff']


def test_no_takeoff_while_the_drone_reports_a_problem(real):
    real.settings['real_flight'] = True
    real.link.trouble = 'Obstacle braking is off'
    with pytest.raises(ValueError, match='braking'):
        real.pilot.takeoff()
    with pytest.raises(ValueError, match='braking'):
        real.pilot.request_takeoff('Wingman')


def brake_link():
    link = object.__new__(Neo2Link)
    link.lock, link.sent, link.brake, link.brake_tries, link.trusted = threading.RLock(), [], None, 0, False
    link.mode, link.connected, link.home, link.moved_at = 'fly', True, None, None
    from app.core import Hub, Telemetry
    link.hub, link.now = Hub(), Telemetry(state='ready', battery=90)
    link._send = lambda **m: link.sent.append(m)
    return link


def test_obstacle_braking_is_switched_on_and_read_back_before_takeoff():
    link = brake_link()
    assert link.problem()
    link._handle('flight', {'state': 'ready', 'airborne': False})
    assert link.sent == [{'command': 'flight', 'action': 'avoidance', 'enabled': True}]
    assert 'Checking' in link.problem()
    link._handle('avoidance_result', {'result': 'on'})
    assert link.problem() is None and link.now.braking == 'on'


def test_braking_is_checked_again_after_every_landing():
    link = brake_link()
    link._handle('flight', {'state': 'ready', 'airborne': False})
    link._handle('avoidance_result', {'result': 'on'})
    link._handle('flight', {'state': 'flying', 'airborne': True})
    link._handle('flight', {'state': 'ready', 'airborne': False})
    assert len(link.sent) == 2 and link.problem()


def test_braking_that_stays_off_blocks_takeoff_for_good():
    link = brake_link()
    link._handle('flight', {'state': 'ready', 'airborne': False})
    for _ in range(3):
        link._handle('avoidance_result', {'result': 'off'})
    assert 'off' in link.problem()
    with pytest.raises(ValueError):
        link.trust_brake()


def test_an_unconfirmed_brake_needs_a_person():
    link = brake_link()
    link._handle('flight', {'state': 'ready', 'airborne': False})
    for _ in range(3):
        link._handle('avoidance_result', {'result': 'no_answer'})
    assert 'did not confirm' in link.problem()
    link.trust_brake()
    assert link.problem() is None


def test_nothing_in_the_app_can_switch_braking_off():
    import pathlib
    import re
    source = '\n'.join(p.read_text() for p in (pathlib.Path(__file__).parent.parent / 'app').glob('*.py'))
    assert re.findall(r"action='avoidance', enabled=(\w+)", source) == ['True']
    assert "action='fast'" not in source and "profile='free'" not in source


def test_a_low_battery_blocks_takeoff():
    link = brake_link()
    link.brake = 'on'
    from dataclasses import replace
    link.now = replace(link.now, battery=20)
    assert 'battery' in link.problem()


# ---- people come first
def test_a_person_takes_over_at_once(flight):
    flight.fly()
    move = flight.pilot.run(Move(forward=10))
    flight.run(1)
    flight.pilot.steer('keys', (0, -1, 0, 0))
    assert move.done.is_set() and move.result == 'taken_over'


def test_letting_go_of_the_keys_means_hover(flight):
    flight.fly()
    flight.pilot.steer('keys', (0, 1, 0, 0))
    flight.run(.2)
    flight.run(3)
    assert math.hypot(*flight.model.v[:2]) < .05


def test_stop_ends_everything(flight):
    flight.fly()
    move = flight.pilot.run(Move(forward=15))
    flight.run(2)
    flight.pilot.stop()
    flight.run(2)
    assert move.result == 'stopped' and math.hypot(*flight.model.v[:2]) < .05 and 'stop' in flight.link.calls


def test_a_second_land_pushes_down(flight):
    flight.fly()
    flight.pilot.land()
    flight.pilot.land()
    assert flight.link.calls[-2:] == ['land', 'force_land']


def test_garbage_from_a_page_never_reaches_the_sticks(flight):
    for bad in ((1, 2, 3), (float('nan'), 0, 0, 0), (0, 0, float('inf'), 0)):
        with pytest.raises(ValueError):
            flight.pilot.steer('keys', bad)


# ---- limits
def test_height_limit(flight):
    flight.fly()
    flight.run(30, each=lambda: flight.pilot.steer('keys', (0, 0, 1, 0)))
    assert 14 < flight.model.z < 15.3


def test_distance_limit_and_the_way_back(flight):
    flight.fly()
    flight.run(30, each=lambda: flight.pilot.steer('keys', (0, 1, 0, 0)))
    assert 36 < flight.away < 41
    flight.run(5, each=lambda: flight.pilot.steer('keys', (0, -1, 0, 0)))
    assert flight.away < 30


def test_pins_beyond_the_limit_are_refused(flight):
    flight.fly()
    with pytest.raises(ValueError, match='limit'):
        flight.pilot.run(Goto([(100, 0, 3)]))


# ---- surroundings
def test_something_in_the_way_ends_the_move(flight):
    flight.fly()
    flight.link.walls = lambda x, y, z: y > 4
    move = flight.pilot.run(Move(forward=12))
    flight.run(15, move.done.is_set)
    assert move.result == 'blocked' and flight.model.y < 4.1 and flight.said('in the way')


def test_never_forward_into_a_person(flight):
    flight.fly()
    flight.pilot.nearest = lambda: 1.2
    flight.run(3, each=lambda: flight.pilot.steer('keys', (0, 1, 0, 0)))
    assert abs(flight.model.y) < .05 and flight.said('right in front')
    flight.run(2, each=lambda: flight.pilot.steer('keys', (0, -1, 0, 0)))
    assert flight.model.y < -1


# ---- battery, connection, page
def test_comes_back_at_twenty_percent(flight):
    flight.fly(4)
    flight.model.x, flight.model.y, flight.model.battery = 12, 9, LOW + .9
    move = flight.pilot.run(Spin(degrees=3000))
    assert flight.run(60, move.done.is_set)
    assert move.result == 'battery' and flight.away > 14
    flight.run(40, lambda: flight.away < .8)
    assert flight.away < .8 and flight.said('coming back')


def test_a_person_can_refuse_the_return(flight):
    flight.fly(4)
    flight.model.x, flight.model.battery = 12, LOW + .1
    flight.run(4)
    flight.pilot.stop()
    flight.run(20)
    assert flight.away > 11


def test_lands_at_ten_percent(flight):
    flight.fly(3)
    flight.model.battery = EMPTY + .1
    flight.run(20, lambda: flight.model.state == 'ready')
    assert flight.model.state == 'ready' and flight.link.calls[-1] == 'land'


def test_old_flight_data_means_hover(real):
    real.settings['real_flight'] = True
    real.fly()
    move = real.pilot.run(Move(forward=10))
    real.run(1)
    real.link.at = real.clock.now
    real.run(3)
    assert move.result == 'no_data' and real.pilot.sent == (0, 0, 0, 0) and math.hypot(*real.model.v[:2]) < .1


def test_hovers_then_lands_when_every_page_is_gone(flight):
    flight.fly()
    move = flight.pilot.run(Move(forward=18))
    flight.page = False
    flight.run(5)
    assert move.result == 'no_page' and flight.model.state == 'flying'
    flight.run(40, lambda: flight.model.state == 'ready')
    assert flight.model.state == 'ready'


def test_a_crashing_program_ends_in_a_hover(flight):
    import time
    flight.fly()

    class Broken(Move):
        def step(self, *_): raise RuntimeError('boom')
    move = flight.pilot.run(Broken(forward=2))
    flight.pilot.RATE = 1000
    flight.pilot.running.set()
    worker = threading.Thread(target=flight.pilot._run, daemon=True)
    worker.start()
    move.done.wait(3)
    flight.pilot.running.clear()
    worker.join(2)
    assert move.result == 'failed' and flight.model.input == (0, 0, 0, 0)
