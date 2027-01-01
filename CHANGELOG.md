# Changelog

## Unreleased

- The HUD draws the practice town and room with the graphics chip, 60 pictures a second while flying. Wingman sends it only the drone's position. Python draws about 10 pictures a second for the detector, and 24 while recording, scanning or locked on
- The HUD no longer uses blurred shadows and glass, and stops redrawing when nothing moves
- Flying and video threads go first on a busy Mac
- People who walk keep one box and one identity, so they are no longer counted twice

## 0.1.0 (1 January 2027)

The first public version. Flown in the simulator only; see [what has been tested](docs/TESTED.md).

- Browser HUD with live video, lock-on, vision modes, map pins, voice, hands and keys
- Simulator with a town and a room, and a webcam mode
- Pilot with limits, battery rules, takeover and take-off by a person only
- Obstacle braking switched on and checked before take-off
- Shots, film maker, music moves, guard, narrator and reactions
- Room to 3D from a flight or a phone video
- Treasure hunt, hide and seek, ring run and the crystal game
- Phone page, MCP server with 35 tools, and `wingman watch`
- Link to the DJI Neo 2, based on farchonDrone and dji-neo2-lan-client
