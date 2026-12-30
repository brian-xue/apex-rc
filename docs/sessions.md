# Two players at once

Two people can play at the same time, each in a window of their own and alone in a race of their own. They share the records. Nothing one of them does should be noticed by the other. This is how it works, what was measured, and what is still open.

**How.** Each race has a simulation, a process of its own. `SESSIONS` in `backend/service/game.py` says how many there are. Everything beside a race is done elsewhere: courses and ghosts by the builder, which only gets the time that nobody else wants, and laps and downloads by the packer ([what that brought](stalls.md)). A third window is told after a second that all places are taken. Clicking into another window still pauses a race, so one person with two windows switches between two races and does not drive both.

**Not measured on the server yet.** All figures below come from GitHub's computers, slowed down to about the speed of the server. They say that two races fit, and how much slower a computer may be until they do not. Only a measurement on the server says which side it is on.

## Two races for ten minutes

Game, HTTPS proxy and both players shared the two threads of one core, in the containers of the real deployment. During half of the time or more, the builder made one ghost after the other. Each row is one computer, on 30 December 2026.

| Work for a tick, middle | Ticks late: 99 % within | latest | States more than 15 ms late | Longest gap between two states | Pauses |
| --- | --- | --- | --- | --- | --- |
| 1.5 ms | 1.4 ms | 3.4 ms | 0 % | 16 ms | 0 |
| 1.5 ms | 1.4 ms | 3.3 ms | 0 % | 16 ms | 0 |
| 1.9 ms | 1.4 ms | 3.5 ms | 0 % | 18 ms | 0 |
| **2.4 ms** | 2.0 ms | **59 ms** | **0.34 %** | 31 ms | 0 |
| *allowed* | *2 ms* | *10 ms* | *0.1 %* | | *0* |

Each of the two players got 60,000 states. In the middle there are 10 ms between two of them, and 99 % come within 12 ms, in the last row 13.5.

**The last row is a computer that is too slow.** All four were slowed until a tick of a single race took 1.1 to 1.4 ms; on the server it took 1.3. With two races, the fourth one needed 2.4 ms for a tick, and then there is no reserve left. The limit lies between 1.9 and 2.4 ms.

## What the other player does

Longest gap in a race while the other player did this, in ms. 10 is a race that nothing disturbs, and 30 was allowed.

| | The three computers above | The one that is too slow |
| --- | --- | --- |
| loads a race and begins | 12 to 15 | 21 |
| a third window asks for a place | 11 to 13 | 19 |
| pauses and goes on | 12 | 13 |
| tries again | 12 to 17 | 13 |
| looks at the records and downloads laps | 11 to 17 | 14 |
| closes the window | 11 to 12 | 14 |
| their simulation is killed, and comes back | 14 to 16 | 24 |
| the builder is killed | 12 to 14 | 14 |

- **A third window** is told after 1.0 to 1.1 s. 2 were allowed.
- **A closed window** frees its place at once, after 0.05 s at the latest. When a computer or its connection is gone without a word, it takes up to 8 s.
- **A simulation that was killed** is back after 4 to 6 s, on the slow computer after 9.
- **Saving:** both players saved 20 laps each while one backup after the other was made, 61 to 73 of them. Every lap is in the database once and has its recording, also in every backup. On the slow computer, one of these races was paused by the server.
- **An update** waits until both have left, with real Docker (`deploy/gcp/test_update.sh`).

## From a cold start

| | The three computers above | The one that is too slow |
| --- | --- | --- |
| First race of all, on a track without course and ghost | 15 to 22 s | 22 s |
| The second player's race, just as new, while nobody drives | 9 to 13 s | 13 s |
| The latest of the first ten ticks after GO | 1.5 ms | 1.4 ms |

10 ms were allowed for the ticks.

**Memory:** 1.5 to 1.7 GB for all processes of the game together, after 16 to 25 new ghosts on up to twelve tracks. 2 GB were allowed, and the server has 7.8.

## What was found on the way

**The health check.** Every 15 seconds Docker started a whole Python inside the container to ask whether the game is well. With one race, the second thread did that. On two computers without much reserve, the ticks of two races came late about every 16 seconds, and no longer after the change. The check is a few lines of shell now, which take 5 ms instead of 42 on a Mac, and it comes every 30 s. A service that hangs is still found after a minute.

**macOS.** On a Mac, both races sometimes miss a state at the same moment. The service then had the processor for 0.2 to 2 ms out of 15: macOS did not let it run. That happens with one player as well, and the tests allow it now.

## Measure it on the server

```bash
deploy/gcp/apex.sh measure      # this commit, which must be on GitHub: the checks, then three races of ten minutes
deploy/gcp/apex.sh measured     # how far it is, and its results
```

It takes about 40 minutes. It builds the version beside the installed one and runs it in containers of its own, with laps of its own. The game stays as it is and can be played: as soon as somebody begins, the measurement ends. An update waits until it is over.

On any computer: `uv run python -m tools.measure_sessions --help`.

## Back to one player

`deploy/gcp/apex.sh back` starts the version before, without a build. To stay with this version and still have one place, set `SESSIONS` to 1.
