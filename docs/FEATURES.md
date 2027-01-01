# Features

Type into the command bar, hold **Space** and speak, or use the buttons. Simple commands are understood on your Mac at once, without the internet. Everything else goes to Claude.

<img src="images/hud.jpg" alt="The heads-up display while circling a parasol in the simulator" width="860">

## Commands that work instantly

| Say | It does |
|---|---|
| stop, wait, freeze, hover, *ruko* | Stops and hovers |
| land, touch down | Lands |
| take off | Shows the take-off button. A person has to hold it. |
| go up two metres, move left 3 m, back a bit | Moves and then hovers, 20 m at most |
| turn right 90 degrees, turn around | Turns |
| look down, look straight down, look level | Tilts the camera |
| circle that, follow me, do a dronie, rocket, helix, boomerang | Flies the shot |
| lock on the red car, let go | Locks on, releases |
| come back | Flies to above the take-off spot |
| take a photo, start recording, cut | Camera |
| night vision, depth view, normal view | Changes the picture |
| scan this room, treasure hunt, hide and seek, guard mode | Starts that feature |

## Things to ask Claude

- "What can you see?" and "Describe this place."
- "Find my blue water bottle." It turns around to look, then locks on.
- "How many red chairs are there?"
- "What does that sign say?" It translates to English if needed.
- "Fly to the fountain, then take a photo from a bit higher."
- "Film me like a hero intro."

## Lock-on

Click anything, draw a box around it, or name it. A detector knows 80 kinds of things; a tracker holds everything else. If the target is hidden for a moment, the lock searches for it and takes it back.

## Shots

| Shot | Path |
|---|---|
| Circle | Once around the target |
| Half orbit | Halfway around |
| Dronie | Back and up, facing the target |
| Rocket | Straight up, camera tilting down |
| Reveal | Rises from low to show the view behind |
| Helix | A widening, climbing spiral |
| Boomerang | An oval around the target and back |
| Follow | Keeps its distance while the target moves |
| Spotlight | You fly, the camera stays on the target |

Every shot steers by the picture, not only by GPS, so it also works indoors. A shot ends with a hover if the target is lost, something is in the way, or you touch any control.

## Film maker

Open **Film** and describe the film, or say it. Claude writes a shot list; you press **Shoot**. Wingman flies each shot, records it, and cuts the clips with a title and a colour look. Add a song first and the cuts land on its beat. The song stays on your Mac.

## Vision modes

<img src="images/views.jpg" alt="Night, edges, depth and heat views of the same square in the simulator" width="760">

Normal, **Night** (brightened, green), **Edges**, **Depth** (near is bright, from a neural network) and **Heat**. Heat is a colour effect. The Neo 2 has no thermal camera, and Wingman does not pretend otherwise.

## Helmet and glasses

**Helmet** uses your webcam to put the display in front of your face and moves it with your head. It only draws graphics on top and never changes your face. For display glasses or a phone in a visor, open <http://localhost:4817/?view=visor> for a black picture with only the instruments.

## Map

The round map shows where the drone is from take-off. Click it to drop a pin and fly there. Pins outside your distance limit are refused. Outdoors the position uses GPS; indoors it is an estimate that drifts.

## Guard

Put the drone or the webcam on a shelf and turn on **Guard**. You have ten seconds to leave. When a person appears, Wingman saves a photo, shows an alert on every open page and says hello. It does not fly and does not recognise who someone is.

Optional: enter a private [ntfy](https://ntfy.sh) topic in Settings for a push message to your phone. Photos are only sent there if you switch that on separately.

## Narrator and personalities

**Narrate** comments on what the camera sees every 15 seconds, for up to five minutes. Pick a voice: Calm, Hype, Pirate, Noir, Naturalist or Grumpy robot.

## More

- [Room to 3D](ROOM_TO_3D.md)
- [Treasure hunt, hide and seek, ring race](GAMES.md)
- [Your phone as a screen and remote](PHONE.md)
- [Claude Code, and filming failed builds](CLAUDE_CODE.md)
