# Several people race alone on one server: a prototype

Not for production, and nothing in the game's own code is changed. It answers one question: how many independent races does a machine with two processors carry, and
what must be shared or kept apart for that?

    APEX_PLACES=2 APEX_SAVE=aside uv run python -m prototypes.sessions.server --port 8027

Then open the page in two windows. The settings are described at the top of `server.py`.

| File | What it is |
| --- | --- |
| `server.py`, `processes.py`, `warm.py` | the service with places, and the processes behind it |
| `bench.py`, `table.py` | people who are programs drive full laps and measure; one table out of many results |
| `slower.c` | takes processor time away (Linux), to get to the speed of a slower machine |
| `check.py` | one race is paused, restarted or killed while another is driven; laps are saved while backups run |
| `windows.mjs` | two real Chrome windows: what losing the focus does |

`.github/workflows/sessions-bench.yml` runs all of it on GitHub, on this branch only.

Two things that are easy to miss:

- With a course from the shelf, the first tick of a new process loads much of Numba (0.2 to 1.5 s), and the race is paused right after GO. `first_steps` prevents that.
- A second `Store()` on the same data folder deletes the files that the first one is writing. So there is one service, not one for each player.
