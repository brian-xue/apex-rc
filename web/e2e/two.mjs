// Two players in Chrome at the same time, each with a window and a race of their own, and a third one for whom there is no room. Start the game first.
import assert from "node:assert/strict";
import { drivesOn, open } from "./page.mjs";
import { pageOf } from "./session.mjs";

const { b, p: one, problems, pauses, url, slow, failed } = await open();
/** Another person: a window that shares nothing with the others. */
const comes = async () => {
  const p = await pageOf(b, url, { viewport: { width: 1000, height: 700 } });
  p.on("pageerror", (e) => problems.push(String(e)));
  await drivesOn(p, pauses);
  await p.goto(url);
  return p;
};
const start = (p) => p.getByRole("button", { name: "Start race" }).click();
const drives = (p) => p.waitForFunction(() => carGame.game.newest?.phase === "driving", null, { timeout: 40000 });
const now = (p) => p.evaluate(() => ({ attempt: carGame.game.newest.attempt, tick: carGame.game.newest.tick, phase: carGame.game.newest.phase }));
const autopilot = (p) => p.evaluate(() => carGame.autopilot({ v: 8.2, lateral: 5 }));
try {
  await one.goto(url);
  const two = await comes(), three = await comes();
  for (const p of [one, two]) {
    await p.getByRole("button", { name: "Start race" }).waitFor();
    await autopilot(p);
    await start(p);
  }
  await Promise.all([one, two].map(drives));
  const [a, z] = await Promise.all([one, two].map(now));
  assert.notEqual(a.attempt, z.attempt);

  // no room for a third one, and the two do not notice
  await start(three);
  const asked = Date.now();
  await three.getByText("All places are taken").waitFor({ timeout: 10000 });
  const told = Date.now() - asked;

  // one tries again, the other drives on
  await one.keyboard.press("KeyR");
  await one.waitForFunction((id) => carGame.game.newest?.attempt !== id && carGame.game.newest?.phase === "driving", a.attempt, { timeout: 40000 });
  const later = await now(two);
  assert.ok(later.attempt === z.attempt && (process.env.CI || later.phase === "driving") && later.tick > z.tick, JSON.stringify([z, later]));

  // one closes the window, and the third one gets the place
  await one.context().close();
  await three.getByRole("alert").getByRole("button").first().click(); // back to the menu
  await autopilot(three);
  await start(three);
  await drives(three);
  assert.equal((await now(two)).attempt, z.attempt);
  assert.deepEqual(problems.filter((x) => !x.includes("409")), []);
  console.log(`two at once: ok, a third one was told after ${told} ms${slow()}`);
} catch (e) {
  await failed().catch(() => {});
  throw e;
} finally {
  await b.close();
}
