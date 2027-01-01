#!/bin/bash
# No writes to the developer environment, frontend or game data.
set -euo pipefail
cd "$(dirname "$0")/.."
engine=${1:-cython}
case "$engine" in
  cython) groups=(--group build) ;;
  jit) groups=(--group build --group jit) ;;
  *) echo 'Usage: local_player/build.sh [cython|jit]' >&2; exit 2 ;;
esac
out=${APEX_OUTPUT:-"$PWD/local_player/dist/$engine"}
cache=${APEX_BUILD_CACHE:-"$PWD/local_player/.build"}
export UV_MANAGED_PYTHON=1
export npm_config_audit=false npm_config_fund=false
unset PYTHONPATH PYTHONHOME CFLAGS CXXFLAGS LDFLAGS CPATH LIBRARY_PATH DYLD_LIBRARY_PATH
if [[ "$(uname -sm)" != "Darwin arm64" ]]; then
  echo "Use an Apple Silicon Mac. See local_player/README.md" >&2
  exit 1
fi
mkdir -p "$cache"
cache=$(cd "$cache" && pwd -P)
revision=$(/usr/bin/plutil -extract export raw local_player/engine.lock)
repository=$(/usr/bin/plutil -extract repository raw local_player/engine.lock)
exporter=${APEX_RESEARCH:-"$cache/research/$revision"}
if [[ -z "${APEX_RESEARCH:-}" && ! -d "$exporter/pilot" ]]; then
  # Fetch the locked commit and its research ancestor into a private build cache.
  # A failed download leaves the next invocation free to start again.
  mkdir -p "$cache/research"
  source_tree=$(mktemp -d "$cache/research/checkout.XXXXXXXX")
  git init -q "$source_tree"
  git -C "$source_tree" fetch --no-tags --depth=8 "$repository" "$revision"
  git -C "$source_tree" checkout -q --detach "$revision"
  mv "$source_tree" "$exporter"
fi
if [[ "$(git -C "$exporter" rev-parse HEAD)" != "$revision" ]]; then
  echo "Expected exporter $revision. Check APEX_RESEARCH or the build cache." >&2
  exit 1
fi
UV_PROJECT_ENVIRONMENT="$cache/export" uv sync --locked --python 3.11.18 --no-dev --no-install-project
UV_PROJECT_ENVIRONMENT="$cache/$engine" uv sync --locked --python 3.11.18 --project local_player --no-dev "${groups[@]}"
"$cache/$engine/bin/python" -IB local_player/build.py "$engine" "$exporter" "$out" "$cache"
"$cache/$engine/bin/python" -IB local_player/inventory.py "$out"
