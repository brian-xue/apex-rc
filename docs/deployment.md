# Playing from anywhere: one VM on Google Cloud

The simulation runs on one Compute Engine VM, the browser draws, exactly as on your own computer. A password keeps everybody else out. One player at a time.

```
browser ── HTTPS, WebSocket ──> Caddy (ports 80, 443) ──> car-game serve (no port to the outside) ──> simulation, 100 Hz
                                                                    └── /srv/apex-rc/data: database, replays, ghosts, courses
```

Everything is in `deploy/`: the image, the Compose file, Caddy's settings, and `gcp/apex.sh`, which does all of the steps below. The script works only in a Google Cloud project of its own, labelled `app=apex-rc`, and refuses every other one.

## Set it up

Needs `gcloud` (signed in), `uv` and a commit that is on GitHub.

```bash
APEX_PROJECT=<new project id> APEX_BILLING=<billing account> deploy/gcp/apex.sh create
```

Creates the project, the budget, the network, the address, and the VM with its end date. What is already there stays as it is.

```bash
deploy/gcp/apex.sh password
```

Makes a random password in `~/.config/apex-rc/password` and gives its hash to the server. To choose your own, write it into that file first (12 characters or more). Running it again ends all sessions.

```bash
deploy/gcp/apex.sh deploy
```

Builds the current commit on the VM and starts it. Run it again for every update; laps stay. The game is at `https://<address with dashes>.sslip.io`, a free name that leads to the address in it. For a domain of your own, point it at the address and set `APEX_HOST`.

| Later | |
| --- | --- |
| `apex.sh status` | address, end date, health, memory, disk |
| `apex.sh export` | all laps in one file, see [below](#before-the-end) |
| `apex.sh stop`, `apex.sh start` | the VM costs nothing while it is stopped, disk and address do. The address stays the same |
| `apex.sh ssh "sudo docker logs --tail 100 apex-rc-game-1"` | what the game says |
| `apex.sh cleanup` | deletes everything that costs money, after you have typed the project's name |

## Who gets in

`car-game play` answers only this computer, as always. `car-game serve` is for servers and does not start without both settings:

| | |
| --- | --- |
| `CAR_GAME_ORIGIN` | the only address the game answers to, such as `https://game.example.com`. `Host` must be its name and `Origin` must be exactly this, for the WebSocket and for everything that changes something; reading works without `Origin`, because browsers leave it out there |
| `CAR_GAME_PASSWORD_FILE` | the scrypt hash that `car-game password` makes. The password itself is never on the server |

Without a session there is nothing but the sign-in page and `GET /v1/ready`. A session is a signed cookie for 30 days: only over HTTPS, only for this host, invisible to scripts. After 10 wrong passwords in ten minutes, an address has to wait.

The game listens on port 8017 inside a network that only Caddy shares and that has no way to the internet. The containers cannot write to themselves and have no special rights. The firewall lets in ports 80 and 443; SSH works only through Google's Identity-Aware Proxy, for people with rights in the project. The VM has no service account, so nothing on it can act on Google Cloud. No secret is in the repository or in the image.

## When something fails

- A process that ends is started again by Docker, also after the VM restarts. If only the simulation has died, the service ends, too, for this reason. That takes a few seconds, and the page says so.
- A container that does not answer its health check for a minute is restarted by a timer (`apex-rc-watch`).
- If Google's hardware fails, the VM starts again on another machine. For maintenance it is moved while it runs, which can pause a race for a moment.
- Logs are kept to 50 MB per container and 200 MB for the system.
- A connection that is lost ends the race, as on your own computer. After 8 seconds at most the server takes a new one.

## The end

The VM has a fixed end: Compute Engine stops it at **2027-03-05 04:55 UTC, March 4, 11:55 pm in New York**. No program has to run for that. `apex.sh status` shows the time as Compute Engine has set it (`terminationTimestamp`). Starting the VM by hand after that time fails until the time is changed.

A stopped VM costs nothing, but its disk ($3.30 a month) and its reserved address ($0.011 an hour, $8 a month, more than while it runs) do. Only `cleanup` ends that.

### Before the end

A free trial account is closed when the trial ends, and Google then deletes the disk after 30 days. So get the laps while the VM runs, a few days before:

```bash
deploy/gcp/apex.sh export
```

This writes `~/.config/apex-rc/exports/apex-rc-<time>.tar.gz` with the database, all replays, ghosts and courses. To play on with them on your own computer, unpack it into an empty folder:

```bash
mkdir ~/apex-laps && tar -xzf <file> -C ~/apex-laps && CAR_GAME_HOME=~/apex-laps uv run car-game play
```

Then:

```bash
deploy/gcp/apex.sh cleanup
```

## Try it on your own computer

```bash
cp deploy/.env.example deploy/.env    # APEX_HOST=localhost, and two paths. The data folder must belong to user 10001 or be open to all
docker compose -f deploy/compose.yaml up -d --build
SESSION=session.txt node web/e2e/deployed.mjs https://localhost   # session.txt: docker exec apex-rc-game-1 car-game session
```

Caddy then uses a certificate of its own, which browsers warn about.
