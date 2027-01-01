<div align="center">

# Wingman

**Fly a DJI Neo 2 from your Mac with Claude as your co-pilot.**
An open source heads-up display, voice and hand control, AI camera shots, Room to 3D, and a treasure hunt. It includes a full simulator, so you can try everything without a drone.

[Get started](docs/GETTING_STARTED.md) · [All features](docs/FEATURES.md) · [Safety](docs/SAFETY.md) · [Connect a Neo 2](docs/CONNECT_YOUR_NEO_2.md) · [Claude Code and MCP](docs/CLAUDE_CODE.md) · [FAQ](docs/FAQ.md)

[![Tests](https://github.com/subh05sus/wingman-dji-neo-2/actions/workflows/tests.yml/badge.svg)](https://github.com/subh05sus/wingman-dji-neo-2/actions/workflows/tests.yml)
![macOS](https://img.shields.io/badge/macOS-Apple%20Silicon-black)
![License: MIT](https://img.shields.io/badge/license-MIT-blue)

<img src="docs/images/demo.gif" alt="Wingman's heads-up display circling a parasol in the simulator, with lock-on box, height, speed, battery and map" width="860">

</div>

> [!IMPORTANT]
> Wingman has only been flown in its own simulator. **It has not yet been flown on a real DJI Neo 2,** and voice and hand control still need testing by real people. The Wi-Fi link comes from community projects that did fly one, on firmware 01.00.0500. Read [what has been tested](docs/TESTED.md) before you connect a drone.

## What it does

| | |
|---|---|
| **Heads-up display** | Live video with height, speed, battery, compass, lock-on boxes and a map. Night, edges, depth and heat-style views. A helmet view that puts you inside the display, like in a superhero film. |
| **Talk to it** | "Circle that umbrella." "Go up two metres." "Read that sign." Wingman finds it, answers out loud and flies. |
| **Hands and keys** | Open palm moves, a fist stops. Or use WASD and the arrow keys. |
| **Camera shots** | Circle, dronie, rocket, helix, boomerang, follow, spotlight, reveal and half orbit, around anything you click or name. |
| **AI film maker** | "Film me like a hero intro." Claude plans the shots, the drone flies them, and Wingman cuts them to your music. |
| **Room to 3D** | Turns a short flight or a phone video into a coloured 3D model you can turn around, export as GLB or PLY, and fly a virtual drone through in a crystal hunt. |
| **Treasure hunt** | Claude looks around, secretly picks real objects and writes riddles. Works with a webcam or phone photos, no drone needed. |
| **More fun** | Hide and seek, a ring race, dancing to a song, a nature-film narrator, and six personalities. |
| **Useful** | Finds lost things, counts, reads and translates signs, and guards a room with photo alerts. |
| **Your phone** | Scan a code for live video, big Land and Stop buttons, shots, the hunt and room scans. Nothing to install. |
| **Claude Code** | An MCP server with 35 tools, and `wingman watch -- npm run build`, which films your face when the build fails. |

<p align="center">
<img src="docs/images/room.jpg" alt="Room to 3D: a room scanned with a drone camera, shown as a 3D model in the browser" width="49%">
<img src="docs/images/hunt.jpg" alt="Treasure hunt: Claude's riddle about a real object in the room, over the webcam picture" width="49%">
</p>

## Try it in five minutes, without a drone

You need a Mac with Apple Silicon, and [Homebrew](https://brew.sh) for three tools.

```bash
brew install python@3.12 ffmpeg node
git clone https://github.com/subh05sus/wingman-dji-neo-2.git wingman
cd wingman
./setup.sh
./wingman
```

Your browser opens. Choose **Practice town**, hold the take-off button, click the parasol and press **Circle**.

Flying, shots, tracking, 3D scans and the simulator work without any AI account. For talking, riddles and film plans, Wingman uses [Claude](https://claude.com/claude-code) through the Claude Code login on your Mac. There is no API key to paste.

## Is it safe?

Wingman is built so that the AI chooses and plain code flies.

- **Claude cannot take off.** It can only ask, and a person has to hold a button.
- **Stop and Land never wait for the AI** or the internet.
- **Obstacle braking stays on.** Before every take-off Wingman switches the drone's own obstacle braking on and reads the setting back. If it reads back off, there is no take-off. Wingman has no switch to turn it off.
- Height and distance limits are enforced twice, in two separate processes.
- It comes back at 20% battery, lands at 10%, hovers when the data stops, and lands if you close the page.
- It never bypasses no-fly zones, never touches the firmware, and has no command that stops the motors in the air.

Obstacle braking can still miss thin wires, glass, bare branches and anything in the dark. The full list, and what each rule does, is in [Safety](docs/SAFETY.md).

## Do I need the DJI Fly app?

Not for flying with Wingman. You need it once to activate the drone, for firmware updates, and as a backup. Close it while Wingman is connected, because the drone talks to one controller at a time.

## Documentation

| | |
|---|---|
| [Getting started](docs/GETTING_STARTED.md) | Install, first simulator flight, keys |
| [Features](docs/FEATURES.md) | Everything it can do and what to say |
| [Connect your Neo 2](docs/CONNECT_YOUR_NEO_2.md) | From picture only to the first real flight |
| [Safety](docs/SAFETY.md) | Every rule, its numbers and its limits |
| [Room to 3D](docs/ROOM_TO_3D.md) | Scan with a drone, webcam or phone video |
| [Games](docs/GAMES.md) | Treasure hunt, hide and seek, rings |
| [Phone](docs/PHONE.md) | Use your phone as a screen and remote |
| [Claude Code and MCP](docs/CLAUDE_CODE.md) | Control it from Claude Code, film failed builds |
| [Architecture](docs/ARCHITECTURE.md) | How the parts fit together |
| [Neo 2 protocol notes](docs/PROTOCOL.md) | Bluetooth, Wi-Fi, video and flight commands |
| [Privacy](docs/PRIVACY.md) | What leaves your Mac, and when |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | When something does not work |
| [What has been tested](docs/TESTED.md) | And what has not |
| [FAQ](docs/FAQ.md) | Short answers |

## Credits

The link to the drone stands on other people's work: [farchonDrone](https://github.com/bektasesref/farchonDrone), [dji-neo2-lan-client](https://github.com/smichea/dji-neo2-lan-client) and [neo-control](https://github.com/lslv1243/neo-control), all MIT. Vision runs on YOLOX, ViTTrack, Depth Anything and MediaPipe. See [THIRD_PARTY.md](THIRD_PARTY.md).

Contributions are welcome, above all reports from real Neo 2 flights. See [CONTRIBUTING.md](CONTRIBUTING.md).

Wingman is an independent hobby project. It is not made, approved or supported by DJI or Anthropic. DJI and Neo are trademarks of DJI; Claude is a trademark of Anthropic. You are responsible for flying safely and legally.

[MIT](LICENSE) © Subhadip Saha
