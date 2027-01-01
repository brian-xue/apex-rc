// A page of the game, local or deployed. For a deployed game, SESSION names a file with what `car-game session` printed on the server. A local game needs none.
import { readFileSync } from "node:fs";

export async function pageOf(browser, url, options = {}) {
  const at = new URL(url), here = at.protocol === "https:" && at.hostname === "localhost"; // a try of the deployment on this computer, with a certificate of its own
  const context = await browser.newContext({ ...options, ignoreHTTPSErrors: here });
  if (process.env.SESSION) await context.addCookies([{ name: "__Host-apex", value: readFileSync(process.env.SESSION, "utf8").trim(), domain: at.hostname, path: "/", secure: true, httpOnly: true, sameSite: "Lax" }]);
  return context.newPage();
}

// During initial setup a shared runner can stall the countdown (see page.mjs).
// Record at most one such pause. Keep the original deadline and never intervene during a measurement.
export async function waitForStart(page, timeout) {
  const deadline = Date.now() + timeout;
  const result = await page.waitForFunction((ci) => {
    const phase = carGame.game.newest?.phase;
    if (phase === "driving") return true;
    if (ci && phase === "countdown") {
      const text = document.querySelector('[aria-label="Paused"]')?.innerText;
      return text?.match(/.*fell behind the simulation.*/)?.[0];
    }
  }, !!process.env.CI, { timeout });
  const reason = await result.jsonValue();
  if (reason === true) return;
  console.log("Paused during setup:", reason);
  const remaining = () => Math.max(1, deadline - Date.now());
  await page.getByRole("button", { name: "Drive on", exact: true }).click({ timeout: remaining() });
  await page.waitForFunction(() => carGame.game.newest?.phase === "driving", null, { timeout: remaining() });
}
