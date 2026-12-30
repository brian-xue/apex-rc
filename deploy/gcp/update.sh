#!/bin/bash
# Runs on the VM as root and brings the game to another version. If the new one does not come up, the old one comes back.
#   update.sh <commit> [--now]   this one, unless somebody plays. --now ends their race. apex.sh deploy does this
#   update.sh back [--now]       the version that ran before this one. It is still there, so nothing is built
#   update.sh passed             the newest commit on main that has passed CI, once, and only while nobody plays
#   update.sh on | off           a timer for `passed`, every five minutes
set -euo pipefail

ROOT=${APEX_ROOT:-/srv/apex-rc}
REPOSITORY=${APEX_REPOSITORY:-https://github.com/brian-xue/apex-rc}
RUNS=${APEX_RUNS:-https://api.github.com/repos/${REPOSITORY#https://github.com/}/actions/workflows/ci.yml/runs}
GAME=apex-rc-game-1
NOTE=$ROOT/data/update.json # the game reads it before somebody begins a race, see closing() in backend/service/game.py

die() { echo "$*"; exit 1; }

passed() { # GitHub tells everybody, so the VM needs no key
  curl -fsS -m 20 "$RUNS?branch=main&event=push&status=success&per_page=1" | grep -o '"head_sha": *"[0-9a-f]\{40\}"' | grep -o '[0-9a-f]\{40\}'
}

playing() { # a race is driven or prepared. One that has stood still for ten minutes does not count. A game that does not answer disturbs nobody
  docker exec "$GAME" python -c "import json, urllib.request as u; exit(not json.load(u.urlopen('http://127.0.0.1:8017/v1/ready', timeout=4)).get('playing'))" 2>/dev/null
}

note() { # <since when an update waits> <whether nobody may begin a race>. After 30 minutes nobody may, either. It counts for 15 minutes, if this script should end before it takes it away
  printf '{"since": %s, "until": %s, "closed": %s}\n' "$1" $(($(date +%s) + 900)) "$2" >"$NOTE.new"
  chmod 644 "$NOTE.new"
  mv "$NOTE.new" "$NOTE"
}

since() { # another commit may have waited before this one
  local from='' to=0
  read -r from to < <(sed -n 's/.*"since": \([0-9]*\), "until": \([0-9]*\),.*/\1 \2/p' "$NOTE" 2>/dev/null) || true
  if [ -n "$from" ] && [ "$to" -gt "$(date +%s)" ]; then echo "$from"; else date +%s; fi
}

free() { # <since>. As soon as nobody may begin a race any more, it looks every ten seconds, so that this does not last longer than it must
  for _ in $(seq 24); do
    playing || return 0
    [ $(($(date +%s) - $1)) -ge 1800 ] || return 1
    sleep 10
  done
  return 1
}

version() { git rev-parse -q --verify "$(docker inspect -f '{{.Config.Image}}' "$GAME" 2>/dev/null | cut -d: -f2)^{commit}" || true; }

built() { docker image inspect "apex-rc:${1:0:12}" >/dev/null 2>&1; }

use() { # <commit>: its files and settings
  git checkout -q --detach "$1"
  printf 'APEX_HOST=%s\nAPEX_DATA=%s\nAPEX_PASSWORD_FILE=%s\nAPEX_VERSION=%s\nAPEX_RACING=%s\n' "$APEX_HOST" "$ROOT/data" "$ROOT/password" "${1:0:12}" "$(git rev-parse "$1:vendor/racing")" >deploy/.env
}

build() { # [--now]. Stops as soon as somebody begins a race, and says 3: with a build beside it, a race stutters
  local job
  git submodule update -q --init --depth 1 || return 1
  setsid docker compose -f deploy/compose.yaml build --quiet &
  job=$!
  while kill -0 "$job" 2>/dev/null; do
    if [ "${1:-}" != --now ] && playing; then
      kill -- "-$job" 2>/dev/null || true
      wait "$job" || true
      return 3
    fi
    sleep 2
  done
  wait "$job"
}

start() { docker compose -f deploy/compose.yaml up -d --no-build --quiet-pull --wait --wait-timeout 180 2>&1 | tail -4; }

change() { # <commit> <the one that runs>. Starts it, or the old one again
  if start; then
    rm -f "$NOTE"
    [ -z "$2" ] || [ "$1" = "$2" ] || echo "$2" >"$ROOT/previous"
    return
  fi
  echo "$1 does not come up. Back to ${2:-nothing}"
  if [ -n "$2" ]; then
    use "$2"
    built "$2" || build --now
    start || true
  fi
  rm -f "$NOTE"
  exit 1
}

open_() { # the clone, and one update at a time
  [ -f "$ROOT/password" ] || die "No password yet: deploy/gcp/apex.sh password"
  [ -d "$ROOT/source/.git" ] || git clone -q --filter=blob:none --no-checkout "$REPOSITORY" "$ROOT/source"
  cd "$ROOT/source"
  [ -n "${APEX_HOST:-}" ] || . deploy/.env
  exec 9>"$ROOT/.updating"
  flock 9
}

update() {
  local commit=$1 how=${2:-} before waiting code=0
  open_
  before=$(version)
  waiting=$(since)

  if [ "$1" = passed ]; then
    commit=$(passed)
    [ "$commit" != "$(cat "$ROOT/passed" 2>/dev/null)" ] || exit 0 # had its turn: one that failed, or that was replaced by hand, does not come back
    git fetch -q --filter=blob:none origin main
    git merge-base --is-ancestor "$commit" FETCH_HEAD || die "$commit is not on main"
    note "$waiting" false
    free "$waiting" || { echo "$commit waits: somebody plays"; exit 0; }
  else
    git fetch -q --filter=blob:none origin "$commit"
    [ "$how" = --now ] || ! playing || die "Somebody plays, so nothing was done. With --now, their race ends."
  fi

  echo "from ${before:-nothing} to $commit"
  use "$commit"
  build "$how" || code=$?
  if [ $code = 3 ]; then
    [ "$1" = passed ] || die "Somebody has begun to play. The build was stopped, and the old version still runs."
    note "$waiting" false
    echo "$commit waits: somebody has begun to play, and the build was stopped"
    exit 0
  elif [ $code != 0 ]; then
    rm -f "$NOTE" # nobody has to wait for a version that cannot be built
    die "$commit cannot be built. The old version still runs."
  fi

  note "$waiting" true # first this, then the question: so nobody can slip in between
  if [ "$how" != --now ] && playing; then
    if [ "$1" = passed ]; then note "$waiting" false; else rm -f "$NOTE"; fi
    echo "$commit is built and waits: somebody plays"
    [ "$1" = passed ] && exit 0 || exit 1
  fi
  [ "$1" != passed ] || echo "$commit" >"$ROOT/passed"
  change "$commit" "$before"
  if [ -f deploy/gcp/update.sh ] && { [ -z "$before" ] || ! git merge-base --is-ancestor "$commit" "$before"; }; then # an older version leaves this script as it is: its own may not know the way back
    install -m 0755 deploy/gcp/update.sh "$ROOT/update.sh"
  fi
  tidy "$commit"
  echo "$commit runs. Before it: $(cat "$ROOT/previous" 2>/dev/null || echo nothing)"
}

back() {
  local how=${1:-} commit before
  open_
  before=$(version)
  commit=$(cat "$ROOT/previous" 2>/dev/null) || die "No version ran before this one."
  built "$commit" || die "The image of $commit is gone. This builds it again: update.sh $commit"
  note "$(date +%s)" true
  if [ "$how" != --now ] && playing; then
    rm -f "$NOTE"
    die "Somebody plays, so nothing was done. With --now, their race ends."
  fi
  echo "from $before back to $commit"
  use "$commit"
  change "$commit" "$before"
  { passed || echo "$before"; } >"$ROOT/passed.new" && mv "$ROOT/passed.new" "$ROOT/passed" # the timer does not bring back what was just replaced
  echo "$commit runs. The next version of main that passes CI replaces it, unless you end that: update.sh off"
}

tidy() { # only this version and the one before stay
  local image
  for image in $(docker images --format '{{.Repository}}:{{.Tag}}' | grep -E '^(apex-rc|caddy):'); do
    case $image in "apex-rc:${1:0:12}" | "apex-rc:$(cut -c1-12 "$ROOT/previous" 2>/dev/null)") ;; *) docker rmi "$image" >/dev/null 2>&1 || true ;; esac # one that runs cannot be removed
  done
  docker image prune -f >/dev/null
  docker builder prune -f --filter until=240h >/dev/null
}

on() {
  printf '[Unit]\nDescription=Bring the game to the newest version that has passed CI\nAfter=docker.service\n[Service]\nType=oneshot\nEnvironment=HOME=/root\nExecStart=%s/update.sh passed\nTimeoutStartSec=30min\n' "$ROOT" >/etc/systemd/system/apex-rc-update.service
  printf '[Timer]\nOnBootSec=5min\nOnUnitInactiveSec=5min\n[Install]\nWantedBy=timers.target\n' >/etc/systemd/system/apex-rc-update.timer
  systemctl daemon-reload
  systemctl enable --now apex-rc-update.timer
}

main() {
  [[ ${2:-} =~ ^(--now)?$ ]] || { echo "Unknown: $2"; exit 1; }
  case ${1:-} in
    on) on ;;
    off) systemctl disable --now apex-rc-update.timer ;;
    passed) update passed ;;
    back) back "${2:-}" ;;
    *) [[ ${1:-} =~ ^[0-9a-f]{40}$ ]] || { sed -n '2,6s/^# \{0,1\}//p' "$0"; exit 1; }; update "$1" "${2:-}" ;;
  esac
  exit # an update may have replaced this file
}
main "$@"
