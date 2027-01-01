#!/usr/bin/env python3
"""Downloads the vision models Wingman runs on this Mac. All are Apache-2.0.

The first download records each file's SHA-256 in models/SHA256.json; later runs verify against it.
"""
import hashlib, json, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HF = 'https://huggingface.co/onnx-community'
MP = 'https://storage.googleapis.com/mediapipe-models'
FILES = {
    # objects and people (80 kinds)
    'models/yolox_s.onnx': 'https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx',
    # keeps a lock on anything you point at
    'models/vittrack.onnx': 'https://github.com/opencv/opencv_zoo/raw/main/models/object_tracking_vittrack/object_tracking_vittrack_2023sep.onnx',
    # live depth picture
    'models/depth_v2_small.onnx': f'{HF}/depth-anything-v2-small/resolve/main/onnx/model.onnx',
    # Room to 3D: depth and camera positions from many pictures at once
    'models/da3/model.onnx': f'{HF}/depth-anything-v3-small/resolve/main/onnx/model.onnx',
    'models/da3/model.onnx_data': f'{HF}/depth-anything-v3-small/resolve/main/onnx/model.onnx_data',
    # hands and face, run in the browser
    'web/public/mp/gesture_recognizer.task': f'{MP}/gesture_recognizer/gesture_recognizer/float16/1/gesture_recognizer.task',
    'web/public/mp/face_landmarker.task': f'{MP}/face_landmarker/face_landmarker/float16/1/face_landmarker.task',
}


def main():
    ledger = ROOT / 'models/SHA256.json'
    known = json.loads(ledger.read_text()) if ledger.exists() else {}
    for name, url in FILES.items():
        path = ROOT / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            print(f'  downloading {name}', flush=True)
            part = path.with_suffix(path.suffix + '.part')
            request = urllib.request.Request(url, headers={'User-Agent': 'curl/8'})
            with urllib.request.urlopen(request, timeout=60) as answer, open(part, 'wb') as out:
                while chunk := answer.read(1 << 20):
                    out.write(chunk)
            part.rename(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if known.setdefault(name, digest) != digest:
            sys.exit(f'{name} does not match the recorded checksum. Delete it and run this again.')
    ledger.write_text(json.dumps(known, indent=1, sort_keys=True))
    print('  models ready')


if __name__ == '__main__':
    main()
