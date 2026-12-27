import assert from "node:assert/strict";
import { test } from "node:test";
import { BrakeBeep, CueBoard, GUIDES, HELP, KeyHint, SpeedHint, cue, helpLabel } from "./help.ts";
import type { AssistView } from "./types.ts";

const view = (o: Partial<AssistView> = {}): AssistView => ({ state: "driving", steering: "you", pedals: "you", s: 0, speed: 6, steer: 0, pedal: 0, action: "hold", brake_in: null, zones: [], corner: null, ...o });
const keys = { reverse: "X" }, corner = { distance: 5, side: "left" as const, kind: "tight", speed: 3 };

test("a steering key lights up for a clear difference and stays until it is nearly gone", () => {
  const k = new KeyHint();
  assert.equal(k.next(0, 0.05, 0, 3), 0);
  assert.equal(k.next(100, 0.09, 0, 3), 1);
  assert.equal(k.next(200, 0.09, 0.06, 3), 1); // 0.03 to go
  assert.equal(k.next(300, 0.09, 0.08, 3), 0);
  assert.equal(k.next(400, -0.2, 0, 3), -1);
  assert.equal(k.next(420, 0.2, 0, 3), -1); // too soon for a new opinion
  assert.equal(k.next(500, 0.2, 0, 3), 1);
});
test("at speed, small steering angles matter", () => {
  assert.equal(new KeyHint().next(0, 0.04, 0, 3), 0);
  assert.equal(new KeyHint().next(0, 0.04, 0, 9), 1);
});
test("noise around the limit does not make the key flicker", () => {
  const k = new KeyHint();
  let changes = 0, was = 0;
  for (let i = 0; i < 600; i++) { // ten seconds of frames
    const now = k.next(i * 16.7, 0.07 + 0.015 * Math.sin(i * 1.7), 0, 4);
    changes += +(now !== was);
    was = now;
  }
  assert.ok(changes <= 1, `${changes} changes`);
});
test("the speed to aim for is readable", () => {
  const s = new SpeedHint();
  let numbers = 0, was = -1;
  for (let i = 0; i < 600; i++) {
    const { kmh } = s.next(i * 16.7, 5, 5 + i / 100);
    numbers += +(kmh !== was);
    was = kmh;
  }
  assert.ok(numbers <= 51, `${numbers} numbers in ten seconds`);
  assert.equal(new SpeedHint().next(0, 7, 5).verdict, "slower");
  assert.equal(new SpeedHint().next(0, 5.1, 5).verdict, "right");
  assert.equal(new SpeedHint().next(0, 3, 5).verdict, "faster");
});
test("one beep for every braking point, before it", () => {
  const b = new BrakeBeep(), at = (brake_in: number | null, o = {}) => b.next(view({ brake_in, ...o }), 6);
  assert.deepEqual([12, 6, 3, 1.1, 0.8, 0, 0, null].map((d) => at(d)), [false, false, false, true, false, false, false, false]);
  assert.deepEqual([2, 1].map((d) => at(d)), [false, true]);
  assert.equal(at(1), false);
  assert.equal(at(null, { state: "spin" }), false);
});
test("the most urgent thing is said, and only one", () => {
  assert.equal(cue(view(), 5, keys), null);
  assert.equal(cue(view({ corner: { ...corner, distance: 40 } }), 5, keys), null);
  const c = cue(view({ corner }), 5, keys)!;
  assert.deepEqual([c.kind, c.text, c.detail, c.side], ["corner", "Tight left", "11 km/h", "left"]);
  assert.equal(cue(view({ corner, brake_in: 0.5 }), 5, keys)!.text, "Brake");
  assert.equal(cue(view({ corner, brake_in: 0.5, pedals: "ai" }), 5, keys)!.kind, "corner"); // the AI brakes: nothing to do
  assert.equal(cue(view({ corner, brake_in: 0.5, state: "spin" }), 5, keys)!.text, "Spin");
  assert.match(cue(view({ state: "blocked" }), 0, keys)!.detail, /X/);
  assert.equal(cue({ steering: "you", pedals: "you", state: "failed" }, 5, keys)!.detail, "You have all the controls");
});
test("a cue stays long enough to be read, but braking does not wait", () => {
  const b = new CueBoard(), c = cue(view({ corner }), 5, keys)!;
  assert.equal(b.next(0, c)!.text, "Tight left");
  assert.equal(b.next(100, null)!.text, "Tight left");
  assert.equal(b.next(120, cue(view({ corner, brake_in: 0 }), 5, keys))!.text, "Brake");
  assert.equal(b.next(200, null)!.text, "Brake");
  assert.equal(b.next(700, null), null);
});
test("every mode says who does what, and offers only what helps there", () => {
  assert.equal(HELP.speed.pedals, "ai");
  assert.equal(HELP.steering.steering, "ai");
  assert.ok(!HELP.steering.guides.includes("steering") && !HELP.speed.guides.includes("sound"));
  assert.deepEqual(HELP.coach.guides, Object.keys(GUIDES));
  assert.equal(helpLabel({ mode: "speed", pace: 0.7 }), "Auto Speed 70 %");
  assert.equal(helpLabel({ mode: "off", pace: 0.7 }), "");
  assert.equal(helpLabel(null), "");
});
