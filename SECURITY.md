# Security

Wingman controls something that flies, so please report these privately first:

- A way to start the motors without a person
- A way to get past the limits in `app/pilot.py`, or to make Stop or Land fail
- A way for another website, or another device without the key, to reach Wingman
- A leak of the drone's Wi-Fi password, the phone key or pictures

**How:** use [Report a vulnerability](https://github.com/subh05sus/wingman-dji-neo-2/security/advisories/new) on GitHub. Please include the steps to repeat it. This is a hobby project, so there is no promised response time.

Everything else can be a normal [issue](https://github.com/subh05sus/wingman-dji-neo-2/issues).

## Supported version

The newest commit on `main`.

## How it is protected

See [Architecture: Security](docs/ARCHITECTURE.md#security) and [Safety](docs/SAFETY.md).

Weaknesses in DJI's own products belong to [DJI's security team](https://security.dji.com), not here.
