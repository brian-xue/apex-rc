// The keyboard settings and their preview in Chrome, then a drive with them. Start the game first.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium } from "playwright-core";
import { drivesOn, pause } from "./page.mjs";
import { pageOf } from "./session.mjs";

const url = process.argv[2] ?? "http://127.0.0.1:8017";
const b = await chromium.launch({ channel: "chrome", args: ["--enable-gpu", "--use-angle=metal", "--autoplay-policy=no-user-gesture-required"] });
const p = await pageOf(b, url, { viewport: { width: 1280, height: 860 } });
const problems = [], pauses = [], shots = process.env.SHOTS;
await drivesOn(p, pauses);
p.on("pageerror", (e) => problems.push(String(e)));
p.on("console", (m) => m.type() === "error" && problems.push(m.text()));
const shot = async (name) => { if (shots) { mkdirSync(shots, { recursive: true }); await p.screenshot({ path: `${shots}/${name}.png` }); } };
const kept = () => p.evaluate(() => carGame.settings.input.keyboard);
const number = async (bar) => parseFloat(await p.locator(`.row[data-bar=${bar}] output`).innerText()) || 0;
const settle = () => p.waitForFunction(() => document.querySelector(".row[data-bar=wheel] output").textContent === "0.0°", null, { timeout: 3000 });
const slider = (name) => p.locator("label.slider", { hasText: name }).locator("input");
const preset = (name) => p.locator(".keyboard .options label", { hasText: name }).first();
/** How far the wheels turn in the preview when the key is held for so long [degrees]: the most of three times. A busy computer holds it much longer, or draws nothing at the peak, and that says nothing about the setting. */
const tap = async (ms) => {
  const seen = [];
  for (let tries = 0; seen.length < 3 && tries < 20; tries++) {
    await settle();
    const [most, held] = await p.evaluate(async (ms) => {
      const out = document.querySelector(".row[data-bar=steer] output"), key = (type) => document.body.dispatchEvent(new KeyboardEvent(type, { code: "KeyA", key: "a", bubbles: true, cancelable: true }));
      let most = 0, on = true;
      const look = () => { most = Math.max(most, parseFloat(out.textContent)); if (on) requestAnimationFrame(look); };
      look();
      const t = performance.now();
      key("keydown");
      await new Promise((r) => setTimeout(r, ms));
      key("keyup");
      const held = performance.now() - t;
      await new Promise((r) => setTimeout(r, 120));
      on = false;
      return [most, held];
    }, ms);
    if (held < ms + 12) seen.push(most);
  }
  assert.equal(seen.length, 3, `this computer cannot hold a key for ${ms} ms`);
  return Math.max(...seen);
};
try {
  await p.goto(url);
  await p.getByRole("button", { name: "Settings" }).click();
  await p.getByRole("heading", { name: "Keyboard handling" }).scrollIntoViewIfNeeded();
  assert.equal((await kept()).preset, "standard");

  // held keys, both ways at once, and letting go
  await p.keyboard.down("a");
  await p.keyboard.down("w");
  await p.waitForTimeout(500);
  const most = await number("steer");
  assert.ok(most > 9 && most < 13, `at 8 m/s Simcade gives about 11.6°, not ${most}`);
  assert.equal(await number("throttle") > 20, true);
  await shot("preview");
  await p.keyboard.down("d");
  await settle();
  await p.keyboard.up("a");
  await p.waitForTimeout(400);
  assert.match(await p.locator(".row[data-bar=key] output").innerText(), /right/);
  await p.keyboard.up("d");
  await p.keyboard.up("w");
  await settle(); // Simcade brakes less while the wheels are turned
  await p.keyboard.down("s");
  await p.waitForTimeout(60);
  await p.evaluate(() => new Promise((f) => requestAnimationFrame(() => requestAnimationFrame(f)))); // a slow computer may not have drawn it yet
  assert.equal(await number("brake"), 100);
  await p.keyboard.up("s");

  // presets: a tap gets finer
  const standard = await tap(80);
  await preset("Smooth").click();
  assert.deepEqual([(await kept()).preset, (await kept()).progressive], ["smooth", true]);
  const smooth = await tap(80);
  assert.ok(smooth > 0 && smooth < 0.7 * standard, `${smooth}° is not finer than ${standard}°`);

  // a slider makes it Custom, and arrow keys then steer instead of moving it
  await slider("Steering sensitivity").focus();
  await p.keyboard.press("ArrowLeft");
  assert.deepEqual([(await kept()).preset, (await kept()).steering], ["custom", 0.6]);
  assert.equal(await p.locator(".keyboard input[value=custom]").isChecked(), true);
  await slider("Throttle sensitivity").click();
  const mine = await kept(), top = await p.evaluate(() => document.querySelector(".overlay").scrollTop);
  assert.notEqual(mine.throttle, 0.8);
  await p.keyboard.down("ArrowDown");
  await p.keyboard.down("ArrowRight");
  await p.waitForTimeout(200);
  assert.ok(await number("steer") > 1);
  await p.keyboard.up("ArrowRight");
  await p.keyboard.up("ArrowDown");
  assert.deepEqual(await kept(), mine);
  assert.equal(await p.evaluate(() => document.querySelector(".overlay").scrollTop), top);
  await preset("Beginner").click();
  await preset("Custom").click();
  assert.deepEqual(await kept(), mine);

  // losing the focus lets go
  await p.keyboard.down("a");
  await p.waitForTimeout(150);
  await p.evaluate(() => dispatchEvent(new Event("blur")));
  await settle();
  await p.keyboard.up("a");

  // it lasts, and the race gets it
  await p.reload();
  await p.getByRole("button", { name: "Settings" }).click();
  assert.deepEqual(await kept(), mine);
  await preset("Beginner").click();
  await p.getByRole("button", { name: "Done" }).click();
  const order = p.waitForRequest((r) => r.url().endsWith("/v1/attempts") && r.method() === "POST");
  await p.getByRole("button", { name: "Practice" }).click();
  await p.getByRole("button", { name: "Start practice" }).click();
  assert.deepEqual((await order).postDataJSON().keyboard, { preset: "beginner", steering: 0.4, release: 1.2, throttle: 0.6, brake: "immediate", progressive: true });
  await p.waitForFunction(() => carGame.game.newest?.phase === "driving", null, { timeout: 30000 });
  await p.keyboard.down("s");
  await p.waitForFunction(() => carGame.game.newest.v_mps === 0, null, { timeout: 5000 });
  const wheel = async (ms) => { // the most the front wheels turn for a tap
    await p.waitForFunction(() => Math.abs(carGame.game.newest.delta) < 1e-3);
    await p.evaluate(() => { // from every state, not from every picture: a slow computer draws too few to see a tap
      const line = carGame.game.timeline, add = line.add;
      globalThis.most = 0;
      line.add = (s, now) => { most = Math.max(most, s.delta); add.call(line, s, now); };
    });
    await p.keyboard.down("a");
    await p.waitForTimeout(ms);
    await p.keyboard.up("a");
    await p.waitForTimeout(200);
    return p.evaluate(() => most * 180 / Math.PI);
  };
  const small = await wheel(60), full = await wheel(900);
  assert.ok(small > 0.2 && small < 6, `a tap turned the wheels by ${small}°`);
  assert.ok(full > 23.9, `a long press reached only ${full}°`);
  // reset
  await p.keyboard.up("s");
  await pause(p);
  await p.getByRole("button", { name: "Menu" }).click();
  await p.evaluate(() => { globalThis.driveOn = true; }); // for the races after this
  await p.getByRole("button", { name: "Settings" }).click();
  await p.getByRole("button", { name: "Reset to standard" }).click();
  assert.deepEqual(await kept(), { preset: "standard", steering: 1, release: 1, throttle: 1, brake: "immediate", progressive: false, own: null });
  await shot("standard");

  // the Coach with a gamepad that only lies there, then with its stick, then with keys again
  await p.evaluate(() => {
    globalThis.fake = { id: "Xbox Wireless Controller (STANDARD GAMEPAD)", index: 0, connected: true, mapping: "standard", axes: [0, 0, 0, 0], buttons: Array.from({ length: 17 }, () => ({ value: 0, pressed: false })) };
    navigator.getGamepads = () => [fake, null, null, null];
  });
  await p.getByRole("button", { name: "Done" }).click();
  await p.locator('[data-k="help"] label', { hasText: "Driving Coach" }).click();
  await p.getByRole("button", { name: "Start practice" }).click();
  await p.waitForFunction(() => carGame.game.newest?.phase === "driving", null, { timeout: 60000 });
  const hints = (want) => p.waitForFunction((want) => [...document.querySelectorAll(".assist .hand kbd")].map((k) => k.textContent).join(",") === want, want, { timeout: 5000 });
  await p.keyboard.down("s");
  await p.waitForFunction(() => carGame.game.newest.v_mps === 0, null, { timeout: 5000 }); // standing: else a slow computer holds the stick for so long that the car hits the wall
  await hints("A,D,S,W");
  await shot("coach-idle-gamepad");
  await p.evaluate(() => { fake.axes = [0.5, 0, 0, 0]; });
  await hints(",,S,W");
  await p.keyboard.up("s");
  await p.evaluate(() => { fake.axes = [0, 0, 0, 0]; fake.buttons[6] = { value: 1, pressed: true }; });
  await hints(",,,");
  await p.keyboard.down("s");
  await p.evaluate(() => { fake.buttons[6] = { value: 0, pressed: false }; });
  await p.keyboard.press("a");
  await hints("A,D,S,W");
  await p.keyboard.up("s");
  console.log(`preview, presets, sliders, focus, storage, driving and hints work; a tap of 80 ms: ${standard}° standard, ${smooth}° smooth; problems:`, problems.length ? problems : "none");
  assert.equal(problems.length, 0);
} catch (e) {
  await shot("failed");
  throw e;
} finally {
  await b.close();
}
