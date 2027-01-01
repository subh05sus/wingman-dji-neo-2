# Connect your DJI Neo 2

> [!WARNING]
> DJI offers no official way to do this. The link was worked out by the community on firmware **01.00.0500**, and a firmware update can break it. Wingman's version of it has been tested against a stand-in, not yet on a real drone. Go step by step.

## Once, in DJI Fly

- Activate the drone and note the firmware version.
- Check that obstacle braking is on.
- Set up what should happen when the connection is lost.
- Then close DJI Fly completely. The drone talks to one controller at a time.

## Keep your Mac online

Wingman joins the drone's own Wi-Fi, so your Mac leaves your home Wi-Fi. Everything local keeps working: Stop, Land, keys, lock-on and shots. Claude needs the internet, so give the Mac a second way online:

- an Ethernet cable or adapter, or
- your phone by USB cable with Personal Hotspot or USB tethering on.

The connection screen tells you whether this is set up.

## Step 1: picture only

1. Turn the drone on, near the Mac.
2. Run `./wingman` and choose **My Neo 2**, then **Picture only**.
3. macOS asks whether your terminal may use Bluetooth and the local network. Allow both.
4. When Wingman asks, **hold the drone's power button for about three seconds**. This approves your Mac. Your DJI account is not involved.
5. The Mac joins the drone's Wi-Fi and the picture appears.

In this mode the bridge refuses every flight command. Try lock-on, the vision modes, guard and the treasure hunt with the drone standing on a table.

## Step 2: the first flight

1. Choose **My Neo 2** again, then **I want to fly**, and go through the checklist.
2. Wait for **Obstacle braking on** at the top left.
   - *Not confirmed*: the drone gave no clear answer. Look in DJI Fly, close it again, then press **It is on**.
   - *Off*: take-off stays blocked. Switch it on in DJI Fly.
3. Hold **Hold to take off**.
4. At head height, test in this order: **Stop**, **Land**, take off again, then small moves with the keys.
5. Only then try "go up one metre", a lock-on, and a slow **Circle** around a chair in the open.

Land may need a second press when the drone hovers just above the ground. Other people saw this on real Neo 2 flights.

## When you quit

The drone lands first, the link closes, and your Mac goes back to its usual Wi-Fi. The drone's Wi-Fi password is used for this session only; it is not logged and not kept.

## Tell others how it went

A short report with your firmware version helps everyone: open a [Neo 2 flight report](https://github.com/subh05sus/wingman-dji-neo-2/issues/new?template=flight_report.yml). Leave out your location, serial number and Wi-Fi name.
