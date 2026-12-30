# What a race feels of everything else

Opening the records, downloading a lap or saving one used to hold up the race of whoever drove at that moment. With one player that was hardly ever noticed, because the same person cannot do both at once, except for the save at the finish line. With several players it would be. This is what it was, what changed, and what the numbers are worth.

**Cause.** The service that passes the states of a race on to the browser is one Python process, and only one thread of it can compute at a time. Four things kept it busy for longer than the 10 ms between two states:

| What | Why | Now |
| --- | --- | --- |
| Download a lap | a CSV of 6,000 rows is written in one call that lets nobody in between | the packer does it, a process of its own |
| Save a lap | the same with JSON and compression | the packer |
| Open the records | 200 descriptions are read, converted and written in the thread that also sends the states | in a thread beside it, and written only once |
| Python's garbage collector | it looks through everything that was ever loaded, 70 to 90 ms, whenever enough has been allocated | what is loaded at the start is left out |

Courses and ghosts come from a third process, the builder. It only gets the time that nobody else wants, so one player can load a race while another one drives.

## Before and after

Longest time between two states around each operation, in ms. 10 is a race that nothing disturbs, and the aim was at most 30. *First time* is the first one in the life of the service, *middle* the median of those after it, *worst* the longest of all. Each version was measured on three computers, with twelve repetitions each, on 30 December 2026.

| | Before: first time | middle | worst | After: first time | middle | worst |
| --- | --- | --- | --- | --- | --- | --- |
| nothing, for comparison | 10 | 10 | 12 | 11 | 11 | 12 |
| open the records | 55 | 56 | 78 | 14 | 14 | 20 |
| best laps of a track | 10 | 11 | 18 | 11 | 11 | 12 |
| “your best lap here”, track not loaded yet | 12 | 12 | 14 | 13 | 12 | 14 |
| picture of a lap | 11 | 12 | 20 | 11 | 12 | 15 |
| load a replay | 11 | 12 | 14 | 11 | 11 | 13 |
| download a lap | 126 | 134 | 233 | 11 | 11 | 13 |
| save a lap | 80 | 78 | 99 | 11 | 11 | 12 |
| records, picture and download in a row | 122 | 130 | 227 | 13 | 14 | 22 |

Before, up to 3.5 % of the states came more than 15 ms late while somebody downloaded laps or looked through the records. After, none did, in any of the 33 races. No race was paused by the server, before or after.

“Your best lap here” needs the course of the track. Before, only the simulation could look that up, and not while somebody drove: the question was given up after 20 s. Now the builder answers it, in the middle after 6 s and at the latest after 11 s, each time for a track that had not been used yet.

**The same laps.** Five recorded races (simulation and simcade, keys and analog, reversed and wet, with driving assistance, practice) give the same recording as before, bit for bit, with the course from the builder and without it (`tools/same_laps.py`).

## From a cold start

| | Before, middle | worst | After, middle | worst |
| --- | --- | --- | --- | --- |
| Until the first race is ready, on a track without course and ghost | 21.7 s | 26.8 s | 14.4 s | 15.3 s |
| Until the first race is ready, with both there already | 9.0 s | 13.7 s | 5.9 s | 7.1 s |
| The latest of the first ten ticks after GO | 1.0 ms | 1.4 ms | 1.0 ms | 1.4 ms |

The times count from the order of the race, in a service that has just been started. The aim for the ticks was at most 10 ms.

A fresh simulation has to load the compiled physics once. When the course comes from the builder, that would happen in the first tick after GO and take 0.2 to 1.5 s. So it takes a few steps before it says that it is ready (`first_steps` in `backend/simulation/worker.py`). This never happened in the game as it was. It would have been new with the builder, and has nothing to do with [the first races that shook](first-races.md): that was the Wi-Fi.

## When something fails

| What dies, during a race | What the player notices |
| --- | --- |
| Builder or packer | nothing. The lap is saved all the same |
| The simulation of somebody else | nothing |
| Their own simulation | this race is over, and the page says so. The next one can start after a moment |
| Their own simulation, three times in five minutes | the same, and no race for five minutes, then for longer. Records and menu go on |

Each of these is a test in `tests/test_places.py`, most with two places. The game itself has one (`SESSIONS` in `backend/service/game.py`).

## What the numbers are worth

- **They are not from the server.** GitHub's computers were slowed down until a tick took as long as it does there, with the game on the two threads of one core. That is the same number of threads, not the same machine.
- **One player.** Two were only tried with the prototype and in the tests. Before the limit is raised, it has to be measured on the server.
- **Records are still the longest gap.** They grow with the number of laps up to 200, which is what was measured.
- **A race is not protected from a Docker build**, so none runs beside one. When somebody begins while the server builds, it takes up to two seconds until the build has stopped. The race is still loading then.
- **Without the packer** a lap is written by the service, as before, with the gap from before. This takes three deaths within five minutes.
- **Memory:** all processes together take 0.68 GB instead of 0.53. After twelve different tracks it was 1.3 GB. The server has 7.8 GB.

To repeat it: `uv run python -m tools.measure_load --help`.
