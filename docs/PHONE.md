# Your phone as a screen and remote

There is no app to install. Wingman runs on your Mac, and the phone opens a web page from it.

<img src="images/phone.jpg" alt="The phone page with live video, shots, and large Land and Stop buttons" width="300">

## Connect

1. Put the phone and the Mac on the same network.
2. In Wingman, open **Phone** and switch the phone page on.
3. Scan the code with the phone camera.

Use the browser's **Add to Home Screen** to keep it like an app.

**The code is the key.** Anyone who scans it can see the picture and fly, so do not post a screenshot of it. Switch the phone page off when you are done. To make old codes useless, quit Wingman, delete `data/private/token`, and start it again.

## What it can do

- Live video with height, distance and battery
- **Land** and **Stop**, large and always at the bottom
- Hold to take off, and hold to approve a take-off that Claude asks for
- Type to Wingman, or use the microphone key of your phone's keyboard
- Circle, dronie, follow, camera angle, come back, photo, clip, guard
- The [treasure hunt](GAMES.md) with your phone's camera
- Upload a video for [Room to 3D](ROOM_TO_3D.md)

Setting up the drone, deleting things and unlocking real flight are only possible on the Mac.

## While a real drone is connected

The Mac is then on the drone's Wi-Fi and no longer on yours. Connect the phone to the Mac by USB cable with Personal Hotspot or USB tethering on; the Mac and the phone then share a small network of their own. This setup has not been tested yet.

If the code shows the wrong address, for example because you use Tailscale, choose it yourself:

```bash
WINGMAN_ADDRESS=100.101.102.103 ./wingman
```

## Is it secure?

The page uses plain HTTP, because phones do not trust certificates from a home Mac. Someone who can record the traffic in your network could read the key. Use it in a network you trust, not in a café. It is closed until you switch it on.
