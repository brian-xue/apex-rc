# Apex RC

A browser-based RC racing game and simulation platform featuring realistic vehicle dynamics, human driving, and autonomous racing powered by MPC and reinforcement learning.

You drive one timed lap on one of 22 tracks, in either direction, against the ghost of an autonomous car. Both start from the same rolling state, on the same physics. The controllers, vehicle and tracks come from [residual-rl-mpc-racing](https://github.com/brian-xue/residual-rl-mpc-racing), pinned in `vendor/racing` and never modified.

## Play

The [standalone Apple Silicon player](local_player/README.md) runs offline with a built-in interpreter and a prebuilt client. RC3 is for local evaluation. Distribution awaits licensing review, signing and notarization.

### From a development checkout

Needs macOS or Linux, [uv](https://docs.astral.sh/uv/) and Node.js 22 or newer.

```bash
git clone --recurse-submodules --shallow-submodules https://github.com/brian-xue/apex-rc
cd apex-rc
uv run car-game setup    # once: 22 maps, client
uv run car-game play
```

After setup the game runs offline.

| Key | |
| --- | --- |
| A, D or arrows | steer |
| W, S or arrows | throttle, brake |
| X | reverse gear, and forwards again. It goes in once the car is almost at rest; then hold the throttle |
| R | retry |
| Esc or P | pause (the lap no longer counts) |
| C, mouse wheel | camera turns with the car, zoom |

A standard gamepad works without setup: left stick, triggers, B for reverse, Y to retry. In the settings you can switch to mouse steering, calibrate any other device that the browser shows as a game controller, such as an RC transmitter on a USB simulator cable, and change keys, dead zones, sound and camera.

Tested so far: keyboard in Chrome on an Apple Silicon Mac, and a simulated game controller with the axes of an RC transmitter. No real gamepad or transmitter has been tried yet.

**Handling.** The car is the same in both modes; only the way from your fingers to it differs.

- *Simcade* smooths the steering, keeps grip for cornering when you accelerate or brake, and helps to catch slides. Made for keys.
- *Simulation* passes everything straight to the car.

A full pedal asks for 50 % of the grip. Settings let you raise that, but braking takes load off the rear axle: much above 50 %, steering while you brake spins the car.

**Driving assistance.** New here, or driving with keys? Choose in the menu who does what:

- *Auto Speed*: you steer, the AI accelerates and brakes in time. Your brake always counts.
- *Auto Steering*: the AI steers along the racing line, you accelerate and brake. Too fast is still too fast.
- *Driving Coach*: you do everything, and see where to brake, how fast to be and how far to steer.
- *Off*: just you and the car.

The pace goes from 50 to 100 %, every hint on screen has a switch, and laps with assistance have their own records, with Auto Speed for every pace. [More about it](docs/assistance.md), with measurements.

**Keyboard handling.** If the car reacts too strongly to your keys, choose *Smooth* under Settings, Keyboard handling, and try it right there: a tap then steers about a third as far, and holding the key still gives full steering. [What each setting does](docs/keyboard.md), with measurements.

## Modes

- **Race**: one timed lap against an AI, or against your own best lap under the same conditions.
- **Practice**: lap after lap without an opponent. Practice laps never become the personal best.
- **Watch**: an AI drives, you look. Pause, jump, slow motion, curves.
- **Records**: every lap you drove, and how it was assisted. Replay it, delete it, or export it as CSV and JSON in the telemetry format of the research project.

After a race, *Compare laps* shows both cars on the road and speed, steering, acceleration and gap at the same place on the track, or against time.

**Opponents.** Easy to Expert are controllers and speed plans [chosen from measured laps](docs/levels.md) for each track, direction and road, at least 3 % apart. *Custom* lets you choose controller, learned policy, racing line, speed plan and MPC weights. You can also [write your own controller](docs/controllers.md). An AI drives its lap before the countdown. If it crashes, its ghost ends there, and there is no time to beat.

## Rules

- A lap counts if the car passes every checkpoint in order, and at least one tire stays on the road (the white line and the curbs' road side belong to it).
- Four tires off: the lap no longer counts, but you can drive on.
- Roads can be dry, damp or wet (100, 80 or 60 % grip). Curbs, grass and gravel have less grip, and grass and gravel slow the car down.
- Touching a wall ends the attempt. Walls stand along the straights; corners have run-off.
- The gap compares times at the same place on the road, whatever line you take.

## How it works

One Python process owns the car and the clock and runs at 100 Hz. The browser sends inputs and draws; it decides nothing. The ghost is driven before the countdown, by the same code and rules, and then only played back.

Around that process there is a service that talks to the browser, a builder that makes courses and ghosts, and a packer that writes laps and downloads. So nothing but the race itself takes time from a race, and when one of them fails, the race goes on. [What that brings, measured](docs/stalls.md).

| Path | |
| --- | --- |
| `backend/adapters/pilot/` | the only code that imports the research project |
| `backend/simulation/` | car, surfaces, controls, clock |
| `backend/race/` | courses, checkpoints, rules, ghosts, recordings |
| `backend/assist/` | driving assistance: what a good driver would do now, and who holds which control |
| `backend/service/` | HTTP and WebSocket, the places for players, and the processes beside them |
| `backend/records/` | lap database, packer |
| `web/src/` | client: input, timeline, renderer, display |
| `contracts/protocol.md` | what they say to each other |

Who computes the AI can be chosen: `uv run car-game play --mpc equality` prepares ghosts sooner, and the way back to the first version of the AI is still there. [What that changes](docs/backends.md), with measurements.

In ordinary driving the car is the research vehicle: `tests/test_vehicle.py` replays recorded research runs and allows 0.01 mm of difference. In spins, below 2 m/s and in reverse, a body-frame version of the same tire model takes over, because the research model never loses speed in a spin.

## Measured

On an Apple M4, Chrome at 1920 × 1080, 27 December 2026, with the scripts below:

| | Result | Target |
| --- | --- | --- |
| Frames over 20 ms in 30 minutes | 0 of 108,018 | at most 1 % |
| Key press to the first picture with a turned wheel, 500 presses | 95 % within 49 ms | 80 ms |
| Retry to countdown, 100 retries | 95 % within 30 ms | 250 ms |
| Drift of the simulation clock within 10 minutes | 1.1 ms | 50 ms |
| Memory growth, minute 5 to 30 | 2.7 % | 10 % |
| Layouts with a clean AI lap and no fault | 44 of 44 | all |

## Develop

```bash
uv run pytest                                  # vehicle, rules, opponents, service: about 40 s
uv run python -m tools.check_tracks            # start, checkpoints, walls, surfaces and a clean lap on all 44 layouts
uv run python -m tools.check_assist            # made-up players with driving assistance on all 44 layouts, dry, damp and wet
uv run python -m tools.check_recovery          # cars put down beside the road, on every track: does the assistance get them back?
uv run python -m tools.compare_steering        # who should steer: MPC, learned steering or the assistant's own law
uv run python -m tools.calibrate               # AI levels: drives about 1,700 laps, 20 minutes
uv run python -m tools.measure_backends --help # who computes the AI: laps, computing time, start, memory
uv run python -m tools.measure_load --help     # what does a race feel of downloads, records and saved laps?
uv run python -m tools.same_laps               # fingerprints of five laps: is the simulation still the same, bit for bit?
cd web && npm run build && npm test
node e2e/drive.mjs lap                         # with the game running: drives Chrome and measures it (also latency, retries, endurance)
node e2e/loop.mjs                              # clicks through every mode and screen, without network
node e2e/assist.mjs                            # every kind of driving assistance, from the menu to the records
node e2e/devices.mjs                           # settings, calibration and driving with a made-up transmitter
node e2e/jitter.mjs out.json --v 20            # does the picture move evenly? In a visible window; uv run python -m tools.jitter reads the file
node e2e/cold.mjs out.json                      # are the first races as smooth as later ones? uv run python -m tools.cold reads the file
```

Pictures are drawn by a clock that keeps the pace of the display. [Why that matters at speed](docs/jitter.md), with measurements. When the connection is silent for a moment, the car goes on as it did for up to 0.1 s: [why the first races on a server shook](docs/first-races.md).

Every pull request runs lint, all tests, the client build, `loop.mjs` and `assist.mjs` on GitHub (`.github/workflows/ci.yml`). GitHub's Macs are shared and sometimes too slow for real time, so a pause for that reason is no failure there. Frame times, delays and the 44 layouts are not part of it: check them on a real Mac.

`uv run python -m backend.race.verify var/replays/*.gz` drives recorded laps again from their commands and reports the first difference, if there is one.

Data goes to `var/` (or `CAR_GAME_HOME`).

The game can also run on a server and be played from anywhere, with a password. [How to deploy it](docs/deployment.md) on one Google Cloud VM, with costs and measurements.
