// Two real Chrome windows on one screen, each with a race of its own: what losing the focus does, and what a browser still gives to a window that has lost it.
//   APEX_PLACES=2 python -m prototypes.sessions.server --port 8027     then     node prototypes/sessions/windows.mjs http://127.0.0.1:8027
// PLAYWRIGHT: a folder with playwright-core in it. The windows are visible, and take the focus from whoever works at this computer.
import { createRequire } from "node:module";
const { chromium } = createRequire(`${process.env.PLAYWRIGHT ?? process.cwd()}/x.js`)("playwright-core");
const url = process.argv[2] ?? "http://127.0.0.1:8027", wait = (ms) => new Promise((r) => setTimeout(r, ms));
// Chrome as people have it: Playwright would otherwise keep windows awake that nobody sees, and tell every page that it has the focus
const b = await chromium.launch({ channel: "chrome", headless: false, ignoreDefaultArgs: ["--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding", "--disable-background-timer-throttling"] });
const report = (what, o) => console.log(JSON.stringify({ what, ...o }));
async function window_(name, left) {
  const p = await (await b.newContext({ viewport: null })).newPage(), cdp = await p.context().newCDPSession(p);
  const { windowId } = await cdp.send("Browser.getWindowForTarget");
  const place = (o) => cdp.send("Browser.setWindowBounds", { windowId, bounds: o });
  await place({ left, top: 60, width: 640, height: 520 });
  await cdp.send("Emulation.setFocusEmulationEnabled", { enabled: false });
  await p.goto(url);
  await p.getByRole("button", { name: "Start race" }).waitFor();
  return {
    name, p, place,
    front: async () => { await p.bringToFront(); await wait(700); },
    start: async () => { await p.getByRole("button", { name: "Start race" }).first().click(); await p.waitForFunction(() => carGame.game.newest?.phase === "driving", null, { timeout: 60000, polling: 100 }); },
    /** For so long: frames, a timer of 10 ms, states, and how it stands. */
    look: (ms) => p.evaluate(async (ms) => {
      let frames = 0, ticks = 0, on = true, longest = 0, last = performance.now();
      const frame = () => { frames++; if (on) requestAnimationFrame(frame); }, t = setInterval(() => ticks++, 10), before = carGame.game.newest?.tick;
      const watch = setInterval(() => { const n = carGame.game.newest?.tick; if (n !== watch.n) { longest = Math.max(longest, performance.now() - last); last = performance.now(); watch.n = n; } }, 4);
      requestAnimationFrame(frame);
      const t0 = performance.now();
      await new Promise((r) => setTimeout(r, ms));
      const s = (performance.now() - t0) / 1000;
      on = false; clearInterval(t); clearInterval(watch);
      const n = carGame.game.newest;
      return { focus: document.hasFocus(), hidden: document.hidden, frames_per_s: Math.round(frames / s), timer_10ms_per_s: Math.round(ticks / s), ticks_per_s: Math.round(((n?.tick ?? 0) - (before ?? 0)) / s), phase: n?.phase,
        paused: document.querySelector('[aria-label="Paused"]')?.innerText.replace(/\s+/g, " ").slice(0, 160) ?? null };
    }, ms),
  };
}
try {
  const a = await window_("A", 40), z = await window_("B", 700);
  await a.front();
  await a.start();
  report("A races alone in front", { a: await a.look(3000) });
  await z.front();
  report("B is clicked, A is still visible", { a: await a.look(1500), b: await z.look(500) });
  await z.start();
  report("B races, A waits", { a: await a.look(1500), b: await z.look(3000) });
  await a.front();
  await a.p.locator('[aria-label="Paused"] button').first().click();
  await a.p.waitForFunction(() => carGame.game.newest?.phase === "driving", null, { timeout: 20000, polling: 100 });
  report("back to A, resumed", { a: await a.look(3000), b: await z.look(500) });
  // what if a page did not pause when it loses the focus?
  await a.p.evaluate(() => { carGame.game.suspend = () => {}; });
  await z.p.evaluate(() => { carGame.game.suspend = () => {}; });
  await z.front();
  await z.p.locator('[aria-label="Paused"] button').first().click();
  await z.p.waitForFunction(() => carGame.game.newest?.phase === "driving", null, { timeout: 20000, polling: 100 });
  const [va, vz] = await Promise.all([a.look(8000), z.look(8000)]);
  report("no pause on losing the focus: both visible, B in front", { a: va, b: vz });
  await z.place({ left: 0, top: 30, width: 1400, height: 860 });
  await wait(1500);
  const [ca, cz] = await Promise.all([a.look(6000), z.look(6000)]);
  report("no pause on losing the focus: B covers A", { a: ca, b: cz });
} finally {
  await b.close();
}
