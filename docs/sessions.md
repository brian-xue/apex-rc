# Two players at once

Two people can play at the same time, each in a window of their own and alone in a race of their own. They share the records. Nothing one of them does should be noticed by the other. This is how it works, what was measured, and what is still open.

**How.** Each race has a simulation, a process of its own. `SESSIONS` in `backend/service/game.py` says how many there are. Everything beside a race is done elsewhere: courses and ghosts by the builder, which only gets the time that nobody else wants, and laps and downloads by the packer ([what that brought](stalls.md)). A third window is told after a second that all places are taken. Clicking into another window still pauses a race, so one person with two windows switches between two races and does not drive both.

**The server did not pass.** With priority for the simulations, all checks were within their limits for the first time, but in each of the three rounds of ten minutes single ticks were too late, up to 96 ms where 10 are allowed ([below](#on-the-server)). So this version is not installed.

## On the server

Measured on 31 December 2026 at 1:08 AM EST with commit `0693c5f`, which gives the simulations [priority](#priority-for-the-simulations), once, beside the installed game and while nobody played: the checks, then three rounds of ten minutes. Nothing was missing. The limits are the same as before.

| | Round 1 | Round 2 | Round 3 | Allowed |
| --- | --- | --- | --- | --- |
| Ticks late: 99 % within | **2.61 ms** | 1.95 ms | **2.04 ms** | 2 ms |
| Latest tick | **96 ms** | **14 ms** | **94 ms** | 10 ms |
| States more than 15 ms late | **0.46 %** | 0.097 % | **0.19 %** | 0.1 % |
| Pauses by the server | **1** | 0 | **1** | 0 |
| First ten ticks after GO | 1.3 ms | 1.2 ms | 1.2 ms | 10 ms |
| Memory | 1.6 GB | 1.6 GB | 1.6 GB | 2 GB |
| Ticks more than 10 ms late | 62 | 4 | 48 | |
| Time that the host took away | 0.2 % | 0.4 % | 0.2 % | |

**All checks passed.** The longest gap was 25 ms of 30, when the builder was killed, and 21 ms when a simulation was. Before the priority it was 37 and 44 ms. A third window was refused after 1.1 s, a closed window freed its place after 0.04 s, a killed simulation was back after 5.0 s, and 67 laps and 65 backups were as they should be. Ghosts took as long as before.

**What the 114 late ticks were:**

- **The host: none of them.** No tick beside a moment in which it took 20 ms or more was over 10 ms late.
- **Round 1 was disturbed from outside.** From 1:16:18 to 1:16:57 AM the server installed its daily system updates, a new Linux this time. That took 32 s of processor time, and the worst ticks of the round, up to 96 ms, fall into it. A moment of 43 ms falls into the end of a login of the person who measured, from before the start. Everything counts all the same. Without both, two moments of 13 and 12 ms are left, which are also over the limit.
- **Rounds 2 and 3 had five more moments, and their cause is not known.** Four were 10 to 22 ms late. One, in round 3, held up both simulations for a quarter of a second, up to 94 ms. The journal of the server shows nothing at that time.
- **All 114 fell into the making of a ghost.** At other times, all three rounds kept the limits for ticks:

| | Ticks late: 99 % within, each round | Latest tick, each round | Ticks more than 10 ms late |
| --- | --- | --- | --- |
| While a ghost was made (20 minutes) | **2.89, 2.09, 2.17 ms** | **96, 14, 94 ms** | 114 |
| At other times (10 minutes) | 1.49, 1.38, 1.31 ms | 8, 7, 5 ms | 0 |

That points to ghosts, but does not prove it: the updates and the login fell into the making of one as well, and it goes on for two thirds of the time.

**Did the priority make it worse?** Ticks of more than 90 ms were not seen in the measurement before it. In the [direct comparison](#priority-for-the-simulations) there was no sign of that: the latest tick was 48 ms with it and 84 ms without. But one unexplained moment is too little to rule it out.

### Before the priority

**It was close, but not within the limits.** Measured on 30 December 2026 at 10:45 PM EST with commit `1e627c0`, beside the installed game, which has had the cheap health check since that evening. Nothing was missing.

| | Round 1 | Round 2 | Round 3 | Allowed |
| --- | --- | --- | --- | --- |
| Ticks late: 99 % within | 1.91 ms | **2.008 ms** | **2.021 ms** | 2 ms |
| Latest tick | **14 ms** | **19 ms** | **20 ms** | 10 ms |
| States more than 15 ms late | 0.06 % | 0.09 % | 0.09 % | 0.1 % |
| Pauses by the server | 0 | 0 | 0 | 0 |
| First ten ticks after GO | 1.3 ms | 1.1 ms | 1.2 ms | 10 ms |
| Memory | 1.6 GB | 1.6 GB | 1.6 GB | 2 GB |

In the checks, the longest gap was **44 ms** of 30, when a simulation was killed and started again, and **37 ms** when the builder was. The rest was good: a third window was refused after 1.0 s, a closed window freed its place after 0.03 s, a killed simulation was back after 5.6 s, and 67 laps and 66 backups were as they should be.

Before the cheap check, 720 of 351,000 ticks were more than 10 ms late. Now it is 51, and the worst moments no longer follow the rhythm of the check.

| All three rounds together | Ticks late: 99 % within, each round | Latest tick, each round | Ticks more than 10 ms late |
| --- | --- | --- | --- |
| While a ghost was made (19 minutes) | **2.07, 2.14, 2.20 ms** | **14, 20, 20 ms** | 35 of 222,000 |
| At other times (11 minutes) | 1.40, 1.43, 1.47 ms | 9, **19**, **20 ms** | 16 of 128,000 |

- **Ghosts are what puts the 99 % over the limit.** Without them it holds with room to spare.
- **Single late ticks have another cause as well.** Without ghosts, one round was within all limits, and two had 5 and 11 ticks that were too late. What had the processor then was not written down in this measurement, so it was [looked for afterwards](#where-single-late-ticks-come-from).
- **The game itself should hardly ever make a ghost while two people drive.** The builder does one job after the other, a race begins only when its own job is done, and nobody can order a third one. This follows from the code and was not tested on its own. The measurement makes ghosts for 63 % of the time all the same, so it is stricter than the game there. It was left that way, because the conditions were not to be relaxed.

### Where single late ticks come from

Two more rounds of ten minutes with two races and without ghosts, on 30 December 2026 at 11:29 PM EST, with the same commit in the same containers. This time a small program wrote down, 20 times a second, what every process and every service of the server used, and what Google's host took away.

| | Round 1 | Round 2 | Allowed |
| --- | --- | --- | --- |
| Ticks late: 99 % within | 1.89 ms | **2.42 ms** | 2 ms |
| Latest tick | **19 ms** | **39 ms** | 10 ms |
| States more than 15 ms late | 0.04 % | **0.29 %** | 0.1 % |
| Ticks more than 10 ms late | 7 of 117,000 | 123 of 117,000 | |
| Time that the host took away | 0.2 % | 0.9 % | |

Every one of the 130 ticks fell into one of two kinds of moments. In all the rest, about 89 % of the time, the latest tick was 9 ms late, and 99 % were within 1.6 ms.

- **The host took the processor away: 107 of the 130,** all in the second round. After seven minutes, with the load as before, Google's host began to take 1 to 4 % of the time, and in the worst moments nearly half of it for 0.3 s. Nothing in the game can prevent that. The machine type of this server is one whose processors [Google shares out as needed](https://cloud.google.com/blog/products/compute/understanding-dynamic-resource-management-in-e2-vms), and it says itself that the slowest 1 % or 0.1 % can differ there.
- **Something else on the server needed the processor for a moment: 23 of the 130,** in nine moments. With two races the core has no room for 60 to 130 ms of other work at once.
  - 8 ticks in five moments: health checks, the installed game's and the measured one's, with everything that Docker does for them. In one of them the measuring program ran as well.
  - 12 ticks in two moments: the measuring program itself, which reads the memory of all processes every 10 s.
  - 3 ticks in two moments: the end of a login of the person who measured, once together with the timer for updates.

So part of it is made by the measurement. Without the host and without what only measuring causes, both rounds had 99 % within 1.8 ms, but still a tick of 12 and one of 13 ms.

**What this does not say:** which of these the 16 ticks of the measurement above were. The host took little then (0.1 to 0.3 %), the journal of the server shows nothing at those of the third round, and they do not follow the 10 s of the measuring program.

**The host decides more than was thought.** In all eleven rounds on this server so far it took between 0.1 and 1.1 % of the time. The four in which it took more than 0.5 % all had ticks 39 to 100 ms late. Of the five rounds with the cheap health check, one was like that.

### Priority for the simulations

Since then, a simulation asks for more of the processor than what else runs in the game's container: `nice -5`. That is an ordinary preference, not a real-time rule, and everything else still gets its share. The container needs no extra rights for it, only the line `ulimits` in [compose.yaml](../deploy/compose.yaml). Taking that line away undoes it. The builder of courses and ghosts stays last, as before.

**Old against new on the server,** on 31 December 2026 at 12:30 AM EST: two races of 15 minutes with two players and ghosts, in which both simulations got another priority every 8 seconds, in random order. So all of them saw the same races, the same work and the same host. In the second race there was much more short other work than the server ever has, every one to three seconds: health checks, starts of Python, and 90 ms of computing.

| | Nice 0, as before | Nice -5 | Nice -10 |
| --- | --- | --- | --- |
| **Normal race** | | | |
| Moments with ticks more than 10 ms late (ticks) | 2 (3) | 1 (7) | 0 |
| Ticks late: 99 % within | 1.98 ms | 1.98 ms | 1.71 ms |
| States more than 15 ms late | 0.04 % | 0.09 % | 0.08 % |
| Longest gaps between two states, 99.9 % within | 18.1 ms | 18.9 ms | 19.8 ms |
| Input until it is seen in a state, 99 % within | 13.7 ms | 14.0 ms | 14.0 ms |
| **With much short other work** | | | |
| Moments with ticks more than 10 ms late (ticks) | 50 (420) | 18 (123) | 10 (62) |
| Ticks late: 99 % within | 7.6 ms | 3.5 ms | 3.2 ms |
| States more than 15 ms late | 1.13 % | 0.86 % | 0.75 % |
| Longest gaps between two states, 99.9 % within | 27.9 ms | 29.6 ms | 32.1 ms |
| Input until it is seen in a state, 99 % within | 17.9 ms | 19.6 ms | 20.3 ms |

The host took 0.3 % of the time in both races, about the same from each priority: 1.7 to 2.0 s in the first one and 1.4 to 1.9 s in the second. None of the ticks over 10 ms were beside a moment in which it took much.

- **It helps against short other work:** about a third of the late moments are left. In the normal race there are too few of them to tell the priorities apart.
- **It has a price:** the service that sends the states now waits for the simulations a little more often. With the added work, 99 % of the inputs were seen 1.7 ms later than before. In the normal race that was 0.3 ms, which is within chance. Half of all inputs are seen after 9.7 ms, as before.
- **-10 would take more from the service** for a gain over -5 that is within chance. So it is -5.
- On GitHub's computers, four races of 15 minutes showed no difference between the priorities, and asking for shorter turns of 1 ms did not help either.

### The first try, with the old health check beside it

Measured four hours earlier with commit `d3bb91b`, in the same way. Nothing was missing.

| | Round 1 | Round 2 | Round 3 | Allowed |
| --- | --- | --- | --- | --- |
| Ticks late: 99 % within | **2.38 ms** | **2.97 ms** | **3.63 ms** | 2 ms |
| Latest tick | **32 ms** | **53 ms** | **100 ms** | 10 ms |
| States more than 15 ms late | **0.26 %** | **0.39 %** | **0.65 %** | 0.1 % |
| Pauses by the server | 0 | 0 | **2 for each player** | 0 |
| First ten ticks after GO | 1.1 ms | 1.2 ms | 1.2 ms | 10 ms |
| Memory | 1.6 GB | 1.6 GB | 1.5 GB | 2 GB |

In the checks, the longest gap was **32.0 ms** of 30, when the builder was killed. The rest was good: a third window was refused after 1.1 s, a closed window freed its place after 0.03 s, a killed simulation was back after 4.9 s, and 67 laps and 65 backups were as they should be.

### What the bottleneck is

These results do not show who had the processor in the late moments. So three more races of eight minutes were driven in the same containers, while a small program wrote down, 20 times a second, what every process used and waited for, and what Google's host took away.

| Eight minutes each | Ticks late: 99 % within | Latest tick | Ticks more than 10 ms late |
| --- | --- | --- | --- |
| One race, with ghosts | 1.4 ms | 13 ms | 3 of 47,000 |
| Two races, without ghosts | **2.6 ms** | **97 ms** | 121 of 93,000 |
| Two races, with ghosts | **4.0 ms** | **90 ms** | 270 of 94,000 |
| *The same two, without the moments of the installed game's check:* | | | |
| Two races, without ghosts | 1.98 ms | **22 ms** | 9 of 81,000 |
| Two races, with ghosts | **3.0 ms** | **23 ms** | 49 of 80,000 |

**The two threads of the one core are full in these moments.** In those that lasted longer than 0.1 s, 2 to 3 of 200 % were idle, and 53 to 102 otherwise. A tick then took 8 to 9 ms instead of 2. For each tick, the simulation computed for 2.6 to 3.1 ms, hardly more than otherwise, but waited 6.7 to 7.0 ms for a thread instead of 0.5 to 0.8. So it is not the simulation that gets slow.

- **The health check of the installed game is what fills them most often.** Every 15 s it starts a whole Python. That costs 0.44 to 0.5 s of a thread each time, about ten times what it takes on a Mac. 93 % of the ticks that were more than 10 ms late without ghosts, and 82 % with them, fell into these moments, and so did the latest ones. With one race a thread is free for it, with two there is none. The version measured here has the cheap check, but it was measured beside the one that has not. That it would disturb the measurement was not seen before.
- **Ghosts are the second cause.** Without the moments of the check, 99 % of the ticks were within 3.3 ms while a ghost was made, and within 2.4 at other times of the same race.
- **What Google's host takes away is not it:** 0.4 to 1.1 % of the time, and nothing in most of the late moments. In a few it adds to it, the most in the longest one of all, with 23 of 200 %.
- **What is left** without check and without ghosts is just inside the 2 ms, but single ticks are still 22 ms late.

In the three official rounds this was not written down. But 19, 14 and 30 of the 40 worst moments of each follow a rhythm of 15.5 s, as the check does.

The two test players run on the server, too, and use about 20 of the 200 %. Real ones do not, so this is a little stricter than a real evening.

**What followed from it:** the cheap health check went to the server first, on its own, and the measurement was repeated. Its result is above.

## Two races for ten minutes, on GitHub's computers

Game, HTTPS proxy and both players shared the two threads of one core, in the containers of the real deployment. During half of the time or more, the builder made one ghost after the other. Each row is one computer, on 30 December 2026.

| Work for a tick, middle | Ticks late: 99 % within | latest | States more than 15 ms late | Longest gap between two states | Pauses |
| --- | --- | --- | --- | --- | --- |
| 1.5 ms | 1.4 ms | 3.4 ms | 0 % | 16 ms | 0 |
| 1.5 ms | 1.4 ms | 3.3 ms | 0 % | 16 ms | 0 |
| 1.9 ms | 1.4 ms | 3.5 ms | 0 % | 18 ms | 0 |
| **2.4 ms** | 2.0 ms | **59 ms** | **0.34 %** | 31 ms | 0 |
| *allowed* | *2 ms* | *10 ms* | *0.1 %* | | *0* |

Each of the two players got 60,000 states. In the middle there are 10 ms between two of them, and 99 % come within 12 ms, in the last row 13.5.

**The last row is a computer that is too slow.** All four were slowed until a tick of a single race took 1.1 to 1.4 ms; on the server it took 1.3. With two races, the fourth one needed 2.4 ms for a tick, and then there is no reserve left.

## The whole measurement, rehearsed

What is meant for the server, as it would run there: the checks, then three races of ten minutes, on three computers. Only the question whether somebody plays was left out, because there was no game to ask. Nothing was missing in any of the nine races and three rounds of checks, so all of them count. This is with the stricter rules [further down](#when-a-measurement-counts).

| Computer | Work for a tick, one race | with two races | Ticks late: 99 % within | latest | States more than 15 ms late | Pauses | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1.0 ms | 1.6 to 2.0 ms | 1.5 ms | 6.5 ms | 0.002 % | 0 | within all limits |
| 2 | 1.1 ms | 2.5 ms | **2.6 ms** | **98 ms** | **0.65 %** | **1, and 2 while saving** | over the limits |
| 3 | 2.5 ms | 2.6 to 2.9 ms | 1.9 ms | **48 ms** | **0.11 %** | 0 | over the limits |
| *allowed* | | | *2 ms* | *10 ms* | *0.1 %* | *0* | |

The third one was slower than intended. The second one is the warning: with one race it was as fast as the server. It is a very fast computer of which 79 % was taken away, in small slices. The server is not slowed like that, so this did not say that it would fail there, but it did say that the speed of one race promises nothing.

Together with the comparison below, 25 races with ghosts were driven on 13 computers. All 12 races in which a tick took up to 2.0 ms were within the limits, and all 13 with 2.4 ms or more were not. Nine of these computers were about as fast as the server with one race. Seven of them had room for two, and two did not.

**This was no good prediction.** On the server a tick took 1.8 to 1.9 ms in the middle, and it failed. What tells it apart from the computer that passed are the slowest 1 % of the ticks: they took 6.0 to 7.5 ms there, and up to 4.5 on the one that passed.

## What the other player does

On the four computers of the first table: the longest gap in a race while the other player did this, in ms. 10 is a race that nothing disturbs, and 30 was allowed. In the rehearsal, the longest of all was 13, 29 and 19 ms on the three computers.

| | Three that are fast enough | The one that is too slow |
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
- **Saving:** both players saved 20 laps each while one backup after the other was made, 61 to 73 of them. On the slow computer, one of these races was paused by the server. All these laps ended in the wall and do not count, so this said nothing about laps that do. [What is checked now](#which-laps-keep-their-recording) says it.
- **An update** waits until both have left, with real Docker (`deploy/gcp/test_update.sh`).

## From a cold start

| | Three that are fast enough | The one that is too slow |
| --- | --- | --- |
| First race of all, on a track without course and ghost | 15 to 22 s | 22 s |
| The second player's race, just as new, while nobody drives | 9 to 13 s | 13 s |
| The latest of the first ten ticks after GO | 1.5 ms | 1.4 ms |

10 ms were allowed for the ticks.

**Memory:** 1.5 to 1.7 GB for all processes of the game together, after 16 to 25 new ghosts on up to twelve tracks. 2 GB were allowed, and the server has 7.8.

## What was found on the way

**The health check.** Every 15 seconds Docker started a whole Python inside the container to ask whether the game is well. With one race, the second thread did that. On two computers without much reserve, the ticks of two races came late about every 16 seconds, and no longer after the change. The check is a few lines of shell now, which take 5 ms instead of 42 on a Mac, and it comes every 30 s. On the server, with everything that Docker does for it, it costs 0.13 to 0.18 s instead of 0.44 to 0.5. A service that hangs is still found after a minute.

**macOS.** On a Mac, both races sometimes miss a state at the same moment. The service then had the processor for 0.2 to 2 ms out of 15: macOS did not let it run. That happens with one player as well, and the tests allow it now.

## What making ghosts costs a race

On the computer that was too slow, 36 of the 40 worst moments fell into the making of a ghost. But ghosts were made during 65 % of the time, so that alone proved little. So the same two races were driven with and without ghosts being made, in turn, twice for eight minutes each, on six computers. Three had about the speed of the server: a tick of a single race took 1.0 to 1.3 ms, and 1.3 there. Three were deliberately too slow, with 2.0 to 2.4 ms.

| Six computers | Work for a tick, middle | Ticks more than 10 ms late, of 1,000 | Latest tick | States more than 15 ms late, worst | Pauses |
| --- | --- | --- | --- | --- | --- |
| Speed of the server, without ghosts | 0.9 to 1.5 ms | 0 | 3 ms | 0 % | 0 |
| Speed of the server, **with ghosts** | 1.0 to 1.9 ms | 0 | 7 ms | 0 % | 0 |
| Too slow, without ghosts | 2.4 to 3.0 ms | 2.0 | 83 ms | 0.6 % | 0 |
| Too slow, **with ghosts** | 3.1 to 4.0 ms | 12.9 | 100 ms | 2.6 % | 15 |

- **Yes, ghosts contribute.** While one is made, a tick takes longer on every one of the six, by 13 to 67 %. The builder only gets time that nobody else wants, but the two threads of the server share one core, so whatever runs on one most likely slows down the other. That explanation was not measured on its own.
- **On a computer with a reserve that does not matter.** At the speed of the server, all limits were held with ghosts as well.
- **On one without a reserve it makes things much worse,** 4 to 9 times as many ticks more than 10 ms late. But ghosts are not the only cause: these three miss the limits without them, too.

So nothing was changed. The first idea for a server with too little reserve was to make no ghosts while two races are being driven. As the code is, the game should hardly ever do that anyway, see [above](#on-the-server). And it would not be enough: on the two computers of the rehearsal that were just too slow, 0.6 to 5.4 of 1,000 ticks were more than 10 ms late while a ghost was made, and 0 to 0.8 at other times. But also then, single ticks came up to 24 ms late.

## Which laps keep their recording

Every lap stays in the history. A lap that counts keeps its recording for good. Of those that do not count, only the newest 30 keep theirs (`KEEP_FAILED` in `backend/records/store.py`), so that crashes do not fill the disk. That is meant to be so and has not changed.

The measurement saves more than 30 laps that do not count and at least five that do, while backups are being made. In the rehearsal these were 40 and 26 or 27, with 47 to 64 backups, and everything was as it should be on all three computers. Then it looks at the game and at every backup on its own:

- Every lap that a player was told is saved is there, once. A backup has all of those from before it was asked for.
- Every lap that counts has its recording. Of the others, exactly the newest 30 have one, and nothing is left of the older ones.
- Each recording can be read, is the one of its lap, and is the same in every backup.
- Each backup is the history as it was at one moment, and none has fewer laps than the one before.

The laps that count are those of a ghost, saved as if somebody had driven them, because the driver of the measurement leaves the track too often.

## When a measurement counts

One in which something was missing looks better than it is. So before anything is compared with a limit, `tools/complete.py` asks whether it is all there:

- Both players drove for the whole ten minutes: at least 95 states a second, never 2 s without one, driving during at least 80 % of the time, and no connection that ended.
- The simulations of both have written down every tick of which a state came, and they, the builder and the packer are the same processes as at the beginning.
- Ghosts were made during at least half of the time, all of them are on the disk, and each is a whole lap that counts: it finished, it is valid, its recording is complete, and it has a lap time.
- The memory of every process was measured each time, and every lap was saved.
- There were three rounds.

Otherwise it says INCOMPLETE and what is missing, and ends with 2. When something is over its limit, it ends with 1. The limits are the same as before. A state that never came counts as a late one now, which is stricter. What is compared with a limit is not rounded: 2.0004 ms are more than 2 ms. The results before the measurement on the server were rounded to 0.01 ms (gaps to 0.1 ms) first.

Nothing waits for ever. The simulations have 120 s to start, a race 180 s to be ready, a place that somebody leaves 30 s to be free, and a simulation that was killed 60 s to come back. All of the checks have 13 minutes, and a race has 6 more than it lasts. The script on the server allows two minutes more for each, 20 minutes for the build, and 90 minutes for everything. Whatever takes longer is named and ends with 2. Then the containers are removed, and updates can go on.

## Measure it on the server

```bash
deploy/gcp/apex.sh measure      # this commit, which must be on GitHub: the checks, then three races of ten minutes
deploy/gcp/apex.sh measured     # how far it is, and its results
```

It takes about 40 minutes. It builds the version beside the installed one and runs it in containers of its own, with laps of its own. It only begins when the game says that nobody plays. The game stays as it is and can be played: as soon as somebody begins, or the game gives no clear answer any more, the measurement ends. An update waits until it is over. Before it touches anything, it looks whether the server has the commands that it needs. All of them come with Debian or are installed by `startup.sh`. `jq` is not among them.

Two things from outside have disturbed a round so far. Debian installs its daily updates between 6 and 7 AM UTC (1 to 2 AM EST), so begin at another time. And a login can end minutes after the person has left, so log out some minutes before, and stay out until it is over.

On any computer: `uv run python -m tools.measure_sessions --help`.

## Back to one player

`deploy/gcp/apex.sh back` starts the version before, without a build. To stay with this version and still have one place, set `SESSIONS` to 1.
