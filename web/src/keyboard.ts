// What the player chose for the keys, and what they do. The simulation decides while driving (backend/simulation/keyboard.py and controls.py); this is
// the same response for the preview in the settings. keyboard.fixture.json, made from the simulation, holds both to the same numbers.
import type { Handling, KeyboardOrder } from "./types.ts";

export type Preset = KeyboardOrder["preset"];
export type Values = Omit<KeyboardOrder, "preset">;
export interface Keyboard extends KeyboardOrder { own: Values | null } // own: what "Custom" last was

const preset = (steering: number, release: number, throttle: number, progressive: boolean): Values => ({ steering, release, throttle, brake: "immediate", progressive });
export const PRESETS: Record<Exclude<Preset, "custom">, Values> = {
  beginner: preset(0.4, 1.2, 0.6, true), smooth: preset(0.65, 1, 0.8, true), standard: preset(1, 1, 1, false), aggressive: preset(1.5, 1.4, 1.5, true),
};
export const LIMITS = { steering: [0.2, 2], release: [0.5, 2], throttle: [0.2, 2] } as const;
export const STANDARD: Keyboard = { preset: "standard", ...PRESETS.standard, own: null };

const values = (k: Values): Values => ({ steering: k.steering, release: k.release, throttle: k.throttle, brake: k.brake, progressive: k.progressive });
export const ordered = (k: Keyboard): KeyboardOrder => ({ preset: k.preset, ...values(k) });
export function choose(k: Keyboard, p: Preset): Keyboard {
  return { ...k, preset: p, ...(p === "custom" ? k.own ?? values(k) : PRESETS[p]) };
}
/** Any change by hand makes it the player's own. */
export function change(k: Keyboard, v: Partial<Values>): Keyboard {
  const own = { ...values(k), ...v };
  return { preset: "custom", ...own, own };
}
/** From what the browser kept, whatever that is: the service refuses a race with values it does not know. */
export function restored(k: unknown): Keyboard {
  const read = (z: unknown): Values => {
    const o = (z && typeof z === "object" ? z : {}) as Record<string, unknown>;
    const number = (n: keyof typeof LIMITS) => (typeof o[n] === "number" && Number.isFinite(o[n]) ? Math.min(LIMITS[n][1], Math.max(LIMITS[n][0], o[n])) : 1);
    return { steering: number("steering"), release: number("release"), throttle: number("throttle"), brake: o.brake === "progressive" ? "progressive" : "immediate", progressive: o.progressive === true };
  };
  const o = (k && typeof k === "object" ? k : {}) as Partial<Keyboard>, own = o.own ? read(o.own) : null;
  if (o.preset === "custom") return { preset: "custom", ...read(o), own: own ?? read(o) };
  const p = o.preset && Object.hasOwn(PRESETS, o.preset) ? o.preset : "standard";
  return { preset: p, ...PRESETS[p], own };
}

export const DT = 0.01, STEER_MAX = 0.4189; // [s], [rad]
const BUILD = 4, RETURN = 7, SERVO = 7.64, PEDAL = 4, FIRST = 0.35, LAST = 1.65, GROW = 0.25, BRAKE_FIRST = 0.5, BRAKE_FULL = 0.15;
const GRIP = 1.0489 * 9.81, WHEELBASE = 0.33, LOCK_MORE = 0.15, WHEEL_RATE = 3.2; // the car: [m/s^2], [m], [rad], [rad/s]
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

export interface Raw { steer: number; throttle: number; brake: number }

const NONE: Raw = { steer: 0, throttle: 0, brake: 0 };

/** What a tick gets from all that the keys did since the last one: how they stand now, and a tap that was over before the tick still counts for it.
 * The same as ``strongest`` in the simulation. */
export class Ticks {
  private last = NONE; private tapped: Partial<Raw> = {};
  put(now: Raw) {
    for (const k of ["steer", "throttle", "brake"] as const) if (now[k] !== this.last[k] && Math.abs(now[k]) > Math.abs(this.tapped[k] ?? 0)) this.tapped[k] = now[k];
    this.last = { ...now };
  }
  next(): Raw {
    const raw = { ...this.last, ...this.tapped };
    this.tapped = {};
    return raw;
  }
}

/** The keys, tried without a race: runs ``each`` for every tick until now, whenever a key moves or a picture is drawn. */
export class Trial {
  private ticks = new Ticks(); private at = 0;
  private read: () => Raw; private each: (raw: Raw) => void;
  constructor(read: () => Raw, each: (raw: Raw) => void) { this.read = read; this.each = each; }
  open(now: number) { this.ticks = new Ticks(); this.at = now; }
  /** ``now``: [ms]. First the ticks that were due before this change, then the change. */
  advance(now: number) {
    if (now - this.at > 300) this.at = now - 300;
    for (; now - this.at >= DT * 1000; this.at += DT * 1000) this.each(this.ticks.next());
    this.ticks.put(this.read());
  }
}

/** Keys to steering and pedals, tick by tick, for a car that rolls straight on at one speed on a dry road. */
export class Response {
  steer = 0; throttle = 0; brake = 0; wheel = 0; // the first three as shares, the wheel in rad
  private side = 0; private held = 0; private gas = 0; private stop = 0; private under: number[] = [0, 0];
  k: Values; handling: Handling; speed: number;
  constructor(k: Values, handling: Handling, speed: number) { this.k = k; this.handling = handling; this.speed = speed; }

  /** Full steering at this speed, as a share of what the wheels can do. */
  get lock() { return this.handling === "simcade" && this.speed > 2 ? Math.min(1, (Math.atan(WHEELBASE * GRIP / this.speed ** 2) + LOCK_MORE) / STEER_MAX) : 1; }

  tick(raw: Raw) {
    const k = this.k, smooth = this.handling === "simcade", side = Math.sign(raw.steer);
    this.held = side === this.side ? this.held + 1 : 0;
    this.side = side;
    this.stop = k.brake === "immediate" || !raw.brake ? raw.brake : Math.min(raw.brake, Math.max(this.stop + (1 - BRAKE_FIRST) / BRAKE_FULL * DT, BRAKE_FIRST));
    this.steer = this.turned(raw.steer * this.lock, smooth);
    let spare = 1;
    if (smooth) {
      const cornering = Math.min(1, this.speed ** 2 * Math.abs(Math.tan(this.steer * STEER_MAX)) / WHEELBASE / GRIP); // the grip that the corner needs
      spare = Math.sqrt(1 - 0.95 * cornering ** 2);
    }
    const rate = smooth ? PEDAL * k.throttle : k.throttle >= 1 ? Infinity : PEDAL * k.throttle / (1 - k.throttle);
    this.gas = raw.throttle ? Math.min(raw.throttle * spare, this.gas + rate * DT) : 0;
    this.throttle = this.gas;
    this.brake = this.stop * (smooth ? Math.max(spare, 0.25) : 1);
    // the steering servo: a limited speed, and two ticks until a command arrives
    const go = clamp((this.steer * STEER_MAX - this.wheel - (this.under[0] + this.under[1]) * DT) / DT, -WHEEL_RATE, WHEEL_RATE);
    this.wheel += this.under.shift()! * DT;
    this.under.push(go);
  }
  private turned(target: number, smooth: boolean): number {
    const most = this.rate(target, smooth) * DT, d = target - this.steer;
    if (target * this.steer < 0 && most > Math.abs(this.steer) && (this.k.progressive || (smooth ? this.k.steering !== 1 || this.k.release !== 1 : this.k.steering < 1))) return 0; // the quick way back ends in the middle
    return Math.abs(d) <= most ? target : this.steer + clamp(d, -most, most);
  }
  private rate(target: number, smooth: boolean): number {
    const { steering, release, progressive } = this.k, servo = (share: number) => (share >= 1 ? Infinity : SERVO * share);
    if (target === 0) return smooth ? RETURN * release : servo(release);
    if (target * this.steer < 0) return smooth ? RETURN * Math.max(1, release, steering) : Infinity;
    if (Math.abs(target) < Math.abs(this.steer)) return smooth ? BUILD * Math.max(1, steering) : Infinity;
    if (!progressive) return smooth ? BUILD * steering : servo(steering);
    return (smooth ? BUILD : SERVO) * steering * (FIRST + (LAST - FIRST) * Math.min(1, this.held * DT / GROW));
  }
}
