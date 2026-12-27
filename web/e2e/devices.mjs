// Clicks through the settings in Chrome with a made-up RC transmitter, then drives with it. Start the game first.
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const b = await chromium.launch({ channel: "chrome", args: ["--enable-gpu", "--use-angle=metal", "--autoplay-policy=no-user-gesture-required"] });
const p = await b.newPage({ viewport: { width: 1280, height: 860 } });
const problems = [];
p.on("pageerror", (e) => problems.push(String(e)));
p.on("console", (m) => m.type() === "error" && problems.push(m.text()));
const axes = (...a) => p.evaluate((a) => { fake.axes = a; }, a);
try {
  await p.addInitScript(() => { globalThis.fake = { id: "RC simulator cable (Vendor: 1234 Product: 5678)", index: 0, connected: true, mapping: "", axes: [0.02, 0.1, 0], buttons: [] }; navigator.getGamepads = () => [fake, null, null, null]; });
  await p.goto(process.argv[2] ?? "http://127.0.0.1:8017");
  await p.getByRole("button", { name: "Settings" }).click();
  await p.getByRole("button", { name: "Set up" }).click();
  await p.getByRole("button", { name: "Everything is at rest" }).click();
  for (const [say, on] of [["to the left", [0.02, 0.9, 0]], ["to the right", [0.02, -0.8, 0]], ["full throttle", [1, 0.1, 0]], ["full brake", [-0.9, 0.1, 0]]]) {
    await p.getByText(say).waitFor({ timeout: 3000 });
    await axes(0.02, 0.1, 0);
    await p.waitForTimeout(120);
    await axes(...on);
  }
  await p.getByText("button for reverse").waitFor({ timeout: 3000 });
  await axes(0.02, 0.1, 0);
  await p.getByRole("button", { name: "Skip" }).click();
  await p.getByRole("button", { name: "Skip" }).click();
  await axes(0.8, 0.5, 0);
  await p.waitForTimeout(100);
  if (process.env.SHOT) await p.screenshot({ path: process.env.SHOT });
  // keys: a new one, one that is taken
  await p.getByRole("button", { name: "Retry", exact: false }).click();
  await p.keyboard.press("KeyA");
  assert.match(await p.locator(".hint2").innerText(), /A already means steer left/);
  await p.keyboard.press("KeyT");
  assert.deepEqual(await p.evaluate(() => carGame.settings.input.keys.retry), ["KeyT"]);
  await axes(0.02, 0.1, 0);
  await p.getByRole("button", { name: "Done" }).click();
  await p.reload();
  await p.getByRole("button", { name: "Practice" }).click();
  await p.getByRole("button", { name: "Start practice" }).click();
  await p.waitForFunction(() => carGame.game.newest?.phase === "driving", null, { timeout: 30000 });
  await axes(-0.9, 0.1, 0);
  await p.waitForFunction(() => carGame.game.newest.v_mps === 0, null, { timeout: 5000 });
  await axes(-0.9, 0.9, 0);
  await p.waitForFunction(() => carGame.game.newest.delta > 0.41, null, { timeout: 5000 });
  await axes(0.02, 0.1, 0);
  await p.keyboard.press("KeyX"); // reverse from the keyboard, throttle from the transmitter
  await axes(0.6, 0.1, 0);
  await p.waitForFunction(() => carGame.game.newest.v_mps > 1 && Math.abs(Math.abs(carGame.game.newest.slip) - Math.PI) < 0.3, null, { timeout: 5000 });
  await p.evaluate(() => { const e = new Event("gamepaddisconnected"); e.gamepad = fake; navigator.getGamepads = () => [null]; dispatchEvent(e); });
  await p.getByText("The controller was disconnected.").waitFor({ timeout: 3000 });
  console.log("calibration, keys, driving, reverse and disconnection work; problems:", problems.length ? problems : "none");
} catch (e) {
  console.log(await p.evaluate(() => JSON.stringify([carGame.game.newest, carGame.input.read(), document.querySelector('.overlay').innerText])).catch(() => ""));
  throw e;
} finally {
  await b.close();
}
