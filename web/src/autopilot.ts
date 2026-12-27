// A simple driver in the page, for measuring and for trying things out. In the console: carGame.autopilot()
import type { Intent } from "./input.ts";
import type { Course, StateMessage } from "./types.ts";

export function autopilot(course: () => Course | null, state: () => StateMessage | null, o = { v: 8, lateral: 4 }): () => Intent {
  let key = "", p: [number, number][] = [], v: number[] = [];
  const wrap = (a: number) => Math.atan2(Math.sin(a), Math.cos(a));
  const learn = (c: Course) => {
    key = c.digest;
    p = [];
    for (let i = 0; i < c.center.length; i += 2) p.push([c.center[i], c.center[i + 1]]);
    const n = p.length, at = (i: number) => p[(i + n) % n], heading = (i: number) => Math.atan2(at(i + 1)[1] - at(i)[1], at(i + 1)[0] - at(i)[0]);
    v = p.map((_, i) => Math.min(o.v, Math.sqrt(o.lateral / Math.max(Math.abs(wrap(heading(i + 5) - heading(i - 5))) / (10 * c.ds), 1e-3))));
    for (let k = 0; k < 2; k++) for (let i = n - 1; i >= 0; i--) v[i] = Math.min(v[i], Math.sqrt(v[(i + 1) % n] ** 2 + 7 * c.ds));
  };
  return () => {
    const c = course(), s = state();
    if (!c || !s) return { steer: 0, throttle: 0, brake: 0, gear: "F" };
    if (key !== c.digest) learn(c);
    let best = 0, d = Infinity;
    p.forEach(([x, y], i) => { const q = (x - s.x) ** 2 + (y - s.y) ** 2; if (q < d) { d = q; best = i; } });
    const ahead = 0.5 + 0.22 * s.v_mps, [x, y] = p[(best + Math.round(ahead / c.ds)) % p.length];
    const a = wrap(Math.atan2(y - s.y, x - s.x) - s.yaw), e = v[(best + 1) % v.length] - s.v_mps;
    const unit = (z: number) => Math.max(0, Math.min(1, z));
    return { steer: Math.max(-1, Math.min(1, Math.atan(0.66 * Math.sin(a) / ahead) / 0.4189)), throttle: unit(0.4 * e), brake: unit(-0.4 * e - 0.05), gear: "F" };
  };
}
