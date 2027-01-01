# Claude Code and MCP

Wingman is an [MCP](https://modelcontextprotocol.io) server, so Claude Code and other MCP clients can look through the drone's camera and fly it within the same limits.

## Use it from Claude Code

1. Start Wingman: `./wingman`, and choose the simulator, the webcam or the drone.
2. Open Claude Code in this folder. It finds `.mcp.json` and asks once whether to use the server.
3. Ask for something:

> Look through the drone and tell me what is on the desk.

> Take off in the simulator, find the red telephone box, circle it and save a photo.

To have it in every project:

```bash
claude mcp add wingman --scope user -- /path/to/wingman/.venv/bin/python -m app.mcp_server
```

Add `--env PYTHONPATH=/path/to/wingman` so that Python finds the app from other folders.

## Tools

There are 35. The most useful ones:

| Tool | What it does |
|---|---|
| `status` | State, battery, position, limits |
| `look` | Returns the newest picture |
| `look_around` | Turns once around and returns pictures of every direction |
| `request_takeoff` | Asks the person. They hold a button; Claude waits up to 45 seconds. |
| `move`, `go_to`, `come_back` | Flying, in metres and degrees |
| `lock_on`, `find`, `count`, `read` | Finding and reading things |
| `shot` | Circle, dronie, follow and the other shots |
| `film_plan` | Writes a shot list. Only a person can start it. |
| `scan_start`, `scan_finish` | Room to 3D |
| `hunt_start`, `hide_and_seek`, `ring_run` | Games |
| `guard`, `narrate`, `photo`, `record` | Camera jobs |
| `stop`, `land` | Always allowed |

Not available to Claude in any way: taking off, approving a take-off, connecting a drone, unlocking real flight, confirming obstacle braking, starting a film and deleting rooms.

## Film your face when the build fails

```bash
./wingman watch -- npm run build
```

Your command runs as usual, with the same output and exit code. When it fails, the camera records a few seconds of you and Claude comments on it. When the same command works again, it films that too. Point the webcam or the parked drone at your chair first.

For use in any folder, link the launcher: `ln -s /path/to/wingman/wingman /usr/local/bin/wingman`.

The last lines of a failed command are sent to Claude for the comment. Do not use it for commands that print secrets.

## Scripts

Everything on the Mac that knows the secret in `data/private/token` may call the local API. It has the same rights as Claude, not more.

```bash
curl -s http://localhost:4817/api/act \
  -H "Authorization: Bearer $(cat data/private/token)" \
  -d '{"name": "status"}'
```

`GET /api/actions` lists the tools with their parameters.

## Which model

Claude Opus 5.6 by default, through the [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk) and your Claude Code login. It counts towards your Claude usage. Change `model` in `data/settings.json` if you want another one.
