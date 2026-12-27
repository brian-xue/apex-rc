import assert from "node:assert/strict";
import { test } from "node:test";
import { mix } from "./audio.ts";
import { padSteer, pedal } from "./input.ts";
import { moved, profile, wrong, type Found } from "./learn.ts";

const buttons = (...v: number[]) => v.map((value) => ({ value, pressed: value > 0.5, touched: false }));

test("an RC transmitter with one trigger channel is learned from what moves", () => {
  // wheel on channel 2 (inverted, off centre), trigger on channel 0: throttle up, brake down
  const rest = { axes: [0.02, 0, 0.1, -1], buttons: [] }, found: Found = {};
  found.left = moved(rest, { ...rest, axes: [0.03, 0, 0.85, -1] }, "axes")!;
  assert.deepEqual(found.left, { index: 2, from: 0.1, to: 0.85 });
  assert.equal(wrong("right", moved(rest, { ...rest, axes: [0, 0, 0.9, -1] }, "axes")!, found), "That is still to the left");
  assert.equal(wrong("right", moved(rest, { ...rest, axes: [0, 0.9, 0.1, -1] }, "axes")!, found), "That is another stick than before");
  found.right = moved(rest, { ...rest, axes: [0.02, 0, -0.7, -1] }, "axes")!;
  assert.equal(wrong("right", found.right, found), null);
  found.throttle = moved(rest, { ...rest, axes: [0.95, 0, 0.6, -1] }, "any", [2])!;
  assert.equal(wrong("brake", found.throttle, found), "That is the throttle");
  found.brake = moved(rest, { ...rest, axes: [-0.8, 0, 0.1, -1] }, "any", [2])!;
  assert.equal(wrong("brake", found.brake, found), null);
  const p = profile(found), pad = (axes: number[]) => ({ axes, buttons: [] });
  assert.equal(padSteer(0.85, p), 1);
  assert.equal(padSteer(-0.7, p), -1);
  assert.equal(padSteer(0.1, p), 0);
  assert.equal(pedal(p.throttle, pad([0.95])), 1);
  assert.equal(pedal(p.brake, pad([0.95])), 0);
  assert.equal(pedal(p.brake, pad([-0.8])), 1);
  assert.equal(pedal(p.throttle, pad([0.02])), 0);
  assert.equal(p.reverse, -1);
});
test("a trigger that is both button and axis counts as a button", () => {
  assert.deepEqual(moved({ axes: [0, -1], buttons: [0, 0] }, { axes: [0, 1], buttons: [0, 1] }), { button: 1 });
  assert.equal(moved({ axes: [0], buttons: [0] }, { axes: [0.2], buttons: [0.3] }), null);
  assert.equal(pedal({ button: 1 }, { axes: [], buttons: buttons(0, 1) }), 1);
});
test("sound follows the car", () => {
  const car = { v_mps: 8, slip_front: 0.02, slip_rear: 0.02, under: [0, 0, 0, 0], accel: 0 }, off = { throttle: 0 }, on = { throttle: 1 };
  assert.ok(mix(car, on).motor > mix(car, off).motor);
  assert.ok(mix(car, off).pitch > mix({ ...car, v_mps: 3 }, off).pitch);
  assert.equal(mix(car, off).squeal, 0);
  assert.ok(mix({ ...car, slip_rear: -0.5 }, off).squeal > 0.8);
  assert.equal(mix({ ...car, slip_rear: 0.5, under: [2, 2, 2, 2] }, off).squeal, 0); // no squeal on grass
  assert.equal(mix({ ...car, under: [3, 0, 3, 0] }, off).gravel, 0.5);
  const still = mix({ ...car, v_mps: 0, under: [3, 3, 3, 3] }, off);
  assert.equal(still.motor + still.gravel + still.roll + still.squeal, 0);
});
