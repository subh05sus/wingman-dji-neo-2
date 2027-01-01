import pytest

from app.commands import understand


@pytest.mark.parametrize('words', ['Stop!', 'stop', 'STOP STOP', 'freeze', 'hold on', 'wait', 'hey wingman stop', 'please stop now', 'ruko', 'abort', 'drone stop', 'stop following me', 'just stop', 'ok stop it', 'halt'])
def test_stop_is_always_understood(words):
    assert understand(words)[0] == 'stop'


@pytest.mark.parametrize('words', ['land', 'Land now', 'please land', 'land the drone', 'set it down', 'touch down', 'wingman, land'])
def test_land(words):
    assert understand(words)[0] == 'land'


@pytest.mark.parametrize('words', ["don't stop", 'read that stop sign', 'is it safe to land there?', 'what do you see?', 'film me like a hero intro', 'where is my bottle', 'fly to the kitchen', 'how high are you', 'tell me about the land here'])
def test_the_rest_goes_to_claude(words):
    assert understand(words) is None


@pytest.mark.parametrize('words, name, arguments', [
    ('go up two meters', 'move', {'up': 2}), ('move back one and a half metres', 'move', {'forward': -1.5}), ('go to the left by 5 metres', 'move', {'right': -5}), ('turn right 90 degrees', 'move', {'turn': 90}),
    ('turn around', 'move', {'turn': 180}), ('descend 3 m', 'move', {'up': -3}), ('circle that tree', 'shot', {'kind': 'circle', 'thing': 'that tree'}), ('follow me', 'shot', {'kind': 'follow', 'thing': 'me'}),
    ('do a dronie', 'shot', {'kind': 'dronie'}), ('look straight down', 'camera', {'pitch': -90}), ('come back', 'come_back', {}), ('take a picture', 'photo', {}), ('stop recording', 'record', {'on': False}),
    ('night vision', 'view', {'mode': 'night'}), ('found it', 'hunt_check', {}), ('scan this room', 'scan_start', {}), ('guard mode', 'guard', {'on': True}), ('stop guarding', 'guard', {'on': False}),
    ("let's play hide and seek", 'hide_and_seek', {}), ('lock on the red car', 'lock_on', {'thing': 'red car'}),
])
def test_plain_commands(words, name, arguments):
    found = understand(words)
    assert found and found[:2] == (name, arguments)


def test_take_off_only_asks():
    assert understand('take off')[0] == 'request_takeoff'


def test_long_distances_are_capped():
    assert understand('go forward 500 metres')[1] == {'forward': 20}
