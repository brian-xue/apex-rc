// Chrome with the game in it, and what the browser tests do again and again.
// On a shared computer (CI is set), the game may pause itself because it cannot keep real time. Then this drives on, as a player would, and counts it.
import { chromium } from "playwright-core";
import { pageOf } from "./session.mjs";

/** On a shared computer: a page that goes on when the game has paused itself. */
export async function drivesOn(p, pauses) {
  if (!process.env.CI) return;
  await p.exposeFunction("paused", (why) => { pauses.push(why); console.log("paused:", why); });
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

/** Pauses the race, and it stays paused: from here on, the next click decides. */
export async function pause(p) {
  await p.evaluate(() => { globalThis.driveOn = false; });
  const paused = p.getByRole("heading", { name: "Paused" });
  if (!(await paused.isVisible())) await p.keyboard.press("Escape"); // else the computer was too slow a moment ago, and Escape would drive on
  await paused.waitFor();
}

export async function open() {
  const shots = process.env.SHOTS;
  const url = process.argv[2] ?? "http://127.0.0.1:8017";
  const b = await chromium.launch({ channel: "chrome", args: [`--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE ${new URL(url).hostname}`, "--enable-gpu", "--use-angle=metal"] });
  const p = await pageOf(b, url, { viewport: { width: 1440, height: 860 }, acceptDownloads: true });
  const problems = [], pauses = [];
  p.on("pageerror", (e) => problems.push(String(e)));
  p.on("console", (m) => m.type() === "error" && problems.push(m.text()));
  await drivesOn(p, pauses);
  return {
    b, p, problems, pauses, url,
    shot: (n) => (shots ? p.screenshot({ path: `${shots}/${n}.png` }) : null),
    click: (name, o = {}) => p.getByRole("button", { name, ...o }).first().click(),
    driving: () => p.waitForFunction(() => carGame.game.newest?.phase === "driving", null, { timeout: 40000 }),
    pause: () => pause(p),
    async restart() {
      const id = await p.evaluate(() => carGame.game.newest.attempt);
      await p.keyboard.press("KeyR");
      await p.waitForFunction((id) => carGame.game.newest?.attempt !== id && carGame.game.newest?.phase === "driving", id, { timeout: 40000 });
    },
    slow: () => (pauses.length ? `; ${pauses.length} pauses, because this computer is too slow` : ""),
    async failed() {
      if (shots) await p.screenshot({ path: `${shots}/failed.png` });
      console.log(problems, (await p.locator(".overlay").innerText().catch(() => "")).slice(0, 300));
    },
  };
}
