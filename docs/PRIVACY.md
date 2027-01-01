# Privacy

Wingman has no account, no server of its own, no analytics and no tracking. It runs on your Mac.

## What leaves your Mac

| When | What | Where |
|---|---|---|
| You talk to Wingman beyond the [instant commands](FEATURES.md) | Your words, and the pictures Claude asks to see | Anthropic, through your Claude Code login |
| Treasure hunt, film plans, "find", "read", narrator, reactions | One or several pictures | Anthropic |
| `wingman watch` and the command fails | The last lines of its output, and a picture | Anthropic |
| You hold Space and speak | Your voice, turned into text by Chrome's speech recognition | Google, by way of Chrome |
| Guard, with an ntfy topic you entered | A short message, and the photo only if you allow it separately | ntfy.sh |
| `setup.sh` | Downloads of packages and models | The package and model hosts named in the script |

Your plan's rules for data apply to what goes to Anthropic.

## What stays on your Mac

- Live video, lock-on, depth, hands, face position and Room to 3D
- Photos, clips, films, scans and songs, in `data/`
- Your settings, the key for the phone page, and the pairing with the drone, in `data/private/`

Git ignores `data/`, so you do not publish it by accident.

Typed commands never use speech recognition. Without the internet, the instant commands, shots, lock-on and scans keep working.

## Other people

A camera that flies is still a camera. Ask before you film people, do not film into homes, and tell guests when guard mode is on. Wingman finds people but does not recognise who they are.

## Delete everything

Delete the `data/` folder, or the whole Wingman folder.
