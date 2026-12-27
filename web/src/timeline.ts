// One clock for everything that is drawn: the simulation's ticks, a little in the past, so that there is always a state on either side.
import type { CarState, Recording, StateMessage } from "./types.ts";

export const TICK_MS = 10;
export const BEHIND_MS = 15;

export const turn = (from: number, to: number) => { // shortest way round
  const d = (to - from) % (2 * Math.PI);
  return d > Math.PI ? d - 2 * Math.PI : d < -Math.PI ? d + 2 * Math.PI : d;
};
const mix = (a: number, b: number, f: number) => a + (b - a) * f;

export interface Pose { x: number; y: number; yaw: number; delta: number }

export class Timeline {
  private states: StateMessage[] = [];
  private offsets: number[] = []; // arrival - tick time, the last 200: the smallest one had the least delay
  newest: StateMessage | null = null;

  reset() {
    this.states = [];
    this.offsets = [];
    this.newest = null;
  }
  add(s: StateMessage, now: number) {
    const last = this.states[this.states.length - 1];
    if (last && s.tick <= last.tick) return;
    if (last && s.tick === last.tick + 1 && now - s.tick * TICK_MS - Math.min(...this.offsets.slice(-5)) > 300) this.offsets = []; // after a pause
    this.states.push(s);
    if (this.states.length > 40) this.states.shift();
    this.offsets.push(now - s.tick * TICK_MS);
    if (this.offsets.length > 200) this.offsets.shift();
    this.newest = s;
  }
  /** The tick to draw at ``now``, with fractions. It never runs past the newest state. */
  tick(now: number): number {
    if (!this.newest) return 0;
    const t = (now - Math.min(...this.offsets) - BEHIND_MS) / TICK_MS;
    return Math.min(t, this.newest.tick);
  }
  at(tick: number): (CarState & Pose) | null {
    const q = this.states;
    if (!q.length) return null;
    let i = q.length - 1;
    while (i > 0 && q[i - 1].tick > tick) i--;
    const b = q[i], a = q[Math.max(0, i - 1)];
    if (b.tick <= tick || a === b) return b;
    const f = Math.max(0, Math.min(1, (tick - a.tick) / (b.tick - a.tick)));
    return { ...b, x: mix(a.x, b.x, f), y: mix(a.y, b.y, f), yaw: a.yaw + turn(a.yaw, b.yaw) * f, delta: mix(a.delta, b.delta, f), v_mps: mix(a.v_mps, b.v_mps, f) };
  }
}

/** A recorded car at any time. Before GO it stands at its start, after its end where it stopped. */
export class Trace {
  readonly n: number;
  readonly rec: Recording;
  constructor(rec: Recording) {
    this.rec = rec;
    this.n = rec.columns.x.length;
  }
  get duration() { return (this.n - 1) * this.rec.dt; }
  value(name: string, t: number): number {
    const c = this.rec.columns[name], q = Math.max(0, Math.min(this.n - 1, t / this.rec.dt)), i = Math.floor(q);
    return i + 1 < this.n ? mix(c[i], c[i + 1], q - i) : c[i];
  }
  pose(t: number): Pose {
    return { x: this.value("x", t), y: this.value("y", t), yaw: this.value("yaw", t), delta: this.value("steer", t) };
  }
  state(t: number): CarState & Pose {
    const i = Math.max(0, Math.min(this.n - 1, Math.round(t / this.rec.dt))), c = this.rec.columns, u = c.under[i];
    const v = this.value("speed", t), slip = c.slip[i], r = c.yaw_rate[i], vx = Math.abs(v * Math.cos(slip)) + 0.3, vy = v * Math.sin(slip);
    return {
      ...this.pose(t), v_mps: v, slip, yaw_rate: r, accel: c.accel[i], tires_in: c.tires_in[i], under: [u & 3, (u >> 2) & 3, (u >> 4) & 3, (u >> 6) & 3],
      slip_front: c.steer[i] - Math.atan((vy + 0.159 * r) / vx), slip_rear: -Math.atan((vy - 0.171 * r) / vx),
    };
  }
}
