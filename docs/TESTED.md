# What has been tested

Wingman flies things near people, so this page says plainly what was checked and how. Last updated: 1 January 2027.

## Not tested yet

- **A real DJI Neo 2.** Wingman has not been flown on one.
- Reading and switching obstacle braking over this Wi-Fi link on a real drone.
- The phone page over USB tethering while the Mac is on the drone's Wi-Fi.
- Voice, hand control, head tracking and display glasses with real people.
- Room to 3D with a real room, and uploads from a real phone.
- Browsers other than Chrome, and Macs other than one with an M5 and 16 GB.

## Tested in the simulator

Wingman's own simulator has a simple flight model and drawn worlds. It shows that the logic works, not that the real drone behaves the same.

| What | Result |
|---|---|
| Circle, half orbit, helix, boomerang, dronie, rocket, follow | Finish on the intended path |
| A combined move | Ends within 0.4 m and 5° of what was asked |
| The phone page, in a phone-sized browser | Take-off, a typed command, Stop and Land work; deleting a room is refused |
| Lock-on to walking people, 4 to 15% of the picture high | In 12 of 14 runs of seven seconds it held the right person for 79 to 100% of the time. In the other two, the person walked behind a column. It let go and did not find them again in that time. It never held on to somebody else. |
| Room to 3D, flown from the app | A 6.0 × 5.6 m room came out as 6.3 × 5.8 m |
| Crystal hunt in that room | All 8 crystals were in reachable places |
| Dance, guard with a photo alert, `wingman watch` | Work |

## Tested with real Claude

These ran on pictures from the simulator: finding, counting, reading signs, the narrator, hide and seek, the build reaction, a planned, shot and edited film, and the treasure hunt through a stand-in webcam. The MCP server was called with a real client. These are single runs, so Claude may still answer worse at other times.

## Automatic tests

On every push, GitHub runs the safety rules, flight paths, command parser, tracking logic, 3D geometry, web access rules, and the drone link against a stand-in for the drone. The bridge has 43 tests of its own.

```bash
.venv/bin/python -m pytest tests
```

## Reported by others

The Bluetooth, Wi-Fi, video and flight link comes from farchonDrone and dji-neo2-lan-client. Their authors describe real flights with a Neo 2 on firmware 01.00.0500.

## Help fill the gaps

Flown it? Send a [flight report](https://github.com/subh05sus/wingman-dji-neo-2/issues/new?template=flight_report.yml), also when it did not work.
