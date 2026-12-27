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
  assert.deepEqual(i.read(), { steer: -1, throttle: 1, brake: 0, gear: "F" });
  i.clear(); // a new race from the menu
  assert.deepEqual(i.read(), { steer: 0, throttle: 0, brake: 0, gear: "F" });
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
