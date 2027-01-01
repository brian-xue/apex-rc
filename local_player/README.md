# Apex RC for Apple Silicon

RC3 is a local evaluation build for Apple Silicon running macOS 14 or later. Use a browser with WebGL 2 and WebSockets. Chrome is the reference browser. The player includes the Python runtime, compiled client, all 22 tracks in both directions, MPC and residual RL opponents, driving assistance, replays and telemetry export. Gameplay works offline. No developer tools, package manager or external interpreter are needed to play.

**Distribution hold.** This build has no Developer ID signature or Apple notarization. Gatekeeper can block downloaded copies. Use only a trusted local build. If macOS blocks or reports damage, stop and obtain a verified replacement. Keep system protections enabled. Track and model permissions and bundled library obligations still need review before public distribution.

Read the [redistribution checklist](REDISTRIBUTION.md) before staging public files. Keep the original evaluation ZIP, its digests and all failed trials unchanged.

## Install and play

1. Keep the ZIP and SHA256SUMS together. Compare the digest with the trusted release record. In Terminal, run `shasum -a 256 -c SHA256SUMS` in that directory.
2. Double-click `Apex-RC-macOS-arm64.zip` in Finder. Move **Apex RC.app** as a unit into a folder you control. Double-click the app.
3. Wait for your default browser to open. Select a course and opponent and choose **Start race**. Use WASD or the arrow keys to drive, **R** to restart and **Esc** to pause.
4. Keep the small launcher open while playing. Close the browser tab and use **Open in Browser** to return to the game. Choose **Quit Game** in the launcher to stop the local service.

The development command stays `uv run car-game play` after setup. Its data stays separate. The standalone game listens only on IPv4 loopback. Load custom Python controllers only from trusted authors. They can run with your user privileges.

## Upgrade, move or recover

- Quit the launcher and wait for it to close. Back up the whole `~/Library/Application Support/Apex RC/` folder, including records, replays, controllers and cached ghosts. Keep the old application until you have checked your records. Replace the entire app and launch it again. To roll back, close the app and use the matching application and backed-up profile together. Never share a live database.
- Browser settings live in the browser profile for the local URL. The launcher remembers its port and automatically selects another if busy. A different port, private window or different browser can show default settings. Records remain in Application Support. Schema 3 and recording formats are unchanged. New numerical builds use separate ghost cache keys.
- If another copy is running, use its window. If the browser does not open, use **Open in Browser** or enter the displayed `http://127.0.0.1` address with its port. Check browser WebGL support and local connection restrictions.
- If startup fails, check `Launch.log` in the player data directory, free disk space and profile permissions. For an incompatible engine, missing file or bad checksum, quit and extract the entire verified ZIP again. Keep your profile. Never patch a library or switch engines inside the app.

## Reproduce the Cython player

Build on arm64 macOS with Git, Xcode Command Line Tools, **uv 0.13.7**, Node and npm. The reference used Homebrew uv 0.13.7, Node 25.9.0, npm 11.12.1, Apple Clang 21 and the macOS 27.2 SDK. Later uv releases can resolve a different standalone Python even with the same Python version. For an unexpected interpreter digest, use uv 0.13.7 and a fresh absolute `UV_PYTHON_INSTALL_DIR`. Keep the digest guard enabled. Check out the exact game commit in the candidate inventory before building. The first build needs access to the public research repository, locked packages, standalone Python and Gym-Khana map archives.

```sh
git clone https://github.com/brian-xue/apex-rc.git
cd apex-rc
# Exact original v0.1.0-rc.3 evaluation candidate
git switch --detach f2ac6297e05c675defb515538682c78853efc720
./local_player/build.sh
(cd local_player/dist/cython && shasum -a 256 -c SHA256SUMS)
```

The script uses tracked inputs from a clean commit. It fetches the exact public exporter revision specified in [engine.lock](engine.lock), independently of the development submodule. No sibling checkout is needed. An optional absolute `APEX_RESEARCH` must be a clean Git checkout at that revision with its pinned ancestor available. The normal game submodule remains at `220e956b42337531c3985464a332da0d8ff13b26`. Use `git submodule update --init --depth 1` for development and the comparison suite.

The default cache is `local_player/.build`. Override with `APEX_BUILD_CACHE`. A verified map cache can be staged at `$APEX_BUILD_CACHE/map-home/.gymkhana/maps`. Each build needs a fresh output directory. Use `APEX_OUTPUT="$PWD/local_player/dist/repeat" ./local_player/build.sh` for another copy. The ZIP normalizes file order, timestamps and modes. Reproduction of the digest requires matching inputs and toolchain. See the inventory for the exact Clang, SDK, Cython, uv, Python, Node and npm versions. The lock verifies the standalone build stamp and executable digest. A toolchain change requires a new validated candidate.

The output directory contains the app, ZIP, SHA256SUMS, DEPENDENCIES.json and THIRD-PARTY-NOTICES.md. The app carries a build manifest with source revisions, compiler flags, lock digests and file checksums. Compare the archive digest separately with a trusted source. Internal checksums detect damaged files but cannot authenticate a replacement app.

## Build and runtime boundaries

- The game lock supplies the full exporter environment. Research `pilot.export_runtime` verifies its ancestry, map inputs and Gym-Khana functions, then exports the versioned runtime, course arrays, vehicle configuration and policies. The research repository owns the simulation implementation.
- The player lock keeps the full numerical wheels. Cython compiles the shared constraint and Riccati modules with initialization and bounds checks, with fast math and floating-point contraction disabled. The build audits each native deployment target and library path. npm builds the frontend in temporary storage.
- The launcher holds the lifetime pipe to the isolated service. A profile lock prevents concurrent writers. The service checks the exported schema, engine, version requirements and catalog before announcing readiness. Shutdown also works when the launcher disappears.
- `./local_player/build.sh jit` builds a separate diagnostic variant using Numba and LLVM. It uses workqueue and omits the optional OpenMP plugin with an unresolved dependency. The default app never silently falls back to it.

See the [validation guide](../tools/player_bench/README.md) for the service sandbox, exact release checks, browser tests and manual Finder checklist.
