// Everything you hear is made here, from the car's motion and the events of the race. No sound files, so it works offline.
import type { Intent } from "./input.ts";
import type { Settings } from "./settings.ts";
import type { CarState } from "./types.ts";

const clamp = (v: number, lo = 0, hi = 1) => Math.max(lo, Math.min(hi, v));

/** What the loops should sound like. The simulation knows no motor speed: road speed and pedals stand in for it. */
export function mix(car: Pick<CarState, "v_mps" | "slip_front" | "slip_rear" | "under" | "accel">, intent: Pick<Intent, "throttle">) {
  const v = car.v_mps, on = (m: number) => car.under.filter((u) => u === m).length / 4, rolling = clamp(v / 3);
  const slip = Math.max(Math.abs(car.slip_front), Math.abs(car.slip_rear)), firm = 1 - on(2) - on(3);
  return {
    pitch: 150 + 118 * v + 70 * intent.throttle, // [Hz]
    motor: clamp(v / 1.5) * (0.35 + 0.65 * intent.throttle) + 0.12 * intent.throttle,
    squeal: clamp((slip - 0.13) / 0.3) * clamp((v - 1) / 3) * firm,
    squealPitch: 900 + 500 * clamp(slip / 0.6) + 40 * v,
    roll: 0.12 * rolling * clamp(v / 9), grass: on(2) * rolling, gravel: on(3) * rolling, curb: on(1) * rolling,
    ribs: 4 + 5 * v, // [Hz] blocks of the curb passing by
  };
}

export class Audio {
  private c: AudioContext | null = null;
  private out!: { motor: GainNode; tires: GainNode; effects: GainNode; all: GainNode };
  private n!: Record<"motor" | "squeal" | "roll" | "grass" | "gravel" | "curb", GainNode>;
  private pitch!: { low: OscillatorNode; high: OscillatorNode; tone: BiquadFilterNode; squeal: BiquadFilterNode; ribs: OscillatorNode };
  private noise!: AudioBuffer;
  private s: Settings["sound"];

  constructor(sound: Settings["sound"]) {
    this.s = sound;
    const wake = () => this.wake(); // browsers allow sound only after the player has touched something
    for (const e of ["pointerdown", "keydown"] as const) addEventListener(e, wake, { capture: true });
  }
  private wake() {
    if (!this.s.on) return;
    if (!this.c) this.build();
    if (this.c!.state === "suspended") void this.c!.resume();
  }
  private build() {
    const c = this.c = new AudioContext({ latencyHint: "interactive" }), gain = (to: AudioNode, v = 0) => { const g = c.createGain(); g.gain.value = v; g.connect(to); return g; };
    const limit = c.createDynamicsCompressor();
    limit.threshold.value = -12;
    limit.connect(c.destination);
    const all = gain(limit, 1);
    this.out = { all, motor: gain(all), tires: gain(all), effects: gain(all) };
    this.noise = c.createBuffer(1, c.sampleRate * 2, c.sampleRate);
    const d = this.noise.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
    const osc = (type: OscillatorType, to: AudioNode) => { const o = c.createOscillator(); o.type = type; o.connect(to); o.start(); return o; };
    const filter = (type: BiquadFilterType, f: number, q: number, to: AudioNode) => { const b = c.createBiquadFilter(); b.type = type; b.frequency.value = f; b.Q.value = q; b.connect(to); return b; };
    const hiss = (to: AudioNode, rate = 1) => { const b = c.createBufferSource(); b.buffer = this.noise; b.loop = true; b.playbackRate.value = rate; b.connect(to); b.start(); };
    const n = this.n = { motor: gain(this.out.motor), squeal: gain(this.out.tires), roll: gain(this.out.tires), grass: gain(this.out.tires), gravel: gain(this.out.tires), curb: gain(this.out.tires) };
    const tone = filter("lowpass", 900, 0.8, n.motor), squeal = filter("bandpass", 1200, 9, n.squeal);
    const low = osc("sawtooth", gain(tone, 0.32)), high = osc("triangle", gain(tone, 0.4)); // the whine of the gears above the hum of the motor
    hiss(squeal);
    hiss(filter("lowpass", 700, 0.3, n.roll));
    hiss(filter("lowpass", 420, 0.5, n.grass), 0.7);
    hiss(filter("bandpass", 1500, 0.5, n.gravel), 0.45);
    const thump = gain(filter("lowpass", 260, 1, n.curb), 0), depth = c.createGain(), ribs = osc("square", depth);
    depth.gain.value = 0.8;
    depth.connect(thump.gain); // the noise comes in bursts, one per block
    hiss(thump);
    this.pitch = { low, high, tone, squeal, ribs };
    this.levels();
  }
  /** After a change in the settings. */
  levels() {
    if (!this.c) { return; }
    const t = this.c.currentTime, set = (g: GainNode, v: number) => g.gain.setTargetAtTime(v, t, 0.03);
    set(this.out.all, this.s.on ? 0.8 : 0);
    set(this.out.motor, 1.5 * this.s.engine ** 2);
    set(this.out.tires, 1.6 * this.s.tires ** 2);
    set(this.out.effects, 0.8 * this.s.effects ** 2);
  }

  /** Once per frame. Without a moving car everything fades. */
  car(car: CarState | null, live: boolean, intent: Intent) {
    const c = this.c;
    if (!c || c.state !== "running") return;
    const m = car && live ? mix(car, intent) : null, t = c.currentTime, to = (p: AudioParam, v: number, k = 0.04) => p.setTargetAtTime(v, t, k);
    to(this.n.motor.gain, m?.motor ?? 0, m ? 0.05 : 0.12);
    for (const k of ["squeal", "roll", "grass", "gravel", "curb"] as const) to(this.n[k].gain, m?.[k] ?? 0, 0.05);
    if (!m) return;
    to(this.pitch.low.frequency, m.pitch / 2);
    to(this.pitch.high.frequency, m.pitch * 1.51);
    to(this.pitch.tone.frequency, 500 + m.pitch * 1.6);
    to(this.pitch.squeal.frequency, m.squealPitch);
    to(this.pitch.ribs.frequency, m.ribs);
  }

  private beep(f: number, at: number, length: number, level = 0.4, type: OscillatorType = "triangle", end = f) {
    const c = this.c;
    if (!c || c.state !== "running" || !this.s.on) return;
    const o = c.createOscillator(), g = c.createGain(), t = c.currentTime + at;
    o.type = type;
    o.frequency.setValueAtTime(f, t);
    if (end !== f) o.frequency.exponentialRampToValueAtTime(end, t + length);
    g.gain.setValueAtTime(0, t);
    g.gain.linearRampToValueAtTime(level, t + 0.006);
    g.gain.exponentialRampToValueAtTime(0.001, t + length);
    o.connect(g).connect(this.out.effects);
    o.start(t);
    o.stop(t + length + 0.02);
  }
  private crash() {
    const c = this.c;
    if (!c || c.state !== "running" || !this.s.on) return;
    const b = c.createBufferSource(), f = c.createBiquadFilter(), g = c.createGain(), t = c.currentTime;
    b.buffer = this.noise;
    f.type = "lowpass";
    f.frequency.setValueAtTime(5200, t);
    f.frequency.exponentialRampToValueAtTime(240, t + 0.35);
    g.gain.setValueAtTime(1, t);
    g.gain.exponentialRampToValueAtTime(0.001, t + 0.45);
    b.connect(f).connect(g).connect(this.out.effects);
    b.start(t, Math.random(), 0.5);
    this.beep(120, 0, 0.3, 0.9, "sine", 45);
  }
  /** ``good``: a split ahead of the ghost, or a lap that counts. */
  play(what: string, good = true) {
    if (what === "count") this.beep(520, 0, 0.16, 0.5);
    else if (what === "go") this.beep(1040, 0, 0.45, 0.6);
    else if (what === "split") { this.beep(good ? 880 : 620, 0, 0.12, 0.35); this.beep(good ? 1175 : 494, 0.09, 0.18, 0.35); }
    else if (what === "invalid") { this.beep(330, 0, 0.16, 0.45, "square"); this.beep(247, 0.14, 0.26, 0.45, "square"); }
    else if (what === "finish") [660, 880, 1100, ...(good ? [1320] : [])].forEach((f, i) => this.beep(f, i * 0.1, 0.3, 0.4));
    else if (what === "wall") this.crash();
    else if (what === "brake") this.beep(784, 0, 0.11, 0.32);
    else if (what === "click") this.beep(700, 0, 0.05, 0.16);
  }
}
