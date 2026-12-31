#!/bin/bash
# The game on one Compute Engine VM. See docs/deployment.md.
#   APEX_PROJECT=... APEX_BILLING=... deploy/gcp/apex.sh create     project, network, address, VM with its end date, budget. What exists stays as it is
#   deploy/gcp/apex.sh password    sets the password. It is made here and stays here; the server gets its hash
#   deploy/gcp/apex.sh deploy      builds and starts the current commit, which must be on GitHub. Not while somebody plays, unless you add --now
#   deploy/gcp/apex.sh back        starts the version that ran before, without a build. Also with --now
#   deploy/gcp/apex.sh auto on     from now on, the VM brings itself to every version of main that has passed CI. auto off ends that
#   deploy/gcp/apex.sh measure [commit] [rounds] [minutes]    has the VM room for two players with this version? Beside the game, never on its laps, and only while nobody plays
#   deploy/gcp/apex.sh measured [folder]                       how far that is, and its results
#   deploy/gcp/apex.sh status | session [minutes] | export [folder] | ssh [command] | stop | start | cleanup
set -euo pipefail
cd "$(dirname "$0")/../.."

SETTINGS=${APEX_SETTINGS:-$HOME/.config/apex-rc}           # outside the repository: password, and which project it is
[ -f "$SETTINGS/settings" ] && . "$SETTINGS/settings"
PROJECT=${APEX_PROJECT:-${PROJECT:-}} BILLING=${APEX_BILLING:-${BILLING:-}}
REGION=${APEX_REGION:-us-east4} ZONE=${APEX_ZONE:-us-east4-a} MACHINE=${APEX_MACHINE:-e2-standard-2}
STOP_AT=${APEX_STOP_AT:-2027-03-05T04:55:00Z}              # five minutes before March 5, 2027 in New York
BUDGET=${APEX_BUDGET:-80USD}
REPOSITORY=${APEX_REPOSITORY:-https://github.com/brian-xue/apex-rc}
NAME=apex-rc

say() { printf '\n== %s\n' "$*" >&2; }
die() { echo "$*" >&2; exit 1; }
g() { gcloud --quiet --project "$PROJECT" "$@"; }
there() { g "$@" >/dev/null 2>&1; }
remote() { g compute ssh "$NAME" --zone "$ZONE" --tunnel-through-iap --command "$1" 2> >(grep -v -e NumPy -e increasing_the_tcp -e '^Using private SSH key' -e '^WARNING: *$' -e '^ *$' >&2); }
address() { g compute addresses describe "$NAME" --region "$REGION" --format='value(address)'; }
host() { echo "${APEX_HOST:-$(address | tr . -).sslip.io}"; }
stops() { g compute instances describe "$NAME" --zone "$ZONE" --format='value(status,scheduling.terminationTime,scheduling.instanceTerminationAction,resourceStatus.scheduling.terminationTimestamp,terminationTimestamp)'; }

[ -n "$PROJECT" ] || die "Which project? Set APEX_PROJECT (and APEX_BILLING for create)."
ours() { # never touch a project that was not made for this
  [ "$(gcloud projects describe "$PROJECT" --format='value(labels.app)' 2>/dev/null)" = "$NAME" ] || die "The project $PROJECT is not labelled app=$NAME. This script only works in a project of its own."
}

create() {
  [ -n "$BILLING" ] || die "Which billing account? Set APEX_BILLING. gcloud billing accounts list"
  if gcloud projects describe "$PROJECT" >/dev/null 2>&1; then ours; else
    say "Project $PROJECT"
    gcloud --quiet projects create "$PROJECT" --name="Apex RC" --labels="app=$NAME"
  fi
  mkdir -p "$SETTINGS" && chmod 700 "$SETTINGS"
  printf 'PROJECT=%s\nBILLING=%s\n' "$PROJECT" "$BILLING" >"$SETTINGS/settings"
  [ "$(gcloud billing projects describe "$PROJECT" --format='value(billingEnabled)')" = True ] || gcloud --quiet billing projects link "$PROJECT" --billing-account="$BILLING" >/dev/null
  g services enable compute.googleapis.com iap.googleapis.com oslogin.googleapis.com billingbudgets.googleapis.com

  say "Budget $BUDGET a month for this project, before credits"
  local budgets='' tries=0
  until budgets=$(gcloud billing budgets list --billing-account="$BILLING" --billing-project="$PROJECT" --format='value(displayName)' 2>/dev/null); do # a new project needs a moment
    tries=$((tries + 1)) && [ $tries -lt 20 ] || die "The budgets of $BILLING cannot be read, so nothing that costs money was created."
    sleep 6
  done
  if ! grep -qx "$NAME" <<<"$budgets"; then
    gcloud --quiet billing budgets create --billing-account="$BILLING" --billing-project="$PROJECT" --display-name="$NAME" --budget-amount="$BUDGET" --calendar-period=month \
      --filter-projects="projects/$PROJECT" --credit-types-treatment=exclude-all-credits --threshold-rule=percent=0.5 --threshold-rule=percent=0.8 --threshold-rule=percent=0.95
  fi

  say "Network: the web for everybody, SSH only through Google's sign-in (IAP)"
  there compute networks describe "$NAME" || g compute networks create "$NAME" --subnet-mode=custom
  there compute networks subnets describe "$NAME" --region "$REGION" || g compute networks subnets create "$NAME" --network "$NAME" --region "$REGION" --range 10.10.0.0/24
  there compute firewall-rules describe "$NAME-web" || g compute firewall-rules create "$NAME-web" --network "$NAME" --allow tcp:80,tcp:443 --source-ranges 0.0.0.0/0 --target-tags "$NAME"
  there compute firewall-rules describe "$NAME-ssh" || g compute firewall-rules create "$NAME-ssh" --network "$NAME" --allow tcp:22 --source-ranges 35.235.240.0/20 --target-tags "$NAME"
  there compute addresses describe "$NAME" --region "$REGION" || g compute addresses create "$NAME" --region "$REGION"

  say "VM $MACHINE in $ZONE, until $STOP_AT"
  there compute instances describe "$NAME" --zone "$ZONE" || g compute instances create "$NAME" --zone "$ZONE" --machine-type "$MACHINE" \
    --image-family debian-13 --image-project debian-cloud --boot-disk-size 30GB --boot-disk-type pd-balanced --no-boot-disk-auto-delete \
    --network-interface "subnet=$NAME,address=$NAME,network-tier=PREMIUM" --tags "$NAME" --labels "app=$NAME" \
    --no-service-account --no-scopes --metadata enable-oslogin=TRUE,block-project-ssh-keys=TRUE --metadata-from-file startup-script=deploy/gcp/startup.sh \
    --shielded-secure-boot --shielded-vtpm --shielded-integrity-monitoring --maintenance-policy MIGRATE --restart-on-failure \
    --termination-time "$STOP_AT" --instance-termination-action STOP
  stops
  echo "Next: $0 password, then $0 deploy. The game will be at https://$(host)"
}

password() {
  local f="$SETTINGS/password"
  [ -f "$f" ] || (umask 077 && openssl rand -base64 18 >"$f") # or write your own into it before
  local hash
  hash=$(uv run --quiet car-game password <"$f")
  installed
  printf '%s\n' "$hash" | remote "sudo install -m 0400 -o 10001 -g 10001 /dev/stdin /srv/apex-rc/password && if sudo docker ps -q --filter name=apex-rc-game | grep -q .; then sudo docker restart apex-rc-game-1 >/dev/null; fi"
  echo "The password is in $f. Everybody who was signed in has to sign in again."
}

installed() { # Docker is there about a minute after the first start
  for _ in $(seq 30); do remote "test -f /srv/apex-rc/.installed" 2>/dev/null && return; sleep 5; done
  die "The VM is not ready. See: $0 ssh 'sudo journalctl -u google-startup-scripts'"
}

updater() { remote "sudo install -m 0755 /dev/stdin /srv/apex-rc/update.sh" <deploy/gcp/update.sh; }

deploy() { # [commit] [--now]
  local commit=HEAD now='' x
  for x in "$@"; do case $x in --now) now=--now ;; *) commit=$x ;; esac; done
  commit=$(git rev-parse "$commit")
  installed
  say "$commit at https://$(host)"
  updater
  remote "sudo env APEX_HOST=$(host) APEX_REPOSITORY=$REPOSITORY /srv/apex-rc/update.sh $commit $now"
  answers
}

back() { # [--now]
  case ${1:-} in '' | --now) ;; *) die "back, or back --now" ;; esac
  remote "sudo /srv/apex-rc/update.sh back ${1:-}"
  answers
}

answers() {
  for _ in $(seq 60); do curl -fsS -m 5 "https://$(host)/v1/ready" 2>/dev/null && echo && return; sleep 2; done
  die "The containers run, but https://$(host) does not answer."
}

auto() { # what it did: apex.sh ssh "sudo journalctl -u apex-rc-update"
  case ${1:-} in on | off) ;; *) die "auto on, or auto off" ;; esac
  installed
  updater
  remote "sudo /srv/apex-rc/update.sh $1"
}

measure() { # [commit] [rounds] [minutes]. It goes on when this computer is gone
  local commit rounds=${2:-3} minutes=${3:-10}
  commit=$(git rev-parse "${1:-HEAD}")
  installed
  remote "sudo install -m 0755 /dev/stdin /srv/apex-rc/measure.sh" <deploy/gcp/measure.sh
  # measure.sh ends itself long before RuntimeMaxSec, also after waiting for an update. That is only for a script that hangs
  remote "sudo systemd-run --collect --unit apex-rc-measure --property RuntimeMaxSec=$((95 + rounds * (minutes + 5)))min --property CPUWeight=20 --setenv APEX_REPOSITORY=$REPOSITORY /srv/apex-rc/measure.sh $commit $rounds $minutes"
  echo "To look: deploy/gcp/apex.sh measured. To end it: deploy/gcp/apex.sh ssh 'sudo systemctl stop apex-rc-measure'"
}

measured() { # [folder]
  local to=${1:-$SETTINGS/measured}
  mkdir -p "$to"
  remote "sudo journalctl -u apex-rc-measure -o cat -n 60 --no-pager; systemctl is-active apex-rc-measure || true"
  remote "sudo tar -C /srv/apex-rc/measured --exclude ./source -cz ." | tar -xz -C "$to"
  echo "Results: $to"
}

status() {
  echo "https://$(host)"
  echo "VM, configured end, action, end as Compute Engine has set it: $(stops)"
  curl -sS -m 5 "https://$(host)/v1/ready" || true
  echo
  remote "uptime; df -h / | tail -1; sudo du -sh /srv/apex-rc/data; sudo docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}'; sudo docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.NetIO}}'"
}

export_() {
  local to
  to="${1:-$SETTINGS/exports}/apex-rc-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
  mkdir -p "$(dirname "$to")"
  remote "sudo docker exec apex-rc-game-1 car-game backup" >"$to.part"
  tar -tzf "$to.part" records.sqlite >/dev/null || die "The export is not complete: $to.part"
  mv "$to.part" "$to"
  echo "$to: $(tar -tzf "$to" | grep -c '^replays/') recorded laps, $(wc -c <"$to" | tr -d ' ') bytes"
}

cleanup() {
  ours
  g compute instances list --format='table(name,zone,status)'; g compute disks list --format='table(name,zone,sizeGb)'; g compute addresses list --format='table(name,address,status)'
  ls "$SETTINGS/exports"/*.tar.gz 2>/dev/null || echo "There is NO export in $SETTINGS/exports."
  echo "This deletes the VM $NAME, its disk with all laps, the address and the network in $PROJECT. It cannot be undone."
  read -r -p "Type the name of the project to do it: " answer
  [ "$answer" = "$PROJECT" ] || die "Nothing was deleted."
  g compute instances delete "$NAME" --zone "$ZONE" --delete-disks=all
  g compute addresses delete "$NAME" --region "$REGION"
  g compute firewall-rules delete "$NAME-web" "$NAME-ssh"
  g compute networks subnets delete "$NAME" --region "$REGION"
  g compute networks delete "$NAME"
  echo "Nothing is left that costs money. The empty project: gcloud projects delete $PROJECT"
}

what=${1:-}; [ $# -gt 0 ] && shift
case $what in
  create) create ;;
  password | deploy | back | auto | measure | measured | status | cleanup) ours; "$what" "$@" ;;
  export) ours; export_ "$@" ;;
  session) ours; remote "sudo docker exec apex-rc-game-1 car-game session --minutes ${1:-120}" ;;
  ssh) ours; if [ $# -gt 0 ]; then remote "$*"; else g compute ssh "$NAME" --zone "$ZONE" --tunnel-through-iap; fi ;;
  stop) ours; g compute instances stop "$NAME" --zone "$ZONE" ;;
  start) ours; g compute instances start "$NAME" --zone "$ZONE"; stops ;;
  *) sed -n '2,10s/^# \{0,1\}//p' "$0"; exit 1 ;;
esac
