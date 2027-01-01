#!/bin/bash
# Pass the reference checkout or .../Contents/Resources/player, then the name and arguments of the test module.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
game=$(cd "$here/../.." && pwd -P)
root=$(cd "$1" && pwd -P)
label=$2
shift 2
if [[ ! -d harness ]]; then
  mkdir -p harness/tools/player_bench
  touch harness/tools/__init__.py harness/tools/player_bench/__init__.py
  cp "$game"/tools/{measure_backends,check_tracks,check_assist,players,check_recovery,same_laps,bot}.py harness/tools/
  cp "$here"/{limits,parity,compat,safety}.py harness/tools/player_bench/
  cp "$game/vendor/racing/policies/recorded.npz" harness/
  awk '/^```python/{take=1;next} take && /^```/{exit} take' "$game/docs/controllers.md" >harness/pursuit.txt
fi
home=$PWD/data/$label/home
path=/no-tools
python=$root/bin/python3.11
if [[ -d "$root/.venv" ]]; then
  python=$root/.venv/bin/python
  home=${APEX_MAP_HOME:?use the test map home}
  path=/usr/bin:/bin
fi
mkdir -p "$home" "$PWD/data/$label/tmp"
exec env -i HOME="$home" CAR_GAME_HOME="$PWD/data/$label/game" TMPDIR="$PWD/data/$label/tmp" \
  NUMBA_THREADING_LAYER=workqueue NUMBA_CACHE_DIR="$PWD/data/$label/numba" PATH="$path" LANG=en_US.UTF-8 \
  "$python" -IB "$here/harness.py" "$root" "$@"
