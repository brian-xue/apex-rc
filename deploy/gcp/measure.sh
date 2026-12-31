#!/bin/bash
# Runs on the VM as root: has this computer room for two players? It measures a version that is not installed, in containers and with laps of its own, and behind the same
# proxy. The game stays as it is. This runs only while the game itself says that nobody plays, and ends as soon as somebody does, or as the game does not answer clearly.
# Takes the rounds, and about ten minutes more. Every step has an end: one that takes too long is ended, everything is cleaned up, and updates can go on.
#   measure.sh <commit> [rounds] [minutes]     3 rounds of 10 minutes, if you do not say. What came out is in /srv/apex-rc/measured
# Ends with 0 if everything is complete and within its limits, with 1 if something is over a limit, and with 2 if something is missing or took too long: then it says nothing about the computer.
set -euo pipefail

ROOT=${APEX_ROOT:-/srv/apex-rc}
REPOSITORY=${APEX_REPOSITORY:-https://github.com/brian-xue/apex-rc}
GAME=apex-rc-game-1 NAME=apex-measure
ANSWER='^ *\{ *"ready" *: *(true|false) *, *"playing" *: *(true|false) *\} *$' # the whole answer of the game to whoever asks on its own computer. Anything else says nothing
CONTROL=${APEX_CONTROL:-} # 1: after every round the same once more, without ghosts being made. The difference is what they cost
ALONE=${APEX_ALONE:-} # 1: for a rehearsal on a computer that has no game which could be asked
CPUS=${APEX_CPUS:-} # for a rehearsal on a larger computer: the processors that everything here gets, as in 0,1

TOOLS="curl cut date docker flock git mkdir seq setsid sleep timeout" # Debian has all but curl, docker and git, and startup.sh installs these
STEP_S=${APEX_STEP_S:-120} FETCH_S=${APEX_FETCH_S:-300} LOCK_S=${APEX_LOCK_S:-1800} BUILD_S=${APEX_BUILD_S:-1200} CHECKS_S=${APEX_CHECKS_S:-900} RACE_MORE_S=${APEX_RACE_MORE_S:-480} ALL_S=${APEX_ALL_S:-} # [s] how long a step may take

die() { echo "$*" >&2; exit 2; }
docker() { timeout "$STEP_S" docker "$@"; } # whatever is not run by while_nobody_plays
fetched() { timeout "$FETCH_S" git "$@" || die "This did not work, or took more than $FETCH_S s: git $1. The measurement was ended."; }

preflight() { # before anything is touched
  local tool missing=''
  for tool in $TOOLS; do type -P "$tool" >/dev/null || missing+=" $tool"; done
  [ -z "$missing" ] || die "This computer has no$missing, so nothing was done."
  docker version >/dev/null 2>&1 || die "Docker does not answer, so nothing was done."
}

at='' state=''
look() { # state: nobody, playing, or unclear. Asked from outside the container, which takes 5 ms of the processor and not 100. Docker is only asked for the address again when nobody answers
  local answer
  if [ -n "$ALONE" ]; then
    state=unclear
    answer=$(docker ps -a --filter "name=^/$GAME\$" --format '{{.Names}}' 2>/dev/null) && [ -z "$answer" ] && state=nobody
    return 0
  fi
  for _ in 1 2 3; do # one answer that comes late says nothing yet
    [ -n "$at" ] || at=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "$GAME" 2>/dev/null | cut -d' ' -f1) || at=''
    if [ -n "$at" ]; then
      answer=$(curl -fsS -m 4 -H 'Host: 127.0.0.1' "http://$at:8017/v1/ready" 2>/dev/null) || answer=''
      if [[ $answer =~ $ANSWER ]]; then
        [ "${BASH_REMATCH[2]}" = true ] && state=playing || state=nobody
        return
      fi
    fi
    at=''
    sleep 1
  done
  state=unclear
}

ends() { # <job>. With everything that it has started, and also if it does not want to
  kill -- "-$1" 2>/dev/null || kill "$1" 2>/dev/null || true
  for _ in $(seq 10); do kill -0 "$1" 2>/dev/null || break; sleep 1; done
  kill -KILL -- "-$1" 2>/dev/null || true
  wait "$1" 2>/dev/null || true
}

while_nobody_plays() { # <what it is> <how many seconds it may take> <command>
  local what=$1 at_most=$2 began=$SECONDS job
  shift 2
  setsid "$@" 9>&- & # it does not get the lock: whatever happens to it, an update does not wait for it
  job=$!
  while kill -0 "$job" 2>/dev/null; do
    look
    if [ "$state" != nobody ]; then
      docker rm -f "$NAME" >/dev/null 2>&1 || true # this first: a player should not have to wait for the rest
      ends "$job"
      [ "$state" = playing ] || die "The game no longer says that nobody plays. The measurement was ended."
      die "Somebody has begun to play. The measurement was ended."
    fi
    if [ $((SECONDS - began)) -ge "$at_most" ] || [ "$SECONDS" -ge "$ALL_S" ]; then
      ends "$job"
      [ "$SECONDS" -lt "$ALL_S" ] || die "The whole measurement took more than $ALL_S s, and was ended during: $what."
      die "Took more than $at_most s: $what. The measurement was ended."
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

over() { # however it ends
  local left
  away
  left=$(docker ps -aq --filter "name=^/$NAME" 2>/dev/null) || left='what Docker does not tell'
  [ -z "$left" ] || echo "CAREFUL: containers of the measurement are still there, and take time from the game. docker rm -f $NAME-proxy $NAME" >&2
  flock -u 9 || true
}

main() {
  local commit=${1:-} rounds=${2:-3} minutes=${3:-10} source=$ROOT/measured/source to k worst=0
  [[ "$commit $rounds $minutes" =~ ^[0-9a-f]{40}\ [1-9][0-9]*\ [1-9][0-9]*$ ]] || { sed -n '2,7s/^# \{0,1\}//p' "$0"; exit 2; }
  preflight
  exec 9>"$ROOT/.updating"
  flock -w "$LOCK_S" 9 || die "An update is still going on after $LOCK_S s, so nothing was done."
  SECONDS=0 ALL_S=${ALL_S:-$((2700 + rounds * (minutes + 5) * 60))} # an update waits until this is over
  look
  case $state in
    nobody) ;;
    playing) die "Somebody plays, so nothing was done." ;;
    *) die "The game does not say that nobody plays, so nothing was done." ;;
  esac
  trap over EXIT
  trap 'exit 143' TERM INT # so that it also cleans up when it is stopped
  away

  mkdir -p "$ROOT/measured"
  [ -d "$source/.git" ] || fetched clone -q --filter=blob:none --no-checkout "$REPOSITORY" "$source"
  cd "$source"
  fetched fetch -q --filter=blob:none origin "$commit"
  fetched checkout -q --detach "$commit" # this gets the files
  fetched submodule update -q --init --depth 1
  while_nobody_plays "the build" "$BUILD_S" docker build --quiet -t "$NAME" -f deploy/Dockerfile --build-arg "RACING_VERSION=$(git rev-parse HEAD:vendor/racing)" . >/dev/null

  to=$ROOT/measured/${commit:0:12}-$(date -u +%Y%m%dT%H%M%SZ)
  mkdir "$to"
  # As in deploy/compose.yaml, only without any network: the players are in there, too. And without a health check: the installed game has the same one, and it has only one
  local check=--no-healthcheck
  [ -z "$ALONE" ] || check=''
  docker run -d --name "$NAME" ${CPUS:+--cpuset-cpus "$CPUS"} --init --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true --ulimit nice=25 $check --network none --add-host game:127.0.0.1 \
    -v "$source/tools:/app/tools:ro" -v "$NAME-data:/data" -v "$NAME-cache:/cache" "$NAME" sleep infinity >/dev/null
  docker run -d --name "$NAME-proxy" ${CPUS:+--cpuset-cpus "$CPUS"} --network "container:$NAME" --read-only --tmpfs /data --tmpfs /config --cap-drop ALL --cap-add NET_BIND_SERVICE --security-opt no-new-privileges:true \
    -e APEX_HOST=localhost -v "$source/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2.11.9-alpine >/dev/null
  sleep 2

  measure() { # <name> <seconds> <arguments>. Each time everything is started anew. -> 0, 1 or 2 as above
    local name=$1 seconds=$2 code=0
    shift 2
    printf '\n== %s\n' "$name"
    while_nobody_plays "$name" "$seconds" docker exec "$NAME" python -m tools.measure_sessions --port 8017 --proxy 443 --home /data --out "/data/$name.json" "$@" || code=$?
    docker cp -q "$NAME:/data/$name.json" "$to/" || code=2
    [ $code -le 1 ] || code=2
    return $code
  }
  counts() { [ "$1" -le $worst ] || worst=$1; }
  measure checks "$CHECKS_S" --checks || counts $?
  for k in $(seq "$rounds"); do
    measure "race-$k" $((minutes * 60 + RACE_MORE_S)) --minutes "$minutes" ${APEX_LOOK:+--look} || counts $?
    [ -z "$CONTROL" ] || measure "without-ghosts-$k" $((minutes * 60 + RACE_MORE_S)) --minutes "$minutes" --ghosts off || true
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
