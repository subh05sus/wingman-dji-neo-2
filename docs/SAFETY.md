# Safety

Wingman lets an AI choose what to film. It never lets the AI decide whether it is safe. This page lists every rule, the number behind it, and what it cannot do.

## The rules

| Rule | What happens |
|---|---|
| **Only a person starts the motors** | Claude can ask for take-off. A person has to hold a button for one second. A request expires after 45 seconds and works once. |
| **Stop and Land are immediate** | They run on your Mac without Claude and without the internet, from the keyboard, the screen, the phone, your voice or your fist. |
| **You always win** | Any key, stick or hand movement ends whatever the drone was doing by itself. |
| **Obstacle braking is on** | See below. |
| **Something in the way** | If the drone is told to move and does not for 2.5 seconds, the move ends and it hovers. |
| **Someone close in front** | If a person about 1.6 m away or nearer is in the middle of the picture, it will not fly forward. |
| **Height** | 15 m unless you change it, 30 m at most. |
| **Distance** | 40 m unless you change it, 60 m at most. It slows down before the limit, and the way back is always open. |
| **Low battery** | No take-off below 25%. At 20% it tells you and comes back after ten seconds unless you say stop. At 10% it lands where it is. |
| **Old data** | If the drone's flight data is more than 1.2 seconds old, it hovers. |
| **You close the page** | After 4 seconds without any open page it hovers, after 20 seconds it lands. |
| **Wingman freezes or crashes** | A separate process talks to the drone. Without fresh stick commands for 250 ms it hovers; without a sign of life for 3 seconds it lands. |
| **Real flight is locked** | You go through a checklist on every start before the real drone may take off. |
| **Speed** | At most 60% of the drone's stick range. |

The height and distance limits are checked twice: in Wingman, and again in the separate bridge process, which uses fixed limits of 30 m, 60 m and 15 minutes.

## Obstacle braking

The Neo 2 has its own sensors and stops in front of obstacles. DJI Fly calls the setting obstacle avoidance or braking. Wingman does this before the first take-off and again after every landing:

1. It tells the drone to switch the setting **on**.
2. It reads the setting back from the drone.
3. The display shows **Obstacle braking on**, and take-off is unlocked.

If the drone says it is **off** after three tries, take-off stays blocked. If the drone gives **no clear answer**, take-off is blocked until you have looked in DJI Fly yourself and confirmed it. Wingman has no button, command or setting that turns braking off, and a test in this repository makes sure it stays that way.

**What to know about it:**

- The command was worked out by the community. Reading it over Wi-Fi has not been confirmed on a real Neo 2 yet.
- Like in DJI Fly, braking can miss thin wires, glass, mirrors, bare branches, water and anything in poor light.
- It stops the drone. It does not plan a way around.
- The drone also sends a ring of distance values. Their unit is not known, so Wingman does not use them.

## What is different from DJI Fly

- There is **no DJI return-to-home command** on this link. Wingman's "come back" flies to the take-off spot using GPS outdoors and an estimate indoors. The estimate drifts.
- There is no live no-fly map. The drone's own zone rules stay active, and Wingman never bypasses them or cancels a landing caused by one. Check your local map before you fly.
- Range depends on your Mac's Wi-Fi. Stay close.

## What Wingman refuses to do

- Switch off obstacle braking, or bypass a flight zone
- Change the drone's firmware
- Ask for your DJI password
- Stop the motors in the air
- Fly out of your sight on its own; every pin is inside your distance limit

## Before every flight

1. DJI Fly is closed on every phone nearby.
2. You have three metres of space, outdoors or in a large empty room.
3. Propellers and guards are whole and clean.
4. You can see the drone the whole time and nobody is underneath.
5. Flying is allowed there. Rules differ between countries, also for drones under 250 g.

Hand gestures, voice and "follow me" are fun, not precise. Keep one hand near **Esc**.

## If something goes wrong

1. Press **Esc**, or the red **Stop** on the phone.
2. Press **L**, or **Land**. Press it a second time if the drone hangs just above the ground.
3. If nothing answers, close the laptop or quit Wingman. The bridge lands the drone, and the drone has its own behaviour for a lost connection.
4. As a last resort, catch or cover it only if you have done so before. The Neo 2 is light, but propellers hurt.

Found a way around one of these rules? Please report it as described in [SECURITY.md](../SECURITY.md).
