# Verifying the macOS player

Use disposable directories on Apple Silicon and a separate login or fresh profile for Finder. Keep build and measurement jobs serial. Preserve the output and status of every run. Never use existing records as fixtures.

Build the [player](../../local_player/README.md). For the harness, initialize the game submodule and run `npm --prefix web ci`. Install Chrome. In a second checkout at `8946526e3da158e945b6606c549a590f6f8f8171` initialize the submodule, sync the locked development environment and run `uv run car-game setup` with a dedicated HOME and CAR_GAME_HOME. The test runner needs that checkout with all 22 maps and its original built client.

Set absolute paths for `PLAYER_REPO` (this checkout), `MAIN` (reference checkout), `MAP_HOME` (the reference test HOME) and `ZIP` (candidate archive). Run from a new scratch directory.

```sh
P="$MAIN/.venv/bin/python"
T="$PLAYER_REPO/tools/player_bench"
ditto -x -k "$ZIP" "Test 賽車"
APP="$PWD/Test 賽車/Apex RC.app"
"$P" -B "$T/footprint.py" "$APP" "$ZIP" > footprint.json
"$P" -B "$T/launch.py" "$APP" lifecycle --lifecycle
"$P" -B "$T/reject.py" "$APP"
"$P" -B "$T/window.py" "$APP" window
```

The footprint check compares every file and execute bit with the ZIP, and deduplicates allocated and logical sizes by inode. Lifecycle reserves port 18217, launches twice, prepares a race, tests normal and forced launcher termination, checks the entire process tree and reopens the same test profile. Damage and incompatible versions are exercised on a disposable app copy followed by replacement and a fresh race. The native service sandbox denies app writes, remote IP traffic and execution of other programs. It also excludes the source tree, Homebrew and user homes when the app is outside those paths. PATH points to no tools. This boundary covers the game processes. The external browser and diagnostic harness run separately.

## Finder and a fresh Mac

The window probe suppresses browser opening. Record the following observations separately from that probe. Use Finder and Archive Utility to expand the ZIP, open the app by double-click, and check the automatic default-browser handoff. Change a setting, drive to a result, close the tab and use **Open in Browser**. Check Records. Choose **Quit Game**. Check cleanup, relocate the app to a different folder with spaces and Unicode, and double-click again. Confirm records and preferences survive on the same origin. Repeat on the minimum supported system with networking disconnected and with no developer tools. Evaluate downloaded quarantine and Gatekeeper separately on the release-signed candidate.

## Endurance

Run two predefined series without other benchmarks. Each waits for a 30-second sample below 60% host utilization, up to ten minutes, before starting. Once started a run is never discarded for host load. Each measures 30 minutes of Chrome practice, 500 steering keys and 100 retries via the real launcher. Keep the Mac awake and save logs even for failures.

```sh
(
  failed=0
  for run in 1 2; do
    /usr/bin/caffeinate -i "$P" -B "$T/direct.py" "$APP" "direct-$run" || failed=1
  done
  "$P" -B "$T/report.py" direct-1/player direct-2/player > report.json || failed=1
  exit "$failed"
)
```

The report includes a result for every argument and returns nonzero for any failure, missing evidence or unfinished harness. One folder keeps its old basename key. A combined report uses input paths, with a numbered suffix for repeated arguments. The harness writes `run-status` before startup and only marks completion after cleanup. Retain the command exit codes for earlier runs without this marker. Their display values are the only available acceptance summaries. Current runs record full-precision memory and clock values and use unrounded p95 values. RSS is the sum for the Python service and four children in MiB. The separate physical footprint diagnostic uses the same five processes in decimal MB. The direct harness logs the native launcher separately as the first process.

Acceptance uses the original 50 ms rolling ten-minute clock range including suspensions, at most 1% of frames over 20 ms, at most 10% growth in service RSS and page heap, and p95 limits of 80 ms for steering and 250 ms for restarts. Every request must have the expected receipt, consecutive attempt and countdown. Inspect the original traces for pauses. The uninterrupted-window range is diagnostic only. For additional worker timing, invoke `drive.py "$APP/Contents/Resources/player" observed endurance=30 latency=500 retries=100` using the harness Python. That diagnostic uses the actual modules with an external observer. It records suspension, resume request and recovery in the worker.

## Reference, compatibility and performance

```sh
/usr/bin/caffeinate -i "$P" -B "$T/suite.py" "$MAIN" "$APP" "$ZIP" results faults timings parity laps browser --map-home "$MAP_HOME" --jobs 5
"$P" -B "$T/summary.py" results > results/evidence/performance.json
```

Review `steps.jsonl` and all the logs. Each stage keeps its exit code, even when another step fails. Use a new directory for any partial series.

- Fault injection exercises blocked browser, blur and pause. These events stay separate from endurance results.
- Timings alternate three first and repeat launches per target and three rounds of warmed simulation. Startup ends at service readiness. First race includes preparation of Austin Expert. Physical footprint covers the service tree and launcher, excluding the browser.
- Parity checks controller inputs, dynamics, learned predictions, trajectories, unusual grip, custom code, constraint and solver boundaries, and fake-clock safety guards.
- Laps compares all 528 opponent trajectories, 44 layouts, 396 assistance cases, recovery, generation and state fingerprints. Run parity and laps together to compare decompressed ghost contents while accounting for distinct software identities.
- Chrome covers the main loop, assistance, keyboard, devices, a timed personal best, the saved ghost and rapid, lost, delayed and duplicated restart traffic across races. The faster supplementary autopilot can leave the track. Compare its result on both targets. Both readers reopen copies of the synthetic databases, migrate a schema 2 fixture, re-drive recordings and compare exports.
- Run `launch.py "$MAIN" negative --map-home "$MAP_HOME" --browser retry-audit` as a separate negative control. Unpatched main should fail the assertion after the four-press audit.
