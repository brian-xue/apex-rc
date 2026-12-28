import assert from "node:assert/strict";
import { test } from "node:test";
import { DEFAULT_INPUT, Input } from "./input.ts";

// a page with a keyboard and a mouse, as far as Input needs one
const page = new EventTarget();
Object.assign(globalThis, { addEventListener: page.addEventListener.bind(page), document: Object.assign(new EventTarget(), { hidden: false }), innerWidth: 1000 });
const send = (type: string, more: object) => page.dispatchEvent(Object.assign(new Event(type, { cancelable: true }), { repeat: false, metaKey: false, ctrlKey: false, altKey: false }, more));
const press = (code: string, more = {}) => send("keydown", { code, key: code, ...more });
const release = (code: string, more = {}) => send("keyup", { code, key: code, ...more });
const driving = (device: "auto" | "mouse" = "auto") => { const i = new Input({ ...DEFAULT_INPUT, device }); i.start(); return i; };
const panel = (i: Input) => { i.enabled = false; };

test("a key released while a panel is open does not steer after the restart", () => {
  const i = driving();
  press("KeyA");
  assert.equal(i.read().steer, 1);
  panel(i);
  release("KeyA");
  i.start();
  assert.equal(i.read().steer, 0);
});
test("a key held through a panel, or pressed there and held, counts after the restart", () => {
  const i = driving();
  let edges = 0, actions = 0;
  press("KeyW");
  panel(i);
  i.onEdge = () => edges++;
  i.onAction = () => actions++;
  press("KeyD");
  press("KeyR");
  assert.deepEqual([edges, actions], [0, 0]); // the panel has the keyboard
  i.start();
  assert.deepEqual(i.read(), { steer: -1, throttle: 1, brake: 0, gear: "F", keys: "stb" });
  i.clear(); // a new race from the menu
  assert.deepEqual(i.read(), { steer: 0, throttle: 0, brake: 0, gear: "F", keys: "stb" });
});
test("no key stays down when Command hides its release", () => {
  const i = driving();
  press("KeyW");
  press("KeyA");
  press("MetaLeft", { key: "Meta", metaKey: true });
  release("KeyA", { metaKey: true });
  assert.deepEqual([i.read().steer, i.read().throttle], [0, 1]);
  release("MetaLeft", { key: "Meta" }); // macOS did not tell that W was released
  assert.equal(i.read().throttle, 0);
  press("KeyW", { repeat: true }); // it was not
  assert.equal(i.read().throttle, 1);
});
test("a mouse button released on a panel does not accelerate after the restart", () => {
  const i = driving("mouse"), road = { closest: () => null }, button = { closest: () => ({}) };
  const at = (type: string, target: object) => page.dispatchEvent(Object.defineProperties(new Event(type), { target: { value: target }, button: { value: 0 }, clientX: { value: 500 } }));
  at("pointermove", road);
  at("pointerdown", road);
  assert.equal(i.read().throttle, 1);
  panel(i);
  at("pointerup", button);
  i.start();
  assert.equal(i.read().throttle, 0);
  at("pointerdown", button);
  assert.equal(i.read().throttle, 0);
});
test("a controller that only lies there leaves the keys alone, and each way of steering is known for what it is", () => {
  const i = driving(), pad = { id: "pad", index: 0, connected: true, mapping: "standard", axes: [0.03, 0], buttons: Array.from({ length: 16 }, () => ({ value: 0, pressed: false })) };
  Object.defineProperty(globalThis, "navigator", { value: { getGamepads: () => [pad] }, configurable: true });
  const now = () => { const { steer, throttle, keys } = i.read(); return [steer, throttle, keys]; };
  assert.deepEqual(now(), [0, 0, "stb"]);
  press("KeyA");
  assert.deepEqual(now(), [1, 0, "stb"]);
  release("KeyA");
  assert.deepEqual(now(), [0, 0, "stb"]); // the way back to the middle is the key's, too
  pad.axes[0] = 1;
  assert.deepEqual(now(), [-1, 0, "tb"]);
  press("KeyW"); // stick and key at once: each for itself
  assert.deepEqual(now(), [-1, 1, "tb"]);
  pad.axes[0] = 0;
  assert.deepEqual(now(), [0, 1, "tb"]); // and the stick's way back is the stick's
  release("KeyW");
  pad.buttons[7].value = 0.5;
  assert.equal(i.read().keys, "b");
  i.clear();
  pad.buttons[7].value = 0;
  assert.equal(i.read().keys, "stb");
  Object.defineProperty(globalThis, "navigator", { value: {}, configurable: true });
});
test("the mouse steers as before: only the keys beside it are keys", () => {
  const i = driving("mouse"), road = { closest: () => null };
  const at = (type: string, x: number) => page.dispatchEvent(Object.defineProperties(new Event(type), { target: { value: road }, button: { value: 0 }, clientX: { value: x } }));
  at("pointermove", 400);
  at("pointerdown", 400);
  assert.deepEqual([i.read().steer > 0, i.read().throttle, i.read().keys], [true, 1, "b"]);
  at("pointerup", 400);
  press("KeyW");
  assert.equal(i.read().keys, "tb");
});
test("left and right at once is neither, and the last one left counts", () => {
  const i = driving();
  press("KeyA");
  press("KeyD");
  assert.deepEqual([i.read().steer, i.read().keys], [0, "stb"]);
  release("KeyA");
  assert.equal(i.read().steer, -1);
  send("blur", {});
  assert.equal(i.read().steer, 0);
});
test("the hints follow what is used for each of steering, throttle and brake", () => {
  const pad = { id: "Xbox Wireless Controller", index: 0, connected: true, mapping: "standard", axes: [0, 0], buttons: Array.from({ length: 16 }, () => ({ value: 0, pressed: false })) };
  let pads: object[] = [pad];
  Object.defineProperty(globalThis, "navigator", { value: { getGamepads: () => pads }, configurable: true });
  const keys = { ...DEFAULT_INPUT.keys, throttle: ["KeyI"], brake: ["KeyK"], reverse: ["KeyQ"] }, i = new Input({ ...DEFAULT_INPUT, keys });
  i.start();
  const now = () => { i.read(); const d = i.digital(), n = i.names(); return [d.steering, d.throttle, d.brake, n.throttle, n.brake].join(" "); };
  assert.equal(now(), "false false false RT LT"); // nothing used yet: the gamepad is there for a reason
  press("KeyI");
  assert.equal(now(), "true true true I K"); // keys, with a gamepad that only lies there
  release("KeyI");
  assert.equal(now(), "true true true I K");
  pad.axes[0] = 0.8;
  assert.equal(now(), "false true true I K"); // steering with the stick, pedals still keys
  press("KeyI");
  assert.equal(now(), "false true true I K");
  assert.equal(i.names().reverse, "B");
  release("KeyI");
  pad.axes[0] = 0;
  pad.buttons[6].value = 1;
  assert.equal(now(), "false true false I LT");
  pad.buttons[6].value = 0;
  pad.buttons[7].value = 1;
  assert.equal(now(), "false false false RT LT"); // all of it with the gamepad
  pad.buttons[7].value = 0;
  press("KeyA");
  press("KeyK");
  press("KeyI");
  assert.equal(now(), "true true true I K"); // and back
  for (const k of ["KeyA", "KeyK", "KeyI"]) release(k);
  pads = [];
  send("gamepaddisconnected", { gamepad: pad });
  assert.equal(now(), "true true true I K");
  Object.defineProperty(globalThis, "navigator", { value: {}, configurable: true });
  const m = new Input({ ...DEFAULT_INPUT, device: "mouse" });
  assert.deepEqual(m.digital(), { steering: false, throttle: true, brake: true });
});
