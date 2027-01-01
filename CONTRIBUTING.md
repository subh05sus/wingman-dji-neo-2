# Contributing

Thank you for helping. The most useful thing right now is a **flight report** from a real DJI Neo 2, also when something did not work: [send one](https://github.com/subh05sus/wingman-dji-neo-2/issues/new?template=flight_report.yml).

## Set up

```bash
git clone https://github.com/subh05sus/wingman-dji-neo-2.git
cd wingman-dji-neo-2
./setup.sh
./wingman
```

Choose the simulator. You do not need a drone to work on Wingman.

## Before you send a change

```bash
.venv/bin/python -m pytest tests
(cd bridge && ../.venv/bin/python test_flight.py && ../.venv/bin/python test_bridge.py)
(cd web && npm run check && npm run build)
```

Read [Architecture](docs/ARCHITECTURE.md) for where things are and how to add a feature.

## Rules for anything that moves the drone

1. Only a person starts the motors. No AI, script or timer may.
2. Stop and Land always work, at once, without the internet.
3. Every movement goes through `pilot.py`, which enforces the limits.
4. Obstacle braking can be switched on, never off.
5. No motor stop in the air, no way around flight zones, no changes to the firmware.
6. New behaviour needs a test in `tests/`, and flies in the simulator first.

Changes that weaken one of these will not be merged, however useful the feature is.

## Style

Small functions, plain names, and comments that say why. Words on screen are short and say what happens next.

## The drone link

`bridge/` is a copy of other people's work, kept unchanged. Please send fixes for it [upstream](bridge/neo2_control/ATTRIBUTION.md) first.

## Do not post

Serial numbers, Wi-Fi names and passwords, positions, `data/private/`, or pictures of people who did not agree.
