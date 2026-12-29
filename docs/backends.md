# Who computes the AI

The AI opponents are the controllers of the [research project](https://github.com/brian-xue/residual-rl-mpc-racing): an MPC, with or without learned steering. Two parts of them can be computed in different ways, called backends there. The game uses the interface and the names of the research project and has no solver of its own.

| | Backend | |
| --- | --- | --- |
| MPC | **`fast`**, the default | the same numbers as the original, computed on arrays |
| | `equality` | first tries each problem without its limits, and asks the solver OSQP only if a limit matters |
| | `reference` | the original |
| Learned steering | **`numpy`**, the default | the released policies as NumPy files. They come with `vendor/racing` |
| | `sb3` | the same policies in PyTorch and Stable-Baselines3 |

```bash
uv run car-game play --mpc equality
```

`CAR_GAME_MPC` and `CAR_GAME_POLICY` do the same for the tools. The choice holds for every AI of that start. A wrong name is an error, and so is a missing policy: nothing else takes its place.

**Recommendation: leave it at `fast` and `numpy`.** `equality` makes ghosts ready sooner on Easy and Normal and on damp and wet roads. On Expert in the dry it gains little or nothing, and its slowest steps are longer.

**What this does not touch.** The AI drives its lap before the countdown. During a race nothing of it runs: not the MPC, not the policy. So your car, its physics, the clock, the rules and the driving assistance are the same with every backend.

## Back to the original

```bash
uv run --group reference car-game setup --reference
```

```bash
uv run --group reference car-game play --mpc reference --policy sb3
```

The group installs PyTorch and Stable-Baselines3, the setup fetches the original policy files. `uv run` without `--group reference` removes the two packages again. CI drives a lap this way, too.

## Ghosts and records

A ghost is kept under a key of everything that can change its lap. Now that includes the backends, the hash of the policy file that was used, and the versions of Numba and of the research project. So a ghost of one backend is never shown for another. After the update every ghost is driven once more, when it is first needed. The old files stay, because old races refer to them.

Your own laps depend on the car, not on the AI. 37 recorded laps from before the update were driven again from their commands: all the same, all with the key they had, so personal bests stay.

## Measured

On an Apple M4, 29 December 2026. *Before* is the game at 3c1f07b: the original MPC with PyTorch.

### Is it the same driving?

Every level on all 44 layouts, on dry, damp and wet roads, 528 laps with each:

| Against *before* | Other end | Largest difference of a lap time | Farthest apart at the same moment | Same to the last bit |
| --- | --- | --- | --- | --- |
| `fast`, `sb3` | 0 | 0 | 0 | 528 of 528 |
| `fast`, `numpy` | 0 | less than 0.1 ms | 0.4 mm | 278 of 528 |
| `equality`, `numpy` | 0 | 0.6 ms | 2 cm | 0 of 528 |

`numpy` rounds differently, so laps with learned steering differ in the last digits. The 278 are the laps of the MPC alone.

The two new ones also drove all 1,716 laps from which the [levels](levels.md) were chosen, among them 107 that hit a wall or do not count. All ended as they did before. The largest difference of a lap time is less than 0.1 ms with `fast` and 10 ms with `equality`. The published times of the levels stay right: they are given to 1 ms, and no lap is off by that much.

### Installation, memory and start

| | before | `fast`, `sb3` | `fast`, `numpy` | `equality`, `numpy` |
| --- | --- | --- | --- | --- |
| Installed packages, MB | 1,435 | 1,435 | **822** | 822 |
| Memory of the simulation after the first ghost, MB | 881 | 880 | **634** | 636 |
| Until the menu is ready, s | 1.18 | 1.17 | **1.11** | 1.15 |
| From an empty process to a race against Expert on Austin, s | 5.96 | 5.42 | **4.46** | 4.56 |
| the same, right after the installation | 9.72 | 9.21 | **6.26** | 7.25 |
| First decision of the AI, ms | 107 | 3.4 | **3.2** | 3.2 |

*Medians of 5 starts, of 4 for the menu, and of 3 right after the installation. For those 3, nothing had been compiled yet. `equality` compiles its solver then, for about a second, while the game starts and never in a race.*

### Computing time

| | before | `fast`, `sb3` | `fast`, `numpy` | `equality`, `numpy` |
| --- | --- | --- | --- | --- |
| One decision, median, ms | 1.49 | 0.91 | **0.91** | 0.23 |
| 95 % | 1.78 | 1.19 | **1.13** | 1.14 |
| 99 % | 3.76 | 3.16 | **3.11** | 3.59 |
| slowest | 8.70 | 8.06 | **8.06** | 11.0 |
| A whole ghost lap, mean, s | 1.91 | 1.28 | **1.26** | 0.77 |

*Normal and Expert on Austin, Monza and Spielberg reverse, dry, damp and wet: 18 laps, 18,840 decisions, three times in turns in one process. Each decision counts with its median of the three.*

What `equality` gains depends on how hard the car is driven:

| Ghost lap, Austin, s | before | `fast` | `equality` | Decisions without OSQP |
| --- | --- | --- | --- | --- |
| Normal, dry | 2.09 | 1.37 | 0.67 | 100 % |
| Expert, wet | 2.26 | 1.49 | 0.73 | 100 % |
| Expert, damp | 1.96 | 1.28 | 0.75 | 84 % |
| Expert, dry | 2.43 | 1.81 | 1.93 | 24 % |

### While you drive

One lap of Austin in real time against Expert, then 150 key presses in Chrome:

| | before | `fast`, `sb3` | `fast`, `numpy` | `equality`, `numpy` |
| --- | --- | --- | --- | --- |
| Key to the first picture with a turned wheel, median, ms | 40.4 | 40.2 | 40.9 | 39.8 |
| 95 % | 49.3 | 49.6 | 49.6 | 48.9 |
| 99 % | 51.5 | 52.3 | 51.2 | 50.3 |
| slowest | 52.4 | 52.6 | 51.9 | 50.6 |
| Work per tick of 10 ms, median, ms | 1.06 | 1.04 | 1.02 | 1.01 |
| 99 % | 2.10 | 2.03 | 2.05 | 2.04 |
| Tick later than planned, 99 %, ms | 2.97 | 2.88 | 2.99 | 2.96 |

No difference beyond the usual spread, as expected: the AI does not run during a race.

## Limits

- One computer. On another kind of processor the last digits can differ, and so can the ghosts, as before.
- `equality` drives a lap that is as fast, not one that is the same. Where the car slides, two solvers can end up a few centimeters apart. The [report of the research project](https://github.com/brian-xue/residual-rl-mpc-racing/blob/main/docs/phase5b.md) shows how often that changes the end of a run: in 3 of 6,496 cases that were chosen because they are hard, all of them pushes of a car that already slides, and in none of its 364 ordinary laps.
- Of the 822 MB that are left, about 400 belong to PyQt6, OpenCV, pygame and ONNX, which Gym-Khana asks for and the game does not use. They cannot be left out without changing what Gym-Khana requires.

## Measure it again

```bash
uv run python -m tools.measure_backends --help
```
