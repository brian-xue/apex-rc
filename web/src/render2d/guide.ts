// The recommended line on the road: arrows where to accelerate, dashes where to roll, bars where to brake.
// The marks lie still. Only what they say changes, and that softly. White arrows only show the way: the car is not under control.
import { Container, Sprite } from "pixi.js";
import type { Guideline, Zone } from "../types.ts";
import { guideMarks } from "./textures.ts";

const REACH = 30, SOFT = 0.09; // [m] of road ahead, [s] in which a mark changes
const KINDS = ["go", "coast", "brake"] as const, COLOR = [0x7ddb8a, 0xffc53d, 0xff4b3a], PLAIN = 0xf7f4ec;
interface Mark { j: number; look: number[]; s: Sprite[] }
const ramp = (x: number, a: number, b: number) => Math.max(0, Math.min(1, (x - a) / (b - a)));

export class GuideLine extends Container {
  private line: Guideline | null = null;
  private marks: Mark[] = [];
  set(line: Guideline | null) {
    this.line = line;
    this.clear();
    if (line && !this.marks.length) {
      const pictures = guideMarks();
      for (let i = 0; i < 2 * Math.ceil(REACH / line.step); i++) {
        const s = pictures.map(({ texture, length, width }) => { const z = new Sprite(texture); z.anchor.set(0.5); z.width = length; z.height = width; z.visible = false; return z; });
        this.addChild(...s);
        this.marks.push({ j: -1, look: [0, 0, 0], s });
      }
    }
  }
  clear() { for (const m of this.marks) { m.j = -1; for (const s of m.s) s.visible = false; } }

  /** ``s``: where the car is along the line [m]. */
  draw(at: { s: number; zones: Zone[]; plain: boolean } | null, dt: number) {
    const line = this.line;
    this.visible = !!line && !!at?.zones.length;
    if (!line || !at?.zones.length) return;
    const n = line.points.length / 2, soft = 1 - Math.exp(-dt / SOFT), first = Math.ceil(at.s / line.step), last = Math.floor(Math.min(at.s + REACH, at.zones[at.zones.length - 1][1]) / line.step);
    let z = 0;
    for (const m of this.marks) if (m.j < first || m.j > last) { m.j = -1; for (const s of m.s) s.visible = false; }
    for (let j = first; j <= last; j++) {
      while (z < at.zones.length - 1 && j * line.step >= at.zones[z][1]) z++;
      const kind = at.plain ? 0 : KINDS.indexOf(at.zones[z][2]), m = this.marks[j % this.marks.length], far = j * line.step - at.s;
      if (m.j !== j) {
        const i = j % n, k = (i + 1) % n, p = line.points;
        for (const s of m.s) { s.position.set(p[2 * i], p[2 * i + 1]); s.rotation = Math.atan2(p[2 * k + 1] - p[2 * i + 1], p[2 * k] - p[2 * i]); }
        m.j = j;
        m.look = KINDS.map((_, q) => +(q === kind));
      }
      const clear = 0.85 * ramp(far, 0.5, 1.5) * (1 - ramp(far, REACH - 9, REACH)); // nothing below the car, and no hard end
      m.s.forEach((s, q) => {
        m.look[q] += (+(q === kind) - m.look[q]) * soft;
        s.alpha = clear * m.look[q];
        s.tint = at.plain ? PLAIN : COLOR[q];
        s.visible = s.alpha > 0.02;
      });
    }
  }
}
