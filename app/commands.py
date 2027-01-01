"""Plain commands that must work at once and without the internet. Everything else goes to Claude."""
import re

NUMBERS = {w: i for i, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve'.split())} | {
    'a': 1, 'an': 1, 'half': .5, 'fifteen': 15, 'twenty': 20, 'thirty': 30, 'forty': 40, 'ninety': 90, 'couple': 2, 'few': 3}
STOP = r'stop|halt|freeze|abort|hold (?:it|on|still|position|there)|hover|wait|whoa|cancel|ruko|ruk ja(?:o)?|bas'
NUMBER = r'(?:(?P<n>\d+(?:\.\d+)?|' + '|'.join(sorted(NUMBERS, key=len, reverse=True)) + r')\b(?: of)?(?: and a half)?)'
POLITE = re.compile(r"^(?:(?:hey|ok|okay|so|now|please|wingman|wing man|can you|could you|would you|just|and|then|quickly|drone)[ ,]+)+|(?:[ ,]+(?:please|now|wingman|for me|quickly|a bit|a little|slightly|again))+$")
UNIT = {'centimetre': .01, 'centimeter': .01, 'cm': .01, 'foot': .3048, 'feet': .3048, 'ft': .3048}

SHOTS = {'circle': r'(?:circle|orbit|go around|fly around|loop around)', 'dronie': r'(?:do a |make a )?(?:dronie|pull ?away|pull back)', 'rocket': r'(?:do a )?rocket(?: shot)?',
         'helix': r'(?:do a )?(?:helix|spiral)', 'boomerang': r'(?:do a )?boomerang', 'follow': r'(?:follow|track|chase)', 'spotlight': r'(?:do a )?spotlight', 'reveal': r'(?:do a )?reveal'}
TARGET = r"(?: (?P<thing>me|it|this|that|us|him|her|them|(?:the |a |that |my )?[a-z ]{2,24}))?"


def number(words, default):
    found = re.search(NUMBER, words)
    if not found:
        return default
    n = found.group('n')
    value = NUMBERS[n] if n in NUMBERS else float(n)
    return value + .5 if 'and a half' in words else value


def metres(words, default):
    value = number(words, default)
    for name, size in UNIT.items():
        if re.search(rf'\b{name}s?\b', words):
            return value * size
    return value


def understand(text):
    """Returns (action, arguments, what to say) or None."""
    words = re.sub(r"[^\w\s.'%°-]", ' ', text.lower()).replace('°', ' degrees').strip(' .')
    words = re.sub(r'\s+', ' ', words)
    while (shorter := POLITE.sub('', words).strip(' ,.')) != words:
        words = shorter
    if not words:
        return ('stop', {}, 'Holding.') if re.search(r'\bwait\b', text.lower()) else None

    # Stop and land first, and generously: a wrong stop costs nothing.
    if re.match(r'(?:stop|end|finish|cut) (?:the )?(?:recording|filming|video|clip)', words) or words == 'cut':
        return 'record', {'on': False}, 'Clip saved.'
    if m := re.match(r'(?:stop|end|quit|turn off|disable) (?:the )?(narrat\w*|guard\w*|hunt\w*|treasure hunt|scan\w*|talking|speaking|hide and seek|game|dancing|music)', words):
        kind = m.group(1)
        if kind.startswith('narr'): return 'narrate', {'on': False}, 'I\'ll keep my thoughts to myself.'
        if kind.startswith('guard'): return 'guard', {'on': False}, 'Guard mode off.'
        if 'hunt' in kind: return 'hunt_stop', {}, 'Hunt over.'
        if kind in ('talking', 'speaking'): return 'quiet', {}, None
        return 'stop', {}, 'Stopped.'
    if re.match(rf'(?:{STOP})\b', words) or re.search(rf'\b(?:stop|ruko|halt|freeze)\b', words) and len(words.split()) <= 4 and not re.search(r"\b(?:don't|not|bus|sign|never)\b", words):
        return 'stop', {}, 'Holding.'
    if re.fullmatch(r'(?:land|touch ?down|set (?:it |her )?down|land (?:it|there|here|the drone|right there|right here|safely|immediately|down)|emergency landing?|neeche utro)', words):
        return 'land', {}, 'Landing.'
    if re.fullmatch(r'(?:take ?off|launch|lift ?off|start flying|get in the air|ud ja(?:o)?)', words):
        return 'request_takeoff', {'why': 'You asked for it'}, 'Hold the button to confirm take-off.'

    if re.fullmatch(r'(?:come|fly|go|get|return)(?: back)?(?: to)?(?: me| here| home| base| back)|return(?: to)?(?: home| base)?|come back(?: here| to me| home)?|wapas aao?', words):
        return 'come_back', {}, 'Coming back.'

    length = r'(?: (?:by )?(?:about )?' + NUMBER + r'(?: more)? ?(?:m|meters?|metres?|cm|centimeters?|centimetres?|feet|foot|ft|steps?)?)?'
    verb = r'(?:go|move|fly|slide|shift|scoot|climb|rise|drop|descend|come|head|step)? ?(?:to the )?'
    if m := re.fullmatch(rf'{verb}(up|down|higher|lower|forwards?|ahead|straight|back|backwards?|closer|further(?: away)?|left|right|sideways|upar|neeche|aage|peeche){length}', words):
        way, far = m.group(1), metres(words, 1)
        vector = {'up': ('up', 1), 'higher': ('up', 1), 'upar': ('up', 1), 'down': ('up', -1), 'lower': ('up', -1), 'neeche': ('up', -1), 'left': ('right', -1), 'right': ('right', 1), 'sideways': ('right', 1),
                  'back': ('forward', -1), 'peeche': ('forward', -1)}.get(way) or ('forward', -1 if way.startswith(('back', 'further')) else 1)
        return 'move', {vector[0]: vector[1] * min(20, far)}, None
    if m := re.fullmatch(r'(climb|rise|ascend|descend|drop)' + length, words):
        return 'move', {'up': (1 if m.group(1) in ('climb', 'rise', 'ascend') else -1) * min(20, metres(words, 1))}, None
    if re.fullmatch(r'(?:turn|spin|look) (?:around|back)|u[- ]?turn|about face', words):
        return 'move', {'turn': 180}, None
    if re.fullmatch(r'(?:do a )?(?:360|spin|full (?:turn|spin))(?: degrees)?', words):
        return 'move', {'turn': 360}, None
    if m := re.fullmatch(r'(?:turn|rotate|yaw|spin|pan|look)(?: to)?(?: the)? (left|right)(?: (?:by )?(?:about )?' + NUMBER + r' ?(?:degrees?|deg)?)?', words):
        n = number(words, 45)
        return 'move', {'turn': (-1 if m.group(1) == 'left' else 1) * (n if n > 4 else 45)}, None
    if m := re.fullmatch(r'(?:look|camera|tilt|tilt the camera|point the camera|gimbal)(?: the camera)? (straight down|all the way down|down|up|level|ahead|straight|forward)', words):
        way = m.group(1)
        return 'camera', {'pitch': -90} if 'the way' in way or way == 'straight down' else {'pitch': 0} if way in ('level', 'ahead', 'straight', 'forward') else {'change': -20 if way == 'down' else 20}, None

    if re.fullmatch(r'(?:take|snap|shoot|get|grab)? ?(?:a |another |one )?(?:photo|picture|pic|snapshot|selfie|shot)(?: of (?:this|that|me|us|it))?', words):
        return 'photo', {}, 'Got it.'
    if re.fullmatch(r'(?:start |begin )?(?:recording|filming|record|film|rolling|action)(?: this| a video| a clip| video)?', words):
        return 'record', {'on': True}, 'Rolling.'
    if m := re.fullmatch(r'(?:switch to |turn on |show |enable |use )?(?:the )?(night|thermal|heat|depth|edge|edges|outline|normal|regular|color|colour)(?: (?:vision|mode|view))', words):
        mode = {'thermal': 'heat', 'edge': 'edges', 'outline': 'edges', 'regular': 'normal', 'color': 'normal', 'colour': 'normal'}.get(m.group(1), m.group(1))
        return 'view', {'mode': mode}, None
    if re.fullmatch(r'(?:let (?:it|go|him|her|them) ?(?:go)?|release|unlock|forget (?:it|him|her|them)|drop (?:the )?(?:lock|target))(?: (?:the )?(?:target|lock))?', words):
        return 'release', {}, 'Released.'
    if m := re.fullmatch(r'(?:lock|lock on|focus|zero in)(?: on)?(?: to)?' + TARGET, words):
        return 'lock_on', {'thing': thing(m)}, None
    for kind, pattern in SHOTS.items():
        if m := re.fullmatch(pattern + r'(?: (?:of|on|around))?' + TARGET, words):
            what = thing(m)
            if len(what.split()) > 3:
                break
            return 'shot', {'kind': kind, **({'thing': what} if what and what not in ('it', 'this', 'that') else {})}, None

    if re.fullmatch(r'(?:found it|i found it|got it|here it is|this is it|is this it|that\'s it|check(?: this| it)?)', words):
        return 'hunt_check', {}, None
    if re.fullmatch(r'(?:give me |i need )?(?:a |another )?(?:hint|clue)', words):
        return 'hunt_hint', {}, None
    if re.fullmatch(r'(?:start|play|begin|let\'s play|let\'s do)(?: a| the)? ?treasure hunt', words):
        return 'hunt_start', {}, None
    if re.fullmatch(r'(?:scan|map)(?: this| the| my)? (?:room|place|area|house)|(?:start )?room (?:to|scan) ?(?:3d)?', words):
        return 'scan_start', {}, None
    if re.fullmatch(r'(?:turn on |start |enable )?guard(?: mode)?(?: on)?|keep watch|stand guard', words):
        return 'guard', {'on': True}, 'Keeping watch.'
    if re.fullmatch(r'(?:start )?narrat(?:e|ing)(?: this| me| my life)?', words):
        return 'narrate', {'on': True}, None
    if re.fullmatch(r'(?:let\'s |start |play )*(?:hide and seek|hide & seek)', words):
        return 'hide_and_seek', {}, None
    return None


def thing(match):
    words = (match.group('thing') or '').strip()
    for lead in ('the ', 'a ', 'my '):
        words = words.removeprefix(lead)
    return words
