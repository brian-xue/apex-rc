#!/bin/bash
# Short other work as on the server: what Docker does for a health check in the game's container, and programs beside it. Every one to three seconds, in random order
while docker inspect apex-measure >/dev/null 2>&1; do
  case $((RANDOM % 3)) in
    0) docker exec apex-measure bash -c 'exec 3<>/dev/tcp/127.0.0.1/8017 && printf "GET /v1/ready HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n" >&3 && read -r -t 4 -u 3 _ code _' ;;
    1) docker exec apex-measure python -c 'import json, asyncio' ;;
    2) systemd-run -q --wait python3 -c 'import time
t = time.process_time()
while time.process_time() < t + 0.09: pass' ;;
  esac >/dev/null 2>&1
  sleep $((1 + RANDOM % 2)).$((RANDOM % 10))
done
