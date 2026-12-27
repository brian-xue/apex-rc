// Curves over the lap, one above the other on the same distance axis, with one cursor through all of them.
import type { Profile } from "../compare.ts";
import { gap } from "../format.ts";
import { h } from "./dom.ts";

export const COLORS = { you: "#e8452c", other: "#2ba3bd" }; // checked for colour blindness and contrast on the panel
const W = 460, H = 92, L = 40, R = 6, T = 6, B = 6;
interface Kind { key: "gap" | "speed" | "steer" | "accel"; title: string; unit: string; scale: number; digits: number; zero: boolean }
const KINDS: Kind[] = [
  { key: "gap", title: "Gap", unit: "s", scale: 1, digits: 2, zero: true }, { key: "speed", title: "Speed", unit: "km/h", scale: 3.6, digits: 0, zero: false },
  { key: "steer", title: "Steering, left is up", unit: "°", scale: 180 / Math.PI, digits: 0, zero: true }, { key: "accel", title: "Acceleration", unit: "m/s²", scale: 1, digits: 1, zero: true },
];
const svg = (tag: string, a: Record<string, string | number>) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in a) e.setAttribute(k, String(a[k])); return e; };
const step = (span: number) => { const p = 10 ** Math.floor(Math.log10(span)); return [1, 2, 5, 10].map((k) => k * p).find((s) => span / s <= 5)!; };

export class Charts {
  readonly el = h("div.charts");
  private rows: { cursor: Element; dots: Element[]; read: HTMLElement[]; lines: (number | null)[][]; kind: Kind; y: (v: number) => number }[] = [];
  private n = 1;
  private place = h("span.place");

  /** Values at equal steps along the lap: ``unit`` m, or s. ``ends``: where sectors end. ``onseek``: the player points at one of the steps. */
  set(laps: { name: string; color: string; p: Profile }[], length: number, unit: "m" | "s", ends: number[], onseek: (i: number) => void) {
    this.unit = unit;
    const n = this.n = laps[0].p.t.length - 1, x = (i: number) => L + (i / n) * (W - L - R);
    this.rows = [];
    this.el.replaceChildren(h("div.legend", ...laps.map((l) => h("span", h("i", { style: `background:${l.color}` }), l.name)), this.place));
    for (const kind of KINDS) {
      if (kind.key === "gap" && (laps.length < 2 || unit === "s")) continue;
      const lines = kind.key === "gap" ? [laps[0].p.t.map((t, i) => (t == null || laps[1].p.t[i] == null ? null : t - laps[1].p.t[i]!))] : laps.map((l) => l.p[kind.key as "speed"].map((v) => (v == null ? null : v * kind.scale)));
      const all = lines.flat().filter((v): v is number => v != null);
      if (!all.length) continue;
      let lo = Math.min(...all), hi = Math.max(...all);
      if (kind.zero || lo > 0) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
      if (hi - lo < 0.02) hi = lo + 0.02;
      const y = (v: number) => H - B - ((v - lo) / (hi - lo)) * (H - T - B), g = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${kind.title} over the lap` });
      for (let s = step(hi - lo), v = Math.ceil(lo / s) * s; v <= hi + 1e-9; v += s) {
        g.append(svg("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: Math.abs(v) < 1e-9 ? "zero" : "grid" }));
        const t = svg("text", { x: L - 5, y: y(v) + 4, "text-anchor": "end" });
        t.textContent = String(+v.toFixed(2)).replace("-", "−");
        g.append(t);
      }
      for (const e of ends.slice(0, -1)) g.append(svg("line", { x1: x((e / length) * n), x2: x((e / length) * n), y1: T, y2: H - B, class: "sector" }));
      lines.forEach((line, k) => {
        let d = "", on = false;
        line.forEach((v, i) => { if (v == null) { on = false; return; } d += `${on ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`; on = true; });
        g.append(svg("path", { d, stroke: kind.key === "gap" ? "#c3c8ce" : laps[k].color }));
      });
      const cursor = svg("line", { y1: T, y2: H - B, class: "cursor" }), dots = lines.map((_, k) => svg("circle", { r: 4, fill: kind.key === "gap" ? "#c3c8ce" : laps[k].color })), read = lines.map(() => h("output"));
      g.append(cursor, ...dots);
      const at = (e: PointerEvent) => { const b = g.getBoundingClientRect(); onseek(Math.max(0, Math.min(n, Math.round((((e.clientX - b.left) / b.width) * W - L) / (W - L - R) * n)))); };
      g.addEventListener("pointerdown", (e) => { (g as SVGSVGElement).setPointerCapture((e as PointerEvent).pointerId); at(e as PointerEvent); });
      g.addEventListener("pointermove", (e) => { if ((e as PointerEvent).buttons) at(e as PointerEvent); });
      this.el.append(h("figure", h("figcaption", h("span", `${kind.title}`), h("span.reads", ...read.map((r, k) => h("span", kind.key === "gap" ? null : h("i", { style: `background:${laps[k].color}` }), r)))), g as unknown as Node));
      this.rows.push({ cursor, dots, read, lines, kind, y });
    }
    this.length = length;
    this.at(0);
  }
  private length = 0; private unit = "m";
  at(i: number) {
    const x = L + (i / this.n) * (W - L - R);
    this.place.textContent = `${((i / this.n) * this.length).toFixed(this.unit === "m" ? 0 : 1)} ${this.unit}`;
    for (const r of this.rows) {
      r.cursor.setAttribute("x1", String(x));
      r.cursor.setAttribute("x2", String(x));
      r.lines.forEach((line, k) => {
        const v = line[i];
        r.dots[k].setAttribute("visibility", v == null ? "hidden" : "visible");
        if (v != null) { r.dots[k].setAttribute("cx", String(x)); r.dots[k].setAttribute("cy", String(r.y(v))); }
        r.read[k].textContent = v == null ? "–" : `${r.kind.key === "gap" ? gap(v, 2) : v.toFixed(r.kind.digits).replace(/^-(0(\.0*)?)$/, "$1").replace("-", "−")} ${r.kind.unit}`;
      });
    }
  }
}
