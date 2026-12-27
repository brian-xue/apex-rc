# Apex RC

A browser-based RC racing game and simulation platform featuring realistic vehicle dynamics, human driving, and autonomous racing powered by MPC and reinforcement learning.

You drive one timed lap of Austin against the ghost of an autonomous car. Both start from the same rolling state, on the same physics. The controllers, vehicle and tracks come from [residual-rl-mpc-racing](https://github.com/brian-xue/residual-rl-mpc-racing), pinned in `vendor/racing` and never modified.

## Play

Needs macOS or Linux, [uv](https://docs.astral.sh/uv/) and Node.js 22 or newer.

```bash
git clone --recurse-submodules --shallow-submodules https://github.com/brian-xue/apex-rc
cd apex-rc
uv run car-game setup    # once: map of Austin, learned policies, client
uv run car-game play
```

After setup the game runs offline. `car-game setup --all-tracks` installs all 22 maps.

| Key | |
| --- | --- |
| A, D or arrows | steer |
| W, S or arrows | throttle, brake |
| X | reverse, once the car is almost at rest |
| R | retry |
| Esc or P | pause (the lap no longer counts) |
| C, mouse wheel | camera turns with the car, zoom |

A standard gamepad works without setup: left stick, triggers, B for reverse, Y to retry.

## Rules

- A lap counts if the car passes every checkpoint in order, and at least one tire stays on the road (the white line and the curbs' road side belong to it).
- Four tires off: the lap no longer counts, but you can drive on.
- Touching a wall ends the attempt. Walls stand along the straights; corners have run-off.
- The gap compares times at the same place on the road, whatever line you take.

## How it works

One Python process owns the car and the clock and runs at 100 Hz. The browser sends inputs and draws; it decides nothing. The ghost is driven before the countdown, by the same code and rules, and then only played back.

| Path | |
| --- | --- |
| `backend/adapters/pilot/` | the only code that imports the research project |
| `backend/simulation/` | car, surfaces, controls, clock |
| `backend/race/` | courses, checkpoints, rules, ghosts, recordings |
| `backend/service/`, `backend/records/` | local HTTP and WebSocket service, lap database |
| `web/src/` | client: input, timeline, renderer, display |
| `contracts/protocol.md` | what they say to each other |

In ordinary driving the car is the research vehicle: `tests/test_vehicle.py` replays recorded research runs and allows 0.01 mm of difference. In spins, below 2 m/s and in reverse, a body-frame version of the same tire model takes over, because the research model never loses speed in a spin.

## Develop

```bash
uv run pytest                                  # vehicle, rules, service: about 20 s
cd web && npm run build && npm test
node e2e/drive.mjs lap                         # with the game running: drives Chrome and measures it
```

Data goes to `var/` (or `CAR_GAME_HOME`).
