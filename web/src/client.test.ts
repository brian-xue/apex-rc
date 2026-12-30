import assert from "node:assert/strict";
import { test } from "node:test";
import { STANDARD_PAD, padSteer, pedal, shaped } from "./input.ts";
import { gap, lapTime } from "./format.ts";
import { AHEAD, BEHIND_MS, FrameClock, Timeline, Trace, turn } from "./timeline.ts";
import type { Recording, StateMessage } from "./types.ts";

const state = (tick: number, x: number, yaw = 0) => ({ type: "state", tick, x, y: 0, yaw, delta: 0, v_mps: 8, phase: "driving" }) as unknown as StateMessage;

test("poses are interpolated 15 ms in the past and never run ahead", () => {
  const t = new Timeline();
  for (let k = 0; k < 20; k++) t.add(state(k, k), 1000 + 10 * k + (k % 3)); // arrivals jitter by up to 2 ms
  assert.equal(t.tick(1000 + 100 + BEHIND_MS), 10);
  assert.ok(Math.abs(t.at(10.25)!.x - 10.25) < 1e-9);
  assert.equal(t.tick(5000), 19);
  assert.equal(t.at(19)!.x, 19);
});
/** A car in a bend at 8 m/s, as the simulation tells it. */
const bend = (tick: number) => { const r = 1.6, v = 8, a = (r * tick) / 100; return { ...state(tick, (v / r) * Math.sin(a)), y: (v / r) * (1 - Math.cos(a)), yaw: a, yaw_rate: r, slip: 0, v_mps: v } as StateMessage; };
test("when states are late, the car goes on as it did, and not for long", () => {
  const t = new Timeline();
  for (let k = 0; k <= 20; k++) t.add(bend(k), 1000 + 10 * k);
  const silent = (ms: number) => t.tick(1200 + BEHIND_MS + ms, AHEAD), off = (tick: number) => { const a = t.at(tick)!, b = bend(tick); return Math.hypot(a.x - b.x, a.y - b.y); };
  assert.equal(silent(90), 29);
  assert.ok(off(29) < 0.01 && Math.abs(t.at(29)!.yaw - bend(29).yaw) < 1e-9, `${off(29)}`);
  assert.ok(Math.hypot(t.at(29)!.x - bend(20).x, t.at(29)!.y - bend(20).y) > 0.6); // it did not stand still
  assert.equal(silent(5000), 20 + AHEAD); // the connection is gone: it stops
  assert.deepEqual(t.at(500), t.at(20 + AHEAD));
  assert.equal(t.tick(5000), 20); // where no more states are to come, it stays at the last one
});
test("as long as states arrive in time, nothing is guessed", () => {
  const t = new Timeline();
  let last = -Infinity;
  for (let k = 0; k <= 300; k++) {
    t.add(bend(k), 1000 + 10 * k + (k % 5) * 2);
    for (const now of [1000 + 10 * k + 8.1, 1000 + 10 * k + 9.9]) {
      const with_ = t.tick(now, AHEAD);
      assert.equal(with_, t.tick(now));
      assert.ok(with_ <= k && with_ >= last);
      last = with_;
    }
  }
});
test("old and repeated states are ignored", () => {
  const t = new Timeline();
  t.add(state(5, 5), 50); t.add(state(4, 99), 51); t.add(state(5, 99), 52);
  assert.equal(t.at(5)!.x, 5);
});
test("heading turns the short way round", () => {
  assert.ok(Math.abs(turn(6.2, 0.1) - 0.1832) < 1e-3);
  const t = new Timeline();
  t.add(state(0, 0, 6.2), 0); t.add(state(1, 1, 0.1), 10);
  assert.ok(Math.abs(t.at(0.5)!.yaw - 6.2916) < 1e-3);
});
/** Frame times as Chrome on a Mac gives them: even on the display, up to 1 ms off in the page. -> the clock's error against the display after a second, [ms] from picture to picture */
function errors(shown: number[]) {
  const c = new FrameClock(), out = shown.map((t, i) => c.next(t + [0, 0, -0.9, 0.9, 0, 0.3, -0.6][i % 7]) - t);
  return { out, late: Math.max(...out.slice(60).map(Math.abs)), rough: Math.max(...out.slice(60).map((e, i) => Math.abs(e - out[59 + i]))) };
}
const at = (hz: number, n: number, from = 1000) => Array.from({ length: n }, (_, i) => from + (i * 1000) / hz);
test("pictures are drawn for even times, whatever the browser says", () => {
  for (const hz of [30, 60, 75, 120, 144]) {
    const { late, rough } = errors(at(hz, 600));
    assert.ok(rough < 0.15 && late < 0.5, `${hz} Hz: ${rough}, ${late}`);
  }
});
test("a picture that was left out moves the clock two steps, a break starts it anew", () => {
  const { rough } = errors(at(60, 600).filter((_, i) => i % 97));
  assert.ok(rough < 0.15, `${rough}`);
  const c = new FrameClock();
  for (const t of at(60, 100)) c.next(t);
  assert.equal(c.next(9000), 9000);
});
test("the clock follows a display that changes its pace", () => {
  for (const [a, b] of [[60, 120], [120, 60], [60, 50]]) {
    const first = at(a, 200), { out } = errors([...first, ...at(b, 400, first[199] + 1000 / b)]);
    assert.ok(out.slice(205).every((e) => Math.abs(e) < 1000 / b / 2) && out.slice(400).every((e) => Math.abs(e) < 0.5), `${a} to ${b} Hz`);
  }
});
/** Frame times of a display that is noisy, leaves pictures out, changes its pace, stops for a while, or gives the same time twice. The same ones for the same seed. */
function* wild(seed: number, n: number, { noise = 0, left = 0, pace = 0, stop = 0, twice = 0 }) {
  const chance = () => (seed = (seed * 48271) % 2147483647) / 2147483647, rates = [30, 50, 60, 75, 90, 120, 144, 240], rate = () => rates[Math.floor(chance() * rates.length)];
  for (let i = 0, hz = rate(), t = 1000, last = 0; i < n; i++) {
    if (chance() < pace) hz = rate();
    t += (1000 / hz) * (chance() < left ? 2 + Math.floor(3 * chance()) : 1) + (chance() < stop ? 100 + 500 * chance() : 0);
    yield (last = chance() < twice ? last || t : Math.max(last, t + noise * (chance() - 0.5)));
  }
}
test("the clock never goes back, whatever the frame times are", () => {
  const all = { noise: 12, left: 0.1, pace: 0.02, stop: 0.003, twice: 0.05 };
  for (const [name, how] of Object.entries({ noise: { noise: 3 }, left: { left: 0.1 }, pace: { noise: 2, pace: 0.02 }, stop: { noise: 2, stop: 0.01 }, twice: { noise: 2, twice: 0.05 }, all })) for (let seed = 1; seed <= 60; seed++) {
    const c = new FrameClock();
    let last = 0;
    for (const t of wild(seed, 1000, how)) {
      const now = c.next(t);
      assert.ok(now >= last, `${name}, seed ${seed}: ${last} to ${now}`);
      last = now;
    }
  }
});
test("where the clock is ahead, it waits for the frame times and goes on evenly", () => {
  const c = new FrameClock(), first = at(60, 100), end = first[99];
  for (const t of first) c.next(t);
  const ahead = c.next(end + 12); // much too early
  assert.ok(ahead > end + 15);
  assert.equal(c.next(end + 13), ahead); // it was at end + 13 before
  const later = at(60, 200, end + 40).map((t) => c.next(t) - t);
  assert.ok(later.every((e, i) => Math.abs(e) < (i < 60 ? 1000 / 120 : 0.05)), `${later}`); // back at the pace of the display within a second
  const again = new FrameClock(); // a game starts with the time of the script, and the first picture has the frame time before it
  assert.deepEqual([again.next(1016), again.next(1012)], [1016, 1016]);
  assert.ok(again.next(1029) > 1016);
});
test("a recording is sampled between ticks and holds its ends", () => {
  const c = { x: [0, 1, 2], y: [0, 0, 0], yaw: [0, 0, 0], steer: [0, 0, 0] };
  const t = new Trace({ v: 1, dt: 0.01, meta: {}, columns: c } as unknown as Recording);
  assert.ok(Math.abs(t.pose(0.015).x - 1.5) < 1e-9);
  assert.equal(t.pose(-1).x, 0);
  assert.equal(t.pose(9).x, 2);
});
test("dead zone, curve and calibration", () => {
  assert.equal(shaped(0.05, 0.06, 1.6), 0);
  assert.equal(shaped(-1, 0.06, 1.6), -1);
  assert.equal(padSteer(-1, STANDARD_PAD), 1); // stick left is positive
  const worn = { ...STANDARD_PAD, steer: { index: 0, left: 0.9, center: 0.1, right: -0.5 } }; // inverted and off centre
  assert.equal(padSteer(0.1, worn), 0);
  assert.equal(padSteer(0.9, worn), 1);
  assert.equal(padSteer(-0.5, worn), -1);
  assert.equal(pedal({ index: 1, from: 1, to: -1 }, { axes: [0, -1], buttons: [] }), 1);
  assert.equal(pedal({ index: 1, from: 1, to: -1 }, { axes: [0, 1], buttons: [] }), 0);
});
test("times and gaps", () => {
  assert.equal(lapTime(60.3127), "1:00.313");
  assert.equal(lapTime(12.34375), "12.344");
  assert.equal(gap(-0.34), "−0.340");
});
