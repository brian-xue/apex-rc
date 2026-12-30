# Why the road shook at speed

Up to December 2026 the picture shook when the car was fast. This is what it was, how it was found, and what changed. If it shakes only now and then, and only on a server, it is [something else](first-races.md).

**Cause.** The display shows a picture exactly every 16.67 ms. The game drew each picture for the moment its script happened to start, and that moment is not even: usually up to 1 ms early or late, now and then 10 ms. A picture drawn for a time 1 ms off shows the road where it is 1 ms later or earlier. At 5 m/s nobody sees that. At 20 m/s it is a pixel (two on a Retina display), forward in one picture and back in the next, several times a second.

**Fix.** The game now draws by a clock that keeps the pace of the display (`FrameClock` in `web/src/timeline.ts`). Nothing else had to change for this: not the simulation, the messages, the interpolation or the camera.

Whatever the frame times are, the drawn time [never goes back](#never-back).

The countdown shook for two more reasons of its own. They are [further below](#the-countdown).

![How far the road moves from each picture to the next, before and after](images/jitter.png)

## Where the uneven times come from

Measured in a visible Chrome 159 window on an Apple M4 (MacBook Air, 60 Hz), with Chrome's own trace of when each picture was on the display:

| From one picture to the next | 1 % | middle | 99 % |
| --- | --- | --- | --- |
| Display | 16.67 ms | 16.67 ms | 16.67 ms |
| The browser's frame time (`requestAnimationFrame`) | 15.7 ms | 16.67 ms | 17.6 ms |
| The clock the game used (`performance.now()` when its script starts) | 15.1 ms | 16.7 ms | 18.3 ms |

Two things add up. Chrome takes its frame time from a callback of macOS that comes up to 1 ms early or late, although the same callback names the right time of the display. And the script starts 0.1 to 1 ms after that, or 10 ms and more when the page is busy. How far the frame times are off changes from run to run: in one later run it was 2 ms, and with the fix the road stayed within 0.25 px there, too (99 %).

Without a window (headless), Chrome makes up its own even frame times. That is why the earlier measurements, and frames per second, showed nothing.

**The proof** is an experiment in which only the clock was exchanged, with the rest of the game as it was. MexicoCity, straight, above 16 m/s; how much the step of the road differs from the step before:

| Clock | 50 % | 95 % | 99 % of pictures |
| --- | --- | --- | --- |
| Start of the script (as it was) | 0.56 px | 1.60 px | 2.00 px |
| The browser's frame time | 0.47 px | 1.61 px | 1.65 px |
| Even | 0.04 px | 0.11 px | 0.12 px |

So the usual advice, to draw for the time that `requestAnimationFrame` gives, would not have helped here.

## What shakes, and what does not

The road and everything on it, all together. The car hardly moves on screen (0.1 to 0.2 px), because the camera is tied to it and both were drawn for the same wrong time. To be sure that these numbers are the picture, 150 pictures of the canvas were compared by their pixels: they shift as the camera says, within 0.1 px.

| Suspect | Finding |
| --- | --- |
| Frame rate | No. 3 of 9,434 pictures were shown twice, and the picture is ready 2 to 3 ms after the frame time |
| Simulation | No. In 32 recorded laps, 15,991 ticks above 12 m/s, the car's step changes by at most 1.2 mm from tick to tick. Full throttle alone gives 0.5 mm. Steering turns back and forth from tick to tick in 0.1 % of them, and the heading does not swing: its step changes by less than 0.06° in 99 % |
| Delivery of the states | No. They arrive 6.7 to 13 ms apart, and 99.9 % are at most 5.6 ms later than the best. The 15 ms that the picture stays behind cover that: no picture in the runs before the fix ran out of states, one of 9,430 after it, and none was lost |
| Estimate of the simulation's clock | No. It moved by more than 0.3 ms with 22 of 13,792 states |
| Interpolation | No. With an even clock and nothing else changed, the road is steady |
| Camera | Not at speed, and no different with a camera that turns. But see below |

## Before and after

Ten runs each, five per camera: up to 5, 10, 15 and 20 m/s, with and without the AI at the wheel, on MexicoCity, Spa and Silverstone. How much the step of the road differs from the step before, for 95 % and 99 % of the pictures [CSS px]:

| Speed | Where | Fixed camera, before | after | Turning camera, before | after |
| --- | --- | --- | --- | --- | --- |
| below 6 m/s | straight | 0.66 / 0.86 | 0.13 / 0.19 | 0.68 / 0.80 | 0.16 / 0.23 |
| | corner | 0.64 / 0.78 | 0.24 / 0.28 | 0.57 / 0.74 | 0.18 / 0.27 |
| 6 to 11 m/s | straight | 1.00 / 1.19 | 0.11 / 0.15 | 0.99 / 1.22 | 0.12 / 0.15 |
| | corner | 1.00 / 1.27 | 0.24 / 0.36 | 0.99 / 1.24 | 0.14 / 0.17 |
| 11 to 16 m/s | straight | 1.36 / 1.71 | 0.12 / 0.14 | 1.33 / 1.54 | 0.13 / 0.18 |
| | corner | 1.26 / 1.68 | 0.26 / 0.30 | 1.36 / 1.47 | 0.18 / 0.26 |
| above 16 m/s | straight | 1.53 / 1.88 | 0.13 / 0.15 | 1.65 / 1.74 | 0.12 / 0.15 |

Before, the error grew with the speed. Now it does not. Most of what is left is the car itself, which speeds up, brakes and turns: that changes the step by up to 0.2 px. The fastest picture measured was at 17.4 m/s. The test driver took no corner faster than 16 m/s.

**What the table leaves out.** Pictures with a sideslip of 0.6 rad (34°) or more: 691 of 9,414 before and 693 of 9,410 after. Above 0.8 rad the camera swings (see [below](#not-changed)), and the pictures around that moment are part of it. Also 6 pictures before and none after that are next to one that was shown twice. `tools/jitter.py` does this by default, says how many it left out, and gives exactly this table with `--together`. With every sideslip counted (`--max-slip 9`), nothing changes above 11 m/s, nor on straights from 6 m/s. The other rows, where the car spins, keep less of the gain:

| Speed | Where | Fixed camera, before | after | Turning camera, before | after |
| --- | --- | --- | --- | --- | --- |
| below 6 m/s | straight | 0.66 / 0.86 | 0.16 / 0.23 | 0.66 / 0.79 | 0.20 / 0.24 |
| | corner | 0.68 / 0.84 | 0.39 / 0.70 | 0.67 / 0.93 | 0.48 / 0.76 |
| 6 to 11 m/s | corner | 1.06 / 1.59 | 0.57 / 0.89 | 1.05 / 1.41 | 0.59 / 1.36 |

- The time in the picture is off by at most 0.12 ms for 95 % of the pictures, instead of 1.1 ms. Errors above 5 ms: 0 instead of 8, with pictures that were shown twice.
- *Watch* and replays had the same fault and use the same clock now: 0.05 ms instead of 0.93 ms.
- **Input delay.** Key press to the first picture with a turned wheel, 240 presses with the old build and 300 with the new one: middle 40.7 and 42.2 ms, 95 % within 49 to 50 and 49 to 52 ms, depending on the run. The budget is 80 ms. The new clock stands a little behind the start of the script, about 0.4 ms in a window and 1 ms without one, where this was measured.
- **Driving and rules.** This fix changes no file outside `web/` that takes part in driving, and the page still sends inputs at the same moments. All tests of simulation, controls and rules pass.

## The countdown

Before GO the car rolls to the start line at 8.4 m/s. Nobody drives it: the simulation only tells the page where to show it. There the car itself jumped back and forth, by about 6 px at worst, three times as much as the road at speed, and the clock above did not help with that.

1. **The path had steps.** The position came from the points of the center line, which are 0.1 m apart, and always from the nearest one. The car rolls 84 mm per tick, so it moved 100 mm in most ticks and not at all in every sixth or so. Now the position between two points is used (`run_up` in `backend/adapters/pilot/lines.py`).
2. **The picture skipped once at GO.** In the race, the page hears at the beginning of a tick where the car is at its end. In the countdown it heard where the car was at the beginning. So at GO all states came 10 ms earlier than the page expected, it set its clock anew, and the picture skipped 7 to 10 ms ahead. Now the countdown is told like the race (`Race.tick` in `backend/simulation/worker.py`).

Shanghai, countdown of 3 s, how much a step differs from the step before, for 50 %, 95 % and 99 % of the pictures [CSS px]:

| Build | Camera | Road | Car | Car, largest in the 0.3 s after GO |
| --- | --- | --- | --- | --- |
| As it was | fixed | 0.40 / 1.75 / 2.02 | 2.16 / 5.80 / 6.15 | 4.23 |
| | turning | 0.38 / 1.73 / 2.01 | 2.37 / 5.58 / 6.15 | 5.59 |
| Even clock | fixed | 0.12 / 0.45 / 0.58 | 2.30 / 5.62 / 5.79 | 9.01 |
| | turning | 0.10 / 0.39 / 0.67 | 2.52 / 5.62 / 6.33 | 4.96 |
| Even clock and path | fixed | 0.06 / 0.45 / 0.51 | 0.01 / 0.32 / 0.44 | 3.71 |
| All three | fixed | 0.04 / 0.44 / 0.52 | 0.01 / 0.31 / 0.47 | 0.05 |
| | turning | 0.04 / 0.38 / 0.66 | 0.01 / 0.47 / 0.84 | 0.04 |

One countdown each, about 173 pictures.

What is left comes from the road: where the run-up is straight, the car's step changes by at most 0.02 px, and the rest is in the bend before the line. On all 44 layouts the steps of the new path are even within 0.03 mm, and it ends exactly at the start.

GO comes at the same moment as before. The car, the inputs that count, the lap time and the rules are the same: what changed is only where the car is shown before GO, and when the page hears of it.

## Never back

The clock had one weakness, found after the measurements above. When it was ahead of the frame times and had to start anew, it took the frame time, which can be before the last picture. That needs frame times more uneven than any we recorded: random ones with noise, with pictures left out or with a display that changes its pace sent it back by up to 3 ms, in about 1 of 20,000 pictures, and very wild ones by up to 11 ms. Now it waits in that case.

A second step back came from elsewhere. After a pause the first new state sets the estimate of the simulation's clock anew, and the picture then asked for a time up to 6 ms before the last one. In Chrome that happened after 5 of 16 pauses, and now after none of 16. The game keeps the last tick it drew (`drawn` in `web/src/game.ts`) and never draws an earlier one, until a new attempt begins. The estimate and the 15 ms are as they were.

Neither changes the smoothness or adds delay:

- For all 31,692 frame times recorded in this investigation, the clock gives exactly the same times as before.
- In Chrome, with both clocks on the same 1,580 pictures and 100 key presses, there was no difference in what is drawn.
- Two new drives, above 16 m/s: 0.13 / 0.14 px with the fixed camera and 0.11 / 0.12 px with the turning one. A new countdown: 0.34 / 0.45 px for the car. No picture went back.
- Input delay, five runs of 75 presses each: middle 40.0 to 43.3 ms with the clock before and 42.6 to 44.4 ms with this one, 95 % within 49 to 51 and 50 to 52 ms. As both draw for the same times, this is how much such runs differ.

## Not changed

When the car spins, with a sideslip of more than 0.8 rad (46°), the camera stops looking where the car goes and looks where it points. Its target jumps, and the picture swings to the side, about 8 px per picture. It was seen at 6 to 8 m/s in a spin, not at speed, so it is not this fault.

Other browsers, displays with 120 Hz and external displays were not measured. The clock is tested with made-up frame times from 30 to 240 Hz, pictures left out, breaks, and a display that changes its pace.

## Measure it again

```bash
uv run car-game play --no-browser
node web/e2e/jitter.mjs fixed.json --view fixed --v 20     # opens a Chrome window and drives for 28 s
uv run python -m tools.jitter fixed.json                   # --max-slip 9: with the pictures of a spin, too
```

The table before and after, about 5 minutes for both cameras. Nothing else may run beside it. The build before is commit `f9895d7`, with the recorder of this one:

```bash
for view in fixed turning; do
  node web/e2e/jitter.mjs $view-20-mexico.json --view $view --v 20 --lateral 4 --track MexicoCity --seconds 28
  node web/e2e/jitter.mjs $view-20-spa.json --view $view --v 20 --lateral 5 --track Spa --assist steering --seconds 24
  for v in 5 10 15; do
    node web/e2e/jitter.mjs $view-$v.json --view $view --v $v --lateral 5 --track Silverstone --mode practice --assist steering --seconds 9
  done
  uv run python -m tools.jitter $view-*.json --together
done
```

With `--countdown` it records from the first picture of the countdown.
