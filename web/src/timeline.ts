// One clock for everything that is drawn: the simulation's ticks, a little in the past, so that there is always a state on either side.
import type { CarState, Recording, StateMessage } from "./types.ts";

export const TICK_MS = 10;
export const BEHIND_MS = 15;
export const AHEAD = 10; // [ticks] how far the car may be drawn beyond the newest state, when the connection is silent

export const turn = (from: number, to: number) => { // shortest way round
  const d = (to - from) % (2 * Math.PI);
  return d > Math.PI ? d - 2 * Math.PI : d < -Math.PI ? d + 2 * Math.PI : d;
};
const mix = (a: number, b: number, f: number) => a + (b - a) * f;

export interface Pose { x: number; y: number; yaw: number; delta: number }

/** Where a car is ``t`` seconds after its last known state, if it goes on as it did: same speed, same turn. A silence of 90 ms, as Wi-Fi has them, puts it 1 cm off, and 7 cm in
 * 1 of 100 cases. Standing still until the next state would put it 60 cm off. */
function onward(s: StateMessage, t: number): CarState & Pose {
  const turned = s.yaw_rate * t, way = s.yaw + s.slip + turned / 2, d = s.v_mps * t;
  return { ...s, x: s.x + d * Math.cos(way), y: s.y + d * Math.sin(way), yaw: s.yaw + turned };
}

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
  /** The tick to draw at ``now``, with fractions. ``ahead``: how many ticks it may run past the newest state, while more are to come. */
  tick(now: number, ahead = 0): number {
    if (!this.newest) return 0;
    const t = (now - Math.min(...this.offsets) - BEHIND_MS) / TICK_MS;
    return Math.min(t, this.newest.tick + ahead);
  }
  at(tick: number): (CarState & Pose) | null {
    const q = this.states;
    if (!q.length) return null;
    let i = q.length - 1;
    while (i > 0 && q[i - 1].tick > tick) i--;
    const b = q[i], a = q[Math.max(0, i - 1)];
    if (b.tick < tick) return onward(b, Math.min(tick - b.tick, AHEAD) * TICK_MS / 1000);
    if (b.tick === tick || a === b) return b;
    const f = Math.max(0, Math.min(1, (tick - a.tick) / (b.tick - a.tick)));
    return { ...b, x: mix(a.x, b.x, f), y: mix(a.y, b.y, f), yaw: a.yaw + turn(a.yaw, b.yaw) * f, delta: mix(a.delta, b.delta, f), v_mps: mix(a.v_mps, b.v_mps, f) };
  }
}

/** The clock of the pictures. The display shows them at even times, but neither the browser's frame times nor the start of our script are even: in Chrome on a Mac
 * they are up to 1 ms off, and at 20 m/s the road moves a pixel in 1 ms. Drawn for those times, the whole road shakes. This clock keeps the pace of the display.
 * It never goes back: where it is ahead of the frame times and has to start anew, it waits for them. */
export class FrameClock {
  private gaps: number[] = []; // [ms] between the last frame times
  private last = NaN;
  private step = 0; // [ms] from one picture to the next
  private at = 0;
  /** ``frame``: the time that requestAnimationFrame gives. Returns the time to draw for, on the same clock. */
  next(frame: number): number {
    const gap = frame - this.last;
    this.last = frame;
    if (!(gap > 0 && gap < 100)) { this.gaps = []; this.step = 0; return (this.at = Math.max(this.at, frame)); } // the first picture, also after a break
    if (gap < 0.7 * this.step) this.gaps = []; // the display has become faster
    this.gaps.push(gap);
    if (this.gaps.length > 60) this.gaps.shift();
    const mid = [...this.gaps].sort((a, b) => a - b)[this.gaps.length >> 1], usual = this.gaps.filter((g) => Math.abs(g - mid) < 0.3 * mid);
    this.step = usual.reduce((a, b) => a + b) / usual.length;
    const next = this.at + Math.max(1, Math.round(gap / this.step)) * this.step, off = frame - next; // more than one step: a picture was left out
    return (this.at = Math.max(this.at, Math.abs(off) > this.step / 2 ? frame : next + 0.1 * off));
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
