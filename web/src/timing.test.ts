// Real key events on a clock of our own: how long a press counts, in the preview and in what the game sends.
import assert from "node:assert/strict";
import { setMaxListeners } from "node:events";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { Game, type Listener } from "./game.ts";
import type { Hud } from "./ui/hud.ts";
import { DEFAULT_INPUT, Input } from "./input.ts";
import { PRESETS, Response, STEER_MAX, Ticks, Trial, type Raw } from "./keyboard.ts";
import type { Renderer } from "./scene.ts";
import { DEFAULTS } from "./settings.ts";

const FPS = [30, 60, 90, 120, 144, 240], PRESSES = [10, 30, 50, 80, 100, 200], OFFSETS = [0.3, 1.7, 3.1, 4.9, 6.2, 7.7, 9.6];
const page = new EventTarget();
let clock = 0;
Object.assign(globalThis, { addEventListener: page.addEventListener.bind(page), removeEventListener: page.removeEventListener.bind(page), document: Object.assign(new EventTarget(), { hidden: false }), innerWidth: 1000 });
setMaxListeners(0, page, document);
Object.defineProperty(performance, "now", { value: () => clock });
const key = (code: string, down: number) => page.dispatchEvent(Object.assign(new Event(down ? "keydown" : "keyup", { cancelable: true }), { code, key: code, repeat: false, metaKey: false, ctrlKey: false, altKey: false }));

type At = [number, () => void];
const every = (ms: number, from: number, until: number, f: () => void): At[] => Array.from({ length: Math.ceil((until - from) / ms) }, (_, i): At => [from + i * ms, f]);
const run = (events: At[]) => { for (const [t, f] of events.sort((a, b) => a[0] - b[0])) { clock = t; f(); } };

/** The preview as the settings use it: a look at every picture and at every key. */
function preview(presses: [number, string, number][], fps: number, until: number, first = 0.4) {
  clock = 0;
  const input = new Input({ ...DEFAULT_INPUT }), got: Raw[] = [], trial = new Trial(() => input.pressed(), (raw) => got.push(raw));
  trial.open(0);
  run([...presses.map(([t, code, down]): At => [t, () => { key(code, down); trial.advance(clock); }]), ...every(1000 / fps, first, until, () => trial.advance(clock))]);
  return got;
}
const most = (raws: Raw[], preset: keyof typeof PRESETS) => { const r = new Response(PRESETS[preset], "simcade", 8); return Math.max(...raws.map((x) => { r.tick(x); return Math.abs(r.steer); })) * STEER_MAX * 180 / Math.PI; };
const pressed = (raws: Raw[]) => raws.filter((r) => r.steer).length;

test("in the preview, a press lasts as long as it was held, at every frame rate", () => {
  for (const fps of FPS) for (const ms of PRESSES) for (const o of OFFSETS) assert.equal(pressed(preview([[50 + o, "KeyA", 1], [50 + o + ms, "KeyA", 0]], fps, 400)), ms / 10, `${fps} fps, ${ms} ms, ${o}`);
});
test("the preview shows the angles of the simulation", () => {
  const tap = (ms: number) => preview([[53.3, "KeyA", 1], [53.3 + ms, "KeyA", 0]], 60, 400);
  for (const [preset, ms, want] of [["standard", 50, 4.8], ["smooth", 50, 1.42], ["smooth", 100, 3.64]] as const) assert.ok(Math.abs(most(tap(ms), preset) - want) < 0.01, `${preset} ${ms}: ${most(tap(ms), preset)}`);
});
test("a tap between two ticks counts once, and is forgotten when the preview opens again", () => {
  assert.equal(pressed(preview([[52, "KeyA", 1], [55, "KeyA", 0]], 60, 200)), 1);
  assert.deepEqual(preview([[52, "KeyA", 1], [54, "KeyA", 0], [56, "KeyD", 1], [84, "KeyD", 0]], 60, 200).map((r) => r.steer).slice(4, 10), [0, 1, -1, -1, 0, 0]);
  clock = 0;
  let down = 0;
  const got: Raw[] = [], trial = new Trial(() => ({ steer: down, throttle: 0, brake: 0 }), (r) => got.push(r));
  trial.open(0);
  down = 1;
  trial.advance(3);
  down = 0;
  trial.advance(5);
  trial.open(100);
  trial.advance(150);
  assert.deepEqual([got.length, pressed(got)], [5, 0]);
});
test("the same keys at the same moments: preview and simulation agree tick by tick", () => {
  for (const c of JSON.parse(readFileSync(new URL("./keyboard.fixture.json", import.meta.url), "utf8")).timed) for (const fps of FPS) {
    const r = new Response(c.keyboard, "simcade", c.speed);
    preview(c.events, fps, c.rows.length * 10 + 40).slice(0, c.rows.length).forEach((raw, i) => {
      r.tick(raw);
      const want = c.rows[i];
      assert.equal(raw.steer, want[2] + 0, `${c.keyboard.preset}, ${fps} fps, tick ${i}`);
      assert.ok(Math.abs(r.steer * STEER_MAX - want[0]) < 2e-5 && Math.abs(r.throttle - want[1]) < 2e-5, `${c.keyboard.preset}, ${fps} fps, tick ${i}`);
    });
  }
});

/** The game itself, with a made-up service, screen and clock. -> what it sent, and when. ``hears``: what the service tells it; ``draw``: gets every picture */
async function sent(presses: [number, string, number][], fps: number, until: number, first: number, hears: [number, object][] = [], draw = (_: { car: { x: number } | null }) => {}, paused?: (why: string) => void) {
  const nothing: unknown = new Proxy(function () {}, { get: (_, k) => (k === Symbol.toPrimitive ? () => 0 : nothing), set: () => true, apply: () => nothing });
  const out: [number, Raw & { seq: number }][] = [], timers: [number, () => void][] = [];
  let picture = (_: number) => {}, socket = {} as { onmessage: (e: { data: string }) => void };
  class Socket { static OPEN = 1; readyState = 1; bufferedAmount = 0; onopen = null; onmessage = null; onclose = null; constructor() { socket = this as unknown as typeof socket; } send(s: string) { const m = JSON.parse(s); if (m.type === "input") out.push([clock, m]); } close() {} }
  Object.assign(globalThis, {
    WebSocket: Socket, location: { origin: "http://here" }, requestAnimationFrame: (f: (t: number) => void) => { picture = f; return 1; }, cancelAnimationFrame: () => {}, clearInterval: () => {},
    window: { setInterval: (f: () => void, ms: number) => timers.push([ms, f]), setTimeout: () => 0 },
    fetch: async (path: string) => ({ ok: true, json: async () => (path === "/v1/attempts" ? { attempt: "a" } : path.startsWith("/v1/attempts/") ? { status: "ready", attempt: "a", mode: "practice", course: "c", ghost: null, assist: null, best: null } : { splits: [1, 2, 3], center: [] }) }),
  });
  clock = 0;
  const input = new Input({ ...DEFAULT_INPUT }), screen = new Proxy({}, { get: (_, k) => (k === "draw" ? draw : nothing) }), game = new Game(screen as Renderer, nothing as Hud, input, structuredClone(DEFAULTS), paused ? new Proxy(nothing as Listener, { get: (_, k) => k === "onSuspended" ? paused : nothing }) : nothing as Listener);
  await game.open({ mode: "practice" } as Parameters<Game["open"]>[0], () => {}, () => true);
  input.onAction = a => { if (a === "retry") game.retry(); };
  run([...presses.map(([t, code, down]): At => [t, () => key(code, down)]), ...hears.map(([t, m]): At => [t, () => socket.onmessage({ data: JSON.stringify(m) })]), ...every(1000 / fps, first, until, () => picture(clock)), ...timers.flatMap(([ms, f]) => every(ms, 3, until, f))]);
  game.close();
  return out;
}
test("what the game sends makes a press as long at every frame rate, and no more than before", async () => {
  for (const fps of FPS) for (const ms of PRESSES) for (const [n, o] of OFFSETS.entries()) {
    const out = await sent([[50 + o, "KeyA", 1], [50 + o + ms, "KeyA", 0]], fps, 400, n), ticks = new Ticks(), got: Raw[] = [];
    for (let k = 1; k <= 38; k++) {
      while (out.length && out[0][0] + 3 < k * 10) { const { steer, throttle, brake } = out.shift()![1]; ticks.put({ steer, throttle, brake }); } // 3 ms on the way
      got.push(ticks.next());
    }
    assert.equal(pressed(got), ms / 10, `${fps} fps, ${ms} ms, ${o}`);
  }
  const quiet = await sent([], 240, 1000, 0);
  assert.ok(quiet.length <= 56 && quiet.length > 35, `${quiet.length} messages in a second without a key`);
  assert.deepEqual(quiet.map(([, m]) => m.seq), quiet.map((_, i) => i + 1));
});
test("the car never steps back on screen: not after a pause, and not when the states come later from then on", async () => {
  const state = (attempt: string, tick: number) => ({ type: "state", attempt, tick, x: tick, y: 0, yaw: 0, delta: 0, v_mps: 8, phase: "driving", ack: 0 });
  for (const fps of FPS) for (const pause of [0, 30, 350, 1000]) for (let phase = 0; phase < 1; phase += 0.1) {
    const told = Array.from({ length: 500 }, (_, k): [number, object] => [20 + k * 10 + (k > 100 ? pause : 0), state("a", k)]), end = 5020 + pause, x: number[] = [];
    const retry = [[end, { type: "restarted", key: "r1", attempt: "a.1" }], ...Array.from({ length: 50 }, (_, k) => [end + 10 + k * 10, state("a.1", k - 150)])] as [number, object][];
    await sent([[end - 2, "KeyR", 1], [end - 1, "KeyR", 0]], fps, end + 510, (phase * 1000) / fps, [...told, ...retry], (s) => { if (s.car) x.push(s.car.x); });
    const anew = x.findIndex((v) => v < 0), back = x.findIndex((v, i) => i > 0 && i !== anew && v < x[i - 1]);
    assert.ok(back < 0, `${fps} fps, pause of ${pause} ms: ${x[back - 1]} to ${x[back]}`);
    assert.ok(x[anew - 1] > 495 && x[anew] < -145 && x[x.length - 1] > -106, "a new attempt starts over"); // and it does not wait for the old one
  }
});

test("a lost restart receipt cannot hide a pause on the new countdown", async () => {
  for (const event of ["held", "suspended"]) {
    const pauses: string[] = [];
    const ack = { type: "restarted", key: "r1", attempt: "a.1" };
    await sent([[1, "KeyR", 1], [2, "KeyR", 0]], 60, 650, 3, [
      [60, { type: "event", event, reason: "asked", attempt: "a.1" }],
      [75, { type: "event", event, reason: "old", attempt: "older.1" }],
      [420, ack], [450, ack],
    ], undefined, why => pauses.push(why));
    assert.deepEqual(pauses, ["asked"]);
  }
});
test("a late receipt cannot pause a later restart", async () => {
  const pauses: string[] = [];
  await sent([[1, "KeyR", 1], [2, "KeyR", 0], [90, "KeyR", 1], [91, "KeyR", 0]], 60, 650, 3, [
    [60, { type: "event", event: "held", reason: "asked", attempt: "a.1" }],
    [110, { type: "restarted", key: "r2", attempt: "a.2" }],
    [420, { type: "restarted", key: "r1", attempt: "a.1" }],
  ], undefined, why => pauses.push(why));
  assert.deepEqual(pauses, []);
});
