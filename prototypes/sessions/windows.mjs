// Two real Chrome windows on one screen, each with a race of its own: what losing the focus does, and what a browser still gives to a window that has lost it.
//   APEX_PLACES=2 python -m prototypes.sessions.server --port 8027     then     node prototypes/sessions/windows.mjs http://127.0.0.1:8027
// The windows are visible, and take the focus from whoever works at this computer. No Playwright: it tells every page that it has the focus, always.
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
const url = process.argv[2] ?? "http://127.0.0.1:8027", port = 9333, wait = (ms) => new Promise((r) => setTimeout(r, ms));
const profile = mkdtempSync(`${tmpdir()}/windows-`), chrome = process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const b = spawn(chrome, [`--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, "--no-first-run", "--no-default-browser-check", ...(process.env.CI ? ["--no-sandbox"] : []), "about:blank"], { stdio: "ignore" });
const report = (what, o) => console.log(JSON.stringify({ what, ...o }));
const get = async (path) => (await fetch(`http://127.0.0.1:${port}${path}`)).json();
async function talk(address) {
  const ws = new WebSocket(address), open = new Map();
  let n = 0;
  await new Promise((r, no) => { ws.onopen = r; ws.onerror = no; });
  ws.onmessage = (e) => { const m = JSON.parse(e.data), o = open.get(m.id); if (o) { open.delete(m.id); m.error ? o[1](new Error(m.error.message)) : o[0](m.result); } };
  return (method, params = {}) => new Promise((...o) => { open.set(++n, o); ws.send(JSON.stringify({ id: n, method, params })); });
}
for (let k = 0; k < 60 && !(await get("/json/version").catch(() => null)); k++) await wait(250);
const all = await talk((await get("/json/version")).webSocketDebuggerUrl);
async function window_(name, left) {
  const { targetId } = await all("Target.createTarget", { url, newWindow: true });
  const { windowId } = await all("Browser.getWindowForTarget", { targetId });
  const place = (bounds) => all("Browser.setWindowBounds", { windowId, bounds });
  await place({ left, top: 60, width: 640, height: 520 });
  const cdp = await talk((await get("/json")).find((t) => t.id === targetId).webSocketDebuggerUrl);
  const evaluate = async (f, ...args) => {
    const r = await cdp("Runtime.evaluate", { expression: `(${f})(...${JSON.stringify(args)})`, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
    return r.result.value;
  };
  const until = async (f, ms = 40000) => { for (const end = Date.now() + ms; Date.now() < end; await wait(100)) if (await evaluate(f).catch(() => false)) return; throw new Error(`${name}: ${f} did not come true`); };
  await until(() => [...document.querySelectorAll("button")].some((x) => x.innerText.trim() === "Start race"));
  return {
    name, place, evaluate, until,
    front: async () => { await cdp("Page.bringToFront"); await wait(700); },
    start: async () => { await evaluate(() => { [...document.querySelectorAll("button")].find((x) => x.innerText.trim() === "Start race").click(); }); await until(() => globalThis.carGame?.game?.newest?.phase === "driving"); },
    resume: async () => { await evaluate(() => document.querySelector('[aria-label="Paused"] button').click()); await until(() => carGame.game.newest?.phase === "driving"); },
    /** For so long: frames, a timer of 10 ms, states, and how it stands. */
    look: (ms) => evaluate(async (ms) => {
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
  await a.resume();
  report("back to A, resumed", { a: await a.look(3000), b: await z.look(500) });
  // what if a page did not pause when it loses the focus?
  await a.evaluate(() => { carGame.game.suspend = () => {}; });
  await z.evaluate(() => { carGame.game.suspend = () => {}; });
  await z.front();
  await z.resume();
  const [va, vz] = await Promise.all([a.look(8000), z.look(8000)]);
  report("no pause on losing the focus: both visible, B in front", { a: va, b: vz });
  await z.place({ left: 0, top: 30, width: 1400, height: 860 });
  await wait(1500);
  const [ca, cz] = await Promise.all([a.look(6000), z.look(6000)]);
  report("no pause on losing the focus: B covers A", { a: ca, b: cz });
} finally {
  await all("Browser.close").catch(() => {});
  await Promise.race([new Promise((r) => b.once("exit", r)), wait(5000)]);
  rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 });
  process.exit();
}
