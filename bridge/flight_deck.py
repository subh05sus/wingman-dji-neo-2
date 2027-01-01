"""Keyboard flight for the Neo 2: one small supervisor above the vendored channel.

Rules, in order of importance:
  1. No fresh stick message for 250 ms means neutral sticks (the aircraft hovers).
  2. LAND always wins. If the aircraft does not descend, the sticks push it down.
  3. If the app disappears while airborne, the aircraft is landed.
  4. Take-off needs an explicit operator confirmation and fresh telemetry. How full the
     battery must be is the aircraft's decision and the pilot's, not ours.
  5. Nothing here can cut the motors in the air.
  6. While the app is alive the aircraft hears the sticks all the time, also when they
     are centred, as from any controller.

Automatic shots and routes stay within what upstream has flown on a Neo 2 (600 of 1000
horizontally and in yaw, 400 vertically). The pilot's own keys use the whole stick.
"""
from dataclasses import dataclass
import math
import struct
import threading
import time

from neo2_control.duml import DumlPacket
from neo2_control.flight import (FlightAction, TRANSLATION_HORIZONTAL_CHANNEL_LIMIT as HORIZONTAL,
                                 TRANSLATION_VERTICAL_CHANNEL_LIMIT as VERTICAL)
from neo2_control.flight_channel import FlightChannel
from neo2_control.flight_observation import FlightObserver
from neo2_control.telemetry import FcOsd

YAW = 600
FULL = 1000  # the pilot's own keys: the whole stick on every axis
NEUTRAL = (0, 0, 0, 0)


@dataclass(frozen=True)
class Profile:
    altitude: float
    distance: float
    seconds: float


# The app flies 'free': the user decides where and how, 120 m is the legal ceiling. The bounded ones remain for trials.
PROFILES = {'office': Profile(1.8, 5., 240.), 'outdoor': Profile(30., 60., 900.), 'free': Profile(120., math.inf, math.inf)}
AUTO_LANDING = 12  # flight mode the aircraft reports while it lands, whoever started it
AIRPORT_LANDING = 0x14  # landing reason: the aircraft leaves a zone where it must not fly
FAR = 60.  # metres from take-off; only a notice, the Wi-Fi range has never been measured


def _with_reasons(fields):
    """Adds what the package does not decode: why the aircraft lands or keeps its motors off.

    Offsets of the general flight status (3, 0x43) as published for DJI aircraft since the
    Phantom 3; not yet confirmed on a Neo 2, so they only inform (see AIRPORT_LANDING).
    """
    def decode(self):
        result = fields(self)
        for name, offset, mask in (('controller_lost', 30, 0x80), ('landing_reason', 37, 0xff), ('start_refusal', 38, 0x7f)):
            if len(self.payload) > offset:
                value = self.payload[offset] & mask
                result[name] = {'value': bool(value) if mask == 0x80 else value, 'raw_hex': self.payload[offset:offset + 1].hex(),
                                'offset_bytes': offset, 'length_bytes': 1, 'unit': 'code', 'valid': True, 'reason': 'decoded'}
        return result
    decode.adds_reasons = True
    return decode


if not getattr(FcOsd.fields, 'adds_reasons', False):
    FcOsd.fields = _with_reasons(FcOsd.fields)


class DeckObserver(FlightObserver):
    """Upstream's evidence checks, minus the limits that would block a descent.

    In the air a low battery or too much height must never take the controls
    away, so FlightDeck clamps the commands instead. Identity, freshness and
    control-route requirements are unchanged.
    """
    mode, battery_wants_landing = None, False
    controller_lost = landing_reason = start_refusal = avoidance_flag = None

    def update(self, route, telemetry, battery, wifi_control, now, **evidence):
        super().update(route, telemetry, battery, wifi_control, now, **evidence)
        fc = power = None
        if self.route is not None:
            fc = self._select(telemetry, (3, 0x43), now, sender=3, receivers=(2, 0xe, 0xaa))
            power = self._select(battery, (3, 0x55), now, sender=3, maximum_age=self.BATTERY_MAXIMUM_AGE)
        for name, field in (('mode', 'flight_mode'), ('controller_lost',) * 2, ('landing_reason',) * 2, ('start_refusal',) * 2):
            setattr(self, name, None if fc is None else self._value(fc, field))
        # Bit 2 of the state push (3, 0x53): obstacle avoidance switched on. From older aircraft, to compare.
        flag = self._landing_flag
        raw = '' if flag is None else flag.get('raw_payload_hex') or ''
        self.avoidance_flag = bool(int(raw[:2], 16) & 2) if len(raw) >= 2 else None
        if power is not None:
            self.battery_wants_landing = any(self._value(power, name) is True for name in (
                'require_land_low_voltage', 'require_land_smart_percent'))

    def permits_yaw_trial(self, now, *, airborne, minimum_battery_percent=0., maximum_altitude_m=1.5):
        sample = self.read(now)
        current = (sample is not None and sample.motion_received_at is not None
                   and 0 <= now - sample.motion_received_at <= self.MAXIMUM_AGE
                   and sample.control_received_at is not None
                   and 0 <= now - sample.control_received_at <= self.MAXIMUM_AGE
                   and self.route.host_control is not None and self.route.host_control.permits_control(now)
                   and sample.control_ready is True)
        if not current:
            return False
        if airborne:
            return sample.flying is True or sample.motors_on is True
        return bool(sample.flying is False and sample.motors_on is False
                    and sample.battery_received_at is not None
                    and 0 <= now - sample.battery_received_at <= self.BATTERY_MAXIMUM_AGE
                    and sample.battery_percent is not None
                    and sample.altitude_m is not None and abs(sample.altitude_m) <= 5)


class DeckChannel(FlightChannel):
    """The vendored channel in its bounded translation profile."""
    trial_altitude_limit = 120.
    fast = False

    def trial_channels_allowed(self, channels):
        if self.fast:
            return all(abs(v) <= FULL for v in channels)
        return super().trial_channels_allowed(channels)

    def __init__(self, *, clock=time.monotonic):
        super().__init__(clock=clock, yaw_trial=True, translation_trial=True, yaw_channel_limit=YAW)
        # The package stops yaw at 600; the pilot's own keys may use all of it.
        self._yaw_channel_limit = FULL
        self._yaw_limits['maximum_channel'] = FULL
        self.observer = DeckObserver()
        self.avoidance, self.setting, self.started_at = Avoidance(), None, -math.inf

    def _parked(self, now):
        sample = None if self.observer is None else self.observer.read(now)
        return (sample is not None and sample.flying is False and sample.motors_on is False
                and self.clock() - self.started_at > 5)  # the motors are only reported a moment after take-off

    def next_packet(self, now, next_sequence):
        packet = super().next_packet(now, next_sequence)
        with self.lock:
            if packet is None and self.scheduled is None and self.action is None and self._available(now) and self._parked(now):
                packet = self.setting = self.avoidance.packet(now, next_sequence)
        return packet

    def can_send(self, sequence, now):
        with self.lock:
            if self.setting is None or self.setting.seq != sequence:
                return super().can_send(sequence, now)
            if self._available(now) and self._parked(self.clock()):
                return True
            self.setting = None
            return False

    def sent(self, sequence, now):
        with self.lock:
            if self.setting is None or self.setting.seq != sequence:
                return super().sent(sequence, now)
            self.setting = None
            self.avoidance.sent(now)

    def receive(self, packet, now):
        with self.lock:
            if not self.avoidance.receive(packet):
                super().receive(packet, now)

    def submit_cancel_landing(self, *, expires_at):
        """CANCEL_LANDING is named by the package but not offered by its channel.

        It passes the same preflight as a neutral stick: airborne, fresh, owned control route.
        """
        with self.lock:
            item = self._intent('action', expires_at, action='cancel_landing', channels=list(NEUTRAL),
                                yaw_limits=dict(self._yaw_limits))
            for old in (self.action, self.control):
                if old is not None:
                    self._finish(old, 'superseded', reason='landing_cancelled')
            self.action = item


class Avoidance:
    """The aircraft's own obstacle brake: the switch DJI Fly calls "Manual Obstacle Avoidance".

    One parameter of the flight controller, addressed by the hash of its name, so another
    firmware cannot turn it into a different one: g_config.avoid_obstacle_limit_cfg.user_avoid_enable_0,
    0 is off, 1 the default. DJI Fly was seen writing this hash to the first Neo over Wi-Fi and other
    people switched it off on a Neo 2 over USB; through this link it is new, so every step is
    reported and the value is read back. Only written on the ground with the motors off.
    """
    HASH = 0x402964f2
    READ, WRITE = 0xf8, 0xf9
    TRIES, WAIT = 3, .7

    def __init__(self, emit=lambda event, **detail: None):
        self.emit = emit
        self.steps, self.current, self.wanted = [], None, None
        self.original = self.value = None
        self.accepted = False

    def request(self, enabled):
        self.wanted, self.accepted, self.value, self.current = enabled, False, None, None
        self.steps = [('before', self.READ), ('write', self.WRITE), ('after', self.READ)]

    def _next(self):
        if self.current is None and self.steps:
            name, command = self.steps.pop(0)
            self.current = {'name': name, 'command': command, 'tries': 0, 'sent_at': None, 'packet': None}
        return self.current

    def packet(self, now, next_sequence):
        step = self._next()
        if step is None or step['sent_at'] is not None and now - step['sent_at'] < self.WAIT:
            return None
        if step['tries'] >= self.TRIES:
            self.emit('avoidance', step=step['name'], answer=None)
            self._done()
            return self.packet(now, next_sequence)
        payload = struct.pack('<I', self.HASH)
        if step['command'] == self.WRITE:
            payload += bytes([(self.original if self.original in (1, 2) else 1) if self.wanted else 0])
        step['packet'] = DumlPacket(2, 3, next_sequence(), 0x40, 3, step['command'], payload)
        return step['packet']

    def sent(self, now):
        self.current['sent_at'] = now
        self.current['tries'] += 1

    def receive(self, packet):
        step = self.current
        if (step is None or step['packet'] is None or packet.cmd_type not in (0x80, 0xc0) or packet.sender & 0x1f != 3
                or (packet.receiver, packet.seq, packet.cmd_set, packet.cmd_id) != (2, step['packet'].seq, 3, step['command'])):
            return False
        body = packet.payload
        known = len(body) >= 6 and body[0] == 0 and struct.unpack_from('<I', body, 1)[0] == self.HASH
        if known and step['command'] == self.READ:
            if step['name'] == 'before' and body[5] in (1, 2):
                self.original = body[5]
            self.value = body[5]
        if step['command'] == self.WRITE:
            self.accepted = known
        self.emit('avoidance', step=step['name'], answer=body[:16].hex(), value=body[5] if known else None)
        self._done()
        return True

    def _done(self):
        last = self.current['name'] == 'after'
        self.current = None
        if last:
            off = self.value == 0 if self.value is not None else None
            result = ('off' if off else 'on') if off is not None else 'accepted' if self.accepted else 'no_answer'
            self.emit('avoidance_result', wanted=self.wanted, result=result)


def clamp(value, limit):
    return max(-limit, min(limit, int(value)))


class FlightDeck:
    INTERVAL = .05
    STICK_AGE = .25
    APP_AGE = 3.
    STALL_SECONDS = 2.5       # the real Neo 2 ignored LAND at 0.5 m; it obeys the sticks
    NEAR_GROUND_SECONDS = 2.  # then it hovers just above the ground and wants a second LAND
    LINK_GRACE = .35          # one late packet is not a lost link
    STALL_DESCENT = .25
    REASON_WAIT = .6          # the reason for a refused take-off may follow the refusal
    CANCEL_ATTEMPTS = 3

    def __init__(self, channel, emit, *, clock=time.monotonic):
        self.channel, self.emit, self.clock = channel, emit, clock
        channel.avoidance.emit = emit
        self.lock = threading.RLock()
        self.profile = PROFILES['office']
        self.state = 'offline'
        self.sticks, self.sticks_at, self.moved_at = NEUTRAL, -math.inf, -math.inf
        self.app_at = clock()
        self.airborne_at = self.takeoff_at = self.land_at = self.land_altitude = None
        self.land_sent_at = self.confirm_at = -math.inf
        self.pushing = False
        self.cancel_at = -math.inf
        self.refused_at = None
        self.cancels = 0          # attempts left to call off a landing
        self.landing_itself = self.up_cancelled = False
        self.push_at = self.push_altitude = None
        self.linked_at = -math.inf
        self.last_airborne = False
        self.last_sample = None
        self.warned = set()
        self.reason = None
        self.stopping = threading.Event()
        self.thread = None

    # ---------------------------------------------------------- operator input
    def alive(self):
        with self.lock:
            self.app_at = self.clock()

    def set_profile(self, name):
        with self.lock:
            if self.last_airborne:
                raise ValueError('profile_locked_in_flight')
            self.profile = PROFILES[name]
            self.channel.fast = False

    def set_fast(self, enabled):
        """The whole stick for the pilot's own keys; automatic flight stays at 60 %."""
        with self.lock:
            if type(enabled) is not bool:
                raise ValueError('fast_must_be_boolean')
            if self.channel.fast and not enabled:
                self.sticks = self._clamped(self.sticks, False)
            self.channel.fast = enabled

    def set_avoidance(self, enabled):
        with self.lock:
            if type(enabled) is not bool:
                raise ValueError('avoidance_must_be_boolean')
            if self.last_airborne:
                raise ValueError('avoidance_only_on_ground')
            with self.channel.lock:
                self.channel.avoidance.request(enabled)

    @staticmethod
    def _clamped(channels, fast):
        return tuple(clamp(v, limit) for v, limit in zip(channels, (FULL,) * 4 if fast else (HORIZONTAL, HORIZONTAL, VERTICAL, YAW)))

    def set_sticks(self, channels):
        with self.lock:
            if (not isinstance(channels, (list, tuple)) or len(channels) != 4
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in channels)):
                raise ValueError('four_stick_values_required')
            self.app_at = self.sticks_at = self.clock()
            self.sticks = self._clamped(channels, self.channel.fast)

    def stop(self):
        """Hover now. Also calls off a landing, whoever started it."""
        with self.lock:
            now = self.clock()
            self.sticks, self.sticks_at, self.moved_at = NEUTRAL, now, now
            self.pushing = False
            landing = self.state == 'landing' or self._landing_mode()
            if self.state == 'landing':
                self._set('flying', 'operator_stop')
            if landing and self.last_airborne and not self._leaving_zone():
                self._cancel_landing(now)
            else:
                self._neutral(now)

    def takeoff(self, confirmed):
        with self.lock:
            now = self.clock()
            sample = self.channel.observation()
            if confirmed is not True:
                raise ValueError('ground_confirmation_required')
            if self.state != 'ready' or sample is None:
                raise ValueError('aircraft_not_ready')
            self.channel.confirm_ground(self.channel.ground_confirmation_key(now), now)
            self.channel.submit_action(FlightAction.TAKEOFF, expires_at=self.clock() + .24)
            self.sticks, self.takeoff_at, self.refused_at = NEUTRAL, now, None
            self.channel.started_at = now
            self.warned.clear()
            self._set('taking_off', 'operator_takeoff')

    def _on_ground(self, now):
        """The aircraft itself says so, just now. Not knowing is not the same as standing on the ground."""
        sample = self.channel.observation() or self.last_sample
        return (sample is not None and sample.flying is False and sample.motors_on is False
                and sample.motion_received_at is not None and now - sample.motion_received_at <= 1.5)

    def land(self, reason='operator_land'):
        with self.lock:
            if self.state in ('ready', 'offline') and self._on_ground(self.clock()):
                self.emit('flight_warning', code='already_on_ground')
                return
            if self.state in ('landing', 'offline') and self.land_at is not None:
                return
            now = self.clock()
            self.land_at, self.land_altitude, self.pushing = now, self._altitude(), False
            self.push_at = self.push_altitude = None
            self.cancels = 0
            self.warned.discard('landing_needs_second_command')
            self.sticks = NEUTRAL
            self._set('landing', reason)
            self._send_land(now)

    def force_land(self):
        with self.lock:
            self.land()
            if self.state != 'landing':
                return
            self.pushing = True
            try:
                self.channel.submit_action(FlightAction.FORCE_LANDING, expires_at=self.clock() + .24)
            except (ValueError, RuntimeError) as error:
                self.emit('flight_warning', code=str(error))

    # ------------------------------------------------------------- supervision
    def _set(self, state, reason=None):
        if state != self.state:
            self.state, self.reason = state, reason
            if state != 'landing':
                self.land_at = None
            self.emit('flight_state', state=state, reason=reason)

    def _warn(self, code):
        if code not in self.warned:
            self.warned.add(code)
            self.emit('flight_warning', code=code)

    def _altitude(self):
        sample = self.channel.observation() or self.last_sample
        return None if sample is None else sample.altitude_m

    def _control(self, channels, now):
        try:
            self.channel.submit_control(channels, expires_at=now + .2)
        except (ValueError, RuntimeError):
            pass  # A missing route shows up as state 'offline'; the aircraft hovers by itself.

    def _landing_mode(self):
        return self.channel.observer.mode == AUTO_LANDING

    def _leaving_zone(self):
        return self._landing_mode() and self.channel.observer.landing_reason == AIRPORT_LANDING

    def _cancel_landing(self, now):
        self.cancels = self.CANCEL_ATTEMPTS
        self.cancel_at = -math.inf
        self._keep_cancelling(now)

    def _keep_cancelling(self, now):
        """Repeats an unanswered cancel a few times, then says that it did not work."""
        if not self.cancels or now - self.cancel_at < .6:
            return
        if self.cancel_at > -math.inf and not self._landing_mode():
            self.cancels = 0
            return
        if self.cancels == 1 and self.cancel_at > -math.inf:
            self.cancels = 0
            self.emit('flight_warning', code='landing_cancel_refused')
            return
        try:
            self.channel.submit_cancel_landing(expires_at=self.clock() + .24)
        except (ValueError, RuntimeError):
            return  # Tried again on the next tick.
        if self.cancel_at > -math.inf:
            self.cancels -= 1
        self.cancel_at = now

    def _own_landing(self, up):
        """The aircraft lands although nobody asked: say so; the pilot's up key calls it off."""
        now = self.clock()
        own = self._landing_mode() and not self.cancels
        if own and not self.landing_itself:
            self.up_cancelled = False
            self.emit('flight_warning', code='aircraft_landing_battery' if self.channel.observer.battery_wants_landing
                      else 'aircraft_landing_zone' if self._leaving_zone() else 'aircraft_landing_itself',
                      why=self.channel.observer.landing_reason, controller_lost=self.channel.observer.controller_lost)
        self.landing_itself = own
        if own and up > 0 and not self.up_cancelled and not self.channel.observer.battery_wants_landing and not self._leaving_zone():
            self.up_cancelled = True
            self._cancel_landing(now)

    def _neutral(self, now):
        self._control(NEUTRAL, now)

    def _send_land(self, now):
        try:
            self.channel.submit_landing(expires_at=now + .24)
            self.land_sent_at = now
        except (ValueError, RuntimeError):
            pass  # Retried every tick until the route accepts it.

    def tick(self):
        with self.lock:
            now = self.clock()
            sample = self.channel.observation()
            fresh = sample is not None and sample.motion_received_at is not None and now - sample.motion_received_at <= .5
            if fresh:
                self.last_sample = sample
                self.last_airborne = sample.flying is True or sample.motors_on is True
            if not fresh or not sample.control_ready:
                if self.state == 'landing' and fresh and now - self.land_at > 1 and self._on_ground(now):
                    self.pushing = False  # down, although the control route is gone
                    self._set('offline', 'landed')
                elif self.state == 'landing':
                    self._landing(now, None)
                elif self.last_airborne:
                    if now - self.linked_at > self.LINK_GRACE:
                        self._set('link_lost', 'telemetry_or_route_missing')
                else:
                    self._set('offline', 'telemetry_or_route_missing')
                return
            self.linked_at = now
            if not self.last_airborne:
                self._grounded(now)
                return
            if self.airborne_at is None:
                self.airborne_at = now
            if self.state in ('offline', 'ready', 'link_lost'):
                self._set('flying', 'airborne_observed')
            if self.state == 'landing':
                self.landing_itself = False
                self._landing(now, sample)
                return
            self._keep_cancelling(now)
            if now - self.app_at > self.APP_AGE:
                self.land('app_not_responding')
                return
            if self.state == 'taking_off':
                if sample.flying is True and now - self.takeoff_at > 2.5:
                    self._set('flying', 'takeoff_complete')
                return
            if now - self.airborne_at > self.profile.seconds:
                self.land('flight_time_limit')
                return
            if sample.battery_percent is not None and sample.battery_percent <= 20:
                self._warn('battery_low')
            self._fly(now, sample)

    def _grounded(self, now):
        self.airborne_at, self.pushing = None, False
        self.cancels, self.landing_itself = 0, False
        if self.state == 'taking_off':
            receipt = self.channel.snapshot()['history']
            refused = [r for r in receipt if r.get('action') == 'takeoff' and r['state'] in ('rejected', 'cancelled', 'expired')
                       and r['created_at'] >= self.takeoff_at]
            if refused and self.refused_at is None:
                self.refused_at = now
            why = self.channel.observer.start_refusal
            if (self.refused_at is not None and (why or now - self.refused_at >= self.REASON_WAIT)) or now - self.takeoff_at > 8:
                answer = refused[-1] if refused else {}
                self.emit('flight_warning', code='takeoff_refused', why=why, answer=answer.get('status_code'),
                          state=answer.get('state'), detail=answer.get('reason'))
                self._set('ready', 'takeoff_refused')
        elif self.state != 'ready':
            # Right after LAND the last "grounded" sample may predate take-off.
            self._set('ready', 'landed' if self.state == 'landing' else 'on_ground')

    def _fly(self, now, sample):
        sticks = self.sticks if now - self.sticks_at <= self.STICK_AGE else NEUTRAL
        right, forward, up, turn = sticks
        self._own_landing(up)
        if up > 0 and (sample.altitude_m is None or sample.altitude_m >= self.profile.altitude):
            up = 0
            self._warn('altitude_limit')
        elif sample.altitude_m is not None and sample.altitude_m < self.profile.altitude - .5:
            self.warned.discard('altitude_limit')
        if sample.distance_m is not None and sample.distance_m > FAR:
            self._warn('far_from_home')
        if sample.distance_m is not None and sample.distance_m > self.profile.distance:
            right, forward = int(right * .4), int(forward * .4)
            self._warn('distance_limit')
        sticks = (right, forward, up, turn)
        if any(sticks):
            self.moved_at = now
        # Centred sticks are sent too. One such packet a second was not enough: the aircraft
        # still landed 24.8 s after the last key (24 December 2026, 19:49). It is left alone
        # while it lands by itself.
        if any(sticks) or now - self.moved_at <= 1 or not self.landing_itself:
            self._control(sticks, now)

    def _landing(self, now, sample):
        if sample is None:
            if now - self.land_sent_at > .5:
                self._send_land(now)
            return
        status = self.channel.landing_confirmation_status(now)
        if status.get('evidence_available') and now - self.confirm_at > 1:
            try:
                key = self.channel.landing_confirmation_key(now, since=self.land_at)
                self.channel.submit_action(FlightAction.CONFIRM_LANDING, expires_at=self.clock() + .24,
                                           confirmation_key=key, since=self.land_at)
                self.confirm_at = now
            except (ValueError, RuntimeError):
                pass
        if self.pushing:
            self._control((0, 0, -VERTICAL, 0), now)
            altitude = sample.altitude_m
            if self.push_at is None or altitude is None or self.push_altitude is None or altitude < self.push_altitude - .05:
                self.push_at, self.push_altitude = now, altitude
            elif now - self.push_at > self.NEAR_GROUND_SECONDS:
                # Its own landing protection may have a reason, so only the pilot overrides it.
                self._warn('landing_needs_second_command')
            return
        if self.land_sent_at < self.land_at or (now - self.land_sent_at > 1.5 and not self._descending(sample)):
            self._send_land(now)
        if now - self.land_at > self.STALL_SECONDS and not self._descending(sample):
            self.pushing = True
            self.emit('flight_warning', code='landing_stalled_descending_with_sticks')

    def _descending(self, sample):
        return (sample.altitude_m is not None and self.land_altitude is not None
                and self.land_altitude - sample.altitude_m >= self.STALL_DESCENT)

    def status(self):
        with self.lock:
            now = self.clock()
            sample = self.last_sample
            ring = self.channel.proximity(now)
            return {'state': self.state, 'reason': self.reason, 'airborne': self.last_airborne,
                    'flight_seconds': 0 if self.airborne_at is None else now - self.airborne_at,
                    'distance': None if sample is None else sample.distance_m,
                    'mode': getattr(self.channel.observer, 'mode', None), 'landing_itself': self.landing_itself,
                    'battery_wants_landing': self.channel.observer.battery_wants_landing,
                    'landing_reason': self.channel.observer.landing_reason, 'start_refusal': self.channel.observer.start_refusal,
                    'avoidance_flag': self.channel.observer.avoidance_flag, 'controller_lost': self.channel.observer.controller_lost,
                    'altitude_limit': self.profile.altitude, 'pushing_down': self.pushing,
                    'proximity': None if ring is None or ring['age_seconds'] > 1 else ring['sectors_min_raw']}

    # --------------------------------------------------------------- lifecycle
    def start(self):
        self.thread = threading.Thread(target=self._run, name='farchon-flight', daemon=True)
        self.thread.start()

    def _run(self):
        while not self.stopping.wait(self.INTERVAL):
            try:
                self.tick()
            except Exception as error:  # The loop itself must survive anything.
                self._warn('supervisor_' + type(error).__name__)

    def shutdown(self, timeout=60):
        """Lands first when airborne; the link is only released afterwards."""
        deadline = self.clock() + timeout
        if self.last_airborne:
            self.land('app_closed')
            while self.last_airborne and self.clock() < deadline:
                time.sleep(.1)
        self.stopping.set()
        if self.thread is not None:
            self.thread.join(2)
        return not self.last_airborne
