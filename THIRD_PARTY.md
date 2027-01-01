# Other people's work in Wingman

Wingman's own code is [MIT](LICENSE). It stands on the following.

## The link to the Neo 2

This is what makes the real drone possible, and none of it is mine.

| Project | Used for | Licence |
|---|---|---|
| [farchonDrone](https://github.com/bektasesref/farchonDrone) by bektasesref | `bridge/`: the bridge process and flight deck, copied unchanged | [MIT](bridge/LICENSE-farchonDrone) |
| [dji-neo2-lan-client](https://github.com/smichea/dji-neo2-lan-client) by smichea | `bridge/neo2_control/`: Bluetooth, Wi-Fi, transport, video and flight protocol | [MIT](bridge/neo2_control/LICENSE) |
| [neo-control](https://github.com/lslv1243/neo-control) by lslv1243 | Reference for the protocol | MIT |

More details: [ATTRIBUTION.md](bridge/neo2_control/ATTRIBUTION.md).

## Models

Downloaded by `setup.sh`, not stored in this repository.

| Model | Used for | Licence |
|---|---|---|
| [YOLOX-S](https://github.com/Megvii-BaseDetection/YOLOX) | Finding people and things | Apache-2.0 |
| [ViTTrack](https://github.com/opencv/opencv_zoo) from OpenCV Zoo | Lock-on | Apache-2.0 |
| [Depth Anything V2 Small](https://huggingface.co/onnx-community/depth-anything-v2-small) | Depth view and relief photos | Apache-2.0 |
| [Depth Anything 3 Small](https://huggingface.co/onnx-community/depth-anything-v3-small) | Room to 3D | Apache-2.0 |
| [MediaPipe](https://ai.google.dev/edge/mediapipe) gesture and face models | Hand control and head tracking | Apache-2.0 |

## Packages

Installed by `setup.sh` under their own licences.

- **Python:** aiohttp, NumPy, SciPy, scikit-image, Pillow, OpenCV, ONNX Runtime, Claude Agent SDK, MCP Python SDK, Segno, Bleak, PyObjC, pytest
- **Web:** React, three.js, MediaPipe Tasks Vision, Vite, TypeScript, and the [Saira](https://fontsource.org/fonts/saira) typeface (SIL Open Font License)
- **Program:** [FFmpeg](https://ffmpeg.org), which you install yourself

## Names

DJI, Neo and DJI Fly are trademarks of DJI. Claude is a trademark of Anthropic. Wingman is an independent project. Neither company made it, sponsors it or approves it.
