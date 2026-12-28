import { Bests } from "../bests.ts";
import { lapTime, trackName } from "../format.ts";
import { GUIDES, HELP, helpLabel } from "../help.ts";
import { keyName, type Action } from "../input.ts";
import * as net from "../net.ts";
import { ordered } from "../keyboard.ts";
import type { Settings } from "../settings.ts";
import type { Best, Catalog, Hands, HelpMode, Level, Mode, Order } from "../types.ts";
import { choice, h } from "./dom.ts";
import { WHO } from "./help.ts";
import { TrackMap } from "./map.ts";

const MODES: { value: Mode; text: string; about: string }[] = [
  { value: "race", text: "Race", about: "One timed lap against a ghost." },
  { value: "practice", text: "Practice", about: "Lap after lap, no opponent." },
  { value: "watch", text: "Watch", about: "See how an AI drives this track." },
];
const LEVELS: Record<string, string> = { easy: "Easy", normal: "Normal", hard: "Hard", expert: "Expert" };
const WEIGHTS: Record<string, string> = { q_y: "Distance to line", q_psi: "Heading", r_du: "Calm steering", q_terminal: "End of horizon" };
const GRIPS: Record<string, string> = { dry: "Dry", damp: "Damp", wet: "Wet" };

export interface MenuActions { start(order: Order): void; records(): void; settings(): void; changed(): void }

export class Menu {
  readonly el = h("main.menu");
  private map = new TrackMap(560, 340);
  private cat: Catalog; private s: Settings; private act: MenuActions;
  private bests = new Bests(net.best, () => { if (!this.sliding) this.draw(); });
  private sliding = false; // the pace is being dragged: drawing the menu again would let go of it
  constructor(cat: Catalog, s: Settings, act: MenuActions) {
    this.cat = cat; this.s = s; this.act = act;
    if (!cat.tracks.some((t) => t.name === s.track && t.installed)) s.track = "Austin";
    this.draw();
  }
  refresh() {
    this.bests.forget();
    this.draw();
  }
  private get track() { return this.cat.tracks.find((t) => t.name === this.s.track)!; }
  private get levels(): Level[] { return this.track.levels[`${this.s.direction}-${this.s.grip}`] ?? []; }
  private get best(): Best | null | undefined {
    const { track, direction, grip, handling, help } = this.s;
    return this.bests.get({ track, direction, grip, handling, assist: this.help, pace: help.pace });
  }
  /** The kind of driving help for the next race. */
  private get help(): HelpMode { return this.cat.assist && this.s.mode !== "watch" ? this.s.help.mode : "off"; }
  private set<K extends keyof Settings>(k: K, v: Settings[K]) { this.s[k] = v; this.act.changed(); this.draw(); }

  order(): Order | null {
    const s = this.s, help = this.help, assist = { mode: help, pace: s.help.pace, guides: HELP[help].guides.filter((g) => s.help.guides[g]) };
    const base = { track: s.track, direction: s.direction, grip: s.grip, handling: s.handling, power: s.power, keyboard: ordered(s.input.keyboard), ...(help !== "off" ? { assist } : {}) };
    if (s.mode === "practice") return { mode: "practice", ...base };
    if (s.opponent === "best" && s.mode === "race") return this.best ? { mode: "personal", ...base } : null;
    if (s.opponent === "custom" && s.custom) return { mode: s.mode, ...base, opponent: { driver: s.custom } };
    const l = this.levels.find((z) => z.name === s.opponent);
    return l && !l.missing_policy ? { mode: s.mode, ...base, opponent: { level: l.name } } : null;
  }

  /** Below the opponent choice: everything that decides how a custom AI drives. */
  private extra(): Node | null {
    const s = this.s, c = this.cat;
    if (s.mode === "practice" || s.opponent !== "custom") return null;
    const d = s.custom ??= structuredClone(c.driver_defaults), lines = this.track.lines;
    d.weights ??= { ...c.mpc_weights };
    if (!(d.line in lines)) d.line = "L0";
    const pick = (label: string, value: string, options: [string, string, boolean?][], set: (v: string) => void) => h("label", h("span", label),
      h("select", { "data-k": label, onchange: (e: Event) => { set((e.target as HTMLSelectElement).value); this.act.changed(); this.draw(); } }, ...options.map(([v, t, off]) => h("option", { value: v, selected: v === value, disabled: !!off }, t))));
    const number = (label: string, value: number, unit: string, o: { min: number; max: number; step: number }, set: (v: number) => void) => h("label", h("span", label), h("span.number", h("input", { type: "number", ...o, value: String(+value.toFixed(3)), onchange: (e: Event) => {
      const el = e.target as HTMLInputElement, v = Math.max(o.min, Math.min(o.max, +el.value || o.min));
      el.value = String(v);
      set(v);
      this.act.changed();
    } }), unit));
    const drivers: [string, string, boolean?][] = Object.entries(c.controllers).flatMap(([k, t]): [string, string, boolean?][] => (k === "slip-rl" ? Object.entries(c.policies).map(([z, here]) => [`${k}/${z}`, `Learned steering, policy ${z}${here ? "" : " (missing)"}`, !here]) : [[k, k.startsWith("own:") ? `Your own: ${t}` : t]]));
    return h("fieldset.custom", h("legend", "Custom AI"),
      pick("Controller", d.seed == null ? d.controller : `${d.controller}/${d.seed}`, drivers, (v) => { const [k, z] = v.split("/"); d.controller = k; d.seed = z == null ? null : +z; }),
      pick("Racing line", d.line, Object.entries(lines).map(([k, t]) => [k, `${k}: ${t.replace(/\s*\(.*\)/, "")}`]), (v) => { d.line = v; }),
      number("Top speed", d.v_cap, "m/s", { min: 3, max: 18, step: 0.1 }, (v) => { d.v_cap = v; }), number("Cornering", d.a_lat, "m/s²", { min: 2, max: 9.5, step: 0.1 }, (v) => { d.a_lat = v; }),
      number("Acceleration", d.a_acc, "m/s²", { min: 1, max: 9, step: 0.1 }, (v) => { d.a_acc = v; }), number("Braking", d.a_dec, "m/s²", { min: 1, max: 9, step: 0.1 }, (v) => { d.a_dec = v; }),
      h("details", { open: this.weights, ontoggle: (e: Event) => { this.weights = (e.target as HTMLDetailsElement).open; } }, h("summary", "MPC weights"), h("div", ...Object.keys(c.mpc_weights).map((k) => number(WEIGHTS[k] ?? k, d.weights![k], "", { min: 0, max: 1000, step: 0.5 }, (v) => { d.weights![k] = v; })))),
      h("p", "The faster the plan, the more likely the AI leaves the road or crashes. Its ghost then ends there, and there is no time to beat."),
      h("button", { onclick: () => { s.custom = structuredClone(c.driver_defaults); this.act.changed(); this.draw(); } }, "Standard values"));
  }
  private weights = false;

  /** Below the choice of assistance: who does what, how fast, and what to show. */
  private helpBox(): Node | null {
    const z = this.s.help, m = HELP[this.help], who = (what: string, x: Hands) => h("span", what, h(`b.who.${x}`, WHO[x]));
    if (this.help === "off") return null;
    const [min, max] = this.cat.assist!.pace, share = (v: number) => `${Math.round(v * 100)} %`, out = h("output", share(z.pace));
    return h("fieldset.custom.help", h("legend", m.name), h("p", m.about), h("p.hands", who("Steering", m.steering), who("Throttle and brake", m.pedals)),
      h("label.slider", { "data-k": "pace" }, h("span", "Pace"), h("input", { type: "range", min, max, step: 0.05, value: String(z.pace), oninput: (e: Event) => { z.pace = +(e.target as HTMLInputElement).value; out.textContent = share(z.pace); this.sliding = true; this.act.changed(); }, onchange: () => { this.sliding = false; this.draw(); } }), out),
      h("div.toggles", ...m.guides.map((g) => h("label.toggle", h("input", { type: "checkbox", checked: z.guides[g], onchange: (e: Event) => { z.guides[g] = (e.target as HTMLInputElement).checked; this.act.changed(); } }), h("span", GUIDES[g])))));
  }
  private keys(): Node {
    const { keys, device } = this.s.input, k = (...a: Action[]) => a.map((x) => h("kbd", keyName(keys[x][0]))), m = HELP[this.help], mouse = device === "mouse";
    return h("p.keys", ...(m.steering !== "you" ? [] : mouse ? ["Mouse steers  "] : [...k("left", "right"), " steer  "]), ...(m.pedals === "you" ? [...k("throttle"), " throttle  "] : []), ...k("brake"), m.pedals === "you" ? " brake  " : " brake, whenever you want  ",
      ...k("reverse"), " reverse gear, and forwards again  ", ...k("retry"), " retry.", device === "auto" ? " A gamepad works too." : mouse ? " The mouse buttons are throttle and brake." : "");
  }

  draw() {
    const s = this.s, focus = (document.activeElement as HTMLInputElement | null)?.closest(".choice, .slider, select")?.getAttribute("data-k");
    if (s.mode !== "practice" && s.opponent !== "custom" && !(s.opponent === "best" && s.mode === "race") && !this.levels.some((l) => l.name === s.opponent)) {
      s.opponent = (this.levels.find((l) => l.name === "normal") ?? this.levels[0])?.name ?? "custom";
    }
    const order = this.order(), best = this.best, level = this.levels.find((l) => l.name === s.opponent);
    const opponents = [
      ...this.levels.map((l) => ({ value: l.name, text: LEVELS[l.name] ?? l.name, note: l.missing_policy ? "policy missing" : l.time ? lapTime(l.time) : "", disabled: l.missing_policy })),
      ...(s.mode === "race" ? [{ value: "best", text: "Your best", note: best ? lapTime(best.lap_time) : best === null ? "no lap yet" : "…", disabled: !best }] : []),
      ...this.more(),
    ];
    const rows: [string, HTMLElement][] = [
      ["direction", choice("Direction", this.cat.directions.map((d) => ({ value: d, text: d === "forward" ? "Forward" : "Reverse" })), s.direction, (v) => this.set("direction", v))],
      ["grip", choice("Road", Object.entries(this.cat.grips).map(([k, g]) => ({ value: String(g), text: GRIPS[k] ?? k, note: `grip ${Math.round(g * 100)} %` })), String(s.grip), (v) => this.set("grip", +v))],
    ];
    if (s.mode !== "watch") rows.push(["handling", choice("Handling", [
      { value: "simcade" as const, text: "Simcade", note: "forgiving, good for keys" }, { value: "simulation" as const, text: "Simulation", note: "direct, best with a gamepad" }], s.handling, (v) => this.set("handling", v))]);
    const help = s.mode !== "watch" && this.cat.assist ? choice("Driving assistance", this.cat.assist.modes.map((m) => ({ value: m, text: HELP[m].name, note: HELP[m].note })), this.help, (v) => this.set("help", { ...s.help, mode: v })) : null;
    if (help) help.dataset.k = "help";
    if (s.mode !== "practice") rows.push(["opponent", choice(s.mode === "watch" ? "Driver" : "Opponent", opponents, s.opponent, (v) => this.set("opponent", v))]);
    for (const [k, el] of rows) el.dataset.k = k;

    const pick = h("select", { onchange: (e: Event) => this.set("track", (e.target as HTMLSelectElement).value), "aria-label": "Track", "data-k": "track" },
      ...this.cat.tracks.map((t) => h("option", { value: t.name, selected: t.name === s.track, disabled: !t.installed }, trackName(t.name) + (t.installed ? "" : " (not installed)"))));
    this.el.replaceChildren(
      h("header", h("h1", "Apex ", h("b", "RC")), h("nav", ...MODES.map((m) => h("button", { className: m.value === s.mode ? "on" : "", "aria-pressed": m.value === s.mode, onclick: () => this.set("mode", m.value) }, m.text)),
        h("button", { onclick: () => this.act.records() }, "Records"), h("button", { onclick: () => this.act.settings() }, "Settings"))),
      h("section.setup", h("p.about", MODES.find((m) => m.value === s.mode)!.about), h("label.track", h("span", "Track"), pick), ...rows.map(([, el]) => el),
        this.extra(),
        level?.missing_policy ? h("p.hint", "This driver needs a learned policy. Install it with: uv run car-game setup") : null,
        h("button.primary", { disabled: !order, onclick: () => { const o = this.order(); if (o) this.act.start(o); } }, s.mode === "watch" ? "Watch the lap" : s.mode === "practice" ? "Start practice" : "Start race"),
        s.mode === "watch" ? null : this.keys()),
      h("section.preview", this.map.el, h("dl", h("dt", "Length"), this.len, h("dt", "Your best"), h("dd", best ? lapTime(best.lap_time) : best === null ? "–" : "…", best && this.help !== "off" ? h("small", ` with ${this.help === "speed" ? helpLabel({ mode: "speed", pace: s.help.pace }) : HELP[this.help].name}`) : null)), help, this.helpBox()));
    void this.preview();
    if (focus) (this.el.querySelector(`[data-k="${focus}"] input:checked, .slider[data-k="${focus}"] input, select[data-k="${focus}"]`) as HTMLElement | null)?.focus();
  }
  private more(): { value: string; text: string; note?: string; disabled?: boolean }[] { return [{ value: "custom", text: "Custom", note: "your settings" }]; }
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
