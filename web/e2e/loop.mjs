// Clicks through the whole game in Chrome: race, compare, records, replay, export, delete, watch, custom AI, personal best. Start the game first.
// On a shared computer (CI is set), the game may pause itself because it cannot keep real time. Then this drives on, as a player would, and counts it.
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const shots = process.env.SHOTS, url = process.argv[2] ?? "http://127.0.0.1:8017";
const b = await chromium.launch({ channel: "chrome", args: ["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "--enable-gpu", "--use-angle=metal"] });
const p = await b.newPage({ viewport: { width: 1440, height: 860 }, acceptDownloads: true });
const problems = [], shot = (n) => (shots ? p.screenshot({ path: `${shots}/${n}.png` }) : null);
p.on("pageerror", (e) => problems.push(String(e)));
p.on("console", (m) => m.type() === "error" && problems.push(m.text()));
let pauses = 0;
if (process.env.CI) {
  await p.exposeFunction("paused", (why) => { pauses++; console.log("paused:", why); });
  await p.addInitScript(() => {
    globalThis.driveOn = true;
    setInterval(() => {
      const panel = document.querySelector('[aria-label="Paused"]'), why = panel?.innerText.match(/.*(fell behind|stopped sending).*/)?.[0];
      if (!driveOn || !why) return;
      panel.querySelector("button").click();
      paused(why);
    }, 50);
  });
}
const pause = async () => { // from here on, the next click decides
  await p.evaluate(() => { globalThis.driveOn = false; });
  await p.keyboard.press("Escape");
  await p.getByRole("heading", { name: "Paused" }).waitFor();
};
const restart = async () => {
  const id = await p.evaluate(() => carGame.game.newest.attempt);
  await p.keyboard.press("KeyR");
  await p.waitForFunction((id) => carGame.game.newest?.attempt !== id && carGame.game.newest?.phase === "driving", id, { timeout: 40000 });
};
const click = (name, o = {}) => p.getByRole("button", { name, ...o }).first().click();
const driving = () => p.waitForFunction(() => carGame.game.newest?.phase === "driving", null, { timeout: 40000 });
try {
  await p.goto(url);
  // a race that ends in a wall, and the comparison with the ghost
  await p.getByRole("button", { name: "Start race" }).waitFor();
  await p.evaluate(() => carGame.autopilot({ v: 8.2, lateral: 5 }));
  await click("Start race");
  await driving();
  await p.waitForFunction(() => carGame.game.newest.station_m > 30, null, { timeout: 40000 }); // walls on both sides until 41 m
  await p.evaluate(() => { const i = carGame.input, r = i.read; i.read = () => ({ steer: 1, throttle: 1, brake: 0, gear: "F" }); globalThis.back = () => { i.read = r; }; });
  await p.getByRole("heading", { name: "Hit a wall" }).waitFor({ timeout: 20000 });
  await click("Compare laps");
  await p.locator(".charts figure").first().waitFor();
  assert.equal(await p.locator(".charts figure").count(), 4);
  await p.waitForTimeout(1500);
  await shot("compare");
  const box = await p.locator(".charts svg").nth(1).boundingBox();
  await p.mouse.click(box.x + box.width * 0.13, box.y + 40);
  const t = await p.evaluate(() => carGame.viewer.t);
  assert.ok(t > 0.5 && t < 6, `jumped to ${t}`);
  const before = await p.evaluate(() => carGame.game.newest.attempt);
  await p.keyboard.press("KeyR"); // no new race behind the curves
  await p.waitForTimeout(300);
  assert.equal(await p.evaluate(() => carGame.game.newest.attempt), before);
  await click("Show by time");
  assert.equal(await p.locator(".charts figure").count(), 3);
  await shot("compare-time");
  await click("Show by distance");
  assert.equal(await p.locator(".charts figure").count(), 4);
  await click("Close");
  await p.getByRole("heading", { name: "Hit a wall" }).waitFor();
  await p.evaluate(() => back());
  await click("Menu", { exact: true });
  // records
  await click("Records");
  await p.getByRole("button", { name: "Replay" }).first().waitFor();
  await shot("records");
  const n = await p.locator(".records tbody tr").count();
  const [file] = await Promise.all([p.waitForEvent("download"), p.getByRole("link", { name: "Export" }).first().click()]);
  assert.match(file.suggestedFilename(), /^Austin-forward-wall-.*\.zip$/);
  await click("Replay");
  await p.waitForFunction(() => carGame.viewer.t > 0.5);
  await p.keyboard.press("Space");
  const a = await p.evaluate(() => carGame.viewer.t);
  await p.waitForTimeout(300);
  assert.equal(await p.evaluate(() => carGame.viewer.t), a); // paused
  await p.keyboard.press("ArrowRight");
  assert.ok(Math.abs(await p.evaluate(() => carGame.viewer.t) - a - 1) < 0.01);
  await p.keyboard.press("Escape");
  await p.getByRole("button", { name: "Delete" }).first().click();
  await click("Really delete?");
  await p.waitForFunction((n) => document.querySelectorAll(".records tbody tr").length === n - 1, n);
  await click("Back");
  // watch an AI
  await click("Watch");
  await click("Watch the lap");
  await p.locator(".controls").waitFor({ timeout: 40000 });
  await p.waitForFunction(() => carGame.viewer.t > 4);
  await shot("watch");
  await click("Close");
  // a custom AI
  await click("Race", { exact: true });
  await p.locator(".options label", { hasText: "Custom" }).click();
  await p.getByLabel("Racing line").selectOption("L2");
  await p.getByLabel("Top speed").fill("99");
  await p.getByLabel("Top speed").press("Tab");
  assert.equal(await p.getByLabel("Top speed").inputValue(), "18");
  await p.getByLabel("Top speed").fill("9");
  await p.getByLabel("Top speed").press("Tab");
  await shot("custom");
  await click("Start race");
  await driving();
  const g = await p.evaluate(() => carGame.game.prepared.ghost_meta);
  assert.equal(g.driver.line, "L2");
  assert.equal(g.driver.v_cap, 9);
  await pause();
  await click("Menu", { exact: true });
  await p.reload(); // choices survive
  await p.getByRole("button", { name: "Start race" }).waitFor();
  assert.equal(await p.getByLabel("Top speed").inputValue(), "9");
  // practice: laps go on
  await p.evaluate(() => carGame.autopilot({ v: 7, lateral: 3.5 }));
  await click("Practice");
  await click("Start practice");
  await driving();
  await p.keyboard.press("KeyR");
  await p.waitForFunction(() => carGame.game.newest?.phase === "countdown");
  await driving();
  await pause();
  const tick = await p.evaluate(() => carGame.game.newest.tick);
  await click("Drive on");
  await p.evaluate(() => { globalThis.driveOn = true; });
  await p.waitForFunction((k) => carGame.game.newest.phase === "driving" && carGame.game.newest.tick > k + 50, tick, { timeout: 10000 });
  // with real keys: one that is released while a panel is open no longer counts afterwards, one that is held there does
  await p.evaluate(() => { delete carGame.input.read; });
  await restart();
  await p.keyboard.down("KeyA");
  await p.getByRole("heading", { name: "Hit a wall" }).waitFor({ timeout: 20000 });
  await p.keyboard.up("KeyA");
  await p.keyboard.down("KeyW");
  await restart();
  await p.waitForFunction(() => carGame.game.newest.tick > 100, null, { timeout: 20000 }); // with the wheels turned, the wall comes after 70
  assert.deepEqual(await p.evaluate(() => carGame.input.read()), { steer: 0, throttle: 1, brake: 0, gear: "F" });
  await p.keyboard.down("KeyD");
  await pause();
  await p.keyboard.up("KeyD");
  await p.keyboard.up("KeyW");
  await click("Drive on");
  await p.waitForFunction(() => carGame.input.enabled);
  assert.deepEqual(await p.evaluate(() => carGame.input.read()), { steer: 0, throttle: 0, brake: 0, gear: "F" });
  assert.deepEqual(problems, [], "errors in the page");
  console.log("the whole loop works; problems: none", pauses ? `; ${pauses} pauses, because this computer is too slow` : "");
} catch (e) {
  await shot("failed");
  console.log(problems, (await p.locator(".overlay").innerText().catch(() => "")).slice(0, 300));
  throw e;
} finally {
  await b.close();
}
