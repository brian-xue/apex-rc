import assert from "node:assert/strict";
import { test } from "node:test";
import { byTime, profile, sectors } from "./compare.ts";
import { Trace } from "./timeline.ts";
import type { Course, Recording } from "./types.ts";

/** ``speed`` m/s along a straight road of 100 m. */
function lap(speed: number, change: (c: Record<string, number[]>) => void = () => {}) {
  const n = Math.round(100 / speed / 0.01) + 2, k = [...Array(n).keys()], zero = k.map(() => 0);
  const columns: Record<string, number[]> = { x: k.map((i) => i * 0.01 * speed), y: zero, yaw: zero, steer: k.map((i) => i / n), speed: k.map(() => speed), accel: zero, station: k.map((i) => i * 0.01 * speed), flags: k.map(() => 3) };
  change(columns);
  return new Trace({ v: 1, dt: 0.01, meta: {}, columns } as unknown as Recording);
}
const course = { length: 100, gates: [[0], [30], [60], [100]], splits: [1, 3] } as unknown as Course;

test("times are compared at the same place", () => {
  const a = profile(lap(10), 100, 100), b = profile(lap(8), 100, 100);
  assert.ok(Math.abs(a.t[50]! - 5) < 1e-6);
  assert.ok(Math.abs(b.t[50]! - a.t[50]! - 1.25) < 1e-6);
  assert.equal(a.speed[70], 10);
});
test("driving back does not count, and a jump leaves a hole", () => {
  const back = profile(lap(10, (c) => { for (let i = 400; i < 500; i++) c.station[i] = 40 - (i - 400) * 0.02; }), 100, 100);
  assert.ok(back.t[39]! < 4 && back.t[60]! > 5.9);
  const jump = profile(lap(10, (c) => { for (let i = 300; i < c.station.length; i++) c.station[i] += 20; }), 100, 100);
  assert.equal(jump.t[40], null);
  assert.ok(jump.t[60] != null);
});
test("a lap that ends early has no values beyond", () => {
  const p = profile(lap(10, (c) => { for (const k in c) c[k].length = 500; }), 100, 100);
  assert.ok(p.t[49] != null && p.t[51] == null && p.speed[80] == null);
});
test("sectors", () => {
  const s = sectors(course, [profile(lap(10), 100, 100), profile(lap(8), 100, 100)]);
  assert.equal(s.length, 2);
  assert.ok(Math.abs(s[0].time[0]! - 3) < 0.02 && Math.abs(s[1].time[1]! - 8.75) < 0.02);
  assert.deepEqual(s[1].top, [10, 8]);
});
test("against time, a shorter lap ends earlier", () => {
  const a = byTime(lap(10), 12.5, 100), b = byTime(lap(8), 12.5, 100);
  assert.equal(a.speed[40], 10);
  assert.equal(a.speed[90], null);
  assert.ok(b.speed[99] != null);
});
