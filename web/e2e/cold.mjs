// Several races in one browser, each recorded from before it is ordered: are the first ones less smooth than the later ones, and why? tools/cold.py reads the file.
//   node e2e/cold.mjs out.json --rounds "Shanghai retry retry Spa Shanghai" [--profile folder] [--seconds 34] [--url http://127.0.0.1:8017] [--assist steering] [--view fixed] [--deep]
// A round is a track (ordered from the menu), ``retry`` (the key R, while driving) or ``reload`` (the page is loaded again, then the track before). Without --profile the browser is
// a new one with nothing in its caches; with it, the folder is used and kept. When the display showed each picture comes from Chrome's own trace. --deep keeps all of that trace, for single hitches.
// --awdl "0 2": macOS only. In these rounds the radio of this Mac also serves AWDL (what AirDrop and Handoff use), as it does by itself now and then. No setting is changed, and it ends with the round.
// --page folder: the page comes from this build, and everything else from --url. So a change of the page can be tried with a deployed game that does not have it. Not for a game on this computer: Chrome does not let such a page connect to it.
// No lap is ever finished here: a race that is left saves nothing on the server. The car keeps to what the driving help says, so it needs --assist steering or coach.
import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { extname, join } from "node:path";
import { parseArgs } from "node:util";
import { chromium } from "playwright-core";

const text = (d) => ({ type: "string", default: d }), flag = { type: "boolean", default: false };
const { positionals: [out = "cold.json"], values: o } = parseArgs({ allowPositionals: true, options: {
  rounds: text("Shanghai retry retry"), profile: text(""), seconds: text("34"), url: text("http://127.0.0.1:8017"), assist: text("steering"), view: text("fixed"), v: text("7"), awdl: text(""), page: text(""), deep: flag, headless: flag } });
const folder = o.profile || mkdtempSync(join(tmpdir(), "apex-cold-"));
const context = await chromium.launchPersistentContext(folder, { channel: "chrome", headless: o.headless, args: ["--enable-gpu", "--use-angle=metal", "--mute-audio"], viewport: { width: 1470, height: 840 }, deviceScaleFactor: 2 });
const at = new URL(o.url), problems = [];
/** Is the lock screen on? Playwright keeps the page drawing behind it, but then no display shows what is recorded. */
const isLocked = () => process.platform === "darwin" && /"CGSSessionScreenIsLocked"\s*=\s*Yes/.test(spawnSync("ioreg", ["-n", "Root", "-d1"], { encoding: "utf8" }).stdout ?? "");
const locked = isLocked();
if (process.env.SESSION) await context.addCookies([{ name: "__Host-apex", value: readFileSync(process.env.SESSION, "utf8").trim(), domain: at.hostname, path: "/", secure: true, httpOnly: true, sameSite: "Lax" }]);

/** Runs in the page before anything of the game: what the browser, the graphics and the connection do, each with its time. */
function watch() {
  const now = () => performance.now();
  const rec = globalThis.rec = { frames: [], states: [], pings: [], sent: [], gl: [], long: [], marks: [], round: -1, frame: 0, began: 0 };
  rec.mark = (name) => rec.marks.push([name, now()]);
  const raf = requestAnimationFrame.bind(globalThis);
  globalThis.requestAnimationFrame = (f) => raf((t) => { rec.frame = t; rec.began = now(); f(t); const last = rec.frames.at(-1); if (last && last.length === 19) last.push(now()); });
  new PerformanceObserver((l) => { for (const e of l.getEntries()) rec.long.push([e.startTime, e.duration]); }).observe({ type: "longtask", buffered: true });
  const Socket = WebSocket;
  globalThis.WebSocket = class extends Socket {
    constructor(...a) {
      super(...a);
      rec.mark("connect");
      this.addEventListener("open", () => { rec.mark("open"); this.asks = setInterval(() => { if (this.readyState === 1) super.send(JSON.stringify({ v: 1, type: "ping", t: now() })); }, 100); });
      this.addEventListener("close", () => clearInterval(this.asks));
      this.addEventListener("message", (e) => {
        const t = now(), d = e.data;
        if (d.startsWith('{"v":1,"type":"state"')) rec.states.push([rec.round, +/"tick":(-?\d+)/.exec(d)[1], t, +/"ack":(\d+)/.exec(d)[1], d.length, /"attempt":"([^"]+)"/.exec(d)[1], +/"x":([-\d.e]+)/.exec(d)[1], +/"y":([-\d.e]+)/.exec(d)[1]]);
        else if (d.includes('"pong"')) rec.pings.push([rec.round, JSON.parse(d).t, t]);
      });
    }
    send(d) { if (d.includes('"type":"input"')) rec.sent.push([rec.round, +/"seq":(\d+)/.exec(d)[1], now()]); super.send(d); }
  };
  const get = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function (kind, ...a) {
    const g = get.call(this, kind, ...a);
    if (g && kind.startsWith("webgl") && !g.watched) {
      g.watched = true;
      for (const k of ["compileShader", "linkProgram", "getProgramParameter", "getShaderParameter", "getActiveUniform", "texImage2D", "texSubImage2D", "generateMipmap", "bufferData", "bufferSubData"]) {
        const f = g[k];
        g[k] = function (...z) { const t = now(), r = f.apply(g, z), took = now() - t; if (took > 0.3 || k === "linkProgram" || k === "texImage2D") rec.gl.push([k, t, took]); return r; };
      }
    }
    return g;
  };
}
/** Runs once the game is there: what each picture shows. */
function follow(v) {
  const { game, input } = carGame, { renderer, timeline } = game, draw = renderer.draw.bind(renderer);
  renderer.draw = (s) => {
    const from = performance.now();
    draw(s);
    const c = s.car, { cam } = renderer, n = timeline.newest;
    if (c) rec.frames.push([rec.round, rec.frame, rec.began, s.now, from, performance.now(), game.drawn, n.tick, Math.min(...timeline.offsets), c.x, c.y, c.yaw, c.v_mps, c.slip, cam.x, cam.y, cam.angle, cam.scale, n.phase === "driving" ? 1 : 0]);
  };
  input.read = () => { // the help steers, and says when to brake
    const n = timeline.newest, zone = n?.assist?.zones?.[0]?.[2], fast = (n?.v_mps ?? 0) > v;
    return { steer: 0, throttle: zone === "go" && !fast ? 0.8 : 0, brake: zone === "brake" ? 0.8 : 0, gear: "F", keys: "" };
  };
  input.onLost = () => {};
}

const kinds = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2", ".woff": "font/woff" };
if (o.page) await context.route((u) => u.origin === at.origin && (u.pathname === "/" || u.pathname.startsWith("/assets/")), (r) => {
  const f = new URL(r.request().url()).pathname.replace(/^\/$/, "/index.html");
  return r.fulfill({ body: readFileSync(join(o.page, f)), contentType: kinds[extname(f)] ?? "application/octet-stream" });
});
const page = context.pages()[0] ?? (await context.newPage());
page.on("pageerror", (e) => problems.push(String(e)));
page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
const load = async () => {
  await page.goto(o.url);
  await page.getByRole("button", { name: "Start race" }).waitFor({ timeout: 30000 });
  await page.waitForTimeout(1500);
  await page.evaluate(follow, +o.v);
};
let radio = null;
const calm = async () => { if (radio) { radio.kill(); radio = null; await page.waitForTimeout(6000); } }; // AWDL stays on for a few seconds
const parts = []; // a page that is loaded again begins a new clock
const collect = async () => parts.push(await page.evaluate(() => { performance.mark("cold"); const { frames, states, pings, sent, gl, long, marks } = rec; return { frames, states, pings, sent, gl, long, marks, end: performance.now(), origin: performance.timeOrigin }; }));
try {
  await page.addInitScript(watch);
  await page.addInitScript(({ assist, view }) => {
    localStorage.setItem("car-game.settings.1", JSON.stringify({ track: "Shanghai", help: { mode: assist, pace: 0.8, guides: { line: true, speed: true, steering: true, cues: true, sound: true } }, view: { rotate: view === "turning", zoom: 1, reducedMotion: false } }));
  }, o);
  const browser = context.browser() ?? context;
  await browser.startTracing(page, { categories: ["benchmark", "blink.user_timing", ...(o.deep ? ["devtools.timeline", "v8", "gpu", "disabled-by-default-v8.gc"] : [])] });
  await load();
  const names = o.rounds.split(/\s+/).filter(Boolean), rounds = [];
  let track = "";
  for (const [i, name] of names.entries()) {
    const retry = name === "retry", noisy = o.awdl.split(/\s+/).includes(String(i));
    if (!noisy) await calm();
    else if (!radio) { radio = spawn("dns-sd", ["-includeAWDL", "-R", "measuring", "_apextest._udp", "local", "40404"], { stdio: "ignore" }); await page.waitForTimeout(2000); }
    if (name === "reload") { await collect(); await load(); }
    else if (!retry) track = name;
    if (!retry && i && name !== "reload") { // back to the menu, as a player goes there
      await page.keyboard.press("Escape");
      await page.getByRole("heading", { name: "Paused" }).waitFor();
      await page.locator(".overlay button", { hasText: /menu/i }).click();
      await page.waitForTimeout(700);
    }
    const before = await page.evaluate((i) => { rec.round = i; rec.mark(`round ${i}`); return carGame.game.newest?.attempt; }, i);
    if (retry) await page.keyboard.press("KeyR");
    else {
      await page.evaluate((t) => { carGame.settings.track = t; }, track);
      await page.getByRole("button", { name: "Start race" }).click();
    }
    await page.waitForFunction((b) => { const n = carGame.game.newest; return n && n.attempt !== b && n.phase === "driving"; }, before, { timeout: 120000 });
    await page.evaluate(() => { rec.mark("driving"); carGame.game.input.onLost = () => {}; }); // whoever sits at this computer may click elsewhere
    const over = await page.waitForFunction(() => !document.querySelector(".overlay").hidden, null, { timeout: +o.seconds * 1000 }).then(() => true, () => false);
    const said = over ? await page.locator(".overlay").innerText() : "";
    rounds.push({ name, track, awdl: noisy, over: said.slice(0, 80).replaceAll("\n", " ") });
    if (over) { console.log(`round ${i} (${name}) ended early: ${said.slice(0, 80).replaceAll("\n", " ")}`); break; }
  }
  await collect();
  const trace = await browser.stopTracing(), { traceEvents: events } = JSON.parse(trace);
  if (o.deep) writeFileSync(out.replace(".json", ".trace.json"), trace);
  const zeros = events.filter((e) => e.name === "cold").map((e) => e.ts / 1000 - e.args.data.startTime), shown = events.filter((e) => e.name === "Display::FrameDisplayed").map((e) => e.ts / 1000).sort((a, b) => a - b);
  parts.forEach((p, i) => { p.shown = shown.map((t) => +(t - zeros[i]).toFixed(3)).filter((t) => t > 0 && t < (p.end ?? Infinity)); });
  if (await page.evaluate(() => carGame.game.running && document.querySelector(".overlay").hidden)) { await page.keyboard.press("Escape"); await page.locator(".overlay button", { hasText: /menu/i }).click(); await page.waitForTimeout(300); }
  const hidden = locked || isLocked();
  if (hidden) console.log("The screen was locked: nobody could see these pictures, so do not judge by them how even they are.");
  writeFileSync(out, JSON.stringify({ about: { ...o, fresh: !o.profile, locked: hidden, when: new Date().toISOString() }, rounds, parts }));
  console.log(out, rounds.map((r) => r.name).join(" "), "problems:", problems.length ? problems : "none");
} finally {
  radio?.kill();
  await context.close();
  if (!o.profile) rmSync(folder, { recursive: true, force: true });
}
