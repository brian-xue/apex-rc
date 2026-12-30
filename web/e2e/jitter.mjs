// Records what every picture really shows while the page drives itself, to find out why it shakes. Start the game first: car-game play --no-browser
//   node e2e/jitter.mjs out.json --v 20 --view fixed|turning --track MexicoCity --seconds 28 [--mode race|practice] [--assist off|speed|steering|coach] [--countdown] [--headless] [--url http://127.0.0.1:8017]
// Per picture: the browser's frame time, the clock of the game, the tick it drew, the pose, the camera, and when the display showed it (from Chrome's own trace).
// With --countdown it begins with the first picture of the countdown, else at GO. Per state of the simulation: tick and arrival. Only a visible window has a real display clock: without a screen, Chrome makes one up that is even. tools/jitter.py reads the file.
import { writeFileSync } from "node:fs";
import { parseArgs } from "node:util";
import { chromium } from "playwright-core";
import { pageOf } from "./session.mjs";

const text = (d) => ({ type: "string", default: d }), flag = { type: "boolean", default: false };
const { positionals: [out = "jitter.json"], values: o } = parseArgs({ allowPositionals: true, options: {
  v: text("20"), lateral: text("4"), view: text("fixed"), track: text("MexicoCity"), seconds: text("28"), mode: text("race"), assist: text("off"), headless: flag, countdown: flag, url: text("http://127.0.0.1:8017") } });
const browser = await chromium.launch({ channel: "chrome", headless: o.headless, args: ["--enable-gpu", "--use-angle=metal", "--mute-audio"] });
const page = await pageOf(browser, o.url, { viewport: { width: 1470, height: 840 }, deviceScaleFactor: 2 });
const problems = [];
page.on("pageerror", (e) => problems.push(String(e)));
page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
try {
  await page.addInitScript(() => {
    const raf = globalThis.requestAnimationFrame.bind(globalThis);
    globalThis.rec = { on: false, frame: 0, frames: [], states: [] };
    globalThis.requestAnimationFrame = (f) => raf((t) => { rec.frame = t; f(t); });
  });
  await page.goto(o.url);
  await page.getByRole("button", { name: "Start race" }).waitFor({ timeout: 30000 });
  const record = async () => {
    await browser.startTracing(page, { categories: ["benchmark", "blink.user_timing"] });
    await page.evaluate(() => { performance.mark("jitter"); rec.on = true; });
  };
  if (o.countdown) await record();
  await page.evaluate(({ v, lateral, view, track, assist, mode }) => {
    const { game, settings, autopilot, start } = carGame, { renderer, timeline } = game;
    Object.assign(settings.view, { rotate: view === "turning", zoom: 1, reducedMotion: false });
    const add = timeline.add.bind(timeline), draw = renderer.draw.bind(renderer);
    timeline.add = (s, now) => { if (rec.on) rec.states.push([s.tick, now]); add(s, now); };
    renderer.draw = (s) => {
      draw(s);
      const { cam, app } = renderer, c = s.car;
      if (rec.on && c) rec.frames.push([rec.frame, s.now, performance.now(), game.drawn ?? timeline.tick(s.now), timeline.newest.tick, c.x, c.y, c.yaw, c.v_mps, c.slip, c.yaw_rate, c.delta, cam.x, cam.y, cam.angle, cam.scale, app.screen.width, app.screen.height]);
    };
    autopilot({ v, lateral });
    start({ mode, track, opponent: mode === "race" ? { level: "normal" } : undefined, direction: "forward", grip: 1, handling: "simcade", power: 0.5, assist: { mode: assist, pace: 0.8, guides: ["line", "speed", "cues"] } });
  }, { ...o, v: +o.v, lateral: +o.lateral });
  await page.waitForFunction(() => carGame.game.newest?.phase === "driving", null, { timeout: 90000 });
  await page.evaluate(() => { carGame.game.input.onLost = () => {}; }); // whoever sits at this computer may click elsewhere
  if (!o.countdown) await record();
  await page.waitForFunction(() => !document.querySelector(".overlay").hidden, null, { timeout: +o.seconds * 1000 }).catch(() => {}); // the end of the lap, or a wall, comes sooner
  const got = await page.evaluate(() => { rec.on = false; return { frames: rec.frames, states: rec.states, phase: document.querySelector(".overlay").innerText.slice(0, 60).replaceAll("\n", " ") || "driving" }; });
  const { traceEvents: events } = JSON.parse(await browser.stopTracing()), mark = events.find((e) => e.name === "jitter"), zero = mark.ts / 1000 - mark.args.data.startTime;
  got.shown = events.filter((e) => e.name === "Display::FrameDisplayed").map((e) => e.ts / 1000 - zero).sort((a, b) => a - b);
  writeFileSync(out, JSON.stringify({ about: o, ...got }));
  console.log(out, got.frames.length, "frames", got.states.length, "states", got.shown.length, "shown; at the end:", got.phase, "problems:", problems.length ? problems : "none");
} finally {
  await browser.close();
}
