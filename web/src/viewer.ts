// Watching a recorded lap: play, pause, jump, slow motion, and curves next to the picture. No simulation runs.
import { byTime, profile, sectors, type Profile } from "./compare.ts";
import { OUTCOMES, REASONS, lapTime } from "./format.ts";
import { helpLabel } from "./help.ts";
import type { Renderer } from "./scene.ts";
import type { Settings } from "./settings.ts";
import { FrameClock, type Trace } from "./timeline.ts";
import type { CarState, Course } from "./types.ts";
import { COLORS, Charts } from "./ui/charts.ts";
import { h } from "./ui/dom.ts";
import type { Hud } from "./ui/hud.ts";

export interface Show { course: Course; main: Trace; driver: "you" | "ai"; other: Trace | null; names: [string, string]; compare: boolean; from?: number; lap?: number }
const N = 600, RATES = [0.25, 0.5, 1, 2, 4];

export class Viewer {
  private play = h("button.play", { "aria-label": "Pause", onclick: () => this.toggle() }, "❚❚");
  private bar = h("input", { type: "range", min: "0", step: "0.01", "aria-label": "Time", oninput: () => { this.go(+this.bar.value); } });
  private clock = h("output.clock");
  private rate = h("button", { "aria-label": "Speed", onclick: () => { this.k = (this.k + 1) % RATES.length; this.rate.textContent = `${RATES[this.k]}×`; } }, "1×");
  private more = h("button", { "aria-pressed": false, onclick: () => this.split(!this.wide) }, "Curves");
  private charts = new Charts();
  private table = h("div.sectors");
  private axis = h("button.axis", { onclick: () => { this.timed = !this.timed; this.curves(); } });
  private side = h("aside", { hidden: true }, this.axis, this.charts.el, this.table);
  private timed = false; private seconds = 1;
  readonly el = h("div.viewer", this.side, h("div.controls", this.play, this.bar, this.clock, this.rate, this.more, h("button.primary", { onclick: () => this.done() }, "Close")));
  private show!: Show; private p: Profile[] = [];
  private t = 0; private k = 2; private playing = true; private then = 0; private pictures = new FrameClock(); private raf = 0; private wide = false; private i = 0;
  running = false;
  private done: () => void = () => {};

  private renderer: Renderer; private hud: Hud; private settings: Settings; private sound: (car: CarState | null, live: boolean) => void;
  constructor(renderer: Renderer, hud: Hud, settings: Settings, sound: (car: CarState | null, live: boolean) => void) {
    this.renderer = renderer; this.hud = hud; this.settings = settings; this.sound = sound;
    this.el.addEventListener("click", (e) => { if (e.detail) (document.activeElement as HTMLElement | null)?.blur(); }); // after the mouse, Space is play and pause again
    addEventListener("keydown", (e) => {
      if (!this.running || e.metaKey || e.ctrlKey || e.altKey || (e.code === "Space" && e.target instanceof HTMLButtonElement)) return;
      const jump = { ArrowLeft: -1, ArrowRight: 1, Comma: -0.05, Period: 0.05 }[e.code];
      if (jump) this.go(this.t + jump);
      else if (e.code === "Space") this.toggle();
      else if (e.code === "KeyC") this.settings.view.rotate = !this.settings.view.rotate;
      else if (e.code === "Escape") this.done();
      else return;
      e.preventDefault();
    });
  }
  open(s: Show, done: () => void) {
    this.close();
    this.show = s;
    this.done = done;
    const { course } = s, from = s.from ?? 0, points = (t: Trace) => { const c = t.rec.columns, out: number[] = []; for (let i = 0; i < t.n; i += 3) out.push(c.x[i], c.y[i]); return out; };
    this.renderer.load(course);
    this.renderer.paths([...(s.other ? [{ points: points(s.other), color: 0x4fd0e6 }] : []), { points: points(s.main), color: s.driver === "you" ? 0xff7a5c : 0x4fd0e6 }]);
    this.hud.course(course);
    this.hud.clear();
    this.p = [profile(s.main, course.length, N, from), ...(s.other ? [profile(s.other, course.length, N)] : [])];
    const laps = [{ name: s.names[0] }, ...(s.other ? [{ name: s.names[1] }] : [])];
    this.timed = false;
    this.curves();
    const v = (z: number | null) => (z == null ? "–" : (z * 3.6).toFixed(0));
    this.table.replaceChildren(h("table", h("thead", h("tr", h("th", ""), ...laps.flatMap((l) => [h("th", l.name), h("th", "top"), h("th", "slowest")]))),
      h("tbody", ...sectors(course, [this.p[0], this.p[1] ?? null]).map((r) => h("tr", h("th", { scope: "row" }, `Sector ${r.sector}`), ...laps.flatMap((_, k) => [h("td", lapTime(r.time[k])), h("td", v(r.top[k])), h("td", v(r.slowest[k]))]))))),
      h("small", "Speeds in km/h. Click a curve to jump there."));
    this.bar.max = String(s.main.duration);
    this.playing = true;
    this.play.textContent = "❚❚";
    this.running = true;
    this.then = performance.now();
    this.split(s.compare);
    this.go(0);
    const loop = (t: number) => { this.raf = requestAnimationFrame(loop); this.frame(this.pictures.next(t)); };
    loop(performance.now());
  }
  /** Against the place on the road, or against time. */
  private curves() {
    const { course, main, other, names, driver, from = 0 } = this.show, color = driver === "you" ? COLORS.you : COLORS.other;
    this.axis.textContent = this.timed ? "Show by distance" : "Show by time";
    this.seconds = Math.max(main.duration - from, other?.duration ?? 0);
    const p = this.timed ? [byTime(main, this.seconds, N, from), ...(other ? [byTime(other, this.seconds, N)] : [])] : this.p;
    const laps = p.map((q, k) => ({ name: names[k], color: k ? COLORS.other : color, p: q })), ends = this.timed ? [] : course.splits.map((g) => course.gates[g][0]);
    this.charts.set(laps, this.timed ? this.seconds : course.length, this.timed ? "s" : "m", ends, (i) => { const t = p[0].t[i]; if (t != null) { this.pause(); this.go(from + t); } });
  }
  close() {
    if (!this.running) return;
    cancelAnimationFrame(this.raf);
    this.running = false;
    this.split(false);
    this.renderer.paths([]);
    this.sound(null, false);
  }
  private split(on: boolean) {
    this.wide = on;
    this.side.hidden = !on;
    this.more.setAttribute("aria-pressed", String(on));
    document.body.classList.toggle("split", on);
  }
  private pause() { if (this.playing) this.toggle(); }
  private toggle() {
    this.playing = !this.playing;
    if (this.playing && this.t >= this.show.main.duration) this.go(0);
    this.play.textContent = this.playing ? "❚❚" : "▶";
    this.play.setAttribute("aria-label", this.playing ? "Pause" : "Play");
  }
  private go(t: number) {
    const to = Math.max(0, Math.min(this.show.main.duration, t));
    if (Math.abs(to - this.t) > 0.3) this.renderer.reset();
    this.t = to;
  }
  private frame(now: number) {
    const s = this.show, m = s.main, from = s.from ?? 0;
    if (this.playing) {
      this.t = Math.min(m.duration, this.t + Math.min(0.1, (now - this.then) / 1000) * RATES[this.k]);
      if (this.t >= m.duration) this.toggle();
    }
    this.then = now;
    const car = m.state(this.t), lapT = this.t - from, ghostT = s.other ? this.t - from : 0, meta = m.rec.meta, over = s.other ? ghostT - s.other.duration : 0;
    this.renderer.draw({ now, car, driver: s.driver, ghost: s.other && ghostT >= 0 ? s.other.pose(ghostT) : null, ghostOpacity: over > 0 ? Math.max(0, 0.6 - over * 0.3) : 0.6, moving: this.playing, view: this.settings.view });
    const place = m.value("station", this.t) / s.course.length * N, a = this.p[0].t;
    this.i = Math.max(0, Math.min(N, Math.round(place)));
    if (a[this.i] == null || Math.abs(a[this.i]! - lapT) > 1) for (let q = 0; q <= N && a[q] != null && a[q]! <= lapT; q++) this.i = q; // off the route: the last verified place
    const other = this.p[1]?.t[this.i], valid = (m.rec.columns.flags[Math.min(m.n - 1, Math.round(this.t / 0.01))] & 1) > 0, ended = this.t >= m.duration && meta.outcome !== "finished";
    const ends = this.p[0].t, sector = s.course.splits.filter((g) => { const e = ends[Math.round((s.course.gates[g][0] / s.course.length) * N)]; return e != null && e < lapT; }).length + 1;
    this.hud.update({ time: this.t >= m.duration && meta.lap_time != null && meta.outcome === "finished" ? meta.lap_time : Math.max(0, lapT), gap: other != null && a[this.i] != null ? a[this.i]! - other : null, best: null, bestLabel: "", sector: Math.min(sector, s.course.splits.length), sectors: s.course.splits.length,
      valid, reason: REASONS[meta.reason ?? ""] ?? "", car, ghost: s.other && over < 1 ? s.other.pose(ghostT) : null, reverse: false, lap: s.lap ?? null, note: `${s.names[0]} ${meta.outcome === "finished" ? lapTime(meta.lap_time) : ""}`, with: helpLabel(meta.assist) });
    this.hud.say(ended ? OUTCOMES[meta.outcome] : "", "warn");
    this.charts.at(this.timed ? Math.max(0, Math.min(N, Math.round((lapT / this.seconds) * N))) : this.i);
    this.bar.value = String(this.t);
    this.clock.textContent = `${lapTime(this.t)} / ${lapTime(m.duration)}`;
    this.sound(car, this.playing && RATES[this.k] === 1);
  }
}
