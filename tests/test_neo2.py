"""The link to the real drone, against a stand-in for the bridge. No radio, no Wi-Fi change, no drone."""
import json
import sys
import time
from pathlib import Path

import pytest

from app.core import Frames, Hub
from app.neo2 import Neo2Link


class NoWifi:
    interface = 'test0'

    def __init__(self): self.joined, self.restored = None, False

    def join(self, name, password):
        self.joined = name
        return True

    def restore(self): self.restored = True


def wait(check, seconds=12):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(.02)
    return False


@pytest.fixture
def connect(tmp_path, monkeypatch):
    links = []

    def make(braking='on', mode='fly'):
        monkeypatch.setenv('FAKE_BRAKING', braking)
        monkeypatch.setenv('FAKE_LOG', str(tmp_path / 'log'))
        heard = []
        hub = Hub()
        hub.listeners.add(heard.append)
        link = Neo2Link(Frames(), hub, mode, [sys.executable, str(Path(__file__).parent / 'fake_bridge.py')], NoWifi())
        link.heard, link.log = heard, lambda: [json.loads(line) for line in (tmp_path / 'log').read_text().splitlines()]
        link.start()
        links.append(link)
        return link
    yield make
    for link in links:
        link.close()
        assert wait(lambda link=link: link.process.poll() is not None)


def test_connects_shows_the_picture_and_checks_the_brake(connect):
    link = connect()
    assert wait(lambda: link.telemetry().braking == 'on')
    assert link.problem() is None
    assert wait(lambda: link.frames.latest()[0] is not None), 'no picture came through the H.265 decoder'
    assert link.frames.latest()[0].shape == (720, 1280, 3)
    opened = next(m for m in link.log() if m['command'] == 'connect')
    assert opened['mode'] == 'fly' and opened['profile'] == 'outdoor'
    assert link.wifi.joined == 'DJI-NEO2-TEST'


def test_the_wifi_password_is_never_shown_or_passed_on(connect):
    link = connect()
    assert wait(lambda: link.telemetry().state == 'ready')
    assert 'not-a-real-password' not in json.dumps(link.heard, default=str) + link.telemetry().message


@pytest.mark.parametrize('answer, state', [('off', 'off'), ('no_answer', 'unknown'), ('accepted', 'unknown')])
def test_every_other_brake_answer_blocks_takeoff(connect, answer, state):
    link = connect(answer)
    assert wait(lambda: link.telemetry().braking == state)
    assert link.problem()
    assert [m['enabled'] for m in link.log() if m.get('action') == 'avoidance'] == [True] * 3


def test_the_picture_only_mode_sends_no_flight_command(connect):
    link = connect(mode='view')
    assert wait(lambda: link.telemetry().state == 'ready')
    time.sleep(.3)
    assert not link.can_fly and not [m for m in link.log() if m['command'] == 'flight']


def test_closing_says_goodbye_and_gives_the_wifi_back(connect):
    link = connect()
    assert wait(lambda: link.telemetry().state == 'ready')
    link.takeoff()
    assert wait(lambda: link.telemetry().airborne)
    link.close()
    assert wait(lambda: link.process.poll() is not None) and wait(lambda: link.wifi.restored)
    assert link.log()[-2:] == [{'command': 'disconnect'}, 'input closed']
