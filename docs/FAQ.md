# FAQ

### Can I control a DJI Neo 2 from a computer?

The community has worked out an unofficial link over Bluetooth and Wi-Fi, and its authors describe real flights with it. DJI offers no SDK for the Neo 2. Wingman puts a display, AI and safety rules on top of that link. Wingman itself has not been flown on a real drone yet; see [what has been tested](TESTED.md).

### Is there an SDK or API for the DJI Neo 2?

Not from DJI. For code, see [`bridge/`](../bridge) and the [protocol notes](PROTOCOL.md). For simple scripts, use Wingman's [local API or MCP server](CLAUDE_CODE.md).

### Can I connect my drone to Claude or Claude Code?

That is what Wingman is for. Claude sees the camera and uses tools such as `move`, `find` and `shot`. It cannot take off without you.

### Does the first DJI Neo work? The Mini, Air, Mavic or Flip?

No. Only the Neo 2 link is included. For the first Neo, [neo-control](https://github.com/lslv1243/neo-control) is a good start. For drones with DJI's official SDK, use that.

### Can I use it without a drone?

Yes. The simulator has a town and a room. The webcam works for the treasure hunt, the helmet view and the build reaction, and a phone video is enough for Room to 3D.

### Do I need the DJI Fly app?

Once for activation, and for firmware updates. Not for flying with Wingman, and it must be closed meanwhile.

### Is there an iPhone or Android app?

No app is needed. Your phone opens a page from your Mac; see [Phone](PHONE.md).

### Which AI does it use, and what does it cost?

Claude Opus 5.6, through your Claude Code login, and it counts towards your Claude usage. Object detection, tracking, depth and 3D run on your Mac with open models. Wingman itself is free.

### Does obstacle avoidance stay on?

Wingman asks the drone to switch it on, checks the answer before take-off, and has no way to switch it off. If the drone says it is off, Wingman does not fly. If the drone gives no clear answer, you have to confirm it yourself. It brakes; it does not plan a way around. Read [its limits](SAFETY.md).

### Does it work offline?

Flying, Stop, Land, shots, lock-on, scans and the simulator do. Talking, riddles and film plans need Claude.

### Windows or Linux?

Not now. Joining Wi-Fi, Bluetooth and video decoding are written for macOS. Contributions are welcome.

### Can it fly to a place on the map by itself?

To a pin within your distance limit, 60 m at most, and in your sight. Not further, on purpose.

### Will it void my warranty or get my account banned?

Nobody can promise that it will not. Wingman does not change the firmware, root the drone or ask for your DJI login. It is still not approved by DJI, and you use it at your own risk.

### Is it legal to fly with this?

The usual drone rules of your country apply to you as the pilot, whatever software you use. Many also cover drones under 250 g.
