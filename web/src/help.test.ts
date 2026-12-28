import assert from "node:assert/strict";
import { test } from "node:test";
import { BrakeBeep, CueBoard, GUIDES, HELP, Handover, KeyHint, SpeedHint, cue, helpLabel, type Driver } from "./help.ts";
import { DEFAULT_INPUT, DEFAULT_KEYS, STANDARD_PAD, controlNames } from "./input.ts";
import type { AssistView } from "./types.ts";

const view = (o: Partial<AssistView> = {}): AssistView => ({ state: "driving", steering: "you", pedals: "you", gear: "F", s: 0, speed: 6, steer: 0, pedal: 0, action: "hold", brake_in: null, zones: [], corner: null, ...o });
const keys: Driver = { mode: "coach", gear: "F", names: controlNames(DEFAULT_INPUT, null) }, corner = { distance: 5, side: "left" as const, kind: "tight", speed: 3 };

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
  assert.equal(cue({ steering: "you", pedals: "you", gear: "F", state: "failed" }, 5, keys)!.detail, "You have all the controls until you restart with R");
});
const says = (a: Partial<AssistView>, v: number, d: Partial<Driver> = {}) => { const c = cue(view(a), v, { ...keys, ...d }); return c && `${c.text}: ${c.detail}`; };
test("every step of backing up is said when it is due, with the throttle", () => {
  assert.equal(says({ state: "blocked" }, 2), "Wall ahead: Steer away from it");
  assert.equal(says({ state: "blocked" }, 0), "Wall ahead: Press X, then hold W to back up");
  assert.equal(says({ state: "blocked", gear: "R" }, 0, { gear: "R" }), "Reverse gear: Hold W to back up");
  assert.equal(says({ state: "backwards", gear: "R" }, 1, { gear: "R" }), "Backing up: Enough room? Hold S, press X, then hold W");
  assert.equal(says({ state: "backwards", gear: "R" }, 1, { gear: "F" }), "Still rolling back: Hold S until the car stands, then hold W"); // the key alone does not stop it
  assert.equal(says({}, 0, { gear: "F" }), null);
  // asked for at speed, the gear waits
  assert.equal(says({}, 4, { gear: "R" }), "Still rolling forwards: Hold S until the car stands, or press X to go on forwards");
  assert.equal(says({ gear: "R" }, 0, { gear: "R" }), "Reverse gear: Hold W to back up, or press X for forwards");
  assert.equal(says({ state: "spin" }, 4, { gear: "R" }), "Spin: Hold S until the car stands");
  assert.equal(says({ state: "failed", gear: "R" }, 0, { gear: "R" }), "Reverse gear: Hold W to back up, or press X for forwards");
});
test("with Auto Speed, it is said whose the pedals are", () => {
  const mode = "speed" as const, ai = "ai" as const;
  assert.equal(says({ state: "blocked", pedals: ai }, 0.3, { mode }), "Wall ahead: The AI stops");
  assert.equal(says({ state: "blocked" }, 0, { mode }), "Wall ahead: The pedals are yours. Press X, then hold W to back up");
  assert.equal(says({ state: "lost" }, 0, { mode }), "Wrong way round: The pedals are yours. Hold W and steer to turn round");
  assert.equal(says({ state: "backwards", gear: "R" }, 1, { mode, gear: "R" }), "Backing up: Enough room? Hold S, press X, then the AI drives on");
  assert.equal(says({ state: "backwards", gear: "R" }, 1, { mode }), "Still rolling back: Hold S until the car stands, then the AI drives on");
  assert.equal(says({ state: "backwards", pedals: ai }, 1, { mode }), "Rolling back: The AI brakes");
  const h = new Handover();
  assert.equal(h.next(0, mode, ai), null); // from the start: nothing has changed hands
  assert.equal(h.next(1000, mode, "you"), null);
  assert.equal(h.next(2000, mode, ai)!.text, "The AI has the pedals");
  assert.ok(h.next(3900, mode, ai));
  assert.equal(h.next(4100, mode, ai), null);
});
test("after the assistance has failed, nobody is promised that the AI drives on", () => {
  const own = controlNames({ ...DEFAULT_INPUT, keys: { ...DEFAULT_KEYS, reverse: ["KeyQ"], throttle: ["ArrowUp"], retry: ["KeyT"] } }, null);
  for (const mode of ["speed", "steering", "coach"] as const) {
    const failed = (gear: "F" | "R", v: number, asked: "F" | "R", names = keys.names) => { const c = cue({ steering: "you", pedals: "you", gear, state: "failed" }, v, { mode, gear: asked, names })!; return `${c.text}: ${c.detail}`; };
    assert.equal(failed("F", 3, "F"), "Assistance has stopped: You have all the controls until you restart with R");
    assert.equal(failed("F", 3, "R"), "Still rolling forwards: Hold S until the car stands, or press X to go on forwards");
    assert.equal(failed("R", 0, "R"), "Reverse gear: Hold W to back up, or press X for forwards");
    assert.equal(failed("R", 1, "R"), "Backing up: Enough room? Hold S, press X, then hold W. No assistance until you restart");
    assert.equal(failed("R", 1, "F"), "Still rolling back: Hold S until the car stands, then hold W. No assistance until you restart");
    assert.equal(failed("R", 1, "R", own), "Backing up: Enough room? Hold S, press Q, then hold ↑. No assistance until you restart");
    assert.equal(failed("F", 0, "F", own), "Assistance has stopped: You have all the controls until you restart with T");
    for (const gear of ["F", "R"] as const) for (const asked of ["F", "R"] as const) for (const v of [0, 1, 5]) assert.doesNotMatch(failed(gear, v, asked), /\bAI\b/);
  }
});
test("the instructions name the player's own controls", () => {
  const pad = (id: string, mapping: GamepadMappingType = "standard") => ({ id, mapping });
  const all = (o: object, p: ReturnType<typeof pad> | null = null) => controlNames({ ...DEFAULT_INPUT, ...o }, p), names = (...z: Parameters<typeof all>) => { const n = all(...z); return [n.reverse, n.throttle, n.brake].join(", "); };
  assert.equal(names({ keys: { ...DEFAULT_KEYS, reverse: ["KeyQ"], throttle: ["ArrowUp"], brake: ["Space"] } }), "Q, ↑, Space");
  assert.equal(names({ device: "mouse" }), "X, the left mouse button, the right mouse button");
  assert.equal(names({}, pad("Xbox Wireless Controller")), "B, RT, LT");
  assert.equal(names({}, pad("DualSense (STANDARD GAMEPAD Vendor: 054c)")), "Circle, R2, L2");
  const radio = { ...STANDARD_PAD, throttle: { index: 1, from: 0, to: 1 }, brake: { index: 1, from: 0, to: -1 } };
  assert.equal(names({ pads: { radio: { ...radio, reverse: 4 } } }, pad("radio", "")), "button 5, the throttle, the brake");
  assert.equal(names({ pads: { radio: { ...radio, reverse: -1 } } }, pad("radio", "")), "X on the keyboard, the throttle, the brake"); // it has no button for it
  assert.deepEqual([all({}).retry, all({ keys: { ...DEFAULT_KEYS, retry: ["KeyT"] } }).retry, all({}, pad("Xbox")).retry, all({ pads: { radio: { ...radio, retry: -1 } } }, pad("radio", "")).retry], ["R", "T", "Y", "R on the keyboard"]);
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
