// The driving assistance in Chrome: every mode chosen in the menu, who has which control, what the switches do, and what stays in the records. Start the game first.
import assert from "node:assert/strict";
import { open } from "./page.mjs";

const { b, p, problems, url, shot, click, driving, pause, slow, failed } = await open();
const mode = (name) => p.locator('[data-k="help"] label', { hasText: name }).click();
const owners = () => p.locator(".assist .who").allInnerTexts().then((t) => t.map((x) => x.toLowerCase()));
const until = (f, arg, ms = 20000) => p.waitForFunction(f, arg, { timeout: ms });
const now = (f) => p.evaluate(f);
/** A player who does what the display says, with the controls that are the player's. */
const follow = (o = {}) => p.evaluate((o) => {
  carGame.input.read = () => {
    const s = carGame.game.newest, a = s?.assist, v = s?.v_mps ?? 0, most = Math.min(1, (Math.atan(3.4 / Math.max(v, 0.1) ** 2) + 0.15) / 0.4189); // Simcade gives less lock at speed
    const steer = a?.steering === "you" && a.steer !== undefined ? Math.max(-1, Math.min(1, a.steer / 0.4189 / most)) : 0;
    return { steer, throttle: +(a?.pedals === "you" && (a.action === "go" || a.action === "hold")), brake: +(a?.pedals === "you" && a.action === "brake"), gear: "F", ...o };
  };
}, o);
/** With real keys, from full speed: the R beside the speed is the gear that is in, not the one asked for. */
const gears = async () => {
  await now(() => { delete carGame.input.read; });
  await p.keyboard.press("KeyR");
  await until(() => carGame.game.newest?.phase === "countdown");
  await driving();
  // looks at every frame: what was asked for, what the simulation says, what is on screen
  await now(() => {
    const seen = (globalThis.seen = []), look = () => { const s = carGame.game.newest; if (globalThis.seen !== seen) return; if (s?.phase === "driving") seen.push([carGame.input.gear, s.gear, document.querySelector(".gear").textContent, s.v_mps]); requestAnimationFrame(look); };
    look();
  });
  const shows = (r) => until((r) => document.querySelector(".gear").textContent === r, r);
  await p.keyboard.press("KeyX");
  await p.keyboard.down("KeyS");
  await shows("R");
  await p.keyboard.up("KeyS");
  await p.keyboard.down("KeyW");
  await until(() => carGame.game.newest.v_mps > 1);
  await p.keyboard.up("KeyW");
  await p.keyboard.press("KeyX");
  await p.keyboard.down("KeyS");
  await shows("");
  await p.keyboard.up("KeyS");
  const seen = await now(() => { const z = globalThis.seen; globalThis.seen = null; return z; });
  assert.ok(seen.some(([asked, is, shown, v]) => asked === "R" && is === "F" && shown === "" && v > 2), "asked for at speed: no R yet");
  assert.ok(seen.some(([asked, is, shown]) => asked === "F" && is === "R" && shown === "R"), "still rolling back: R stays");
  let late = 0;
  for (const [, is, shown] of seen) { late = (is === "R") === (shown === "R") ? 0 : late + 1; assert.ok(late < 4, "the display follows the simulation"); }
};
const menu = async () => { await pause(); await click("Menu", { exact: true }); await now(() => { globalThis.driveOn = true; delete carGame.input.read; }); };
try {
  await p.goto(url);
  await p.getByRole("button", { name: "Start race" }).waitFor();

  // Off: nothing new on screen, nothing new in the simulation
  assert.ok(await p.locator('[data-k="help"] input').first().isChecked());
  await click("Start race");
  await driving();
  assert.equal(await now(() => carGame.game.newest.assist), undefined);
  assert.equal(await now(() => carGame.game.prepared.assist), null);
  assert.ok(await p.locator(".assist").isHidden());
  await gears();
  await menu();

  // Auto Speed: the AI has the pedals, the player the wheel, and the brake always counts
  await mode("Auto Speed");
  await shot("help-menu");
  await follow();
  await click("Start race");
  await driving();
  assert.deepEqual(await owners(), ["you", "ai"]);
  assert.match(await p.locator(".with").innerText(), /Auto Speed 60 %/);
  await until(() => carGame.game.newest.station_m > 48);
  assert.ok(await now(() => carGame.game.renderer.advice.visible));
  assert.ok(await p.locator(".cue").isVisible());
  await shot("help-speed");
  await follow({ brake: 1 });
  await until(() => carGame.game.newest.v_mps < 1);
  assert.equal(await now(() => carGame.game.newest.phase), "driving");
  await follow({ throttle: 0 });
  await until(() => carGame.game.newest.v_mps > 2); // the AI drives on by itself
  await gears();
  await menu();

  // into reverse and out of it with real keys, one of them changed: every step is said when it is due, and whose the pedals are
  await now(() => { carGame.settings.input.keys.reverse = ["KeyQ"]; });
  const says = (text) => until((t) => document.querySelector(".cue:not([hidden])")?.textContent.includes(t), text);
  await click("Start race");
  await driving();
  await p.keyboard.press("KeyQ"); // much too fast for it
  await says("Still rolling forwardsHold S until the car stands, or press Q");
  await p.keyboard.down("KeyS");
  await says("Reverse gearHold W to back up");
  assert.deepEqual(await owners(), ["you", "you"]);
  await shot("help-reverse");
  await p.keyboard.up("KeyS");
  await p.keyboard.down("KeyW");
  await says("Backing upEnough room? Hold S, press Q, then the AI drives on");
  await shot("help-backing");
  await p.keyboard.up("KeyW");
  await p.keyboard.down("KeyS");
  await says("Reverse gear");
  await p.keyboard.press("KeyQ");
  await p.keyboard.up("KeyS");
  await says("The AI has the pedals");
  assert.deepEqual(await owners(), ["you", "ai"]);
  await p.keyboard.down("KeyA"); // across the road, towards the wall
  await says("Wall aheadThe pedals are yours. Press Q, then hold W to back up");
  assert.deepEqual(await owners(), ["you", "you"]);
  await shot("help-wall");
  await p.keyboard.up("KeyA");
  assert.equal(await now(() => carGame.game.newest.phase), "driving");
  await p.keyboard.press("KeyR"); // a retry in the middle of it: the AI has the pedals, forwards
  await p.waitForFunction(() => carGame.game.newest?.phase === "driving" && carGame.game.newest.attempt.endsWith(".1"), null, { timeout: 20000 });
  assert.deepEqual(await owners(), ["you", "ai"]);
  assert.equal(await now(() => carGame.game.newest.assist.gear), "F");
  await menu();
  assert.match(await p.locator(".keys").innerText(), /Q\s+reverse gear/);
  await now(() => { carGame.settings.input.keys.reverse = ["KeyX"]; });

  // Auto Steering: without a hand on the wheel, and with a key held that no longer steers
  await mode("Auto Steering");
  await click("Practice");
  assert.ok(await p.locator('[data-k="help"] label', { hasText: "Auto Steering" }).locator("input").isChecked());
  await click("Start practice");
  await p.keyboard.down("KeyA");
  await driving();
  assert.deepEqual(await owners(), ["ai", "you"]);
  assert.ok(await p.locator(".aim").isVisible());
  await until(() => carGame.game.newest.v_mps < 3 || carGame.game.newest.phase === "ended"); // it rolls, between two walls
  assert.equal(await now(() => carGame.game.newest.phase), "driving");
  await p.keyboard.up("KeyA");
  await p.keyboard.down("KeyW");
  await until(() => carGame.game.newest.v_mps > 4.5);
  await p.keyboard.up("KeyW");
  assert.ok(slow() || await now(() => carGame.game.newest.valid)); // a pause takes the lap out of the records
  await shot("help-steering");
  await gears();
  await menu();

  // Coach: only what is switched on is shown, and the player does it all
  await click("Race", { exact: true });
  await mode("Driving Coach");
  for (const t of ["Line on the road", "Speed to aim for"]) await p.locator(".help .toggle", { hasText: t }).click();
  await follow();
  await click("Start race");
  await driving();
  assert.deepEqual(await owners(), ["you", "you"]);
  await until(() => carGame.game.newest.station_m > 20);
  assert.ok(await p.locator(".aim").isHidden());
  assert.ok(!await now(() => carGame.game.renderer.advice.visible));
  assert.ok(await p.locator(".rail .band").isVisible());
  await gears();
  await now(() => { carGame.input.read = () => ({ steer: 1, throttle: 1, brake: 0, gear: "F" }); });
  await p.getByRole("heading", { name: "Hit a wall" }).waitFor({ timeout: 20000 });
  assert.match(await p.locator(".overlay").innerText(), /Driven with Driving Coach 60 %/);
  await shot("help-result");
  await click("Menu", { exact: true });

  // records and replay say how it was driven, choices survive, and nobody is assisted while watching
  await click("Records");
  await p.getByRole("button", { name: "Replay" }).first().waitFor();
  assert.match(await p.locator(".records tbody tr").first().innerText(), /Driving Coach 60 %/);
  await shot("help-records");
  await click("Replay");
  await until(() => carGame.viewer.t > 0.5);
  assert.match(await p.locator(".with").innerText(), /Driving Coach 60 %/);
  assert.ok(await p.locator(".assist").isHidden());
  await p.keyboard.press("Escape");
  await p.reload();
  await p.getByRole("button", { name: "Start race" }).waitFor();
  assert.ok(await p.locator('[data-k="help"] label', { hasText: "Driving Coach" }).locator("input").isChecked());
  assert.equal(await p.locator(".help .toggle input:checked").count(), 3);
  await click("Watch");
  assert.equal(await p.locator('[data-k="help"]').count(), 0);
  assert.deepEqual(problems, [], "errors in the page");
  console.log("the assistance works; problems: none", slow());
} catch (e) {
  await failed();
  throw e;
} finally {
  await b.close();
}
