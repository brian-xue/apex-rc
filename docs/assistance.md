# Driving assistance

You choose it in the menu, for races and for practice. It works with both handling modes and against every opponent.

| | You | The AI | On screen |
| --- | --- | --- | --- |
| **Off** | do everything | does nothing | as before |
| **Auto Speed** | steer; your brake always counts | accelerates and brakes | line, steering hint, next corner |
| **Auto Steering** | accelerate and brake | steers along the racing line | line, speed to aim for, pedals, next corner, a beep before braking points |
| **Driving Coach** | do everything | only advises | all of these |

Everything on screen has its own switch.

**Pace** (50 to 100 %) scales all speeds. 100 % is the speed plan of the *Hard* opponent. On Austin, on a dry road, a lap at the advised speed takes about 1:43 at 50 %, 1:26 at 60 %, 1:14 at 70 %, 1:05 at 80 % and 0:53 at 100 %. Start at 60 %.

## Reading the display

- **Who has what.** One bar for the steering, one for the pedals. *You* is red, *AI* is violet. When a control changes hands, its label jumps.
- **Steering.** The white needle is where the wheels are, the coloured band is where they should be, green when that is right. With keys, the key to press lights up.
- **Pedals.** The filled part is what the pedals do now, the white mark is what they should do. The key for it lights up; a green frame around the throttle key means: hold this speed.
- **Line on the road.** Green arrows: accelerate. Amber dashes: roll. Red bars: brake. This is worked out from the speed you have, so if you are slow, the red bars move towards the corner. White arrows only show the way, because the car is not under control.
- **Beside the time.** The next corner, its speed, and how close it is; *Brake*; or what to do after a spin, on the grass or in front of a wall.
- **Backing up.** The key for reverse only changes the gear, and only once the car hardly moves. The display says every step when it is due, with the names of your own keys or buttons: change gear, throttle, brake, change back, and then who drives on.

## What you can rely on

- What the AI commands passes the same limits of motor, brakes, steering servo and delay as your own commands, and the tires are the same. If you drive too fast with Auto Steering, the car runs wide, spins and crashes.
- Driving Coach never touches the controls. With the same inputs, a lap with it is identical to a lap with Off, bit for bit. A test checks that.
- With Off there is no assistant at all.
- Nobody replays anything. The advice comes from the car as it is and from its place on the track, so it fits when you are late, off the line or turned round.

| | Auto Speed | Auto Steering |
| --- | --- | --- |
| The car spins | The AI brakes to a standstill, then the pedals are yours | The AI steers against it, you brake |
| It looks the wrong way | The same. The AI takes the pedals back once the car has looked along the road for 0.2 s | Your steering keys come first, the AI helps when you let go |
| A slow car heads for a wall | The AI stops and gives you the pedals: reverse gear, then throttle | The AI steers away or asks you to back up; below 1 m/s your steering keys come first |
| Reverse gear | The pedals are yours at once. The AI takes them back 0.2 s after you are in the forward gear again and the car can go on | The AI steers backwards, too; below 1 m/s your steering keys come first |
| Off the road | Back at walking pace, 1.8 to 2.7 m/s | The AI steers back, past the beginnings of walls |
| The assistance breaks | The game pauses, then everything is yours | The same |

If the Coach breaks, the hints disappear and the game goes on. A retry starts the assistance again; until then you drive by yourself, and the instructions for reverse say so.

## Records

Every kind of assistance has its own personal bests, per track, direction, road and handling, and so does the Coach. Laps without assistance keep the records they had. With Auto Speed, every pace has its own, too, because there the AI drives the pace. With Auto Steering and the Coach the pace is only advice: it is stored and shown, but does not separate records. Laps from before this rule were sorted by the pace stored with them; none was lost. Every recording keeps the kind of assistance, its pace, the guidance shown, the racing line and the version (`meta.assist`).

## How it works

`backend/assist/advisor.py` is one module for all modes. Twenty times a second, inside the 100 Hz simulation, it reads the car (position, speed, heading, yaw rate, sideslip, wheel angle), what is below the tires, and the place on the track, and says what a good driver would do now.

- **Speed.** Racing line L2 of the research project (35 cm of room at every wall) and its speed planner, with limits scaled by the pace. The speed is lower on slippery ground, when the car drifts towards an edge, when it slides, and off the road. After such a moment it only rises again without haste, so calm steering is rewarded with speed. The pedals only get the grip that cornering leaves.
- **Steering.** The curvature ahead plus feedback on the errors of the car (offset, heading, their rates, wheel angle) with gains for its speed. Beside the road it first drives the way back in thought, and takes a steeper one if a wall begins in between. If there is none, the car has to back up.
- **Hints for people** aim at the line a little ahead, from where the car will be when somebody has seen the hint and moved. They are smoothed, and an advice for the pedals stands for at least 0.3 s, unless it is to brake.

`backend/assist/assistant.py` decides tick by tick who holds which control. `web/src/help.ts`, `web/src/ui/help.ts` and `web/src/render2d/guide.ts` show it.

### Why the MPC does not steer

`tools/compare_steering.py` lets the controllers of the research project steer for the same made-up player: laps on Austin, and four times 160 cars placed at random.

| | MPC | MPC with learned steering | This module |
| --- | --- | --- | --- |
| Distance from the line at 60, 80 and 100 % (rms) | 18, 21, 25 mm | 39, 43, 38 mm | 18, 22, 29 mm |
| The player drives 10 % faster than the plan | 90 mm | 60 mm | 40 mm |
| 20 % faster | hits a wall | leaves the road | leaves the road |
| Back on the line after small errors | 92 % | 92 % | 90 % |
| after large errors | 79 % | 81 % | 80 % |
| from a slide | 92 % | 92 % | 92 % |
| standing, turned any way | 69 % | 69 % | 69 % |
| No solution found while standing like that | 684 times | 684 times | never |
| Time for one decision, median | 3 ms | 3 ms | 0.1 ms |
| slowest of 100 | 4 to 18 ms | 4 to 18 ms | 0.2 ms |
| slowest of all | 55 ms | 239 ms | 0.5 ms |

They steer equally well, but a tick of the simulation is only 10 ms long, and the feedback always has an answer. So no new policy had to be trained, and the MPC stays what it was: an opponent.

## Measured

On an Apple M4, 27 December 2026. The players are made up (`tools/players.py`): they see the car late and tap keys that they hold for at least 40 to 90 ms, or move a stick. *Clean* means finished, with at least one tire on the road all the way.

**All 22 tracks, both directions** (44 layouts). Clean laps; all others ended at a wall:

| Handling, pace | Road | Auto Speed | Auto Steering | Driving Coach |
| --- | --- | --- | --- | --- |
| Simcade, 50 % | dry | 44 of 44 | 44 of 44 | 44 of 44 |
| Simcade, 60 % | dry, damp, wet | 132 of 132 | 132 of 132 | 132 of 132 |
| Simcade, 80 % | dry | 41 of 44 | 44 of 44 | 43 of 44 |
| Simulation, 60 % | dry, wet | 85 of 88 | 88 of 88 | 86 of 88 |

Beside Auto Speed steers the *normal* player below, with keys in Simcade and a stick in Simulation. With Auto Steering and the Coach, the player only does what the display says: keys for the pedals, and for the Coach a stick for the wheel.

**With and without Auto Speed.** Austin, both directions, dry, Simcade, steering with keys. The same players once use the pedals themselves and once leave them to the AI. Clean laps of 8, without and with Auto Speed:

| Player | reacts after | misjudges the line by | 50 % | 60 % | 70 % | 80 % |
| --- | --- | --- | --- | --- | --- | --- |
| quick | 0.10 s | 4 cm | 8 → 8 | 8 → 8 | 8 → 8 | 4 → 8 |
| normal | 0.17 s | 10 cm | 7 → 8 | 3 → 8 | 1 → 8 | 2 → 7 |
| slow | 0.24 s | 12 cm | 4 → 8 | 1 → 7 | 0 → 6 | 0 → 3 |
| clumsy | 0.28 s | 18 cm | 0 → 3 | 0 → 4 | 0 → 1 | 0 → 1 |

**Beside the road.** 528 cars, put down at random on all tracks, up to 4 m from the middle, rolling with up to 4 m/s and turned by up to 86 degrees:

| | Auto Speed | Auto Steering |
| --- | --- | --- |
| Back on the road | 445 | 484 |
| Stops in front of a wall, the player has to back up | 49 | 41 |
| Looks the wrong way, the player has to turn it round | 34 | 0 |
| Touches a wall | 0 | 3 |

**Time.** One piece of advice takes 0.05 ms (worst of 1800: 0.08 ms). Beside the road, where it also looks for a way past the walls, it takes 0.1 ms (worst of 3000: 0.5 ms). With the Coach, a tick of the simulation took 0.8 ms of its 10 ms (99 % below 1.4 ms, worst 4.7 ms).

**Picture.** A lap with the Coach in Chrome, 1920 × 1080: 60 frames per second, 1 of 4447 frames late. Drawing took 2 ms (99 % below 3.5 ms). From pressing a steering key to the picture it took 41 ms (95 % below 50 ms).

## Limits

- No person has driven with it yet. The made-up players only say that it can work.
- On many straights the walls stand at the edge of the road, 1.1 m from its middle. Auto Speed brakes when the car drifts towards one, but it cannot steer: who reacts late still hits a wall now and then, and more often at a higher pace.
- Because of that braking, a lap with Auto Speed takes 5 to 50 % longer than the pace promises, depending on how calmly you steer.
- The advice knows one racing line. If you find a better one, the steering hint will not agree with you.
- In front of a wall, or across the road, you have to back up yourself. The assistance only says so.
- With Auto Steering and the Coach, a lap at 100 % and one at 50 % compete with each other.
- A real gamepad, a real RC transmitter and the sounds are untested.

## Try it without a person

```bash
uv run pytest tests/test_assist.py                                      # ownership, recovery, failure, calm, cost, Off and Coach change nothing
uv run python -m tools.check_assist                                     # all tracks, directions and roads: 396 laps, about 4 minutes
uv run python -m tools.check_recovery                                   # 1056 cars put down beside the road, about half a minute
uv run python -m tools.compare_steering                                 # MPC, learned steering and this module, about 3 minutes
uv run python -m tools.check_assist --tracks Austin --modes off speed --player quick normal slow clumsy --pace 0.5 0.6 0.7 0.8 --seeds 4 --grips 1
node web/e2e/assist.mjs                                                 # in Chrome, with the game running
```
