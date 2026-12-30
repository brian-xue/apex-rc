#!/bin/bash
# Runs on the VM as root and brings the game to another version. If the new one does not come up, the old one comes back.
#   update.sh <commit>   this one, now. apex.sh deploy does this
#   update.sh passed     the newest commit on main that has passed CI, once, and only while nobody plays
#   update.sh on | off   a timer for `passed`, every five minutes
set -euo pipefail

ROOT=${APEX_ROOT:-/srv/apex-rc}
REPOSITORY=${APEX_REPOSITORY:-https://github.com/brian-xue/apex-rc}
RUNS=${APEX_RUNS:-https://api.github.com/repos/${REPOSITORY#https://github.com/}/actions/workflows/ci.yml/runs}
GAME=apex-rc-game-1

passed() { # GitHub tells everybody, so the VM needs no key
  curl -fsS -m 20 "$RUNS?branch=main&event=push&status=success&per_page=1" | grep -o '"head_sha": *"[0-9a-f]\{40\}"' | grep -o '[0-9a-f]\{40\}'
}

playing() { # a race is driven or prepared. A game that does not answer disturbs nobody
  docker exec "$GAME" python -c "import json, urllib.request as u; exit(not json.load(u.urlopen('http://127.0.0.1:8017/v1/ready', timeout=4)).get('playing'))" 2>/dev/null
}

build() {
  git checkout -q --detach "$1"
  git submodule update -q --init --depth 1
  printf 'APEX_HOST=%s\nAPEX_DATA=%s\nAPEX_PASSWORD_FILE=%s\nAPEX_VERSION=%s\nAPEX_RACING=%s\n' "$APEX_HOST" "$ROOT/data" "$ROOT/password" "${1:0:12}" "$(git rev-parse "$1:vendor/racing")" >deploy/.env
  docker compose -f deploy/compose.yaml build --quiet
}

start() { docker compose -f deploy/compose.yaml up -d --quiet-pull --wait --wait-timeout 180 2>&1 | tail -4; }

update() {
  local commit=$1 before
  [ -f "$ROOT/password" ] || { echo "No password yet: deploy/gcp/apex.sh password"; exit 1; }
  [ -d "$ROOT/source/.git" ] || git clone -q --filter=blob:none --no-checkout "$REPOSITORY" "$ROOT/source"
  cd "$ROOT/source"
  [ -n "${APEX_HOST:-}" ] || . deploy/.env
  exec 9>"$ROOT/.updating"
  flock 9 # one at a time
  before=$(docker inspect -f '{{.Config.Image}}' "$GAME" 2>/dev/null | cut -d: -f2) || true

  if [ "$1" = passed ]; then
    commit=$(passed)
    [ "$commit" != "$(cat "$ROOT/passed" 2>/dev/null)" ] || exit 0 # had its turn: one that failed, or that was replaced by hand, does not come back
    git fetch -q --filter=blob:none origin main
    git merge-base --is-ancestor "$commit" FETCH_HEAD || { echo "$commit is not on main"; exit 1; }
    if playing; then echo "$commit waits: somebody plays"; exit 0; fi
  else
    git fetch -q --filter=blob:none origin "$commit"
  fi

  echo "from ${before:-nothing} to $commit"
  build "$commit"
  if [ "$1" = passed ]; then
    if playing; then echo "$commit is built and waits: somebody plays"; exit 0; fi
    echo "$commit" >"$ROOT/passed"
  fi
  if ! start; then
    echo "$commit does not come up. Back to ${before:-nothing}"
    [ -n "$before" ] || exit 1
    build "$(git rev-parse "$before")"
    start
    exit 1
  fi
  [ ! -f deploy/gcp/update.sh ] || install -m 0755 deploy/gcp/update.sh "$ROOT/update.sh"
  docker image prune -af >/dev/null
  docker builder prune -f --filter until=240h >/dev/null
  echo "$commit runs"
}

on() {
  printf '[Unit]\nDescription=Bring the game to the newest version that has passed CI\nAfter=docker.service\n[Service]\nType=oneshot\nEnvironment=HOME=/root\nExecStart=%s/update.sh passed\nTimeoutStartSec=30min\n' "$ROOT" >/etc/systemd/system/apex-rc-update.service
  printf '[Timer]\nOnBootSec=5min\nOnUnitInactiveSec=5min\n[Install]\nWantedBy=timers.target\n' >/etc/systemd/system/apex-rc-update.timer
  systemctl daemon-reload
  systemctl enable --now apex-rc-update.timer
}

main() {
  case ${1:-} in
    on) on ;;
    off) systemctl disable --now apex-rc-update.timer ;;
    passed) update passed ;;
    *) [[ ${1:-} =~ ^[0-9a-f]{40}$ ]] || { sed -n '2,5s/^# \{0,1\}//p' "$0"; exit 1; }; update "$1" ;;
  esac
  exit # an update may have replaced this file
}
main "$@"
