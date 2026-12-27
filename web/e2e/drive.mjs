// Drives the real game in Chrome and measures it. Start the game first: car-game play --no-browser
//   node e2e/drive.mjs lap        a whole lap with the autopilot: frame times, result, picture
//   node e2e/drive.mjs latency    steering keys at a standstill: key to first drawn wheel movement
//   node e2e/drive.mjs retries    warm restarts: key to countdown
import { chromium } from "playwright-core";

const [what = "lap", amount = "", url = "http://127.0.0.1:8017"] = process.argv.slice(2);
const browser = await chromium.launch({ channel: "chrome", headless: !process.env.HEADED, args: ["--enable-gpu", "--use-angle=metal"] });
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
const problems = [];
page.on("console", (m) => { if (m.type() === "error") problems.push(m.text()); });
page.on("pageerror", (e) => problems.push(String(e)));
const wait = (ms) => page.waitForTimeout(ms);
const driving = () => page.waitForFunction(() => carGame.game.newest?.phase === "driving", null, { timeout: 60000 });
const stats = (a) => { a.sort((x, y) => x - y); const q = (p) => +a[Math.min(a.length - 1, Math.floor(p * a.length))].toFixed(1); return { n: a.length, p50: q(0.5), p95: q(0.95), p99: q(0.99), max: q(1) }; };
try {
  await page.goto(url);
  await page.getByRole("button", { name: "Start race" }).waitFor({ timeout: 30000 });
  const gpu = await page.evaluate(() => { const g = document.createElement("canvas").getContext("webgl2"), e = g?.getExtension("WEBGL_debug_renderer_info"); return e ? g.getParameter(e.UNMASKED_RENDERER_WEBGL) : "none"; });
  console.log("renderer:", gpu);
  if (what === "lap") {
    await page.evaluate(() => carGame.autopilot());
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
    console.log(JSON.stringify((await page.evaluate(() => carGame.perf.report())).latency));
  } else if (what === "retries") {
    await page.getByRole("button", { name: "Start race" }).click();
    await driving();
    const all = [];
    let ghosts = new Set();
    for (let i = 0; i < (+amount || 100); i++) {
      const r = await page.evaluate(async () => {
        const g = carGame.game, before = g.newest.attempt, t = performance.now();
        dispatchEvent(new KeyboardEvent("keydown", { code: "KeyR" }));
        while (!(g.newest && g.newest.attempt !== before && g.newest.phase === "countdown")) await new Promise((f) => setTimeout(f, 1));
        return [performance.now() - t, g.prepared.ghost, g.newest.ack];
      });
      all.push(r[0]);
      ghosts.add(r[1]);
      await wait(i % 4 ? 60 : 1700); // sometimes while driving, sometimes in the countdown
    }
    console.log(JSON.stringify(stats(all)), "ghosts used:", ghosts.size);
  }
  console.log("problems:", problems.length ? problems : "none");
} finally {
  await browser.close();
}
