// Drives the real game in Chrome and measures it. Start the game first: car-game play --no-browser
//   node e2e/drive.mjs lap        a whole lap with the autopilot: frame times, result, picture
//   node e2e/drive.mjs latency    steering keys at a standstill: key to first drawn wheel movement
//   node e2e/drive.mjs retries    warm restarts: key to countdown
//   node e2e/drive.mjs endurance  practice for 30 minutes: memory of all processes, clock, frames
// A deployed game: node e2e/drive.mjs latency 150 https://game.example.com, with SESSION as in session.mjs (not endurance)
// With driving assistance: ASSIST="Driving Coach" node e2e/drive.mjs lap
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chromium } from "playwright-core";
import { pageOf, waitForStart } from "./session.mjs";

const [what = "lap", amount = "", url = "http://127.0.0.1:8017"] = process.argv.slice(2);
const browser = await chromium.launch({ channel: "chrome", headless: !process.env.HEADED, args: ["--enable-gpu", "--use-angle=metal", "--js-flags=--expose-gc"] });
const page = await pageOf(browser, url, { viewport: { width: 1920, height: 1080 } });
if (process.env.APEX_PROBE) {
  const { probe } = await import("./endurance-probe.mjs");
  await page.addInitScript(probe);
  page.on("console", (m) => { if (m.text().startsWith("APEX_PROBE ")) console.log(m.text()); });
}
const problems = [];
page.on("console", (m) => { if (m.type() === "error") problems.push(m.text()); });
page.on("pageerror", (e) => problems.push(String(e)));
const wait = (ms) => page.waitForTimeout(ms);
const driving = () => page.waitForFunction(() => carGame.game.newest?.phase === "driving", null, { timeout: 60000 });
const stats = (a) => { a.sort((x, y) => x - y); const q = (p) => a[Math.min(a.length - 1, Math.floor(p * a.length))]; return { n: a.length, p50: q(0.5), p95: q(0.95), p99: q(0.99), max: q(1) }; };
try {
  await page.goto(url);
  await page.getByRole("button", { name: "Start race" }).waitFor({ timeout: 30000 });
  const gpu = await page.evaluate(() => { const g = document.createElement("canvas").getContext("webgl2"), e = g?.getExtension("WEBGL_debug_renderer_info"); return e ? g.getParameter(e.UNMASKED_RENDERER_WEBGL) : "none"; });
  console.log("renderer:", gpu);
  if (process.env.ASSIST) await page.locator('[data-k="help"] label', { hasText: process.env.ASSIST }).click();
  if (what === "lap") {
    await page.evaluate(() => carGame.autopilot({ v: 7, lateral: 3.5 }));
    await page.getByRole("button", { name: "Start race" }).click();
    await driving();
    await page.evaluate(() => carGame.perf.reset());
    await wait(9000);
    await page.screenshot({ path: process.env.SHOT ?? "/dev/null", type: "png" }).catch(() => {});
    await page.locator(".result").waitFor({ timeout: 150000 });
    await wait(400);
    console.log(JSON.stringify(await page.evaluate(() => carGame.perf.report())));
    console.log((await page.locator(".result").innerText()).replaceAll("\n", " | "));
    if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT.replace(".png", "-result.png") });
  } else if (what === "latency") {
    await page.getByRole("button", { name: "Practice" }).click();
    await page.getByRole("button", { name: "Start practice" }).click();
    await driving();
    await page.keyboard.down("KeyS");
    await page.waitForFunction(() => carGame.game.newest.v_mps === 0, null, { timeout: 5000 });
    await page.keyboard.up("KeyS");
    await page.evaluate(() => carGame.perf.reset());
    for (let i = 0; i < (+amount || 150); i++) {
      const k = i % 2 ? "KeyA" : "KeyD";
      await page.keyboard.down(k);
      await wait(90 + (i * 7) % 17); // drifts against the frame clock
      await page.keyboard.up(k);
      await page.waitForFunction(() => Math.abs(carGame.game.newest.delta) < 0.002);
      await wait(60 + (i * 11) % 23);
    }
    console.log(JSON.stringify(stats(await page.evaluate(() => carGame.perf.latency))));
  } else if (what === "retries") {
    const requests = [], receipts = [];
    page.on("websocket", socket => {
      for (const kind of ["framesent", "framereceived"]) {
        socket.on(kind, ({ payload }) => {
          if (typeof payload !== "string" || !payload.includes("restart")) return;
          const m = JSON.parse(payload);
          if (m.type === "restart") requests.push(m.key);
          if (m.type === "restarted") receipts.push([m.key, m.attempt]);
        });
      }
    });
    await page.getByRole("button", { name: "Start race" }).click();
    await waitForStart(page, 60000);
    const base = await page.evaluate(() => carGame.game.prepared.attempt);
    const all = [], ghosts = new Set(), attempts = [];
    for (let i = 0; i < (+amount || 100); i++) {
      const r = await page.evaluate(async () => {
        const g = carGame.game, before = g.newest?.attempt, t = performance.now();
        if (!before) throw new Error("missing snapshot before retry");
        dispatchEvent(new KeyboardEvent("keydown", { code: "KeyR" }));
        while (!(g.newest && g.newest.attempt !== before && g.newest.phase === "countdown")) {
          if (performance.now() - t > 5000) throw new Error("retry never reached countdown");
          await new Promise((f) => setTimeout(f, 1));
        }
        return [performance.now() - t, g.prepared.ghost, g.newest.attempt];
      });
      all.push(r[0]);
      ghosts.add(r[1]);
      attempts.push(r[2]);
      await wait(i % 4 ? 60 : 1700); // sometimes while driving, sometimes in the countdown
    }
    console.log(JSON.stringify(stats(all)), "ghosts used:", ghosts.size);
    await wait(1000);
    const final = await page.evaluate(() => carGame.game.newest?.attempt);
    const expected = all.map((_, i) => [`r${i + 1}`, `${base}.${i + 1}`]);
    console.log("RETRY_AUDIT", JSON.stringify({ requests, receipts, attempts, final }));
    assert.deepEqual(requests, expected.map(([k]) => k));
    assert.deepEqual(receipts, expected);
    assert.deepEqual(attempts, expected.map(([, id]) => id));
    assert.equal(final, attempts.at(-1));
    assert.equal(ghosts.size, 1);
    assert.deepEqual(problems, []);
  } else if (what === "endurance") {
    const minutes = +amount || 30, run = (...a) => execFileSync(a[0], a.slice(1), { encoding: "utf8" }).trim();
    const service = run("lsof", "-ti", `tcp:${new URL(url).port}`, "-sTCP:LISTEN").split("\n")[0];
    const pids = [service, ...run("pgrep", "-P", service).split("\n")];
    assert.equal(pids.length, 5);
    function memory() {
      const rows = run("ps", "-o", "pid=,rss=", "-p", pids.join(",")).split("\n");
      const rssKiB = Object.fromEntries(rows.map(line => line.trim().split(/\s+/).map(Number)));
      assert.deepEqual(Object.keys(rssKiB).sort(), [...pids].sort());
      const rss = Object.values(rssKiB).reduce((a, b) => a + b, 0) / 1024;
      return { epoch: Date.now() / 1000, rss, rssKiB };
    }
    await page.getByRole("button", { name: "Practice" }).click();
    await page.evaluate(() => {
      carGame.autopilot({ v: 7, lateral: 3.5 });
      const w = globalThis.watch = { runs: 0, ends: 0, stops: 0, clock: [], id: "", low: Infinity };
      setInterval(() => {
        const s = carGame.game.newest;
        if (s?.phase === "driving") {
          if (s.attempt !== w.id) { w.id = s.attempt; w.runs++; w.clock = []; w.low = Infinity; }
          w.low = Math.min(w.low, performance.now() - s.tick * 10);
        }
        const b = [...document.querySelectorAll("button")].find((z) => /^(Retry|Drive on)$/.test(z.textContent.trim()));
        globalThis.apexProbe?.observe(s, b);
        if (b) { b.textContent.trim() === "Retry" ? w.ends++ : w.stops++; b.click(); }
      }, 7);
      setInterval(() => { if (w.low < Infinity) w.clock.push(w.low); w.low = Infinity; globalThis.apexProbe?.finish(); }, 10000);
    });
    await page.getByRole("button", { name: "Start practice" }).click();
    await driving();
    await page.evaluate(() => carGame.perf.reset());
    const log = [];
    let worst = 0;
    for (let m = 1; m <= minutes; m++) {
      await wait(60000);
      const z = await page.evaluate(() => { gc(); const w = watch, c = w.clock.slice(-60), r = carGame.perf.report(); carGame.perf.reset(); return { heap: performance.memory.usedJSHeapSize / 2 ** 20, runs: w.runs, ends: w.ends, stops: w.stops, lap: carGame.game.newest?.lap, span: c.length * 10, drift: c.length > 1 ? Math.max(...c) - Math.min(...c) : 0, late: r.late, frames: r.frames.n, max: r.frames.max }; });
      Object.assign(z, memory());
      // Preserve unrounded acceptance values and the exact service/worker population.
      if (process.env.APEX_PROBE) console.log("APEX_MINUTE", JSON.stringify({ minute: m, ...z }));
      log.push(z);
      worst = Math.max(worst, z.drift);
      console.log(`${String(m).padStart(2)} min  python ${z.rss.toFixed(0)} MB  page ${z.heap.toFixed(1)} MB  run ${z.runs} lap ${z.lap}  crashes ${z.ends} stops ${z.stops}  clock ${z.drift.toFixed(1)} ms in ${z.span} s  frames ${z.frames}, ${z.late} over 20 ms, longest ${z.max} ms`);
    }
    const from = log[Math.min(4, log.length - 1)], to = log.at(-1), grow = (k) => `${((to[k] / from[k] - 1) * 100).toFixed(1)} %`, sum = (k) => log.reduce((s, z) => s + z[k], 0);
    console.log(`after 5 minutes to the end: python ${grow("rss")}, page ${grow("heap")}; largest clock change within 10 minutes ${worst.toFixed(1)} ms; ${sum("late")} of ${sum("frames")} frames over 20 ms`);
  }
  console.log("problems:", problems.length ? problems : "none");
} finally {
  await browser.close();
}
