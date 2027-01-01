# Architecture

```mermaid
flowchart LR
  subgraph Browser
    HUD["HUD (React, WebGL)"]
    Phone["Phone page"]
  end
  subgraph Mac["Your Mac"]
    Server["server.py"] --> Studio["studio.py<br/>48 actions"]
    Studio --> Pilot["pilot.py<br/>safety rules, 20 times a second"]
    Studio --> Vision["vision.py<br/>detect, track, depth"]
    Studio --> Recon["recon.py<br/>Room to 3D"]
    Brain["brain.py"] --> Studio
    MCP["mcp_server.py"] --> Server
    Pilot --> Link{"link"}
    Link --> Sim["Simulator"]
    Link --> Bridge["bridge process"]
  end
  HUD <--> Server
  Phone <--> Server
  Brain <--> Claude(("Claude"))
  Code["Claude Code"] --> MCP
  Bridge <--> Drone(("DJI Neo 2"))
```

## Who decides what

| Layer | Decides | Speed |
|---|---|---|
| Claude | What to look for, which shot, what to say | Seconds |
| `shots.py` | The path, steered by the picture | 20 per second |
| `pilot.py` | Whether a stick command may pass | 20 per second |
| `bridge/` | The same limits again; hover and land if Wingman goes silent | 20 per second |
| The drone | Stability, obstacle braking, zones, its own battery landing | Its own |

Each layer can only ask the one below it. Claude never sends stick values.

## Files

| File | Job |
|---|---|
| `app/studio.py` | Every feature as an **action** with a name, a description and typed parameters. The HUD, the phone, Claude and MCP all use this one list. Actions marked `claude=False` do not exist for AI. |
| `app/pilot.py` | The only code that may move the drone: take-off approval, limits, battery, lost page, manual takeover |
| `app/shots.py` | Shots, moves, routes, scan path, dance. `Response` learns how fast the drone reacts to the sticks. |
| `app/links.py` | One interface for the simulator, the webcam and the drone, with the flight model |
| `app/neo2.py` | Starts the bridge, joins and restores Wi-Fi, decodes video with ffmpeg, checks obstacle braking |
| `app/world.py` | The practice town and room. Drawn here in software for the detector, photos and recordings, and sent once to the HUD, which draws its own |
| `app/vision.py` | YOLOX finds 80 kinds of things, ViTTrack holds the lock, Depth Anything V2 draws depth |
| `app/recon.py`, `app/rooms.py` | Room to 3D |
| `app/media.py` | Photos, clips, beat detection, film cutting |
| `app/brain.py` | The conversation with Claude, and short picture questions with JSON answers |
| `app/commands.py` | Commands that must work at once and offline |
| `app/server.py` | Local web server, WebSocket, phone page |
| `app/mcp_server.py` | MCP over stdio, passed on to the running app |
| `web/src/` | HUD: `feed.ts` draws the picture with WebGL, `scene.ts` the practice world from the camera position alone, `hud.ts` the instruments, `room.tsx` the 3D viewer |
| `bridge/` | Vendored drone link, unchanged. See [PROTOCOL.md](PROTOCOL.md). |

## Coordinates

Metres east, north and up from the take-off spot. Yaw is clockwise from north. The camera angle is 0 when level and −90 straight down.

## Security

- The HUD server listens on `127.0.0.1` only. It checks the Host and Origin headers, so other websites in your browser cannot reach it, and scripts need a secret.
- The phone page is a second server on port 4818. It is closed until you open it, needs the secret from the code, and allows a fixed list of actions.
- File names from requests are checked against their folder.
- The drone's Wi-Fi password is handed to macOS through standard input, never on a command line, and not logged.

## Develop

```bash
.venv/bin/python -m pytest tests              # a few seconds, no drone, no models
(cd bridge && ../.venv/bin/python test_flight.py && ../.venv/bin/python test_bridge.py)
cd web && npm run check && npm run build
WINGMAN_DEV=1 ./wingman --no-browser          # and `npm run dev` in web/ for live reload
```

Tests fly in made-up time: a minute of flight takes milliseconds. Useful variables: `WINGMAN_PORT`, `WINGMAN_DATA`, `WINGMAN_ADDRESS`.

### Add a feature

Write a method in `app/studio.py` and decorate it. It then appears in the HUD's commands, for Claude and over MCP:

```python
@action('Nods the camera, as a yes.')
async def nod(self):
    for pitch in (-20, 0, -20, 0):
        self.pilot.link.gimbal(pitch)
        await asyncio.sleep(.5)
```

Movement must go through `self.pilot.run(...)`, so that the safety rules apply.
