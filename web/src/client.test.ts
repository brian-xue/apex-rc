import assert from "node:assert/strict";
import { test } from "node:test";
import { STANDARD_PAD, padSteer, pedal, shaped } from "./input.ts";
import { gap, lapTime } from "./format.ts";
import { BEHIND_MS, Timeline, Trace, turn } from "./timeline.ts";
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
