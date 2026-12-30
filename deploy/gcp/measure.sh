#!/bin/bash
# Runs on the VM as root: has this computer room for two players? It measures a version that is not installed, in containers and with laps of its own, and behind the same
# proxy. The game stays as it is. This runs only while the game itself says that nobody plays, and ends as soon as somebody does, or as the game does not answer clearly.
# Takes the rounds, and about eight minutes more.
#   measure.sh <commit> [rounds] [minutes]     3 rounds of 10 minutes, if you do not say. What came out is in /srv/apex-rc/measured
# Ends with 0 if everything is complete and within its limits, with 1 if something is over a limit, and with 2 if something is missing: then it says nothing about the computer.
set -euo pipefail

ROOT=${APEX_ROOT:-/srv/apex-rc}
REPOSITORY=${APEX_REPOSITORY:-https://github.com/brian-xue/apex-rc}
GAME=apex-rc-game-1 NAME=apex-measure
CONTROL=${APEX_CONTROL:-} # 1: after every round the same once more, without ghosts being made. The difference is what they cost
ALONE=${APEX_ALONE:-} # 1: for a rehearsal on a computer that has no game which could be asked
CPUS=${APEX_CPUS:-} # for a rehearsal on a larger computer: the processors that everything here gets, as in 0,1

die() { echo "$*" >&2; exit 2; }

at='' state=''
look() { # state: nobody, playing, or unclear. Asked from outside the container, which takes 5 ms of the processor and not 100. Docker is only asked for the address again when nobody answers
  local answer
  if [ -n "$ALONE" ]; then
    state=unclear
    answer=$(timeout 10 docker ps -a --filter "name=^/$GAME\$" --format '{{.Names}}' 2>/dev/null) && [ -z "$answer" ] && state=nobody
    return 0
  fi
  for _ in 1 2 3; do # one answer that comes late says nothing yet
    [ -n "$at" ] || at=$(timeout 10 docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "$GAME" 2>/dev/null | cut -d' ' -f1) || at=''
    if [ -n "$at" ]; then
      answer=$(curl -fsS -m 4 -H 'Host: 127.0.0.1' "http://$at:8017/v1/ready" 2>/dev/null | jq -c .playing 2>/dev/null) || answer=''
      case $answer in false) state=nobody; return ;; true) state=playing; return ;; esac
    fi
    at=''
    sleep 1
  done
  state=unclear
}

while_nobody_plays() { # <command>
  local job
  setsid "$@" &
  job=$!
  while kill -0 "$job" 2>/dev/null; do
    look
    if [ "$state" != nobody ]; then
      docker rm -f "$NAME" >/dev/null 2>&1 || true
      kill -- "-$job" 2>/dev/null || true
      wait "$job" || true
      [ "$state" = playing ] || die "The game no longer says that nobody plays. The measurement was ended."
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
  local commit=$1 rounds=${2:-3} minutes=${3:-10} source=$ROOT/measured/source to k worst=0
  [[ $commit =~ ^[0-9a-f]{40}$ ]] || { sed -n '2,6s/^# \{0,1\}//p' "$0"; exit 2; }
  exec 9>"$ROOT/.updating"
  flock 9 # an update waits until this is over
  look
  case $state in
    nobody) ;;
    playing) die "Somebody plays, so nothing was done." ;;
    *) die "The game does not say that nobody plays, so nothing was done." ;;
  esac
  trap away EXIT
  trap 'exit 143' TERM INT # so that it also cleans up when it is stopped
  away

  mkdir -p "$ROOT/measured"
  [ -d "$source/.git" ] || git clone -q --filter=blob:none --no-checkout "$REPOSITORY" "$source"
  cd "$source"
  git fetch -q --filter=blob:none origin "$commit"
  git checkout -q --detach "$commit"
  git submodule update -q --init --depth 1
  while_nobody_plays docker build --quiet -t "$NAME" -f deploy/Dockerfile --build-arg "RACING_VERSION=$(git rev-parse HEAD:vendor/racing)" . >/dev/null

  to=$ROOT/measured/${commit:0:12}-$(date -u +%Y%m%dT%H%M%SZ)
  mkdir "$to"
  # As in deploy/compose.yaml, only without any network: the players are in there, too
  docker run -d --name "$NAME" ${CPUS:+--cpuset-cpus "$CPUS"} --init --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true --network none --add-host game:127.0.0.1 \
    -v "$source/tools:/app/tools:ro" -v "$NAME-data:/data" -v "$NAME-cache:/cache" "$NAME" sleep infinity >/dev/null
  docker run -d --name "$NAME-proxy" ${CPUS:+--cpuset-cpus "$CPUS"} --network "container:$NAME" --read-only --tmpfs /data --tmpfs /config --cap-drop ALL --cap-add NET_BIND_SERVICE --security-opt no-new-privileges:true \
    -e APEX_HOST=localhost -v "$source/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2.11.9-alpine >/dev/null
  sleep 2

  measure() { # <name> <arguments>. Each time everything is started anew. -> 0, 1 or 2 as above
    local name=$1 code=0
    shift
    printf '\n== %s\n' "$name"
    while_nobody_plays docker exec "$NAME" python -m tools.measure_sessions --port 8017 --proxy 443 --home /data --out "/data/$name.json" "$@" || code=$?
    docker cp -q "$NAME:/data/$name.json" "$to/" || code=2
    [ $code -le 1 ] || code=2
    return $code
  }
  counts() { [ "$1" -le $worst ] || worst=$1; }
  measure checks --checks || counts $?
  for k in $(seq "$rounds"); do
    measure "race-$k" --minutes "$minutes" ${APEX_LOOK:+--look} || counts $?
    [ -z "$CONTROL" ] || measure "without-ghosts-$k" --minutes "$minutes" --ghosts off || true
  done
  echo
  [ "$rounds" -ge 3 ] || { echo "Only $rounds of 3 rounds."; worst=2; }
  case $worst in
    0) echo "Everything is complete and within its limits. See $to" ;;
    1) echo "Everything is complete, but not within its limits. See $to" ;;
    *) echo "INCOMPLETE: this does not say whether there is room for two players. See $to" ;;
  esac
  exit $worst
}
main "$@"
