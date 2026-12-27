// The course as a picture: ground, road, curbs, walls and scenery, from the same shapes the rules use.
import { Container, Graphics, Matrix, Sprite, Texture } from "pixi.js";
import type { Course } from "../types.ts";
import { groundTextures, random, treeTexture } from "./textures.ts";

const pairs = (a: number[]) => { const p: [number, number][] = []; for (let i = 0; i < a.length; i += 2) p.push([a[i], a[i + 1]]); return p; };
const tile = (texture: Texture, metres: number) => ({ texture, matrix: new Matrix().scale(metres / texture.width, metres / texture.height), textureSpace: "global" as const });

let ground: ReturnType<typeof groundTextures> | null = null;
let trees: Texture[] | null = null;

/** Drawn below the cars, and above them (tree tops). Coordinates are map metres. */
export function drawTrack(c: Course): { below: Container; above: Container } {
  ground ??= groundTextures();
  trees ??= [11, 12, 13].map(treeTexture);
  const below = new Container(), above = new Container(), w = c.half_width;
  const [x0, y0, x1, y1] = c.bounds, m = 45, center = pairs(c.center);
  const line = (g: Graphics, close = true) => { g.moveTo(...center[0]); for (let i = 1; i < center.length; i++) g.lineTo(...center[i]); if (close) g.closePath(); return g; };

  below.addChild(new Graphics().rect(x0 - m, y0 - m, x1 - x0 + 2 * m, y1 - y0 + 2 * m).fill(tile(ground.grass, 5)),
    new Graphics().rect(x0 - m, y0 - m, x1 - x0 + 2 * m, y1 - y0 + 2 * m).fill(tile(ground.patches, 31)));

  below.children[1].alpha = 0.25; // drawn strong and shown faint: smoother steps

  const gravel = new Graphics();
  for (const ring of c.gravel) gravel.poly(ring).fill(tile(ground.gravel, 2.2)).stroke({ width: 0.07, color: 0x9c8a62, alpha: 0.55, alignment: 0.5 });
  below.addChild(gravel);

  const join = { join: "round", cap: "round" } as const;
  below.addChild(
    line(new Graphics()).stroke({ width: 2 * w + 0.5, color: 0x54703a, alpha: 0.5, ...join }), // worn grass along the road
    line(new Graphics()).stroke({ width: 2 * w, color: 0xf3f1ea, ...join }), // the white lines belong to the road
    line(new Graphics()).stroke({ width: 2 * w - 0.1, ...tile(ground.asphalt, 3.2), ...join }),
    line(new Graphics()).stroke({ width: 0.9, color: 0x26282c, alpha: 0.13, ...join })); // rubber where cars drive

  below.addChild(drawStart(c), drawCurbs(c));
  const verges = new Graphics(); // where a wall stands inside the nominal road, the road ends there
  for (const ring of c.verges) verges.poly(ring).fill(tile(ground.grass, 5)).poly(ring).fill({ color: 0x54703a, alpha: 0.5 });
  below.addChild(verges);
  const walls = new Graphics(), shade = new Graphics();
  for (const wall of c.walls) {
    shade.poly(wall.outer.map((v, i) => v + (i % 2 ? -0.09 : 0.09))).fill({ color: 0x141a10, alpha: 0.33 });
    walls.poly(wall.outer).fill(0xe4e2dc);
    for (const h of wall.holes) { shade.poly(h.map((v, i) => v + (i % 2 ? -0.09 : 0.09))).cut(); walls.poly(h).cut(); }
    walls.poly(wall.outer).stroke({ width: 0.025, color: 0x6e737a });
    for (const h of wall.holes) walls.poly(h).stroke({ width: 0.025, color: 0x6e737a });
  }
  below.addChild(shade, walls);
  scenery(c, center, below, above);
  return { below, above };
}

/** Alternating blocks. A curb arrives as one ring: its road side forwards, then its grass side backwards. */
function drawCurbs(c: Course): Graphics {
  const g = new Graphics(), block = Math.max(1, Math.round(0.42 / 0.1));
  for (const ring of c.curbs) {
    const p = pairs(ring), n = Math.floor(p.length / 2);
    const far = (i: number) => p[p.length - 1 - i];
    g.poly(ring).fill(0xf6efe2);
    if (Math.hypot(p[0][0] - far(0)[0], p[0][1] - far(0)[1]) > 0.6) continue; // not in that order: plain
    for (let i = 0; i < n - 1; i += 2 * block) {
      const j = Math.min(i + block, n - 1), q: number[] = [];
      for (let k = i; k <= j; k++) q.push(...p[k]);
      for (let k = j; k >= i; k--) q.push(...far(k));
      g.poly(q).fill(0xcf3a2b);
    }
  }
  return g;
}

function drawStart(c: Course): Graphics {
  const g = new Graphics(), [, x, y, cx, cy] = c.gates[0], n = 10, s = (2 * c.half_width - 0.1) / n;
  const at = (along: number, side: number) => [x + along * cx - side * cy, y + along * cy + side * cx];
  for (let r = 0; r < 2; r++) for (let i = 0; i < n; i++) {
    const a = r * s, b = -c.half_width + 0.05 + i * s;
    g.poly([...at(a, b), ...at(a + s, b), ...at(a + s, b + s), ...at(a, b + s)]).fill((r + i) % 2 ? 0x1b1d20 : 0xf6f4ee);
  }
  for (const k of c.splits.slice(0, -1)) { // sector ends: a thin line
    const [, gx, gy, dx, dy] = c.gates[k], h = c.half_width - 0.05;
    g.moveTo(gx - h * -dy, gy - h * dx).lineTo(gx + h * -dy, gy + h * dx).stroke({ width: 0.05, color: 0xffd23f, alpha: 0.75 });
  }
  return g;
}

function scenery(c: Course, center: [number, number][], below: Container, above: Container) {
  const rnd = random(7), [x0, y0, x1, y1] = c.bounds;
  const free = (x: number, y: number) => { let d = Infinity; for (let i = 0; i < center.length; i += 5) d = Math.min(d, Math.hypot(center[i][0] - x, center[i][1] - y)); return d; };
  const [, sx, sy, cx, cy] = c.gates[0];
  for (const side of [-1, 1]) { // a pit building next to the start, on whichever side has room
    const spot = (a: number, d: number) => [sx + a * cx - side * d * cy, sy + a * cy + side * d * cx] as [number, number];
    if ([-7, -3, 1, 5].some((a) => free(...spot(a, 7.6)) < 4 || free(...spot(a, 5)) < 3.4)) continue;
    const box = (a0: number, a1: number, d0: number, d1: number) => [...spot(a0, d0), ...spot(a1, d0), ...spot(a1, d1), ...spot(a0, d1)];
    const g = new Graphics().poly(box(-7, 5, 4, 7.2).map((v, i) => v + (i % 2 ? -0.35 : 0.35))).fill({ color: 0x141a10, alpha: 0.3 });
    g.poly(box(-7.4, 5.4, 3.4, 7.4)).fill(0xb9bcc0).poly(box(-7, 5, 4.3, 7.2)).fill(0xf2efe8);
    for (let i = 0; i < 6; i++) g.poly(box(-6.8 + 2 * i, -5.2 + 2 * i, 4.4, 5.1)).fill(i % 2 ? 0x2b3138 : 0xe8452c);
    g.poly(box(-7, 5, 6.4, 6.6)).fill(0xd4d1c9);
    below.addChild(g);
    break;
  }
  for (let i = 0, n = 0; i < 1400 && n < 170; i++) {
    const x = x0 - 14 + rnd() * (x1 - x0 + 28), y = y0 - 14 + rnd() * (y1 - y0 + 28), d = free(x, y);
    if (d < 6.5 || Math.hypot(x - sx, y - sy) < 12 || rnd() > 0.9 - 0.02 * d) continue;
    n++;
    const size = 1.5 + rnd() * 1.6, shade = new Sprite(trees![n % 3]), top = new Sprite(trees![n % 3]);
    for (const s of [shade, top]) { s.anchor.set(0.5); s.width = s.height = size; s.rotation = rnd() * 7; }
    shade.tint = 0x101808; shade.alpha = 0.28;
    shade.position.set(x + 0.3, y - 0.3); top.position.set(x, y);
    below.addChild(shade); above.addChild(top);
  }
}
