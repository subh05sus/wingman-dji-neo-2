# Troubleshooting

## Starting

**"Wingman is not set up yet"**: run `./setup.sh`.

**"Wingman is already running"**: another terminal window has it open. Use that one, or quit it with Ctrl-C.

**The page is blank**: run `cd web && npm ci && npm run build`, then start again.

**Claude does not answer**: run `claude` once in a terminal and log in. Stop, Land, shots and lock-on work without Claude.

**macOS refuses to open `Wingman.command`**: open Terminal in the folder and run `./wingman` instead.

**The picture is slow or jumps**: update to the newest version and restart Wingman. In the practice town it should move at about 60 pictures a second. If it does not, other programs may be using the whole Mac: open Activity Monitor, sort by CPU, and close what you do not need. In Chrome, check that Settings, System, "Use graphics acceleration when available" is on.

## Voice and hands

**It does not hear me**: use Chrome, and allow the microphone for `localhost:4817`. Speech recognition needs the internet.

**Hands do nothing**: allow the camera, sit in good light, and show your open palm first.

## Phone

**The page does not open**: the phone and the Mac must be on the same network. Guest networks often keep devices apart. Check that macOS allows incoming connections for Python.

**"Scan the code in Wingman again"**: the key changed, or cookies were cleared.

## The Neo 2

**No Neo 2 found**: turn the drone off and on, bring it close, and close DJI Fly on every phone. Allow Bluetooth for your terminal app in System Settings, Privacy & Security, Bluetooth, then restart the terminal.

**It waits for the power button**: hold the drone's power button for about three seconds while Wingman asks.

**macOS cannot join the Wi-Fi**: choose the drone's network in the Wi-Fi menu yourself. Wingman notices.

**Connected, but no picture**: turn goggles and the remote controller off, restart the drone and connect again. With goggles on, the drone may keep the picture on its own radio.

**"macOS is blocking the local network"**: allow your terminal app in System Settings, Privacy & Security, Local Network.

**"Obstacle braking not confirmed"**: the drone gave no clear answer. Check the setting in DJI Fly, close it, and confirm in Wingman.

**"Obstacle braking is off"**: switch it on in DJI Fly and reconnect. Wingman does not fly without it.

**The drone refuses to take off**: check the battery, the propellers, and whether you are in a restricted zone.

**Land stops just above the ground**: press Land again if it is clear below.

**My Mac is still on the drone's Wi-Fi**: quit Wingman, or choose your own network in the Wi-Fi menu.

**It stopped working after a firmware update**: the link is not official, and an update can change it. Please [report it](https://github.com/subh05sus/wingman-dji-neo-2/issues) with the version number.

## Lock-on

**It lets go of a person**: they went behind something, left the picture, or are very small in it. It lets go on purpose rather than follow a stranger. Lock again, or fly closer.

## Room to 3D

**"Not enough overlap"**: move slower and sideways, and see every corner twice.

**The size is wrong**: normal for a phone video, which has no ruler.

## Report a problem

Open an [issue](https://github.com/subh05sus/wingman-dji-neo-2/issues) with your macOS version, what you did and what the terminal printed. Remove names of Wi-Fi networks, positions and keys.
