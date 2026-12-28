import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { PRESETS, Response, STANDARD, STEER_MAX, change, choose, ordered, restored } from "./keyboard.ts";

const known = JSON.parse(readFileSync(new URL("./keyboard.fixture.json", import.meta.url), "utf8"));

test("the preview does what the simulation does, for every kind of setting", () => {
  for (const c of known.cases) {
    const r = new Response(c.keyboard, c.handling, c.speed);
    known.script.forEach(([steer, throttle, brake]: number[], i: number) => {
      r.tick({ steer, throttle, brake });
      if (i % known.every) return;
      const want = c.rows[i / known.every], got = [r.steer * STEER_MAX, r.wheel, r.throttle, r.brake];
      got.forEach((v, n) => assert.ok(Math.abs(v - want[n]) < 1e-4, `${c.keyboard.preset} ${c.handling} ${c.speed} m/s, tick ${i}, value ${n}: ${v}, not ${want[n]}`));
    });
  }
});
test("the presets are the same here and in the simulation", () => {
  for (const c of known.cases) if (c.keyboard.preset !== "custom") assert.deepEqual({ preset: c.keyboard.preset, ...PRESETS[c.keyboard.preset as keyof typeof PRESETS] }, c.keyboard);
});
test("a change by hand is Custom, and Custom comes back after a look at another preset", () => {
  const mine = change(choose(STANDARD, "smooth"), { steering: 0.5 });
  assert.deepEqual([mine.preset, mine.steering, mine.throttle, mine.progressive], ["custom", 0.5, 0.8, true]);
  const back = choose(choose(mine, "aggressive"), "custom");
  assert.deepEqual(ordered(back), ordered(mine));
  assert.deepEqual([STANDARD.preset, STANDARD.steering, STANDARD.own], ["standard", 1, null]);
});
test("whatever the browser kept becomes something the service accepts", () => {
  for (const nothing of [undefined, null, 3, "smooth", [], { preset: "toString" }]) assert.deepEqual(restored(nothing), STANDARD);
  assert.deepEqual(ordered(restored({ preset: "smooth", steering: 9 })), { preset: "smooth", ...PRESETS.smooth }); // a preset is what it is today
  assert.deepEqual(ordered(restored({ preset: "custom", steering: 9, release: 0, throttle: "x", brake: "never", progressive: 1 })), { preset: "custom", steering: 2, release: 0.5, throttle: 1, brake: "immediate", progressive: false });
  const mine = change(STANDARD, { throttle: 0.35, brake: "progressive" });
  assert.deepEqual(restored(JSON.parse(JSON.stringify(mine))), mine);
});
