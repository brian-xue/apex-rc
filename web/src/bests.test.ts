import assert from "node:assert/strict";
import { test } from "node:test";
import { Bests, type Conditions } from "./bests.ts";
import type { Best } from "./types.ts";

const here: Conditions = { track: "Austin", direction: "forward", grip: 1, handling: "simcade", assist: "off", pace: 0.6 };
const lap = (lap_time: number): Best => ({ lap_time, replay: "a", splits: [], driven_at: "" });
const answered = () => new Promise((f) => setTimeout(f));

test("the best comes from the service, once for the same conditions", async () => {
  const asked: Conditions[] = [];
  let changes = 0;
  const b = new Bests(async (c) => { asked.push(c); return c.track === "Austin" ? lap(70) : null; }, () => changes++);
  assert.equal(b.get(here), undefined);
  assert.equal(b.get(here), undefined);
  await answered();
  assert.equal(b.get(here)?.lap_time, 70);
  b.get({ ...here, track: "Spa" });
  await answered();
  assert.equal(b.get({ ...here, track: "Spa" }), null);
  assert.deepEqual([asked.length, changes], [2, 2]);
});
test("the pace matters with Auto Speed only", async () => {
  const asked: string[] = [], b = new Bests(async (c) => { asked.push(`${c.assist} ${c.pace}`); return null; }, () => {});
  for (const assist of ["off", "steering", "coach", "speed"] as const) for (const pace of [0.6, 0.8]) b.get({ ...here, assist, pace });
  await answered();
  assert.deepEqual(asked, ["off 0.6", "steering 0.6", "coach 0.6", "speed 0.6", "speed 0.8"]);
});
test("an answer from before the last race is not used", async () => {
  const answers: ((b: Best | null) => void)[] = [], b = new Bests(() => new Promise((f) => answers.push(f)), () => {});
  b.get(here);
  b.forget();
  b.get(here);
  answers[1](lap(65));
  answers[0](lap(70));
  await answered();
  assert.equal(b.get(here)?.lap_time, 65);
});
test("a service that does not answer means no best, not an error", async () => {
  const b = new Bests(async () => { throw new Error("gone"); }, () => {});
  b.get(here);
  await answered();
  assert.equal(b.get(here), null);
});
