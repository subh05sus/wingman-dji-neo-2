"""Flight rules against a simulated aircraft; no radio is ever opened."""
from dataclasses import replace
import struct
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from flight_deck import DeckChannel, FlightDeck
from neo2_control.battery import BatteryReceiver
from neo2_control.duml import DumlPacket, DumlSequence
from neo2_control.flight import FlightAction
from neo2_control.flight_observation import FlightRoute
from neo2_control.host_control import HostControlState
from neo2_control.telemetry import TelemetryReceiver
from neo2_control.wlm_switch import WIFI_SERVICE_MODES


class Aircraft:
    """Answers the real wire packets with a crude vertical model."""
    def __init__(self):
        self.now = 100.
        self.channel = DeckChannel(clock=lambda: self.now)
        self.channel.bind_transport('192.168.2.1', 9003)
        self.events = []
        self.deck = FlightDeck(self.channel, lambda e, **d: self.events.append((e, d)), clock=lambda: self.now)
        self.sequence = DumlSequence(current=0x800a)
        self.altitude, self.motors, self.flying, self.battery = 0., False, False, 80
        self.climb, self.vertical, self.sent = 0., 0, []
        self.linked = self.obeys_land = self.telemetry = True
        self.mode, self.heard, self.patience, self.obeys_cancel, self.battery_flags = 6, 100., 20., True, 0
        self.refuses, self.landing_reason, self.parameter = 0, 0, 1

    def packet(self, packet):
        self.sent.append(packet)
        self.heard = self.now
        if packet.cmd_id in (0xf8, 0xf9):
            if self.parameter is None:
                return None
            if packet.cmd_id == 0xf9:
                self.parameter = packet.payload[4]
            return DumlPacket(3, 2, packet.seq, 0x80, 3, packet.cmd_id, b'\0' + packet.payload[:4] + bytes([self.parameter]))
        if packet.cmd_id == 0x2a:
            action = FlightAction(packet.payload[0])
            if action is FlightAction.TAKEOFF and self.refuses:
                return DumlPacket(3, 2, packet.seq, 0x80, 3, 0x2a, b'\x01')
            if action is FlightAction.TAKEOFF:
                self.motors = True
                self.climb = .6
            elif action in (FlightAction.LAND, FlightAction.FORCE_LANDING) and self.obeys_land:
                self.climb, self.mode = -.5, 12
            elif action is FlightAction.CANCEL_LANDING and self.obeys_cancel:
                self.climb, self.mode = 0., 6
            return DumlPacket(3, 2, packet.seq, 0x80, 3, 0x2a, b'\0')
        word = int.from_bytes(packet.payload[2:10], 'little')
        self.vertical = ((word >> 30) & 0x7ff) - 1024
        return None

    def step(self, seconds=.05, app=True):
        for _ in range(round(seconds / .05)):
            self.now += .05
            if self.motors and self.mode != 12 and self.now - self.heard > self.patience:
                self.mode, self.climb = 12, -.2   # 24 December 2026, 19:19:32: nothing heard for 23 s
            if self.motors:
                self.altitude += (self.climb + self.vertical / 660) * .05
                if self.climb > 0 and self.altitude >= 1.2:
                    self.climb = 0
                self.flying = self.altitude > .1
                if self.altitude <= 0 and self.climb + self.vertical / 660 < 0:
                    self.altitude, self.climb, self.motors, self.flying, self.mode = 0, 0, False, False, 6
            generation = ('a' * 64, 0x12345678, 0x23456789, 123)
            if self.linked:
                host = HostControlState(generation, self.now, self.now, 1., WIFI_SERVICE_MODES,
                                        replace(WIFI_SERVICE_MODES, liveview_service=2), True, True)
                route = FlightRoute(*generation, self.now, True, host_control=host)
                fc, power = TelemetryReceiver(), BatteryReceiver(maximum_age=3)
                flags = (8 if self.motors else 0) | (4 if self.flying else 0)
                body = bytearray(85)
                struct.pack_into('<h', body, 16, round(self.altitude * 10))
                struct.pack_into('<I', body, 32, flags)
                body[30], body[37] = self.mode, self.landing_reason
                body[38] = self.refuses if any(p.cmd_id == 0x2a for p in self.sent) else 0
                if self.telemetry:
                    fc.feed(DumlPacket(3, 0xe, 0x9000, 0, 3, 0x43, bytes(body)).encode(), self.now, direct_context=host)
                power.feed(DumlPacket(3, 2, 0x9001, 0, 3, 0x55, struct.pack('<IHBBBB', self.battery_flags, 8000, 20, 10, self.battery, 1)).encode(),
                           self.now, direct_context=host)
                self.channel.set_ready(True, self.now)
                self.channel.update_observations(route, fc.snapshot(self.now), power.snapshot(self.now), {}, self.now)
            else:
                self.channel.set_ready(False, self.now)
            if app:
                self.deck.alive()
            self.deck.tick()
            for _ in range(3):
                packet = self.channel.next_packet(self.now, self.sequence.next)
                if packet is None or not self.channel.can_send(packet.seq, self.now):
                    break
                self.channel.sent(packet.seq, self.now)
                reply = self.packet(packet)
                if reply is not None:
                    self.channel.receive(reply, self.now)

    def actions(self):
        return [FlightAction(p.payload[0]).name for p in self.sent if p.cmd_id == 0x2a]

    def hovering(self):
        self.step(.2)
        self.deck.takeoff(True)
        self.step(4)
        assert self.deck.state == 'flying', (self.deck.state, self.events)
        self.sent.clear()


def axes(packet):
    word = int.from_bytes(packet.payload[2:10], 'little')
    return [round((((word >> s) & 0x7ff) - 1024) / .66) for s in (8, 19, 30, 41)]


class FlightTests(unittest.TestCase):
    def setUp(self):
        self.a = Aircraft()

    def test_takeoff_needs_confirmation(self):
        self.a.step(.2)
        self.assertEqual(self.a.deck.state, 'ready')
        with self.assertRaisesRegex(ValueError, 'ground_confirmation'):
            self.a.deck.takeoff(False)
        self.assertEqual(self.a.sent, [])

    def test_a_low_battery_is_the_pilots_decision(self):
        """24 December 2026, 19:42: at 22 % this app refused five times and the aircraft was never asked."""
        self.a.battery = 12
        self.a.hovering()
        self.assertTrue(self.a.flying)

    def test_refused_takeoff_says_why_and_can_be_repeated(self):
        self.a.step(.2)
        self.a.refuses = 0x17
        self.a.deck.takeoff(True)
        self.a.step(1.5)
        found = [d for e, d in self.a.events if e == 'flight_warning']
        self.assertEqual([(d['code'], d['why'], d['answer'], d['state']) for d in found], [('takeoff_refused', 0x17, 1, 'rejected')])
        self.assertEqual(self.a.deck.state, 'ready')
        self.a.refuses = 0
        self.a.deck.takeoff(True)
        self.a.step(4)
        self.assertEqual(self.a.deck.state, 'flying')

    def test_second_flight_after_landing(self):
        self.a.hovering()
        self.a.deck.land()
        self.a.step(8)
        self.assertEqual(self.a.deck.state, 'ready')
        self.a.hovering()

    def test_leaving_an_airport_zone_is_announced_and_never_cancelled(self):
        self.a.hovering()
        self.a.mode, self.a.climb, self.a.landing_reason = 12, -.2, 0x14
        self.a.step(.2)
        self.assertEqual([d['code'] for e, d in self.a.events if e == 'flight_warning'], ['aircraft_landing_zone'])
        self.a.deck.stop()
        for _ in range(10):
            self.a.deck.set_sticks([0, 0, 300, 0])
            self.a.step()
        self.assertEqual(self.a.actions(), [])

    def test_obstacle_brake_is_switched_and_read_back_on_the_ground(self):
        self.a.step(.2)
        self.a.deck.set_avoidance(False)
        self.a.step(1)
        self.assertEqual(self.a.parameter, 0)
        self.assertEqual([p.payload.hex() for p in self.a.sent], ['f2642940', 'f264294000', 'f2642940'])
        self.assertEqual([d for e, d in self.a.events if e == 'avoidance_result'], [{'wanted': False, 'result': 'off'}])
        self.a.deck.set_avoidance(True)
        self.a.step(1)
        self.assertEqual(self.a.parameter, 1)

    def test_obstacle_brake_without_an_answer_is_reported(self):
        self.a.step(.2)
        self.a.parameter = None
        self.a.deck.set_avoidance(False)
        self.a.step(10)
        self.assertEqual([d['result'] for e, d in self.a.events if e == 'avoidance_result'], ['no_answer'])
        self.assertEqual(len(self.a.sent), 9)

    def test_obstacle_brake_is_never_written_in_flight(self):
        self.a.hovering()
        with self.assertRaisesRegex(ValueError, 'ground'):
            self.a.deck.set_avoidance(False)
        self.a.deck.land()
        self.a.step(8)
        self.a.deck.set_avoidance(False)
        self.a.deck.takeoff(True)
        self.a.step(4)
        self.assertEqual(self.a.deck.state, 'flying')
        self.assertEqual(self.a.parameter, 1, 'waits until the motors are off again')

    def test_no_takeoff_without_link(self):
        self.a.linked = False
        self.a.step(.2)
        with self.assertRaisesRegex(ValueError, 'not_ready'):
            self.a.deck.takeoff(True)

    def test_keys_move_and_release_returns_to_neutral(self):
        self.a.hovering()
        for _ in range(10):
            self.a.deck.set_sticks([100, 500, 0, -300])
            self.a.step()
        for expected, actual in zip([100, 500, 0, -300], axes(self.a.sent[-1])):
            self.assertAlmostEqual(expected, actual, delta=2)
        self.a.sent.clear()
        self.a.step(.6)                         # app alive, but no stick messages
        self.assertEqual(axes(self.a.sent[-1]), [0, 0, 0, 0])
        moving = [p for p in self.a.sent if any(abs(v) > 2 for v in axes(p))]
        self.assertLessEqual(len(moving), 6)    # 250 ms at 20 Hz
        self.a.sent.clear()
        self.a.step(3)
        self.assertTrue(self.a.sent and all(axes(p) == [0, 0, 0, 0] for p in self.a.sent))

    def test_amplitude_is_limited(self):
        self.a.hovering()
        self.a.deck.set_sticks([5000, -5000, -5000, 5000])
        self.a.step()
        for expected, actual in zip([600, -600, -400, 600], axes(self.a.sent[-1])):
            self.assertAlmostEqual(expected, actual, delta=2)
        with self.assertRaises(ValueError):
            self.a.deck.set_sticks([float('nan'), 0, 0, 0])

    def test_office_ceiling_blocks_climb_but_never_descent(self):
        self.a.hovering()
        for _ in range(120):
            self.a.deck.set_sticks([0, 0, 400, 0])
            self.a.step()
        self.assertLess(self.a.altitude, 2.2)
        self.assertIn(('flight_warning', {'code': 'altitude_limit'}), self.a.events)
        self.a.altitude = 9.                    # lifted by wind, far above the limit
        self.a.battery = 5                      # and nearly empty
        self.a.step(.2)
        self.a.deck.set_sticks([0, 0, -400, 0])
        self.a.step()
        self.assertLess(axes(self.a.sent[-1])[2], -390)

    def test_land_touches_down(self):
        self.a.hovering()
        self.a.deck.land()
        self.a.step()
        self.assertEqual(axes(self.a.sent[0]), [0, 0, 0, 0])
        self.assertEqual(self.a.actions()[0], 'LAND')
        self.a.step(4)
        self.assertEqual((self.a.deck.state, self.a.motors), ('ready', False))

    def test_ignored_land_is_pushed_down_with_the_sticks(self):
        # Seen on a real Neo 2: LAND acknowledged, aircraft kept hovering.
        self.a.hovering()
        self.a.obeys_land = False
        self.a.deck.land()
        self.a.step(12)
        self.assertGreater(self.a.actions().count('LAND'), 1)
        self.assertIn(('flight_warning', {'code': 'landing_stalled_descending_with_sticks'}), self.a.events)
        self.assertEqual((self.a.deck.state, self.a.motors), ('ready', False))

    def test_forced_landing_starts_descending_at_once(self):
        self.a.hovering()
        self.a.obeys_land = False
        self.a.deck.force_land()
        self.a.step(.3)
        self.assertIn('FORCE_LANDING', self.a.actions())
        self.assertLess(self.a.vertical, -200)
        self.a.step(5)
        self.assertFalse(self.a.motors)

    def test_fast_sticks_in_every_profile_and_never_left_on(self):
        self.a.step(.2)
        self.a.hovering()
        self.a.deck.set_sticks([1000, -1000, 0, 0])
        self.a.step()
        self.assertEqual(axes(self.a.sent[-1])[:2], [600, -600])
        self.a.deck.set_fast(True)
        self.a.deck.set_sticks([1000, -1000, 0, 2000])
        self.a.step()
        self.assertEqual(axes(self.a.sent[-1]), [1000, -1000, 0, 1000])
        self.a.deck.set_fast(False)
        self.a.step()
        self.assertEqual(axes(self.a.sent[-1])[:2], [600, -600])
        self.a.deck.stop()
        self.a.sent.clear()
        self.a.step()
        self.assertEqual(axes(self.a.sent[0]), [0, 0, 0, 0])
        self.a.deck.land()
        self.a.step(6)
        self.a.deck.set_profile('office')
        self.assertFalse(self.a.deck.channel.fast)

    def test_free_profile_only_keeps_the_legal_ceiling(self):
        self.a.step(.2)
        self.a.deck.set_profile('free')
        self.a.hovering()
        self.a.altitude = 60.
        self.a.deck.airborne_at -= 5000        # no flight time limit
        self.a.deck.set_sticks([0, 0, 400, 0])
        self.a.step()
        self.assertEqual((self.a.deck.state, axes(self.a.sent[-1])[2]), ('flying', 400))
        self.a.altitude = 121.
        self.a.deck.set_sticks([0, 0, 400, 0])
        self.a.step(.1)
        self.assertEqual(axes(self.a.sent[-1])[2], 0)

    def test_one_late_packet_is_not_a_lost_link(self):
        # First real flight: a 0.1 s gap was announced as a lost link.
        self.a.hovering()
        self.a.linked = False
        self.a.step(.6)
        self.assertEqual(self.a.deck.state, 'flying')
        self.a.step(1)
        self.assertEqual(self.a.deck.state, 'link_lost')

    def test_hover_above_the_ground_asks_for_a_second_land(self):
        # First real flight: pushed down to 0.2 m, it waited until L was pressed again.
        self.a.hovering()
        self.a.obeys_land = False
        self.a.deck.land()
        original = self.a.packet

        def protected(packet):
            reply = original(packet)
            if self.a.altitude <= .3:
                self.a.vertical = 0
            return reply
        self.a.packet = protected
        self.a.step(9)
        self.assertIn(('flight_warning', {'code': 'landing_needs_second_command'}), self.a.events)
        self.assertTrue(self.a.motors)
        self.a.obeys_land = True
        self.a.deck.force_land()
        self.a.step(2)
        self.assertFalse(self.a.motors)

    def test_stop_overrides_keys_and_cancels_a_pushed_descent(self):
        self.a.hovering()
        self.a.deck.set_sticks([600, 600, 0, 0])
        self.a.step()
        self.a.sent.clear()
        self.a.deck.stop()
        self.a.step()
        self.assertEqual(axes(self.a.sent[0]), [0, 0, 0, 0])
        self.a.obeys_land = False
        self.a.deck.land()
        self.a.step(4.4)
        self.assertTrue(self.a.deck.pushing)
        self.a.deck.stop()
        self.a.step(.2)
        self.assertEqual((self.a.deck.state, self.a.vertical), ('flying', 0))

    def test_app_that_stops_responding_lands_the_aircraft(self):
        self.a.hovering()
        self.a.step(3.5, app=False)
        self.assertEqual(self.a.deck.state, 'landing')
        self.a.step(4, app=False)
        self.assertFalse(self.a.motors)

    def test_land_on_the_ground_never_starts_a_landing(self):
        """24 December 2026: L right after connecting left the app at "landing" with the aircraft on the floor."""
        self.a.step(.3)
        for ready in (True, False):
            if not ready:  # picture and telemetry, but no control route
                original = self.a.channel.observation
                self.a.channel.observation = lambda: replace(original(), control_ready=False)
                self.a.step(.3)
                self.assertEqual(self.a.deck.state, 'offline')
            self.a.deck.land()
            self.a.deck.force_land()
            self.a.step(1)
            self.assertEqual(self.a.deck.state, 'ready' if ready else 'offline')
            self.assertFalse(self.a.deck.pushing)
        self.assertEqual(self.a.actions(), [])
        self.assertIn(('flight_warning', {'code': 'already_on_ground'}), self.a.events)

    def test_land_still_works_when_nothing_is_known(self):
        self.a.telemetry = False
        self.a.step(.3)
        self.a.deck.land()
        self.assertEqual(self.a.deck.state, 'landing')

    def test_app_crash_at_full_stick_stops_at_once_and_lands(self):
        """24 December 2026: the app crashed while the pilot held a key in the air. The helper sees its input close."""
        self.a.hovering()
        self.a.deck.set_fast(True)
        for _ in range(10):
            self.a.deck.set_sticks([1000, 0, 0, 0])
            self.a.step(.05)
        self.assertGreater(max(abs(v) for p in self.a.sent if p.cmd_id != 0x2a for v in axes(p)), 900)
        self.a.sent.clear()
        done = []
        closing = threading.Thread(target=lambda: done.append(self.a.deck.shutdown()))
        closing.start()
        for i in range(400):  # the same thing the helper does: nobody calls alive() any more
            self.a.step(.05, app=False)
            time.sleep(.002)
            if i == 10:
                late = [axes(p) for p in self.a.sent if p.cmd_id != 0x2a][-3:]
                self.assertTrue(all(abs(v) < 5 for a in late for v in (a[0], a[1], a[3])), late)
            if done:
                break
        closing.join(5)
        self.assertEqual(done, [True])
        self.assertIn('LAND', self.a.actions())
        self.assertFalse(self.a.motors)

    def test_land_requested_during_a_dropout_is_sent_when_the_link_returns(self):
        self.a.hovering()
        self.a.linked = False
        self.a.step(1)
        self.assertEqual(self.a.deck.state, 'link_lost')
        self.a.deck.land()
        self.a.step(1)
        self.assertEqual(self.a.actions(), [])
        self.a.linked = True
        self.a.step(5)
        self.assertIn('LAND', self.a.actions())
        self.assertFalse(self.a.motors)

    def test_hands_off_hover_is_never_mistaken_for_a_lost_controller(self):
        """24 December 2026: after 23 s without a key the aircraft landed by itself."""
        self.a.hovering()
        self.a.step(90)
        self.assertEqual((self.a.mode, self.a.deck.state), (6, 'flying'))
        self.assertGreater(self.a.altitude, 1)
        self.assertTrue(all(axes(p) == [0, 0, 0, 0] for p in self.a.sent))
        self.assertGreater(len(self.a.sent), 1500, 'centred sticks all the time, as from any controller')

    def test_silence_stays_when_the_app_is_gone(self):
        self.a.hovering()
        self.a.step(4, app=False)
        self.assertEqual(self.a.deck.state, 'landing')

    def test_own_landing_is_announced_and_left_alone(self):
        self.a.hovering()
        self.a.mode, self.a.climb = 12, -.2
        self.a.step(2)
        self.assertEqual([d['code'] for e, d in self.a.events if e == 'flight_warning'], ['aircraft_landing_itself'])
        self.assertTrue(self.a.deck.status()['landing_itself'])
        self.assertEqual(self.a.actions(), [])

    def test_up_key_cancels_the_aircrafts_own_landing(self):
        self.a.hovering()
        self.a.mode, self.a.climb = 12, -.2
        self.a.step(1)
        for _ in range(6):
            self.a.deck.set_sticks([0, 0, 200, 0])
            self.a.step()
        height = self.a.altitude
        self.a.step(5)
        self.assertEqual(self.a.actions(), ['CANCEL_LANDING'])
        self.assertGreater(self.a.altitude, height - .1)
        self.assertFalse(self.a.deck.status()['landing_itself'])

    def test_critical_battery_landing_is_not_cancelled_by_the_up_key(self):
        self.a.hovering()
        self.a.battery, self.a.battery_flags = 8, 1 << 3
        self.a.mode, self.a.climb = 12, -.2
        for _ in range(20):
            self.a.deck.set_sticks([0, 0, 200, 0])
            self.a.step()
        self.assertEqual(self.a.actions(), [])
        self.assertIn('aircraft_landing_battery', [d.get('code') for e, d in self.a.events])

    def test_stop_cancels_a_landing(self):
        self.a.hovering()
        self.a.deck.land()
        self.a.step(.5)
        self.assertEqual(self.a.mode, 12)
        self.a.deck.stop()
        self.a.step(.3)
        height = self.a.altitude
        self.a.step(3)
        self.assertEqual(self.a.actions(), ['LAND', 'CANCEL_LANDING'])
        self.assertAlmostEqual(self.a.altitude, height, delta=.02)
        self.assertEqual(self.a.deck.state, 'flying')
        self.a.deck.land()                       # and landing still works afterwards
        self.a.step(5)
        self.assertFalse(self.a.motors)

    def test_refused_cancel_is_reported_and_not_repeated_forever(self):
        self.a.hovering()
        self.a.obeys_cancel = False
        self.a.deck.land()
        self.a.step(.2)
        self.a.climb = -.05
        self.a.deck.stop()
        self.a.step(6)
        self.assertEqual(self.a.actions().count('CANCEL_LANDING'), 3)
        self.assertIn(('flight_warning', {'code': 'landing_cancel_refused'}), self.a.events)

    def test_stop_in_a_normal_hover_sends_no_cancel(self):
        self.a.hovering()
        self.a.deck.stop()
        self.a.step(2)
        self.assertEqual(self.a.actions(), [])

    def test_land_during_takeoff(self):
        self.a.step(.2)
        self.a.deck.takeoff(True)
        self.a.step(1)
        self.a.deck.land()
        self.a.step(5)
        self.assertFalse(self.a.motors)


if __name__ == '__main__':
    unittest.main()
