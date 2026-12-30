# Playing from anywhere: one VM on Google Cloud

The simulation runs on one Compute Engine VM, the browser draws, exactly as on your own computer. A password keeps everybody else out. Two people can play at the same time, each alone in a race of their own.

```
browser ── HTTPS, WebSocket ──> Caddy (ports 80, 443) ──> car-game serve (no port to the outside) ──> simulation, 100 Hz
                                                                    ├── builder: courses and ghosts, with the time that is left
                                                                    ├── packer: writes laps, makes downloads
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

Builds the current commit on the VM and starts it. Run it again for every update; laps stay. It only goes on when the game says that nobody plays. If somebody does, or if the game gives no clear answer, nothing changes. With `--now` it does not ask, and a race ends. The very first time there is no game to ask. The game is at `https://<address with dashes>.sslip.io`, a free name that leads to the address in it. For a domain of your own, point it at the address and set `APEX_HOST`.

| Later | |
| --- | --- |
| `apex.sh status` | address, end date, health, memory, disk |
| `apex.sh export` | all laps in one file, see [below](#before-the-end) |
| `apex.sh back` | the version that ran before, see [the way back](#the-way-back) |
| `apex.sh stop`, `apex.sh start` | the VM costs nothing while it is stopped, disk and address cost [the same as before](#what-still-costs-money-then). The address stays the same |
| `apex.sh ssh "sudo docker logs --tail 100 apex-rc-game-1"` | what the game says |
| `apex.sh cleanup` | deletes everything that costs money, after you have typed the project's name |

### Updates by themselves

```bash
deploy/gcp/apex.sh auto on      # auto off ends it
```

From then on, whatever is merged into `main` is played a few minutes after its CI run has passed. Every five minutes the VM asks GitHub for the newest commit on `main` with a passed run, builds it, and starts it once nobody plays. GitHub gets no key to Google Cloud, and nothing new is open to the outside.

- **A race that is being driven is never interrupted.** The update is built and started only while nobody has a race open or is loading one. If somebody begins while the VM builds, the build stops, and the next try goes on from what is done. Somebody in the menu notices nothing but a few seconds without an answer.
- **Silence is not a yes.** Only when the game itself answers that nobody plays, something happens. When it is too slow, answers something else or not at all, the update waits and asks again five minutes later. So a game that is broken is not repaired by the next version on its own: that takes `apex.sh deploy --now` or `apex.sh back --now`.
- **A forgotten race does not hold it up.** One that has stood still for 10 minutes, paused or at its result, counts as left. Until an update has closed the game, whoever comes back can still go on with it. After that they read that a new version is coming, because the update relies on nobody playing.
- **It does not wait forever.** After 30 minutes nobody can begin a new race until the update is in. Whoever has one open can finish it, and retry. The page says why. An update that cannot be built, or a script that ends too early, locks nobody out for more than 15 minutes.
- If the new version does not come up, the one before comes back. Every version gets one turn: one that failed is not tried again, and neither is one that you have replaced with `apex.sh deploy`, until something newer passes.
- What it did: `apex.sh ssh "sudo journalctl -u apex-rc-update"`.

### The way back

```bash
deploy/gcp/apex.sh back         # --now does not ask whether somebody plays, and ends their race
```

Starts the version that ran before this one. Its image is still on the VM, so nothing is built, and it takes as long as a restart. Doing it twice brings the newer one back. The automatic update leaves what you have replaced alone, but the next version of `main` that passes CI comes as usual. To prevent that, use `apex.sh auto off` as well.

Laps stay in both directions as long as the database has the same version (`SCHEMA` in `backend/records/store.py`). If the previous image is gone, `apex.sh deploy <commit>` builds it again.

With automatic updates, whoever can push to `main` decides what runs on the VM. The VM still cannot act on Google Cloud, and its end date stays.

## Who gets in

`car-game play` answers only this computer, as always. `car-game serve` is for servers and does not start without both settings:

| | |
| --- | --- |
| `CAR_GAME_ORIGIN` | the only address the game answers to, such as `https://game.example.com`. `Host` must be its name and `Origin` must be exactly this, for the WebSocket and for everything that changes something; reading works without `Origin`, because browsers leave it out there |
| `CAR_GAME_PASSWORD_FILE` | the scrypt hash that `car-game password` makes. The password itself is never on the server |

Without a session there is nothing but the sign-in page and `GET /v1/ready`. A session is a signed cookie for 30 days: only over HTTPS, only for this host, invisible to scripts. After 10 wrong passwords in ten minutes, an address has to wait.

The game listens on port 8017 inside a network that only Caddy shares and that has no way to the internet. The containers cannot write to themselves and have no special rights. The firewall lets in ports 80 and 443; SSH works only through Google's Identity-Aware Proxy, for people with rights in the project. The VM has no service account, so nothing on it can act on Google Cloud. No secret is in the repository or in the image.

## When something fails

- If a simulation dies, only its own race is over. The service starts it again, and the page says so. After three deaths within five minutes it is left alone for five minutes, then for twice as long each time, up to an hour. Menu and records work all the time.
- If the builder dies, the simulation makes course and ghost itself. If the packer dies, it gets the lap again, or the service writes it. No race notices, and no lap is lost.
- A service that ends is started again by Docker, also after the VM restarts.
- A container that hangs is restarted by a timer (`apex-rc-watch`). With a frozen service, the game was back after 64 s; it can take up to two minutes.
- If Google's hardware fails, the VM starts again on another machine. For maintenance it is moved while it runs, which can pause a race for a moment.
- Logs are kept to 50 MB per container and 200 MB for the system.
- A connection that is lost ends the race, as on your own computer. After 8 seconds at most the server takes a new one.

## How it plays

Measured on 29 December 2026 from a Mac (M4, Chrome) in the eastern US, 5 GHz Wi-Fi, against the same game on that Mac alone. The Wi-Fi had good and bad minutes, so there are two columns for the VM. Each number is the median / the value that 95 % stay below, or 99 % where it says so.

| | On the Mac alone | VM, good minutes | VM, bad minutes |
| --- | --- | --- | --- |
| Key to picture (150 taps) | 42 / 50 ms | 62 / 71 ms | 63 / 131 ms |
| Retry to countdown (60 retries) | [95 % within 30 ms](../README.md) | 44 / 50 ms | |
| Round trip | 0.4 / 0.7 ms | 18 / 22 ms | 19 / 106 ms |
| States that come more than 15 ms late | 0 % | 0.7 % | 5 to 22 % |
| Longest silence in a race | 34 ms | 78 ms | 245 ms |
| States lost on the way | 1 of 3,893 | 0 of 5,004 | 0 of 5,094 |
| Pictures more than 5 ms off their time | 0 of 4,539 | 3 of 1,673 | 956 of 4,526 |
| Time error of the picture, 95 / 99 % | 0.17 / 0.19 ms | 0.16 / 0.19 ms | 17 / 78 ms |
| Work for one tick of 10 ms, median / 99 % | 0.6 / 1.4 ms | 1.3 / 2.3 ms | 1.3 / 2.7 ms |
| Tick later than planned, median / 99 % | 2.1 / 3.0 ms | 0.7 / 1.3 ms | 0.7 / 1.4 ms |

- **The VM keeps the pace.** A race takes 16 % of its two processors and 0.4 to 0.7 GB for the game, 1.1 to 1.5 GB in all. It sends 50 KB/s and receives 30 KB/s. A new ghost takes 5 to 11 s, on the Mac 1.5 s; after that it comes from the disk.
- **The road costs 20 ms.** That is the round trip. In good minutes the picture is as even as at home.
- **In bad minutes the picture stops for up to 0.1 s, several times a minute, sometimes longer.** That was the Wi-Fi between the Mac and its router: of 500 pings to the router and to the internet at the same time, 30 to the internet took more than 40 ms, and with 28 of these the router was slow, too. The Mac's radio serves AirDrop and Handoff at these times, and the first races on the server shook for that reason: [how that was found, and what helps](first-races.md). A cable avoids it. The page now lets the car go on as it did for up to 0.1 s. It could also draw later to hide such gaps, but it would have to wait 100 ms, and every key would feel that late.
- **A silence does not end the race.** The game on one computer pauses after 150 ms without input. That paused two of the first races over the internet, so `car-game serve` waits 400 ms (`--patience`). Until then the car does what it was told last.
- **The car is the same.** Six laps driven on the VM, computed again on the Mac from their commands, stay within 0.07 mm.

Measure it yourself, with the game free (`SESSION` is a file with the output of `apex.sh session`):

```bash
uv run python -m tools.measure_remote <address> --session session.txt     # round trip, late states, ticks, traffic
SESSION=session.txt node web/e2e/drive.mjs latency 150 <address>          # key to picture
SESSION=session.txt node web/e2e/jitter.mjs out.json --v 20 --url <address> && uv run python -m tools.jitter out.json
```

## What it costs

Prices for us-east4 from Google's price list (Cloud Billing API), read on 29 December 2026. The VM is a standard one on demand, without any discount.

| | Price | A month of 31 days | Until 5 March 2027 (65 days) |
| --- | --- | --- | --- |
| e2-standard-2: 2 processors, 8 GB | $0.0755 an hour | $56.15 | $118.03 |
| Disk, 30 GB balanced | $0.11 per GB and month | $3.30 | $7.07 |
| Public IPv4 address, VM running or stopped | $0.005 an hour | $3.72 | $7.82 |
| **Running all the time** | | **$63.17** | **$132.92** |
| Traffic to the player, $0.12 per GiB | 0.17 GiB, $0.02, for an hour of driving | $1.21 for 60 hours | |
| Logs | far below the 50 GiB a month that are free | $0 | $0 |

So about **$65 a month**. Even with somebody driving day and night, traffic would add $15. Stopping the VM while nobody plays saves its $0.0755 an hour, and nothing else.

### Alerts are not a limit

The budget `apex-rc` is $80 a month for this project alone. It counts before credits, so its mails at 50, 80 and 95 % come although the trial credit pays. It only sends mails, and [Google says so](https://docs.cloud.google.com/billing/docs/how-to/budgets): nothing is stopped at 100 %, and as costs are reported late, a mail can come late, too. Google's [spend caps](https://docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps), which do stop a service, do not exist for Compute Engine (as of 29 December 2026).

What limits the costs:

- the end date of the VM, for the largest part of them;
- `apex.sh cleanup`, for all of them;
- the free trial: as long as the billing account has not been upgraded, Google charges the credit and nothing else, and closes the account when the credit or the time runs out. After an upgrade, whatever the credit does not cover is charged to you.

## The end

The VM has a fixed end: Compute Engine stops it at **2027-03-05 04:55 UTC, March 4, 11:55 pm in New York**. No program has to run for that. `apex.sh status` shows the time as Compute Engine has set it (`terminationTimestamp`). Starting the VM by hand after that time fails until the time is changed.

### What still costs money then

| After the automatic stop | Price | A month of 31 days |
| --- | --- | --- |
| VM, traffic, logs | | $0 |
| Disk, 30 GB balanced | $0.11 per GB and month | $3.30 |
| Public IPv4 address, still with the stopped VM | $0.005 an hour | $3.72 |
| **Until `cleanup`** | $0.23 a day | **$7.02** |

Google counts a reserved address as in use while it belongs to a VM, [running or stopped](https://cloud.google.com/vpc/network-pricing), so stopping does not change its price. The higher price for unused addresses, $0.011 an hour in us-east4 or $8.18 a month, would only apply if the VM were deleted and the address kept. `cleanup` deletes both, and the disk.

### Before the end

When the trial ends, Google closes the billing account, stops everything and marks the data for deletion. Without an upgrade within 30 days, [it is gone for good](https://docs.cloud.google.com/free/docs/free-cloud-features#free-trial-ends). So get the laps while the VM runs, a few days before:

```bash
deploy/gcp/apex.sh export
```

This writes `~/.config/apex-rc/exports/apex-rc-<time>.tar.gz` with the database, all replays, ghosts and courses, also while somebody plays: every lap that has a recording in the database has it in the file. If that cannot be had, it says so and writes no export. To play on with them on your own computer, unpack it into an empty folder:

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
