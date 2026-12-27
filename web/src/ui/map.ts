// The whole track, small: menu, HUD and results use the same drawing.
import { prepareCanvas } from "./dom.ts";

export class TrackMap {
  readonly el = document.createElement("canvas");
  private base: HTMLCanvasElement | null = null;
  private k = 1; private ox = 0; private oy = 0;
  private w: number; private hgt: number;
  private points: number[] = [];
  constructor(w: number, hgt: number) { this.w = w; this.hgt = hgt; this.el.setAttribute("role", "img"); this.el.setAttribute("aria-label", "Track map"); }

  track(points: number[], start?: [number, number], width = 6, color = "#f7f4ec") {
    this.points = points;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let i = 0; i < points.length; i += 2) { x0 = Math.min(x0, points[i]); x1 = Math.max(x1, points[i]); y0 = Math.min(y0, points[i + 1]); y1 = Math.max(y1, points[i + 1]); }
    const m = width + 6;
    this.k = Math.min((this.w - 2 * m) / (x1 - x0), (this.hgt - 2 * m) / (y1 - y0));
    this.ox = this.w / 2 - this.k * (x0 + x1) / 2;
    this.oy = this.hgt / 2 + this.k * (y0 + y1) / 2;
    this.base = document.createElement("canvas");
    const g = prepareCanvas(this.base, this.w, this.hgt);
    g.lineJoin = "round";
    g.beginPath();
    for (let i = 0; i < points.length; i += 2) g.lineTo(...this.at(points[i], points[i + 1]));
    g.closePath();
    for (const [w, c] of [[width + 3, "#14181dcc"], [width, color]] as const) { g.lineWidth = w; g.strokeStyle = c; g.stroke(); }
    if (start) { const [x, y] = this.at(...start); g.fillStyle = "#e8452c"; g.beginPath(); g.arc(x, y, width * 0.75, 0, 7); g.fill(); g.lineWidth = 1.5; g.strokeStyle = "#14181d"; g.stroke(); }
    this.draw([]);
  }
  at(x: number, y: number): [number, number] { return [this.ox + this.k * x, this.oy - this.k * y]; }
  draw(cars: { x: number; y: number; color: string; r: number }[]) {
    const g = prepareCanvas(this.el, this.w, this.hgt);
    if (this.base) g.drawImage(this.base, 0, 0, this.w, this.hgt);
    for (const c of cars) {
      const [x, y] = this.at(c.x, c.y);
      g.beginPath(); g.arc(x, y, c.r, 0, 7); g.fillStyle = c.color; g.fill(); g.lineWidth = 2; g.strokeStyle = "#14181d"; g.stroke();
    }
  }
  get length() { return this.points.length; }
}
