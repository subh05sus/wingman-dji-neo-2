# Getting started

This takes about five minutes and needs no drone.

## What you need

- A Mac with Apple Silicon (M1 or newer)
- Python 3.11 to 3.13, ffmpeg and Node.js: `brew install python@3.12 ffmpeg node`
- Google Chrome. Voice and hand control are tested there only.
- Optional: [Claude Code](https://claude.com/claude-code), logged in once. Talking, riddles, film plans and "find my keys" need it. Everything else works without it.

## Install

```bash
git clone https://github.com/subh05sus/wingman-dji-neo-2.git wingman
cd wingman
./setup.sh
```

`setup.sh` keeps everything inside this folder: a Python environment, about 250 MB of vision models, and the built display. Delete the folder to remove Wingman completely.

## Start

```bash
./wingman
```

The display opens at <http://localhost:4817>. You can also double-click `Wingman.command` in Finder. Press Ctrl-C in the terminal to quit; a flying drone lands first.

## Your first flight, in the simulator

1. Choose **Practice town**.
2. Hold **Hold to take off** for a second. The drone climbs to about 1.5 m.
3. Click the yellow and white parasol. An orange box locks onto it.
4. Open **Shots** and press **Circle**.
5. Press **Esc** to stop at any time, and **L** to land.

Then try typing or saying:

- "go up two metres"
- "find the red telephone box"
- "how many people can you see?"
- "film the person in the red shirt like a hero intro"

**Practice room** is a small indoor world, good for Room to 3D and the treasure hunt. **This Mac's camera** uses your webcam for everything that does not need to fly.

## Keys

| Key | What it does |
|---|---|
| W A S D | Forward, left, back, right |
| Arrow up, down | Climb, descend |
| Arrow left, right | Turn |
| Left Shift | Full speed while held (60% of the drone's stick at most) |
| Esc | **Stop and hover** |
| L | **Land** |
| Space, held | Talk |
| C | Photo |
| V | Start or stop a clip |
| 1 to 5 | Normal, night, edges, depth, heat |
| H | Hide the controls |
| Click or drag on the picture | Lock onto something |

## Hands

Press the hand button in the command bar. Your camera picture stays in the browser.

| Show | What happens |
|---|---|
| Open palm | Takes hold. Move your hand from there and the drone moves the same way. |
| Anything else, or no hand | Lets go, and the drone hovers |
| Fist | Stop |
| Two fingers | Photo |
| Thumb down, for 1.5 seconds | Land |

## Next

- [Everything it can do](FEATURES.md)
- [Connect a real Neo 2](CONNECT_YOUR_NEO_2.md)
- [If something does not work](TROUBLESHOOTING.md)
