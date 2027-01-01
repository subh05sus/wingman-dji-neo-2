"""`wingman watch -- npm run build`: runs a command as usual. When it fails, the camera films your reaction.

When a command that failed last time finally works, it films that too. The command's own output and exit code stay as they are.
"""
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from collections import deque

from .config import PRIVATE, token

URL = f'http://127.0.0.1:{os.environ.get("WINGMAN_PORT", 4817)}/api/act'


def react(event, detail):
    data = json.dumps({'name': 'reaction', 'arguments': {'event': event, 'detail': detail}}).encode()
    request = urllib.request.Request(URL, data=data, headers={'Authorization': f'Bearer {token()}', 'Content-Type': 'application/json'})
    try:
        urllib.request.urlopen(request, timeout=60).close()
    except urllib.error.HTTPError as error:
        print(f'wingman: {json.load(error).get("error")}', file=sys.stderr)
    except OSError:
        print('wingman: not running, so nobody filmed that. Start it with ./wingman first.', file=sys.stderr)


def main(command):
    command = command[1:] if command[:1] == ['--'] else command
    if not command:
        print('Usage: wingman watch -- <command>, for example: wingman watch -- npm run build', file=sys.stderr)
        return 2
    last = deque(maxlen=12)
    env = dict(os.environ)      # your command must not see Wingman's own Python path
    theirs = env.pop('WINGMAN_THEIR_PATH', None)
    if theirs is not None:
        env.pop('PYTHONPATH', None)
        if theirs:
            env['PYTHONPATH'] = theirs
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace', env=env)
    except OSError as error:
        print(f'wingman: {error}', file=sys.stderr)
        return 127
    try:
        for line in process.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            last.append(line.strip())
        code = process.wait()
    except KeyboardInterrupt:
        process.wait()
        return 130
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    memory = PRIVATE / 'watch.json'
    try:
        failed = json.loads(memory.read_text())
    except (OSError, ValueError):
        failed = []
    key = hashlib.sha256(json.dumps([os.getcwd(), command]).encode()).hexdigest()[:16]
    if code:
        react('failed', f'{" ".join(command)[:80]} failed: {" / ".join(x for x in last if x)[-300:]}')
        failed = [k for k in failed if k != key][-50:] + [key]
    elif key in failed:
        react('passed', f'{" ".join(command)[:80]} works again')
        failed.remove(key)
    memory.write_text(json.dumps(failed))
    return code if code >= 0 else 128 - code


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
