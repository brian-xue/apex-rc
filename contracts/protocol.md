# Protocol, version 1

Everything is JSON. Positions are map metres, time is seconds or 10 ms ticks (tick 0 is GO), angles are radians counter-clockwise from +x, steering is positive to the left. `null` means that a value does not exist.

## HTTP

| Request | Answer |
| --- | --- |
| `GET /v1/ready` | `{"ready": true}` while a simulation process is up. Asked on the computer itself, also `playing`: whether a race is driven or prepared. One that has stood still for 10 minutes does not count |
| `GET /v1/catalog` | Tracks, directions, road conditions, opponents, controllers, policies, versions (`mpc` and `policy` say who computes the AI) |
| `GET /v1/tracks/{name}/preview` | Outline of a track for the menu |
| `POST /v1/attempts` | Prepares a race. Body: `mode` (`race`, `practice`, `personal`, `watch`), `track`, `direction`, `grip`, `handling`, `power` (share of the grip that a full pedal asks for), `keyboard` (`{"preset", "steering", "release", "throttle", "brake", "progressive"}`, see [keyboard handling](../docs/keyboard.md); without it, the standard), `device` (for the history), `opponent` (`{"level": …}` or `{"driver": {…}}`), `assist` (`{"mode": "off", "speed", "steering" or "coach", "pace": 0.5 to 1, "guides": […]}`, see [driving assistance](../docs/assistance.md); without it, off). Answer: `{"attempt", "status": "preparing"}`. 409, and nothing changes, while another window has a race: see [one window at a time](#one-window-at-a-time) |
| `GET /v1/attempts/{id}` | `preparing` with a `text`, `failed` with a `text`, or `ready` with the ids of course and ghost, the start, the personal best and, with assistance, the recommended line (`guide`: `points` `[x, y, …]` every `step` metres, `length`) |
| `GET /v1/assets/{courses\|ghosts\|replays}/{id}` | gzip'd JSON that never changes |
| `GET /v1/results`, `DELETE /v1/results/{replay}` | The newest laps (`limit`, 200 without it), or with `bests=true` every personal best, however old; forget a lap |
| `GET /v1/best` | `{"best": {"lap_time", "replay", "splits", "driven_at"}}` or `null`: the fastest lap that a lap driven now would be ranked against. Query: `track`, `direction`, `grip`, `handling`, `assist` (the mode), `pace` (counts with `speed` only). Laps from other versions of the physics, the rules or the course do not count |
| `GET /v1/results/{replay}/telemetry` | A zip: 50 ms rows and a description in the telemetry format of the research project, and all 10 ms rows |

The service answers only to its own page: `Host` must be this computer and `Origin`, if there is one, must be the service itself.

[Deployed](../docs/deployment.md), `Host` must be the public name, and everything but `/login` and `GET /v1/ready` needs a session: without one, 401, or for a page the way to `/login`. `POST`, `DELETE` and the WebSocket must name the page in `Origin`. `GET /v1/ready` answers 503 until the game has come up.

### Who has a place

Two windows can race at the same time, each alone and in a simulation of its own. A window names itself with the header `X-Window`, any text of its own up to 64 characters. A place belongs to it from its `POST /v1/attempts` until it leaves the race:

- While it loads the race, it asks for `GET /v1/attempts/{id}` again and again. When it has not asked for 3 s, or has not connected 10 s after `ready`, the race is given up. Until then it may order another race, which replaces the first.
- While it is connected, in a race, paused or looking at the result, nobody else gets this place. Only when nothing has moved for 10 minutes, and no other place is free, the next order takes it, and the old connection is closed with code 4408.
- A race that has failed, or that is only watched and is ready, belongs to nobody.

When all places are taken, everybody else, also a request without the header, gets 409 after waiting 1 s for somebody to leave. It waits longer while the simulation of a place is just coming back. A window that has a place gets no second one: it waits up to 10 s for its own, in case its last connection broke and that has not been noticed yet.

An order gets 503 with a sentence for the player when an update is about to be installed, or when the simulation has died too often and is left alone for a while.

While an update has closed the game, a race goes on as long as its place is held by the rules above. Once that time is over, nothing brings it back: asking for it again does not hold the place any more, a new connection is refused with 4408, and so is `start`, `resume`, `restart` or `suspend` on an old one. The reason is the sentence for the player.

## WebSocket `/v1/live`

One connection for each race. A second one is closed with code 4409. `/v1/live?attempt={id}` connects only to this race, and is closed with code 4410 when there has been another one since. Without `attempt`, it gets the first place that has no connection, which is only good for tools that are alone.

To the service:

```json
{"v": 1, "type": "input", "attempt": "a7", "seq": 92, "steer": 0.24, "throttle": 0.32, "brake": 0, "gear": "F", "keys": "st"}
```

`steer` is -1 (right) to 1 (left), the pedals are 0 to 1, `gear` is `F` or `R`. `keys` names what comes from keys, not from an axis: `s` steering, `t` throttle, `b` brake. Only that follows the `keyboard` settings; without `keys`, nothing does. The newest input counts; a key pressed and released between two ticks still counts for one tick. Only changes count as pressed: send each one at once, and repeat what is held at least every 100 ms. A repeat never makes a press longer. Inputs of an old attempt or with an old `seq` are ignored. After 150 ms without input the run is suspended, on a deployed game after 400 ms (`car-game serve --patience`).

`{"type": "start"}`, `{"type": "restart", "key": "r1"}`, `{"type": "suspend", "reason": "focus"}`, `{"type": "resume"}`, `{"type": "leave"}`. The same `key` twice is one restart.

From the service:

- `state`, once per tick: the car (`x`, `y`, `yaw`, `delta`, `v_mps`, `slip`, …), `phase` (`countdown`, `driving`, `ended`), `tick` (negative before GO; 0, the start itself, is the last one of the countdown), `ack` (last input used), `gap` to the ghost at the same place on the road (negative: ahead) or `null`, `gear` that is in (`F` or `R`; the one asked for waits until the car hardly moves), `station_m`, `sector`, `valid`. If the client is slow, older states are dropped, never events.
- With driving assistance, every `state` has an `assist`, renewed every 5 ticks:

  | | |
  | --- | --- |
  | `steering`, `pedals` | whose they are now: `you` or `ai` |
  | `gear` | the same as `gear` of the `state` |
  | `state` | `driving`, `off` (the road), `spin`, `lost` (looks the wrong way), `blocked` (a wall is in the way), `backwards`, `failed` (then no advice follows) |
  | `s` | place on the recommended line, metres from its start |
  | `speed`, `steer`, `pedal` | what is right here: m/s, wheel angle, -1 (full brake) to 1 (full throttle) |
  | `action` | the same for a key: `go`, `hold`, `coast`, `brake` |
  | `brake_in` | metres to the next braking point, or `null` |
  | `zones` | `[[from, to, "go"], …]`: what to do on the next 30 m of the line, from the speed the car has |
  | `corner` | the next one: `distance`, `side`, `kind` (`hairpin`, `tight`, `medium`, `fast`), `speed`; or `null` |
  | `ai_pedal` | what the AI does with the pedals, while it has them |
- `event`, in order: `split`, `lap`, `invalid` (`off_track`, `missed_checkpoint`, `suspended`), `suspended`, `held`, `resumed`, `end` (`finished`, `wall`, `fault`), `died` (the simulation has stopped, `reason` is a sentence for the player).
- `restarted` with the new attempt id, and `saved` with the replay id and whether the lap is a new personal best (`best`, and then `record` as in `/v1/best`).

## Recordings

`{"v": 1, "dt": 0.01, "meta": {…}, "columns": {"x": [...], …}}`: one value per tick, the first at GO. `under` packs the materials below the four tires, two bits each (0 asphalt, 1 curb, 2 grass, 3 gravel). `flags`: 1 valid, 2 position fit for comparison, 4 reverse, 8 the controller's solver failed. `cmd_steer` and `cmd_accel` are what the car was told, whoever told it, so a lap with assistance can be driven again from them, too. `meta.assist` says how it was assisted: `mode`, `pace`, `guides`, `line`, `version`; `null` without.
