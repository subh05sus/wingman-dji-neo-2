"""Where things live, and the settings that survive a restart."""
import json
import os
import secrets
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / 'models'
DATA = Path(os.environ.get('WINGMAN_DATA', ROOT / 'data'))
MEDIA = DATA / 'media'
SCANS = DATA / 'scans'
PRIVATE = DATA / 'private'

DEFAULTS = {
    'model': 'claude-opus-5-6',
    'persona': 'calm',
    'voice_replies': True,
    'max_altitude': 15.0,       # metres above take-off
    'max_distance': 40.0,       # metres from take-off
    'speed': 0.5,               # share of full stick for hands-off flight
    'real_flight': False,       # the real drone may take off only after this is switched on
    'notify_topic': '',         # ntfy.sh topic for guard alerts; empty is off
    'notify_photos': False,
    'scene': 'town',
}
# The bridge process enforces 30 m and 60 m once more by itself (its "outdoor" profile).
LIMITS = {'max_altitude': (2, 30), 'max_distance': (5, 60), 'speed': (.1, 1)}


class Settings:
    def __init__(self, path=None):
        self.path = path or DATA / 'settings.json'
        self.lock = threading.Lock()
        self.values = dict(DEFAULTS)
        try:
            stored = json.loads(self.path.read_text())
            self.values.update({k: v for k, v in stored.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass
        self.values['real_flight'] = False  # asked again on every start

    def __getitem__(self, key):
        return self.values[key]

    def update(self, changes):
        with self.lock:
            for key, value in changes.items():
                if key not in DEFAULTS:
                    raise ValueError(f'Unknown setting: {key}')
                kind = type(DEFAULTS[key])
                if kind is float and type(value) in (int, float):
                    low, high = LIMITS[key]
                    value = float(min(high, max(low, value)))
                elif type(value) is not kind:
                    raise ValueError(f'{key} has the wrong type')
                self.values[key] = value
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.values, indent=1))
        return dict(self.values)


def token():
    """The secret a phone or Claude Code needs to talk to Wingman. Kept between runs."""
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = PRIVATE / 'token'
    if not path.exists():
        path.write_text(secrets.token_urlsafe(18))
        path.chmod(0o600)
    return path.read_text().strip()
