// Two laps side by side: every quantity against the place on the road, so that the same corner is at the same place in all curves.
import type { Trace } from "./timeline.ts";
import type { Course } from "./types.ts";

export interface Profile { t: (number | null)[]; speed: (number | null)[]; steer: (number | null)[]; accel: (number | null)[] }

/** Values at ``n + 1`` equally spaced places from the start line to the finish. null where the car never verifiably was. */
export function profile(trace: Trace, length: number, n: number, from = 0): Profile {
  const { station, flags } = trace.rec.columns, out: Profile = { t: [], speed: [], steer: [], accel: [] }, dt = trace.rec.dt;
  let k = Math.max(0, Math.round(from / dt)), top = -Infinity, s0 = NaN, t0 = NaN;
  for (let i = 0; i <= n; i++) {
    const s = (i / n) * length;
    let t: number | null = null;
    while (k < trace.n) { // the first time the car gets this far
      if (flags[k] & 2 && station[k] > top) {
        if (station[k] >= s) {
          t = Number.isNaN(s0) || station[k] - s0 > 2 ? (station[k] - s < 0.2 ? k * dt : null) : t0 + (s - s0) / (station[k] - s0) * (k * dt - t0);
          break;
        }
        top = s0 = station[k];
        t0 = k * dt;
      }
      k++;
    }
    out.t.push(t == null ? null : t - from);
    for (const [name, col] of [["speed", "speed"], ["steer", "steer"], ["accel", "accel"]] as const) out[name].push(t == null ? null : trace.value(col, t));
  }
  return out;
}

/** The same quantities against time, for spins and reversing, where one place on the road means nothing. */
export function byTime(trace: Trace, seconds: number, n: number, from = 0): Profile {
  const out: Profile = { t: [], speed: [], steer: [], accel: [] };
  for (let i = 0; i <= n; i++) {
    const t = (i / n) * seconds, there = t + from <= trace.duration + 0.005;
    out.t.push(there ? t : null);
    for (const k of ["speed", "steer", "accel"] as const) out[k].push(there ? trace.value(k, Math.max(0, t + from)) : null);
  }
  return out;
}

export interface SectorRow { sector: number; time: [number | null, number | null]; top: [number | null, number | null]; slowest: [number | null, number | null] }
/** Time, top speed and slowest speed of each sector, for both laps. */
export function sectors(course: Course, laps: [Profile, Profile | null]): SectorRow[] {
  const ends = course.splits.map((g) => course.gates[g][0]), n = laps[0].t.length - 1, at = (s: number) => Math.round((s / course.length) * n);
  return ends.map((end, i) => {
    const a = at(i ? ends[i - 1] : 0), b = Math.min(n, at(end));
    const both = <T>(f: (p: Profile) => T | null): [T | null, T | null] => [f(laps[0]), laps[1] ? f(laps[1]) : null];
    const speeds = (p: Profile) => p.speed.slice(a, b + 1).filter((v): v is number => v != null);
    return {
      sector: i + 1, time: both((p) => (p.t[b] != null && (i === 0 || p.t[a] != null) ? p.t[b]! - (i ? p.t[a]! : 0) : null)),
      top: both((p) => (speeds(p).length ? Math.max(...speeds(p)) : null)), slowest: both((p) => (speeds(p).length ? Math.min(...speeds(p)) : null)),
    };
  });
}
