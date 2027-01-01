# DJI Neo 2: notes on Bluetooth, Wi-Fi, video and flight commands

DJI has no public SDK for the Neo 2 and [has said it does not plan one](https://github.com/dji-sdk/Mobile-SDK-Android-V5/issues/725). What follows is a summary of community work. The credit belongs to [smichea/dji-neo2-lan-client](https://github.com/smichea/dji-neo2-lan-client), [farchonDrone](https://github.com/bektasesref/farchonDrone) and [lslv1243/neo-control](https://github.com/lslv1243/neo-control), all MIT. It was observed on firmware **01.00.0500** and can change with any update. Wingman's author has not verified it independently.

## Connecting

1. The drone advertises the Bluetooth LE service `FFF0`.
2. It asks for approval: hold the **power button** for about three seconds. It then gives out its Wi-Fi name and password.
3. The computer joins that Wi-Fi. The drone is at `192.168.2.1`, UDP port `9003`.
4. Commands are DUML packets inside a reliable UDP transport.
5. After the live view is selected, the camera picture arrives as an H.265 stream. With goggles or a controller switched on, the drone may keep the picture on its own radio.

## Flight

Sticks are sent 20 times a second as four values from −1000 to 1000: right, forward, up, turn right. Without them the drone lands by itself after about 25 seconds.

| Command | Note |
|---|---|
| Take-off, land | Landing sometimes stalls near 0.5 m. The bridge repeats it and then pushes down with the sticks. |
| Forced landing | `0x1F`, used for the second press of Land |
| Cancel a landing | `0x0E`, never used when the drone lands because of a flight zone |
| Motor stop in the air | Deliberately not implemented |

## Obstacle braking

| | |
|---|---|
| Parameter | `g_config.avoid_obstacle_limit_cfg.user_avoid_enable_0` |
| Hash of the name | `0x402964f2` |
| Read, write | command set 3, `0xF8` and `0xF9` |
| Values | 0 off, 1 on (the default) |

Wingman writes **on**, and only on the ground with the motors off: read, write, read back.

## The bridge process

`app/neo2.py` talks to `bridge/neo2_bridge.py` with one JSON object per line over standard input and output. Video goes through a private Unix socket.

- **Commands:** `scan`, `connect`, `wifi_joined`, `alive`, `sticks`, `flight`, `camera`, `disconnect`
- **Events:** `devices`, `confirm`, `join_wifi`, `wifi_ready`, `state`, `telemetry`, `flight`, `flight_warning`, `avoidance_result`, `error`, `ended`
- **Modes:** `view` refuses every packet that is not about the picture; `camera` adds the gimbal and photos; `fly` adds flight

You can test against `tests/fake_bridge.py`, which speaks the same lines without a radio.

## Not known, or not working

- The unit of the distance ring the drone sends
- A return-to-home command
- Sport mode
- Anything about firmware newer than the one above

If you find something out, please [open an issue](https://github.com/subh05sus/wingman-dji-neo-2/issues). Do not post serial numbers, Wi-Fi names, passwords or positions.
