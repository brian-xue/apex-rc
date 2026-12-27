import { lapTime, trackName } from "../format.ts";
import * as net from "../net.ts";
import type { Settings } from "../settings.ts";
import type { Catalog, Level, Mode, Order, Result } from "../types.ts";
import { choice, h } from "./dom.ts";
import { TrackMap } from "./map.ts";

const MODES: { value: Mode; text: string; about: string }[] = [
  { value: "race", text: "Race", about: "One timed lap against a ghost." },
  { value: "practice", text: "Practice", about: "Lap after lap, no opponent." },
  { value: "watch", text: "Watch", about: "See how an AI drives this track." },
];
const LEVELS: Record<string, string> = { easy: "Easy", normal: "Normal", hard: "Hard", expert: "Expert" };
const GRIPS: Record<string, string> = { dry: "Dry", damp: "Damp", wet: "Wet" };

export interface MenuActions { start(order: Order): void; records(): void; settings(): void; changed(): void }

export class Menu {
  readonly el = h("main.menu");
  private map = new TrackMap(560, 380);
  private cat: Catalog; private s: Settings; private act: MenuActions; private results: Result[] = [];
  constructor(cat: Catalog, s: Settings, act: MenuActions) {
    this.cat = cat; this.s = s; this.act = act;
    if (!cat.tracks.some((t) => t.name === s.track && t.installed)) s.track = "Austin";
    this.draw();
  }
  async refresh() {
    this.results = await net.results().catch(() => []);
    this.draw();
  }
  private get track() { return this.cat.tracks.find((t) => t.name === this.s.track)!; }
  private get levels(): Level[] { return this.track.levels[`${this.s.direction}-${this.s.grip}`] ?? []; }
  private get best(): Result | undefined {
    return this.results.find((r) => r.best && r.track === this.s.track && r.direction === this.s.direction && r.grip === this.s.grip && r.handling === this.s.handling);
  }
  private set<K extends keyof Settings>(k: K, v: Settings[K]) { this.s[k] = v; this.act.changed(); this.draw(); }

  order(): Order | null {
    const s = this.s, base = { track: s.track, direction: s.direction, grip: s.grip, handling: s.handling, power: s.power };
    if (s.mode === "practice") return { mode: "practice", ...base };
    if (s.opponent === "best" && s.mode === "race") return this.best ? { mode: "personal", ...base } : null;
    if (s.opponent === "custom" && s.custom) return { mode: s.mode, ...base, opponent: { driver: s.custom } };
    const l = this.levels.find((z) => z.name === s.opponent);
    return l && !l.missing_policy ? { mode: s.mode, ...base, opponent: { level: l.name } } : null;
  }

  /** Below the opponent choice: nothing, or how to fix what is missing. */
  protected extra(): Node | null { return null; }

  draw() {
    const s = this.s, focus = (document.activeElement as HTMLInputElement | null)?.closest(".choice, select")?.getAttribute("data-k");
    if (s.mode !== "practice" && s.opponent !== "custom" && !(s.opponent === "best" && s.mode === "race") && !this.levels.some((l) => l.name === s.opponent)) {
      s.opponent = (this.levels.find((l) => l.name === "normal") ?? this.levels[0])?.name ?? "custom";
    }
    const order = this.order(), best = this.best, level = this.levels.find((l) => l.name === s.opponent);
    const opponents = [
      ...this.levels.map((l) => ({ value: l.name, text: LEVELS[l.name] ?? l.name, note: l.missing_policy ? "policy missing" : l.time ? lapTime(l.time) : "", disabled: l.missing_policy })),
      ...(s.mode === "race" ? [{ value: "best", text: "Your best", note: best ? lapTime(best.lap_time) : "no lap yet", disabled: !best }] : []),
      ...this.more(),
    ];
    const rows: [string, HTMLElement][] = [
      ["direction", choice("Direction", this.cat.directions.map((d) => ({ value: d, text: d === "forward" ? "Forward" : "Reverse" })), s.direction, (v) => this.set("direction", v))],
      ["grip", choice("Road", Object.entries(this.cat.grips).map(([k, g]) => ({ value: String(g), text: GRIPS[k] ?? k, note: `grip ${Math.round(g * 100)} %` })), String(s.grip), (v) => this.set("grip", +v))],
    ];
    if (s.mode !== "watch") rows.push(["handling", choice("Handling", [
      { value: "simcade" as const, text: "Simcade", note: "helps you, good for keys" }, { value: "simulation" as const, text: "Simulation", note: "no help at all" }], s.handling, (v) => this.set("handling", v))]);
    if (s.mode !== "practice") rows.push(["opponent", choice(s.mode === "watch" ? "Driver" : "Opponent", opponents, s.opponent, (v) => this.set("opponent", v))]);
    for (const [k, el] of rows) el.dataset.k = k;

    const pick = h("select", { onchange: (e: Event) => this.set("track", (e.target as HTMLSelectElement).value), "aria-label": "Track", "data-k": "track" },
      ...this.cat.tracks.map((t) => h("option", { value: t.name, selected: t.name === s.track, disabled: !t.installed }, trackName(t.name) + (t.installed ? "" : " (not installed)"))));
    this.el.replaceChildren(
      h("header", h("h1", "Apex ", h("b", "RC")), h("nav", ...MODES.map((m) => h("button", { className: m.value === s.mode ? "on" : "", "aria-pressed": m.value === s.mode, onclick: () => this.set("mode", m.value) }, m.text)),
        h("button", { onclick: () => this.act.records() }, "Records"), h("button", { onclick: () => this.act.settings() }, "Settings"))),
      h("section.setup", h("p.about", MODES.find((m) => m.value === s.mode)!.about), h("label.track", h("span", "Track"), pick), ...rows.map(([, el]) => el),
        this.extra(),
        level?.missing_policy ? h("p.hint", "This driver needs a learned policy. Install it with: car-game setup") : null,
        h("button.primary", { disabled: !order, onclick: () => { const o = this.order(); if (o) this.act.start(o); } }, s.mode === "watch" ? "Watch the lap" : s.mode === "practice" ? "Start practice" : "Start race"),
        s.mode === "watch" ? null : h("p.keys", h("kbd", "A"), h("kbd", "D"), " steer  ", h("kbd", "W"), " throttle  ", h("kbd", "S"), " brake  ", h("kbd", "X"), " reverse  ", h("kbd", "R"), " retry. A gamepad works too.")),
      h("section.preview", this.map.el, h("dl", h("dt", "Length"), this.len, h("dt", "Your best"), h("dd", best ? lapTime(best.lap_time) : "–"))));
    void this.preview();
    if (focus) (this.el.querySelector(`[data-k="${focus}"] input:checked, select[data-k="${focus}"]`) as HTMLElement | null)?.focus();
  }
  protected more(): { value: string; text: string; note?: string; disabled?: boolean }[] { return []; }
  private len = h("dd", "–");
  private drawn = "";
  private async preview() {
    const t = this.s.track;
    if (this.drawn === t) return;
    this.drawn = t;
    try {
      const p = await net.preview(t);
      if (this.s.track !== t) return;
      this.map.track(p.points, [p.points[0], p.points[1]], 9);
      this.len.textContent = `${Math.round(p.length)} m`;
    } catch { this.drawn = ""; }
  }
  /** Space or Enter anywhere starts. */
  startNow() { const o = this.order(); if (o) this.act.start(o); }
}
