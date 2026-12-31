#!/bin/bash
# Tries update.sh against a real Docker and the real game, as CI does after it has built and started the game. Needs APEX_ROOT, APEX_REPOSITORY and APEX_HOST, and
# leaves commits in the checkout: only for a computer that is thrown away.
set -euo pipefail
export APEX_RUNS=http://127.0.0.1:8099/runs.json
GAME=apex-rc-game-1 AT=https://localhost LOG=$APEX_ROOT/update.log
good=$(git rev-parse HEAD)

say() { printf '\n== %s\n' "$*"; }
runs() { docker ps --filter "name=$GAME" --filter health=healthy --format '{{.Image}}' | grep -qx "apex-rc:${1:0:12}" || { echo "not $1, but:"; docker ps; exit 1; }; }
commit() { git -c user.name=ci -c user.email=ci@localhost commit -qam "$1"; git update-ref refs/heads/main HEAD; git rev-parse HEAD; }
refused() { if "$@" >"$LOG" 2>&1; then cat "$LOG"; echo "this should have been refused"; exit 1; fi; cat "$LOG"; }
ask() { curl -sk -o "$APEX_ROOT/answer" -w '%{http_code}' -H "Cookie: __Host-apex=$session" -H "Origin: $AT" -H "Content-Type: application/json" "$@"; }
begin() { # [file]. A race that somebody prepares, and keeps as long as the file is there
  local plays=${1:-$APEX_ROOT/plays}
  session=$(docker exec "$GAME" car-game session)
  for _ in $(seq 40); do [ "$(ask -d '{"track": "Austin", "mode": "practice"}' $AT/v1/attempts)" = 200 ] && break; sleep 0.5; done
  id=$(jq -er .attempt "$APEX_ROOT/answer")
  (while [ -f "$plays" ]; do curl -sk -o /dev/null -H "Cookie: __Host-apex=$session" "$AT/v1/attempts/$id"; sleep 0.3; done) &
}
ends() { rm -f "$APEX_ROOT/plays"; sleep 11; } # a page that has not connected keeps its race for ten seconds
passes() { mkdir -p "$APEX_ROOT/github"; echo "{\"workflow_runs\": [{\"head_sha\": \"$1\"}]}" >"$APEX_ROOT/github/runs.json"; }

say "A version by hand, one that cannot be built, and one that does not start"
sleep 11 # nobody has asked for the last race of CI since
deploy/gcp/update.sh "$good"
runs "$good"
sed -i 's/^EXPOSE 8017/RUN false\n&/' deploy/Dockerfile
refused deploy/gcp/update.sh "$(commit 'Cannot be built')"
grep -q "cannot be built" "$LOG"
runs "$good"
git checkout -q --detach "$good"
sed -i 's/^CMD .*/CMD ["false"]/' deploy/Dockerfile
refused deploy/gcp/update.sh "$(commit 'Does not start')"
runs "$good"

say "Forward, back without a build, and forward again"
git checkout -q --detach "$good"
echo >>deploy/Caddyfile
echo '# a newer script' >>deploy/gcp/update.sh
next=$(commit 'Something new')
deploy/gcp/update.sh "$next"
runs "$next"
SECONDS=0
deploy/gcp/update.sh back
echo "back after $SECONDS s"
runs "$good"
deploy/gcp/update.sh back
runs "$next"
deploy/gcp/update.sh "$good" # an older version by hand does not bring its older script along
runs "$good"
tail -1 "$APEX_ROOT/update.sh" | grep -q "a newer script"
deploy/gcp/update.sh back
runs "$next"

echo >>deploy/Caddyfile
newest=$(commit 'And something newer')
passes "$newest"
(cd "$APEX_ROOT/github" && exec python3 -m http.server 8099 --bind 127.0.0.1 >/dev/null 2>&1) &
trap 'kill %1 2>/dev/null || true' EXIT
sleep 1

say "While two people play, there is no room for a third, and nothing else happens"
touch "$APEX_ROOT/plays" "$APEX_ROOT/plays-too"
begin
begin "$APEX_ROOT/plays-too"
[ "$(ask -d '{"track": "Austin", "mode": "practice"}' $AT/v1/attempts)" = 409 ]
jq -e '.detail | contains("All places are taken")' "$APEX_ROOT/answer"
refused deploy/gcp/update.sh "$good"
refused deploy/gcp/update.sh back
[ ! -e "$APEX_ROOT/data/update.json" ]
deploy/gcp/update.sh passed | tee "$LOG"
grep -q "waits: somebody plays" "$LOG"
jq -e '.closed == false' "$APEX_ROOT/data/update.json"
runs "$next"

say "One of them leaves, and the update waits for the other"
ends
deploy/gcp/update.sh passed
refused deploy/gcp/update.sh "$good"
runs "$next"

say "When it has waited for half an hour, nobody begins a race, and it comes as soon as the last one is over"
jq -c '.since -= 1800' "$APEX_ROOT/data/update.json" | sed 's/:/: /g; s/,/, /g' >"$APEX_ROOT/data/.changed"
mv "$APEX_ROOT/data/.changed" "$APEX_ROOT/data/update.json"
[ "$(ask -d '{"track": "Austin", "mode": "practice"}' $AT/v1/attempts)" = 503 ]
jq -e '.detail | contains("new version")' "$APEX_ROOT/answer"
(sleep 5; rm -f "$APEX_ROOT/plays-too") &
deploy/gcp/update.sh passed
runs "$newest"
[ ! -e "$APEX_ROOT/data/update.json" ]
touch "$APEX_ROOT/plays"
begin # and now somebody can
ends
[ -z "$(deploy/gcp/update.sh passed)" ] # it has had its turn

say "A game that does not answer may be one that somebody plays"
git checkout -q --detach "$good"
sed -i 's/^EXPOSE 8017/RUN sleep 987\n&/' deploy/Dockerfile
slow=$(commit 'Takes long to build')
passes "$slow"
docker pause "$GAME"
deploy/gcp/update.sh passed | tee "$LOG"
grep -q "does not say" "$LOG"
refused deploy/gcp/update.sh "$good"
refused deploy/gcp/update.sh back
[ ! -e "$APEX_ROOT/data/update.json" ]
docker unpause "$GAME"
for _ in $(seq 60); do (runs "$newest") >/dev/null && break; sleep 1; done # to Docker, what was paused is unhealthy until the next check, half a minute later
runs "$newest"

say "Somebody begins a race while a new version is being built"
deploy/gcp/update.sh passed >"$LOG" 2>&1 &
job=$!
for _ in $(seq 120); do pgrep -f '^sleep 987' >/dev/null && break; sleep 1; done
pgrep -f '^sleep 987'
touch "$APEX_ROOT/plays"
SECONDS=0
begin
wait "$job"
cat "$LOG"
grep -q "The build was stopped" "$LOG"
for _ in $(seq 20); do pgrep -f '^sleep 987' >/dev/null || break; sleep 0.5; done
if pgrep -f '^sleep 987'; then exit 1; fi
echo "the build was gone after $SECONDS s"
runs "$newest"
ends

say "A measurement that takes too long is ended, leaves nothing behind, and an update can go on"
gone() { # <what it said>
  cat "$LOG"
  grep -q "$1" "$LOG"
  [ -z "$(docker ps -aq --filter name=apex-measure)$(docker volume ls -q --filter name=apex-measure)$(docker images -q apex-measure)" ]
  flock -n "$APEX_ROOT/.updating" true
  runs "$newest"
}
code=0
APEX_BUILD_S=15 deploy/gcp/measure.sh "$slow" 1 1 >"$LOG" 2>&1 || code=$?
[ $code = 2 ]
gone "Took more than 15 s: the build"
for _ in $(seq 20); do pgrep -f '^sleep 987' >/dev/null || break; sleep 0.5; done
if pgrep -f '^sleep 987'; then exit 1; fi
code=0
APEX_CHECKS_S=20 deploy/gcp/measure.sh "$newest" 1 1 >"$LOG" 2>&1 || code=$?
[ $code = 2 ]
gone "Took more than 20 s: checks"
code=0
APEX_ALL_S=1 deploy/gcp/measure.sh "$newest" 1 1 >"$LOG" 2>&1 || code=$?
[ $code = 2 ]
gone "The whole measurement took more than 1 s"

say "Everything as it should be"
