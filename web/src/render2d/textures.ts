// Every picture in the game is drawn here, once, at start. No image files.
import { Texture } from "pixi.js";

export function random(seed: number) { // mulberry32: the same scenery every time
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function canvas(w: number, h: number, draw: (c: CanvasRenderingContext2D) => void, repeat = false, shrink = 1): Texture {
  let el = document.createElement("canvas");
  el.width = w;
  el.height = h;
  draw(el.getContext("2d")!);
  for (let k = 1; k < shrink; k *= 2) { // browsers dither gradients: averaging removes the pattern before it is enlarged
    const half = document.createElement("canvas");
    half.width = el.width / 2;
    half.height = el.height / 2;
    half.getContext("2d")!.drawImage(el, 0, 0, half.width, half.height);
    el = half;
  }
  const t = Texture.from(el);
  t.source.autoGenerateMipmaps = true;
  if (repeat) t.source.style.addressMode = "repeat";
  return t;
}

/** A tile of many small dabs that fits its own edges. */
function dabs(size: number, base: string, kinds: { n: number; colors: string[]; r: [number, number]; long?: number; soft?: boolean }[], seed: number, shrink = 1): Texture {
  return canvas(size, size, (c) => {
    const rnd = random(seed);
    c.fillStyle = base;
    c.fillRect(0, 0, size, size);
    for (const k of kinds) for (let i = 0; i < k.n; i++) {
      const x = rnd() * size, y = rnd() * size, r = k.r[0] + rnd() * (k.r[1] - k.r[0]), a = rnd() * Math.PI;
      c.fillStyle = k.colors[Math.floor(rnd() * k.colors.length)];
      for (const dx of [0, -size, size]) for (const dy of [0, -size, size]) {
        if (x + dx < -9 * r || x + dx > size + 9 * r || y + dy < -9 * r || y + dy > size + 9 * r) continue;
        if (k.soft) {
          const g = c.createRadialGradient(x + dx, y + dy, 0, x + dx, y + dy, r), color = c.fillStyle as string;
          g.addColorStop(0, k.colors[i % k.colors.length]);
          g.addColorStop(1, `${k.colors[i % k.colors.length].slice(0, 7)}00`);
          c.fillStyle = g;
          c.beginPath(); c.arc(x + dx, y + dy, r, 0, 7); c.fill();
          c.fillStyle = color;
          continue;
        }
        c.beginPath();
        c.ellipse(x + dx, y + dy, r * (k.long ?? 1), r, a, 0, 7);
        c.fill();
      }
    }
  }, true, shrink);
}

export function groundTextures() {
  return {
    grass: dabs(512, "#6f9a4e", [
      { n: 260, colors: ["#6a954a55", "#7ba85855", "#64904655"], r: [30, 90], soft: true },
      { n: 5200, colors: ["#5f8a4266", "#82ae5e66", "#75a15366", "#57803d55"], r: [0.8, 1.7], long: 3.2 },
    ], 1),
    patches: dabs(512, "#00000000", [{ n: 60, colors: ["#3f6b2ce0", "#b7c97ac0", "#3f6b2cc0"], r: [50, 150], soft: true }], 2, 8),
    asphalt: dabs(512, "#4a4c50", [
      { n: 120, colors: ["#43454a55", "#54565b55"], r: [30, 90], soft: true },
      { n: 9000, colors: ["#5d606666", "#3b3d4166", "#6a6d7244", "#33353966"], r: [0.6, 1.4] },
    ], 3),
    gravel: dabs(512, "#cdb98f", [
      { n: 7000, colors: ["#b8a27799", "#ded0aa99", "#a8936a88", "#e8ddbd88"], r: [1.6, 3.6], long: 1.2 },
    ], 4),
  };
}

export interface Paint { body: string; dark: string; light: string; glass: string; stripe: string; outline?: string }
export const PLAYER: Paint = { body: "#e8452c", dark: "#a92a18", light: "#ff7a5c", glass: "#1d2733", stripe: "#fff6ea" };
export const GHOST: Paint = { body: "#4fd0e6", dark: "#1f8ba3", light: "#b9f3fc", glass: "#0f5566", stripe: "#e9fdff", outline: "#e9fdff" };

const PX = 340; // pixels per metre of car
export const CAR = { length: 0.58, width: 0.31, pxPerM: PX, wheelX: 0.159, rearX: -0.171, wheelY: 0.128 };

/** Seen from above, nose to the right. Wheels are separate: the front ones steer. */
export function carTexture(p: Paint): Texture {
  const w = Math.round(0.66 * PX), h = Math.round(0.36 * PX);
  return canvas(w, h, (c) => {
    c.translate(w / 2, h / 2);
    c.scale(PX, PX);
    const shape = (pts: number[][]) => { // closed smooth outline, mirrored
      const all = [...pts, ...pts.slice().reverse().map(([x, y]) => [x, -y])];
      c.beginPath();
      all.forEach(([x, y], i) => {
        const [nx, ny] = all[(i + 1) % all.length];
        if (i === 0) c.moveTo((x + nx) / 2, (y + ny) / 2);
        const [ox, oy] = all[(i + 2) % all.length];
        c.quadraticCurveTo(nx, ny, (nx + ox) / 2, (ny + oy) / 2);
      });
      c.closePath();
    };
    c.strokeStyle = "#20242a"; // axles
    c.lineWidth = 0.014;
    for (const x of [CAR.wheelX, CAR.rearX]) { c.beginPath(); c.moveTo(x, -0.125); c.lineTo(x, 0.125); c.stroke(); }
    c.fillStyle = p.dark; // rear wing
    c.beginPath(); c.roundRect(-0.292, -0.142, 0.05, 0.284, 0.012); c.fill();
    c.fillStyle = p.body;
    c.beginPath(); c.roundRect(-0.292, -0.142, 0.026, 0.284, 0.01); c.fill();
    c.fillStyle = "#23272e"; // front splitter
    c.beginPath(); c.roundRect(0.232, -0.135, 0.05, 0.27, 0.018); c.fill();
    const body = [[0.29, 0.035], [0.285, 0.075], [0.235, 0.085], [0.2, 0.072], [0.11, 0.076], [0.075, 0.135], [-0.075, 0.143], [-0.115, 0.092], [-0.225, 0.082], [-0.262, 0.075], [-0.268, 0.03]];
    shape(body);
    const g = c.createLinearGradient(0, -0.14, 0, 0.14);
    g.addColorStop(0, p.dark); g.addColorStop(0.2, p.body); g.addColorStop(0.5, p.light); g.addColorStop(0.8, p.body); g.addColorStop(1, p.dark);
    c.fillStyle = g;
    c.fill();
    c.save();
    c.clip();
    c.fillStyle = p.stripe;
    c.fillRect(-0.3, -0.026, 0.62, 0.018);
    c.fillRect(-0.3, 0.008, 0.62, 0.018);
    c.beginPath(); c.moveTo(0.3, -0.1); c.lineTo(0.245, -0.1); c.lineTo(0.262, 0); c.lineTo(0.245, 0.1); c.lineTo(0.3, 0.1); c.fill(); // light nose: which end is the front
    c.restore();
    c.lineWidth = 0.006;
    c.strokeStyle = p.outline ?? "#5d160b";
    if (p.outline) c.setLineDash([0.028, 0.016]);
    shape(body);
    c.stroke();
    c.setLineDash([]);
    shape([[0.075, 0.03], [0.06, 0.062], [0.0, 0.074], [-0.075, 0.068], [-0.1, 0.03]]); // cabin
    c.fillStyle = p.glass;
    c.fill();
    c.fillStyle = p.body;
    c.beginPath(); c.roundRect(-0.066, -0.05, 0.088, 0.1, 0.02); c.fill();
    c.fillStyle = "#ffffff40";
    c.beginPath(); c.moveTo(0.058, -0.052); c.lineTo(0.03, -0.058); c.lineTo(0.044, 0.0); c.lineTo(0.064, 0.0); c.fill();
  });
}

export const wheelTexture = (ghost: boolean) => canvas(40, 22, (c) => {
  c.fillStyle = ghost ? "#12677b" : "#17191d";
  c.beginPath(); c.roundRect(0, 0, 40, 22, 5); c.fill();
  c.fillStyle = ghost ? "#8fe6f5" : "#4a4f57";
  for (let x = 4; x < 38; x += 6) c.fillRect(x, 2, 2, 18);
});

/** What the recommended line is made of: an arrow, a dash and a bar across, driving direction to the right, white. Sizes in metres. */
export const guideMarks = () => [
  { length: 0.3, width: 0.3, texture: canvas(96, 96, (c) => {
    c.fillStyle = "#fff";
    c.beginPath(); c.moveTo(20, 6); c.lineTo(50, 6); c.lineTo(86, 48); c.lineTo(50, 90); c.lineTo(20, 90); c.lineTo(54, 48); c.fill();
  }) },
  { length: 0.26, width: 0.13, texture: canvas(96, 48, (c) => { c.fillStyle = "#fff"; c.beginPath(); c.roundRect(4, 12, 88, 24, 12); c.fill(); }) },
  { length: 0.17, width: 0.44, texture: canvas(48, 124, (c) => { c.fillStyle = "#fff"; c.beginPath(); c.roundRect(10, 4, 28, 116, 7); c.fill(); }) },
];

export const softDot = () => canvas(64, 64, (c) => {
  const g = c.createRadialGradient(32, 32, 0, 32, 32, 32);
  g.addColorStop(0, "#fff"); g.addColorStop(0.45, "#ffffff88"); g.addColorStop(1, "#ffffff00");
  c.fillStyle = g;
  c.fillRect(0, 0, 64, 64);
});

export const carShadow = () => canvas(128, 80, (c) => {
  c.filter = "blur(7px)";
  c.fillStyle = "#0b1208";
  c.beginPath(); c.roundRect(18, 16, 92, 48, 14); c.fill();
});

export function treeTexture(seed: number): Texture {
  return canvas(160, 160, (c) => {
    const rnd = random(seed), leaves = ["#3f6b31", "#4b7a3a", "#5a8c45", "#6b9d52"];
    leaves.forEach((color, k) => {
      c.fillStyle = color;
      for (let i = 0; i < 26 - 4 * k; i++) {
        const a = rnd() * 7, r = Math.sqrt(rnd()) * (58 - 13 * k);
        c.beginPath(); c.arc(80 + r * Math.cos(a) - 3 * k, 80 + r * Math.sin(a) - 4 * k, 15 - 2 * k + rnd() * 6, 0, 7); c.fill();
      }
    });
  });
}
