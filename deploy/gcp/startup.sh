#!/bin/bash
# Runs as root at every start of the VM: installs Docker once, and keeps logs small. The game itself is started by Docker, see ../compose.yaml.
set -euo pipefail

if ! command -v docker >/dev/null; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -q
  apt-get install -yq ca-certificates curl git
  install -m 0755 -d /etc/apt/keyrings /etc/docker
  curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" >/etc/apt/sources.list.d/docker.list
  echo '{ "log-driver": "local", "log-opts": { "max-size": "10m", "max-file": "5" }, "live-restore": true }' >/etc/docker/daemon.json
  apt-get update -q
  apt-get install -yq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=200M\nMaxRetentionSec=1month\n' >/etc/systemd/journald.conf.d/apex-rc.conf
systemctl restart systemd-journald

# Docker starts a container again that has ended, but not one that hangs
cat >/etc/systemd/system/apex-rc-watch.service <<'EOF'
[Unit]
Description=Restart containers of the game that do not answer
After=docker.service
[Service]
Type=oneshot
ExecStart=/bin/sh -c 'docker ps -q --filter label=com.docker.compose.project=apex-rc --filter health=unhealthy | xargs -r docker restart'
EOF
cat >/etc/systemd/system/apex-rc-watch.timer <<'EOF'
[Timer]
OnBootSec=2min
OnUnitActiveSec=1min
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now apex-rc-watch.timer

# 10001 is the user inside the image
install -d -m 0755 /srv/apex-rc
install -d -m 0750 -o 10001 -g 10001 /srv/apex-rc/data
touch /srv/apex-rc/.installed
