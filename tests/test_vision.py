"""Finding a target again after a slow answer."""
import numpy as np

from app.core import Frames, Hub
from app.vision import Lock, Vision, alike, looks


def vision(*tracks):
    frames = Frames()
    frames.put(np.zeros((90, 160, 3), np.uint8))
    v = Vision(frames, Hub())
    v.tracks = [{'id': i, 'label': label, 'box': box, 'score': .9, 'hits': 5, 'at': 0.} for i, label, box in tracks]
    return v


def test_follows_what_moved_while_claude_was_looking():
    v = vision((7, 'person', (.1, .3, .1, .4)), (8, 'person', (.7, .3, .1, .4)))
    _, then = v.snapshot()
    v.tracks[0]['box'] = (.3, .3, .1, .4)
    assert v.catch_up((.11, .31, .1, .38), then) == (.3, .3, .1, .4)


def test_a_slightly_wrong_box_still_finds_a_small_person():
    v = vision((7, 'person', (.50, .40, .02, .10)), (9, 'person', (.60, .40, .02, .10)))
    _, then = v.snapshot()
    assert v.catch_up((.508, .41, .024, .09), then) == (.50, .40, .02, .10)
    assert v.catch_up((.1, .1, .5, .5), then, 9) == (.60, .40, .02, .10)      # Claude named the number


def test_does_not_guess_when_nothing_matches():
    v = vision((7, 'person', (.1, .3, .1, .4)))
    _, then = v.snapshot()
    assert v.catch_up((.5, .5, .2, .2), then) is None
    v.tracks = []
    assert v.catch_up((.1, .3, .1, .4), then) is None


def test_a_person_straight_ahead_is_measured_and_others_are_not():
    v = vision((1, 'person', (.45, .1, .1, .8)), (2, 'person', (.0, .0, .2, 1.)))
    v.aspect = 16 / 9
    assert 1.5 < v.person_ahead() < 3.5
    v.tracks = v.tracks[1:]
    assert v.person_ahead() is None


def scene(x, shirt, tall=60):
    """A grey wall with one simple figure: head, shirt, trousers."""
    image = np.full((240, 420, 3), 150, np.uint8)
    wide = tall // 3
    image[150 - tall:150 - tall * 5 // 6, x:x + wide] = 120, 160, 210
    image[150 - tall * 5 // 6:150 - tall // 2, x:x + wide] = shirt
    image[150 - tall // 2:150, x:x + wide] = 90, 60, 40
    return image, (x / 420, (150 - tall) / 240, wide / 420, tall / 240)


class Quiet:
    """A tracker that sees nothing, so only the detector's answers count."""
    def init(self, *_): pass
    def update(self, image): return False, (0, 0, 1, 1)
    def getTrackingScore(self): return 0.


def lock_on(image, box):
    lock = object.__new__(Lock)
    lock.tracker, lock.label, lock.known, lock.state, lock.score, lock.lost_at = Quiet(), 'person', True, 'locked', 1., None
    lock.weak = lock.doubt = 0
    lock.speed, lock.tall = (0., 0.), box[3]
    lock._set(image, box)
    lock.print = lock._looks(image, box)
    return lock


RED, GREEN = (40, 40, 200), (60, 170, 60)


def test_shirts_tell_people_apart():
    a, at = scene(100, RED)
    b, there = scene(160, GREEN)
    assert alike(looks(a, at, True), looks(b, there, True)) < .2 < .8 < alike(looks(a, at, True), looks(*scene(180, RED), True))


def test_the_lock_does_not_jump_to_a_stranger():
    lock = lock_on(*scene(100, GREEN))
    for _ in range(5):
        image, box = scene(102, RED)
        lock.correct(image, [('person', .9, *box)])
    assert lock.state == 'lost'
    image, box = scene(130, GREEN)
    lock.correct(image, [('person', .9, *scene(20, RED)[1]), ('person', .9, *box)])
    assert lock.state == 'locked' and abs(lock.box[0] - box[0]) < .01


def test_a_few_weak_pictures_do_not_lose_the_target():
    image, box = scene(100, RED)
    lock = lock_on(image, box)
    for _ in range(4):
        lock.follow(image)
    assert lock.state == 'locked'
    for _ in range(4):
        lock.follow(image)
    assert lock.state == 'lost'


def test_a_walker_stays_one_person():
    v, clock = vision(), [0.]
    v.tracks = []
    for k in range(12):         # moves more than their own width between two looks
        v._associate([('person', .9, .1 + k * .03, .4, .022, .12), ('person', .9, .8, .4, .03, .15)])
        for t in v.tracks:
            t['at'] -= .2
    assert len(v.tracks) == 2 and v.next_id == 3
