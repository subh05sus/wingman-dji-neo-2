# Room to 3D

Turns pictures of a room into a coloured 3D model you can turn around in the browser and fly a virtual drone through. Everything is computed on your Mac.

<img src="images/room.jpg" alt="A scanned room as a 3D model" width="760">

## Three ways to scan

**With the drone, or in the simulator.** Take off in the middle of the room and open **3D**, then **Scan**. The drone flies a small circle three times, looking ahead, then lower, then at the floor. It takes about a minute and a half. You need two metres of free space around it.

**With a phone video.** Film a slow walk around the room, 30 to 90 seconds. Drop the video on the 3D panel, or choose it on the [phone page](PHONE.md).

**With the webcam.** Start a scan and carry the laptop around slowly.

## How to get a good scan

- **Move sideways, do not only turn.** Depth comes from seeing things from two places.
- Move slowly, and turn lights on.
- Let pictures overlap: see every corner twice.
- White walls, mirrors, windows and shiny floors are hard for it.

## What you get

| | |
|---|---|
| **Look around** | Drag to turn, scroll to zoom |
| **Points or surface** | The measured points, or a closed mesh |
| **Crystal hunt** | Your room becomes a game level: collect the crystals hidden in it |
| **GLB** | For Blender, Unity, Godot, Unreal, Quick Look and most 3D tools |
| **PLY** | The point cloud with colours |

**Relief** makes a quick 3D picture from a single photo.

Files are in `data/scans/`. Deleting a room in the app removes them.

## How exact is it?

In the simulator, a room of 6.0 by 5.6 m came out as 6.3 by 5.8 m. That is one room and a best case. Real rooms will be less exact, and a phone video has no ruler at all: Wingman assumes you held the phone at 1.5 m, so sizes can be clearly off. Use it for looking, planning and games, not for ordering furniture.

## How it works

1. Pictures go in overlapping groups through [Depth Anything 3](https://github.com/ByteDance-Seed/Depth-Anything-3), which estimates depth and camera positions together.
2. Groups are joined through the pictures they share.
3. Places that were seen twice are looked at again together.
4. With flight data, every group is turned and placed the way the drone really flew, so errors do not add up. The height above the floor gives the real size, and pictures that disagree with the compass are left out. Without flight data, the remaining error is spread over the whole path.
5. The depth pictures are merged into one surface with colours.

The code is in [`app/recon.py`](../app/recon.py).
