# Keyboard handling

A key is on or off. How long you hold it has to say how much you mean, and these settings change how that works. They only touch keys: controllers, mouse steering, RC transmitters and the AI never go through them, even if you use a controller and keys in the same race. The car itself, its tires and its steering servo stay as they are.

You find them under Settings, Keyboard handling. The car beside the sliders shows at once what your keys do, without a race.

**Start with Smooth** if the car feels nervous. Take *Beginner* if it still does, and *Aggressive* if you want the corners of *Standard*, or quicker, with finer taps. *Standard* is the game as it was before, and stays the choice until you change it.

| Preset | Steering | Return | Throttle | Progressive steering | Brake |
| --- | --- | --- | --- | --- | --- |
| Beginner | 40 % | 120 % | 60 % | on | immediate |
| Smooth | 65 % | 100 % | 80 % | on | immediate |
| Standard | 100 % | 100 % | 100 % | off | immediate |
| Aggressive | 150 % | 140 % | 150 % | on | immediate |

Moving any control makes it *Custom*. Your own values come back when you choose *Custom* again.

## What each setting does

All speeds are in full steering (24°) or full pedal per second, counted in the 100 ticks per second of the simulation. Screen and connection have no say in it.

| Setting | Range | In Simcade | In Simulation |
| --- | --- | --- | --- |
| Steering sensitivity *s* | 20 to 200 % | builds up at 4 *s* | below 100 %: 7.64 *s*. From 100 % on: at once, and the servo is the limit |
| Steering return *r* | 50 to 200 % | goes back at 7 *r* | below 100 %: 7.64 *r*. From 100 % on: at once |
| Throttle sensitivity *t* | 20 to 200 % | builds up at 4 *t* | below 100 %: 4 *t* / (1 - *t*). From 100 % on: at once |
| Progressive steering | on, off | starts at 0.35 times the speed above and reaches 1.65 times after 0.25 s | the same, on 7.64 *s* |
| Brake | immediate, progressive | progressive: half at once, all of it after 0.15 s | the same |

- 7.64 is the speed of the steering servo. So 100 % in Simulation is the direct connection it always was.
- Full steering and full power are always reached, only later.
- **The other key** never waits for a low sensitivity: the wheels come back at least as fast as with *Standard*. The quick way back ends in the middle. From there the chosen build-up begins, already at the speed that belongs to how long that key is down. So a tap never steers further because the wheels came from the other side. Only *Standard* carries on through the middle for the rest of that one tick, as it always did.
- Simcade gives less steering at speed. When the car gets faster, that limit still applies at once, with any setting.
- There is one ramp, the one Simcade always had. Nothing is smoothed twice.
- A press counts for the ticks between the key going down and going up, at any frame rate. The page sends every change at once and repeats what is held; the repeats do not count as pressed. A tap that is over before a tick has seen it counts for one tick.
- Pause, restart and a lost window let go of the keys. A key that is still held starts anew, the throttle as well. The wheels stay where they were, and so does a trigger or stick.

**Why this curve.** The speed of the steering grows in a straight line while the key is held, so the angle grows with the square of the time. Three things decided it. The first tick already moves the wheels, so nothing is added to the delay. After 0.25 s the angle is where the even ramp has it, so a sensitivity means the same with and without the curve. And there is no step in it that could surprise you. A power of the held time alone would start from zero and feel like a delay. A curve over the angle, as sticks have, would make every return and every second tap depend on where the wheels are.

## Measured

`tools/measure_keys.py` presses keys of exact length in the real simulation. Steering is what the wheels are told, then what they reach. They differ only where the servo is the limit.

**Simcade**

| Speed | Preset | 30 ms | 50 ms | 100 ms | 200 ms | full steering | back to the middle | past the middle, other key | repeated 50 ms taps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2 m/s | Beginner | 0.5 / 0.5° | 0.9 / 0.9° | 2.2 / 2.2° | 6.5 / 6.5° | 490 ms | 120 ms | 130 ms | 0.9° |
| 2 m/s | Smooth | 0.8 / 0.8° | 1.4 / 1.4° | 3.6 / 3.6° | 10.5 / 10.5° | 340 ms | 150 ms | 160 ms | 1.4° |
| 2 m/s | Standard | 2.9 / 2.9° | 4.8 / 4.8° | 9.6 / 9.6° | 19.2 / 19.2° | 250 ms | 150 ms | 150 ms | 4.8° |
| 2 m/s | Aggressive | 1.7 / 1.7° | 3.3 / 3.3° | 8.4 / 8.4° | 24.0 / 24.0° | 200 ms | 110 ms | 110 ms | 3.3° |
| 5 m/s | Beginner | 0.5 / 0.5° | 0.9 / 0.9° | 2.2 / 2.2° | 6.5 / 6.5° | 370 ms | 90 ms | 100 ms | 0.9° |
| 5 m/s | Smooth | 0.8 / 0.8° | 1.4 / 1.4° | 3.6 / 3.6° | 10.5 / 10.5° | 270 ms | 100 ms | 110 ms | 1.4° |
| 5 m/s | Standard | 2.9 / 2.9° | 4.8 / 4.8° | 9.6 / 9.6° | 16.3 / 16.3° | 180 ms | 100 ms | 100 ms | 4.8° |
| 5 m/s | Aggressive | 1.7 / 1.7° | 3.3 / 3.3° | 8.4 / 8.4° | 16.3 / 16.3° | 160 ms | 70 ms | 80 ms | 3.3° |
| 8 m/s | Beginner | 0.5 / 0.5° | 0.9 / 0.9° | 2.2 / 2.2° | 6.5 / 6.5° | 290 ms | 60 ms | 70 ms | 0.9° |
| 8 m/s | Smooth | 0.8 / 0.8° | 1.4 / 1.4° | 3.6 / 3.6° | 10.0 / 10.0° | 220 ms | 70 ms | 80 ms | 1.4° |
| 8 m/s | Standard | 2.9 / 2.9° | 4.8 / 4.8° | 9.6 / 9.6° | 11.4 / 11.4° | 130 ms | 70 ms | 70 ms | 4.8° |
| 8 m/s | Aggressive | 1.7 / 1.7° | 3.3 / 3.3° | 8.4 / 8.4° | 11.6 / 11.6° | 130 ms | 50 ms | 60 ms | 3.3° |
| 12 m/s | Beginner | 0.5 / 0.5° | 0.9 / 0.9° | 2.2 / 2.2° | 5.9 / 5.9° | 260 ms | 50 ms | 60 ms | 0.9° |
| 12 m/s | Smooth | 0.8 / 0.8° | 1.4 / 1.4° | 3.6 / 3.6° | 8.2 / 8.2° | 200 ms | 60 ms | 70 ms | 1.4° |
| 12 m/s | Standard | 2.9 / 2.9° | 4.8 / 4.8° | 9.3 / 9.3° | 9.3 / 9.3° | 110 ms | 60 ms | 60 ms | 4.8° |
| 12 m/s | Aggressive | 1.7 / 1.7° | 3.3 / 3.3° | 8.4 / 8.4° | 9.6 / 9.6° | 120 ms | 50 ms | 50 ms | 3.3° |

**Simulation**, the same at every speed, because it has no limit at speed:

| Speed | Preset | 30 ms | 50 ms | 100 ms | 200 ms | full steering | back to the middle | past the middle, other key | repeated 50 ms taps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 8 m/s | Beginner | 0.9 / 0.9° | 1.7 / 1.7° | 4.3 / 4.3° | 12.4 / 12.4° | 310 ms | 10 ms | 20 ms | 1.7° |
| 8 m/s | Smooth | 1.4 / 1.4° | 2.7 / 2.7° | 7.0 / 7.0° | 20.1 / 20.1° | 230 ms | 10 ms | 20 ms | 2.7° |
| 8 m/s | Standard | 24.0 / 5.5° | 24.0 / 9.2° | 24.0 / 18.3° | 24.0 / 24.0° | 10 ms | 10 ms | 10 ms | 9.2° |
| 8 m/s | Aggressive | 3.3 / 3.3° | 6.2 / 6.2° | 16.1 / 15.2° | 24.0 / 24.0° | 140 ms | 10 ms | 20 ms | 6.2° |

The times are those of the steering command. In Simulation the servo then needs its own time: the wheels stand at full steering after 150 ms with *Standard*, 170 ms with *Aggressive*, 250 ms with *Smooth* and 320 ms with *Beginner*. Back to the middle takes 150 ms with each of them, and past the middle with the other key 160 ms.

- With *Smooth*, a tap of 50 ms steers 1.4° instead of 4.8°. Full steering at 8 m/s takes 0.22 s instead of 0.13 s: that is the price.
- *Aggressive* is finer than *Standard* up to about 0.13 s, and then just as quick or quicker.
- **Delay:** from the key to the first movement of the wheels it takes 30 ms with every preset: one tick, and the two that the steering of the car always had. The settings add nothing.
- Repeated taps do not add up.

![Front wheels over time for a tap, a long press and a change of direction](images/keyboard-response.png)

Holding a key at 8 m/s makes the car slide. In Simcade the later part of the curves is mostly the help catching that slide.

![Steering angle by length of the press at four speeds](images/keyboard-taps.png)

**The same keys on Austin.** Two taps of 50 ms and two of 100 ms, left and right in turn, on the start straight at 8 m/s. They move the car 67 cm across the road with *Standard*, 46 cm with *Aggressive*, 15 cm with *Smooth* and 9 cm with *Beginner*.

![Place across the road and wheel angle for the same taps](images/keyboard-austin.png)

**Laps on Austin.** Made-up players with nothing but keys, who see late and aim badly, without assistance, in Simcade, 20 attempts each:

| Player | Preset | Finished | Lap | Key presses | The wheels move |
| --- | --- | --- | --- | --- | --- |
| quick | beginner | 19 of 20 | 83.0 s | 5.2 per s | 53°/s |
| quick | smooth | 20 of 20 | 82.0 s | 6.3 per s | 64°/s |
| quick | standard | 20 of 20 | 81.9 s | 9.0 per s | 134°/s |
| quick | aggressive | 20 of 20 | 81.0 s | 7.5 per s | 102°/s |
| normal | beginner | 12 of 20 | 83.3 s | 4.2 per s | 48°/s |
| normal | smooth | 13 of 20 | 82.3 s | 4.8 per s | 62°/s |
| normal | standard | 10 of 20 | 86.2 s | 6.5 per s | 127°/s |
| normal | aggressive | 17 of 20 | 82.2 s | 6.0 per s | 112°/s |

- *Smooth* and *Beginner* need about half the wheel movement and fewer key presses for the same lap time. More finished laps than with *Standard* would need more attempts to be certain.
- *Aggressive* was planned with an even ramp. With that, none of 20 normal players finished. With the curve, 17 did, and the laps were as quick. So it has the curve.
- In Simulation, none of them finishes a lap with any preset. It is made for sticks.

## Records

The settings are kept with every recording. They do not split the records: a lap with *Smooth* and one with *Standard* compete with each other, like laps with keys and with a stick.

## Limits

- No person has judged these presets yet. The made-up players react to the car, but they cannot say what feels right.
- The preview shows a car that rolls straight on at one speed on a dry road. The help in a slide depends on the car's motion and is missing there.
- Settings apply from the next race on, not to one that is paused.
- The simulation counts from when a key arrives, not from when it was pressed. On one computer that is the same. Over a network, uneven delays would make presses longer or shorter by as much as they differ.
- How long a key is held depends on keyboard and browser, too: some keyboards report only every 8 ms or so.

## Try it without a person

```bash
uv run pytest tests/test_keyboard.py tests/test_key_timing.py
uv run python -m tools.measure_keys --even                  # the tables, also for even ramps
uv run python -m tools.measure_keys --plots docs/images     # the pictures
uv run python -m tools.measure_keys --austin 10 --handling simcade --even
uv run python -m tools.measure_keys --fixture               # after a change on purpose: new numbers for the test of the preview
node web/e2e/keys.mjs                                       # in Chrome, with the game running
```
