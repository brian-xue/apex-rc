#!/bin/bash
# Runs on the VM as root: has this computer room for two players? It measures a version that is not installed, in containers and with laps of its own, and behind the same
# proxy. The game stays as it is, and as soon as somebody plays there, this ends. Takes the rounds, and about eight minutes more.
#   measure.sh <commit> [rounds] [minutes]     3 rounds of 10 minutes, if you do not say. What came out is in /srv/apex-rc/measured
set -euo pipefail

ROOT=${APEX_ROOT:-/srv/apex-rc}
REPOSITORY=${APEX_REPOSITORY:-https://github.com/brian-xue/apex-rc}
GAME=apex-rc-game-1 NAME=apex-measure
CONTROL=${APEX_CONTROL:-} # 1: after every round the same once more, without ghosts being made. The difference is what they cost
CPUS=${APEX_CPUS:-} # for a rehearsal on a larger computer: the processors that everything here gets, as in 0,1

die() { echo "$*"; exit 1; }

at=''
playing() { # asked from outside the container, which takes 5 ms of the processor and not 100. Docker is only asked for the address again when nobody answers
  local answer
  if [ -z "$at" ] || ! answer=$(curl -fsS -m 4 -H 'Host: 127.0.0.1' "http://$at:8017/v1/ready" 2>/dev/null); then
    at=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "$GAME" 2>/dev/null | cut -d' ' -f1)
    [ -n "$at" ] && answer=$(curl -fsS -m 4 -H 'Host: 127.0.0.1' "http://$at:8017/v1/ready" 2>/dev/null) || return 1
  fi
  grep -q '"playing": *true' <<<"$answer"
}

unless_somebody_plays() { # <command>
  local job
  setsid "$@" &
  job=$!
  while kill -0 "$job" 2>/dev/null; do
    if playing; then
      docker rm -f "$NAME" >/dev/null 2>&1 || true
      kill -- "-$job" 2>/dev/null || true
      wait "$job" || true
      die "Somebody has begun to play. The measurement was ended."
    fi
    sleep 3
  done
  wait "$job"
}

away() {
  docker rm -f "$NAME-proxy" "$NAME" >/dev/null 2>&1 || true
  docker volume rm -f "$NAME-data" "$NAME-cache" >/dev/null 2>&1 || true
  docker rmi "$NAME" >/dev/null 2>&1 || true
}

main() {
  local commit=$1 rounds=${2:-3} minutes=${3:-10} source=$ROOT/measured/source to k good=0
  [[ $commit =~ ^[0-9a-f]{40}$ ]] || { sed -n '2,4s/^# \{0,1\}//p' "$0"; exit 1; }
  exec 9>"$ROOT/.updating"
  flock 9 # an update waits until this is over
  if playing; then die "Somebody plays, so nothing was done."; fi
  trap away EXIT
  trap 'exit 143' TERM INT # so that it also cleans up when it is stopped
  away

  mkdir -p "$ROOT/measured"
  [ -d "$source/.git" ] || git clone -q --filter=blob:none --no-checkout "$REPOSITORY" "$source"
  cd "$source"
  git fetch -q --filter=blob:none origin "$commit"
  git checkout -q --detach "$commit"
  git submodule update -q --init --depth 1
  unless_somebody_plays docker build --quiet -t "$NAME" -f deploy/Dockerfile --build-arg "RACING_VERSION=$(git rev-parse HEAD:vendor/racing)" . >/dev/null

  to=$ROOT/measured/${commit:0:12}-$(date -u +%Y%m%dT%H%M%SZ)
  mkdir "$to"
  # As in deploy/compose.yaml, only without any network: the players are in there, too
  docker run -d --name "$NAME" ${CPUS:+--cpuset-cpus "$CPUS"} --init --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true --network none --add-host game:127.0.0.1 \
    -v "$source/tools:/app/tools:ro" -v "$NAME-data:/data" -v "$NAME-cache:/cache" "$NAME" sleep infinity >/dev/null
  docker run -d --name "$NAME-proxy" ${CPUS:+--cpuset-cpus "$CPUS"} --network "container:$NAME" --read-only --tmpfs /data --tmpfs /config --cap-drop ALL --cap-add NET_BIND_SERVICE --security-opt no-new-privileges:true \
    -e APEX_HOST=localhost -v "$source/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2.11.9-alpine >/dev/null
  sleep 2

  measure() { # <name> <arguments>. Each time everything is started anew
    local name=$1 code=0
    shift
    printf '\n== %s\n' "$name"
    unless_somebody_plays docker exec "$NAME" python -m tools.measure_sessions --port 8017 --proxy 443 --home /data --out "/data/$name.json" "$@" || code=$?
    docker cp -q "$NAME:/data/$name.json" "$to/" || return 1
    return $code
  }
  measure checks --checks || good=1
  for k in $(seq "$rounds"); do
    measure "race-$k" --minutes "$minutes" ${APEX_LOOK:+--look} || good=1
    [ -z "$CONTROL" ] || measure "without-ghosts-$k" --minutes "$minutes" --ghosts off || true
  done
  printf '\n%s\n' "$([ $good = 0 ] && echo "Everything is within its limits." || echo "Not everything is within its limits.") See $to"
  exit $good
}
main "$@"
