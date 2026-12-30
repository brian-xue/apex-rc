# Why the first races on the server shook

On the deployed game, the picture sometimes jerked badly in the first races, and some rounds later it was smooth. This is what it was, how it was found, and what changed. It is not the fault described in [jitter.md](jitter.md): that one was in the clock of the page, this one is in the air.

**Cause.** A Mac has one Wi-Fi radio. For AirDrop, Handoff and Universal Control it also serves a second, direct network between Apple devices (AWDL). While that is on, the radio leaves the router's channel twice a second for about 95 ms, or more often. In that time nothing arrives from the server. The page drew the car where it was last known, so it stood still, and then skipped ahead by up to 0.1 s of driving. macOS switches this on by itself, for half a minute or for minutes, and off again. It has nothing to do with the first race: it is on or it is not.

**Fix.** While states are missing, the car now goes on as it did, at the same speed and with the same turn, for at most 0.1 s (`onward` in `web/src/timeline.ts`). As long as states arrive in time, every picture is exactly as before. No delay was added.

**What it does not fix.** A key pressed during such a silence still counts late. And a silence of more than 0.4 s still pauses the race. [What helps against the cause](#what-helps-against-the-cause) is a matter of the Mac and the router.

## Before and after

First race in a new browser on the deployed game, Shanghai, with AWDL on for the whole race. Old and new page took turns, with the same server. Jerks are pictures whose time is off by more than 5 ms, counted from the first picture of the countdown:

| | 1 s | 3 s | 5 s | 10 s | 30 s | after the first 10 s |
| --- | --- | --- | --- | --- | --- | --- |
| Before, three races | 20 / 22 / 22 | 65 / 64 / 66 | 114 / 111 / 109 | 257 / 229 / 211 | 533 / 691 / 641 | 420 / 522 / 486 |
| After, three races | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 2 / 0 / 0 | 4 / 0 / 0 | 2 / 0 / 0 |

The same races, first 30 s:

| | Before | After |
| --- | --- | --- |
| Pictures drawn at or beyond the newest state | 488 to 594 of 1,800 | 562 to 588 of 1,800 |
| Car in the picture, away from where the simulation had it at that moment, 95 % / 99 % | 27 to 42 / 34 to 86 px | 0.2 / 0.5 px |
| the same, largest | 42 to 122 px | 0.9 to 6.2 px |
| States more than 15 ms late | 25 to 31 % | 30 to 31 % |
| Longest time between two states | 105 to 296 ms | 105 to 136 ms |
| Input to picture, middle / 95 % | 56 to 59 / 130 to 185 ms | 56 to 57 / 125 to 135 ms |

The connection was as bad after as before. The difference in the 95 % of the input delay comes from one race with silences of up to 0.3 s, not from the fix.

Without AWDL, on the server, input to picture was 53 to 55 ms (middle) and 62 to 64 ms (95 %) in six races before, and 52 to 54 and 61 to 63 ms in two after. No picture is guessed that would not have stood still before.

**How good is the guess?** In 38 laps driven by people, the car after 90 ms is 11 mm from where the guess puts it (middle), 29 mm in 95 % and 67 mm in 99 % of the cases. That is 0.7, 2 and 4 px. Standing still, as before, it is 0.6 m, 1.3 m and 1.8 m. The test driver above drives calmly, so its numbers are better than a person's will be.

## How it was found

All of it on an Apple M4 (macOS 27.2, Chrome 159 in a visible window, 60 Hz), against the VM in us-east4 and against the same version on the Mac itself.

1. **The server ran what was in main.** All files of backend and tracks, the racing submodule and the delivered page were the same, byte for byte.
2. **Races were recorded from before they were ordered** (`web/e2e/cold.mjs`), with every picture, state, ping, input, graphics call and long task.
3. **In a race that shook, states stopped for about 95 ms, every 524 ms.** Everything else went on as usual. Pings from the Mac to its own router stopped at the same moments, so it was the Wi-Fi and not the internet or the VM.
4. **The log of macOS says why.** It notes when AWDL goes on and off, and its share of the radio's time: 22 % is one silence of 95 ms in 524 ms, 34 % is two. Every race with these silences was in a time when it was on.
5. **It can be switched on.** `dns-sd -includeAWDL` asks for it without changing a setting. With it, a fifth of the pings to the router took more than 40 ms, and none without. In the race for which it was switched on, the picture shook, whether that was the first or the second one.
6. **It takes the radio.** With the game on the Mac itself, nothing goes through the air, and a race with AWDL on is smooth.

In three more races, two of the old page and one of the new, a silence was longer than 0.4 s and the game paused. For two of them the log says that AWDL had the whole radio for some seconds (*Fast Discovery*, when it looks for other devices); in the third it had just been switched on.

## First races and later ones

Jerks in the first 1, 3, 5, 10, 30 s, and after the first 10 s. Races of the page as it was, 28 s after GO:

| | Where | AWDL | 1 s | 3 s | 5 s | 10 s | 30 s | after |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1. First race, new browser | server | off | 0 | 0 | 0 | 0 | 0 | 0 |
| | server | off | 0 | 0 | 0 | 0 | 6 | 10 |
| | server | off | 1 | 5 | 8 | 14 | 14 | 0 |
| | server | on, by itself | 22 | 62 | 104 | 215 | 625 | 422 |
| | server | switched on | 23 | 62 | 108 | 218 | 653 | 487 |
| 2. Retry | server | off | 0 | 0 | 0 | 0 | 0 to 2 | 0 to 2 |
| | server | on, by itself | 8 | 30 | 52 | 107 | 315 | 208 |
| 3. Another track, Montreal | server | off, then on | 0 | 0 | 0 | 0 | paused | |
| 4. Page loaded again | server | on, by itself | 11 | 35 | 53 | 109 | 306 | 197 |
| 1. First race, new browser | Mac | – | 0 | 0 | 0 | 0 | | |
| 2. Retry | Mac | – | 0 | 0 | 0 | 0 | | |
| 1. First race, new browser, five times † | Mac | – | 0 | 0 | 0 | 0 | 0 | 0 to 3 |
| 2. Retry, three times † | Mac | – | 0 | 0 | 0 | 0 to 2 | 0 to 2 | 0 |
| 3. A track never prepared before, Spa † | Mac | – | 0 | 0 | 0 | 0 | 0 | 0 |
| 4. Page loaded again † | Mac | – | 0 | 0 | 0 | 0 | 0 | 0 |
| 5. Server with nothing cached, used browser † | Mac | – | 0 | 0 | 0 | 0 | 0 | 0 |
| the same, retry † | Mac | – | 0 | 0 | 0 | 0 | 0 | 0 |
| First race, new browser † | Mac | switched on | 0 | 0 | 0 | 0 | 0 | 0 |

† **With the lock screen on.** These races were recorded after the Mac had locked itself. Chrome went on drawing 60 pictures a second, and arrival of the states, ticks and script times count as they are. But nobody could have seen these pictures, so they are weaker evidence for how even the picture is. The two rows without the mark, 11 s after GO each, were recorded before, like everything from the server in this table and all of *Before and after*. Six races of the page with the fix, two on the Mac and four on the server without AWDL, had the lock screen on, too: no jerks in any.

On the Mac the log was not compared with each race, as AWDL makes no difference there (last row).

6\. Server against Mac: with AWDL off both are smooth, and the server adds the 20 ms of the road to every input.

The fourth row had five silences of 50 ms, 1.66 s apart. The log does not say what they were. It happened once.

| Suspect | Finding |
| --- | --- |
| Shaders, textures, start of PixiJS | No. The slowest calls took 5 to 20 ms, all before the first picture of the countdown |
| JavaScript, garbage collection, blocked page | No. The script of a picture took at most 4 ms from the first second on, and the page was never blocked for more than 6 ms |
| Frame clock | No. The time in the pictures is as even in the first second as later: 99 % within 1.2 ms |
| Connection | **Yes**, as above |
| Estimate of the simulation's clock | No. In races without silences it moved by 0 to 3 ms in the first second, all small steps together |
| Numba, preparing tracks, ghosts | No. With an empty data folder and an empty Numba cache, ticks took at most 2 ms in the first 5 s, and at most 3.2 ms in the whole race |
| The VM | No. In 12 laps its ticks were at most 6.7 ms late. During the races two thirds or more of the processor were idle, and nothing waited for it |

## What helps against the cause

- A network cable.
- Switching off AirDrop, Handoff and Universal Control while playing. Other programs can still ask for AWDL.
- A router on channel 149 or 44, where AWDL is at home, so that the radio does not have to change. This is what [others report](https://meter.com/mac-osx-awdl-psa); it was not tried here.

A web page cannot switch it off or see it.

## Not measured

Whether the race that was first noticed to shake had this cause cannot be proved afterwards. The races marked † should be repeated with the screen unlocked. Other browsers, Macs and networks were not measured, nor a cold server on the VM itself, because that would have meant restarting the game. Here no lap was finished, so what happens while a lap is being saved is not part of it.

## Measure it again

With the game running on the Mac, or with a session for the deployed one (`SESSION=session.txt` and `--url <address>`, see [deployment.md](deployment.md#how-it-plays)):

```bash
node web/e2e/cold.mjs out.json --rounds "Shanghai retry Spa reload"     # a new browser each time, with a visible window
node web/e2e/cold.mjs awdl.json --rounds "Shanghai retry" --awdl "0"     # the first race with AWDL on, macOS only
uv run python -m tools.cold out.json awdl.json
```

The recorder says so if the Mac is locked.

`--page <folder>` takes the page from a local build and everything else from the deployed server. That is how the fix was measured without deploying it. When AWDL was on:

```bash
/usr/bin/log show --last 10m --info --predicate 'process == "kernel" AND eventMessage CONTAINS "AWDL"' | grep -E "ENABLE-AWDL|AWDL is|DutyCycle"
```
