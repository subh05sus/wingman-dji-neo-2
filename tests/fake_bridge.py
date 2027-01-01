"""Stands in for bridge/neo2_bridge.py: same lines in and out, a generated picture, no radio and no drone."""
import json
import os
import socket
import subprocess
import sys
import threading
import time

BRAKING = os.environ.get('FAKE_BRAKING', 'on')
state, airborne, log = 'offline', False, open(os.environ['FAKE_LOG'], 'w')
lock = threading.Lock()


def tell(event, **detail):
    with lock:
        print(json.dumps({'event': event, **detail}), flush=True)


def fly():
    while True:
        tell('flight', state=state, airborne=airborne, flight_seconds=3. if airborne else 0)
        tell('telemetry', battery=88, altitude=1.2 if airborne else 0., speed=0., yaw=90., velocity=[0., 0., 0.], satellites=14, latitude=10., longitude=20.)
        time.sleep(.05)


def video(path):
    client = socket.socket(socket.AF_UNIX)
    client.connect(path)
    made = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=1280x720:r=30:d=2', '-c:v', 'libx265', '-preset', 'ultrafast', '-x265-params', 'log-level=none:keyint=15', '-pix_fmt', 'yuv420p', '-f', 'hevc', 'pipe:1'], capture_output=True).stdout
    try:
        while True:
            for i in range(0, len(made), 20000):
                client.sendall(made[i:i + 20000])
                time.sleep(.01)
    except OSError:
        pass


for line in sys.stdin:
    m = json.loads(line)
    if m['command'] not in ('alive', 'sticks'):
        log.write(json.dumps(m) + '\n')
        log.flush()
    if m['command'] == 'scan':
        tell('devices', devices=[{'id': 'A', 'name': 'DJI Neo 2'}])
    elif m['command'] == 'connect':
        tell('join_wifi', ssid='DJI-NEO2-TEST', password='not-a-real-password')
        threading.Thread(target=video, args=(m['socket'],), daemon=True).start()
    elif m['command'] == 'wifi_joined':
        state = 'ready'
        tell('wifi_ready')
        tell('state', state='connected')
        threading.Thread(target=fly, daemon=True).start()
    elif m['command'] == 'flight' and m['action'] == 'avoidance':
        tell('avoidance_result', wanted=m['enabled'], result=BRAKING)
    elif m['command'] == 'flight' and m['action'] == 'takeoff':
        state, airborne = 'flying', True
    elif m['command'] == 'flight' and m['action'] in ('land', 'force_land'):
        state, airborne = 'ready', False
log.write('"input closed"\n')
log.close()
