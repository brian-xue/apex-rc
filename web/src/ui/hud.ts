// What the driver sees over the road: time and gap on top, speed and map at the edges, the middle stays free.
import { gap, lapTime, side } from "../format.ts";
import type { CarState, Course } from "../types.ts";
import type { Pose } from "../timeline.ts";
import { h } from "./dom.ts";
import { type HelpData, HelpPanel } from "./help.ts";
import { TrackMap } from "./map.ts";

export interface HudData {
  time: number | null; best: number | null; bestLabel: string; gap: number | null; sector: number; sectors: number; valid: boolean; reason: string;
  car: (CarState & Pose) | null; ghost: Pose | null; reverse: boolean; lap: number | null; note: string;
  with?: string; help?: HelpData | null; // the driving help: its name, and what it says
}

export class Hud {
  private time = h("div.time", "0.000");
  private best = h("div.best");
  private with = h("div.with");
  private gap = h("div.gap");
  private sector = h("div.sector");
  private speed = h("div.speed");
  private gear = h("div.gear");
  private note = h("div.note");
  private banner = h("div.banner", { "aria-live": "assertive" });
  private flash = h("div.flash", { "aria-live": "polite" });
  private invalid = h("div.invalid", { hidden: true });
  private map = new TrackMap(210, 150);
  readonly help = new HelpPanel();
  readonly el = h("div.hud", { hidden: true },
    h("div.top", h("div.left", this.sector, this.best, this.with), h("div.middle", this.time, this.gap), this.help.cue, h("div.right", this.note)),
    this.invalid, this.banner, this.flash,
    h("div.bottom", h("div.map", this.map.el), this.help.el, h("div.speedo", this.help.aim, this.gear, this.speed, h("small", "km/h"))));
  private shown: Record<string, string> = {};
  private flashTimer = 0;

  course(c: Course) { this.map.track(c.center, [c.gates[0][1], c.gates[0][2]], 5); }
  private text(el: HTMLElement, key: string, v: string) { if (this.shown[key] !== v) { el.textContent = v; this.shown[key] = v; } }

  update(d: HudData) {
    this.text(this.time, "time", d.time == null ? "–" : lapTime(d.time));
    this.text(this.best, "best", d.best == null ? "" : `${d.bestLabel} ${lapTime(d.best)}`);
    this.text(this.sector, "sector", (d.lap ? `Lap ${d.lap} · ` : "") + `Sector ${d.sector} of ${d.sectors}`);
    this.text(this.note, "note", d.note);
    this.text(this.with, "with", d.with ?? "");
    this.help.update(performance.now(), d.help ?? null);
    this.text(this.gap, "gap", d.gap == null ? "" : `${gap(d.gap, 2)} ${side(d.gap)}`);
    this.gap.className = `gap ${d.gap == null ? "" : side(d.gap)}`;
    this.text(this.speed, "speed", String(Math.round((d.car?.v_mps ?? 0) * 3.6)));
    this.text(this.gear, "gear", d.reverse ? "R" : "");
    this.invalid.hidden = d.valid;
    if (!d.valid) this.text(this.invalid, "invalid", `Lap does not count: ${d.reason.toLowerCase()}`);
    const cars = [];
    if (d.ghost) cars.push({ x: d.ghost.x, y: d.ghost.y, color: "#4fd0e6", r: 5 });
    if (d.car) cars.push({ x: d.car.x, y: d.car.y, color: "#e8452c", r: 6 });
    this.map.draw(cars);
  }
  say(text: string, kind = "") {
    if (this.shown.banner === text + kind) return;
    this.shown.banner = text + kind;
    this.banner.replaceChildren(text ? h("span", text) : "");
    this.banner.className = `banner ${kind}`;
  }
  /** A split or lap time, for a moment. */
  show(title: string, value: string, delta: number | null) {
    this.flash.replaceChildren(h("span", title), h("strong", value), delta == null ? "" : h("em", { className: side(delta) }, `${gap(delta)} ${side(delta)}`));
    this.flash.classList.add("on");
    clearTimeout(this.flashTimer);
    this.flashTimer = window.setTimeout(() => this.flash.classList.remove("on"), 2600);
  }
  clear() { this.say(""); this.flash.classList.remove("on"); this.help.clear(); }
}
