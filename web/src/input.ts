// From devices to intent: steer -1 (right) to 1 (left), throttle and brake 0 to 1. Calibration happens here and only here.
import { STANDARD, type Keyboard } from "./keyboard.ts";

/** ``keys``: which of steering, throttle and brake come from keys ("s", "t", "b"). Only for them the keyboard settings count. */
export interface Intent { steer: number; throttle: number; brake: number; gear: "F" | "R"; keys?: string }
export interface Axis { index: number; from: number; to: number } // axis value at 0 and at full effect
export interface PadProfile {
  steer: { index: number; left: number; center: number; right: number };
  throttle: { button: number } | Axis;
  brake: { button: number } | Axis;
  deadZone: number; curve: number; // curve 1: straight, above: finer around the middle
  reverse: number; retry: number; pause: number; // buttons, -1: none
}
export type Action = "left" | "right" | "throttle" | "brake" | "reverse" | "retry" | "pause" | "camera";
export type Keys = Record<Action, string[]>;
export interface InputSettings {
  keys: Keys; device: "auto" | "keyboard" | "mouse"; mouseSpan: number; pads: Record<string, PadProfile>; keyboard: Keyboard;
}

export const DEFAULT_KEYS: Keys = {
  left: ["KeyA", "ArrowLeft"], right: ["KeyD", "ArrowRight"], throttle: ["KeyW", "ArrowUp"], brake: ["KeyS", "ArrowDown"],
  reverse: ["KeyX"], retry: ["KeyR"], pause: ["Escape", "KeyP"], camera: ["KeyC"],
};
export const STANDARD_PAD: PadProfile = {
  steer: { index: 0, left: -1, center: 0, right: 1 }, throttle: { button: 7 }, brake: { button: 6 }, deadZone: 0.06, curve: 1.6, reverse: 1, retry: 3, pause: 9, // B, Y, menu
};
export const DEFAULT_INPUT: InputSettings = { keys: DEFAULT_KEYS, device: "auto", mouseSpan: 0.5, pads: {}, keyboard: STANDARD };

/** What a key is called on screen. */
export const keyName = (code: string) => code.replace(/^Key|^Digit/, "").replace("ArrowLeft", "←").replace("ArrowRight", "→").replace("ArrowUp", "↑").replace("ArrowDown", "↓").replace("Escape", "Esc");

/** What the player calls the controls that matter when the car has to go backwards, to put after "press" or "hold". */
export interface Names { reverse: string; throttle: string; brake: string; retry: string }
const BUTTONS: [RegExp, string][] = [ // of a standard gamepad, in the order of the browser
  [/054c|playstation|dualshock|dualsense/i, "Cross Circle Square Triangle L1 R1 L2 R2 Share Options L3 R3"],
  [/057e|nintendo|switch|joy-con/i, "B A Y X L R ZL ZR − + L3 R3"],
  [/./, "A B X Y LB RB LT RT View Menu LS RS"],
];
export function controlNames(s: InputSettings, pad: Pick<Gamepad, "id" | "mapping"> | null): Names {
  const key = (a: Action) => keyName(s.keys[a][0]);
  if (!pad) return s.device === "mouse" ? { reverse: key("reverse"), throttle: "the left mouse button", brake: "the right mouse button", retry: key("retry") } : { reverse: key("reverse"), throttle: key("throttle"), brake: key("brake"), retry: key("retry") };
  const p = s.pads[pad.id] ?? STANDARD_PAD, names = pad.mapping === "standard" ? BUTTONS.find(([z]) => z.test(pad.id))![1].split(" ") : [];
  const pull = (z: PadProfile["throttle"], what: string) => ("button" in z && names[z.button]) || what;
  const push = (i: number, a: Action) => (i < 0 ? `${key(a)} on the keyboard` : names[i] ?? `button ${i + 1}`);
  return { reverse: push(p.reverse, "reverse"), retry: push(p.retry, "retry"), throttle: pull(p.throttle, "the throttle"), brake: pull(p.brake, "the brake") };
}

const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

export function shaped(v: number, deadZone: number, curve: number): number {
  const a = Math.abs(v);
  return a <= deadZone ? 0 : Math.sign(v) * Math.pow(clamp((a - deadZone) / (1 - deadZone), 0, 1), curve);
}
export function padSteer(raw: number, p: PadProfile): number {
  const { left, center, right } = p.steer;
  const toLeft = (raw - center) / (left - center || 1), toRight = (raw - center) / (right - center || 1);
  return shaped(clamp(toLeft > 0 ? toLeft : -toRight, -1, 1), p.deadZone, p.curve);
}
export function pedal(p: PadProfile["throttle"], pad: Pick<Gamepad, "axes" | "buttons">): number {
  if ("button" in p) return shaped(pad.buttons[p.button]?.value ?? 0, 0.03, 1);
  return shaped(clamp(((pad.axes[p.index] ?? p.from) - p.from) / (p.to - p.from || 1), 0, 1), 0.05, 1);
}

export class Input {
  private down = new Set<string>();
  /** What the player steers with. */
  get source(): string { return this.settings.device === "mouse" ? "mouse" : this.settings.device === "auto" && this.padId ? this.padId.slice(0, 120) : "keyboard"; }
  private mouse = { x: 0, throttle: 0, brake: 0, seen: false };
  private gear: "F" | "R" = "F";
  private keyed: { s?: boolean; t?: boolean; b?: boolean } = {}; // what moved each of them last: a key, or something with a way of its own. Empty: nothing yet
  private byKeys = false; // a gamepad is there, but the keyboard was used last
  private padId: string | null = null;
  private padIsNeutral = false;
  /** Set by the game. ``edge``: something changed that should not wait for the next frame. */
  onEdge: () => void = () => {};
  onAction: (a: "retry" | "pause" | "camera") => void = () => {};
  onLost: (what: string) => void = () => {};
  enabled = false;

  settings: InputSettings;

  constructor(settings: InputSettings) {
    this.settings = settings;
    addEventListener("keydown", (e) => this.key(e, true));
    addEventListener("keyup", (e) => this.key(e, false));
    addEventListener("blur", () => { this.clear(); this.onLost("focus"); });
    document.addEventListener("visibilitychange", () => { if (document.hidden) { this.clear(); this.onLost("hidden"); } });
    addEventListener("pointermove", (e) => { this.mouse.x = e.clientX / innerWidth; this.mouse.seen = true; });
    addEventListener("pointerdown", (e) => this.button(e, 1));
    addEventListener("pointerup", (e) => this.button(e, 0));
    addEventListener("contextmenu", (e) => { if (this.enabled && this.settings.device === "mouse") e.preventDefault(); });
    addEventListener("gamepaddisconnected", (e) => {
      if (e.gamepad.id === this.padId) { this.padId = null; this.clear(); this.onLost("device"); }
    });
  }
  clear() {
    this.down.clear();
    this.keyed = {};
    this.mouse.throttle = this.mouse.brake = 0;
  }
  start() {
    this.gear = "F";
    this.enabled = true;
  }
  /** Which keys are worth showing: what the player uses for each of them, or, before anything was used for it, for the rest. The keys work beside the mouse, too. */
  digital() {
    const mouse = this.settings.device === "mouse", other = mouse || this.byKeys || !this.pad(), { s, t, b } = this.keyed;
    return { steering: !mouse && (s ?? other), throttle: mouse || (t ?? b ?? other), brake: mouse || (b ?? t ?? other) };
  }
  names(): Names {
    const pad = this.pad(), keys = controlNames(this.settings, null);
    if (!pad) return keys;
    const by = this.digital(), its = controlNames(this.settings, pad), rest = this.byKeys ? keys : its;
    return { reverse: rest.reverse, retry: rest.retry, throttle: (by.throttle ? keys : its).throttle, brake: (by.brake ? keys : its).brake };
  }
  private button(e: PointerEvent, v: number) {
    if (v && (!this.enabled || this.settings.device !== "mouse" || (e.target as HTMLElement).closest?.("button"))) return; // a release always counts
    if (e.button === 0) this.mouse.throttle = v;
    if (e.button === 2) this.mouse.brake = v;
    this.onEdge();
  }
  private action(code: string): Action | null {
    for (const a in this.settings.keys) if (this.settings.keys[a as Action].includes(code)) return a as Action;
    return null;
  }
  private key(e: KeyboardEvent, down: boolean) {
    if (!down && e.key === "Meta") this.clear(); // macOS does not tell which keys were released while Command was down
    if (down && (e.metaKey || e.ctrlKey || e.altKey)) return;
    const a = this.action(e.code), drives = a === "left" || a === "right" || a === "throttle" || a === "brake";
    // Also while a panel is open: a key that is released there must not steer after the restart, and one that is held there must.
    if (drives && down) this.down.add(e.code);
    if (drives && !down) this.down.delete(e.code);
    if (!this.enabled || !a) return;
    e.preventDefault();
    if (e.repeat) return;
    this.byKeys = true;
    if (a === "retry" || a === "pause" || a === "camera") { if (down) this.onAction(a); return; }
    if (a === "reverse" && down) this.gear = this.gear === "F" ? "R" : "F";
    this.onEdge();
  }
  private held(a: Action) { return this.settings.keys[a].some((k) => this.down.has(k)) ? 1 : 0; }

  private pads: Record<string, boolean> = {};
  pad(): Gamepad | null {
    if (this.settings.device !== "auto") return null;
    const all = navigator.getGamepads?.().filter((p): p is Gamepad => !!p?.connected) ?? [];
    return all.find((p) => this.settings.pads[p.id]) ?? all.find((p) => p.mapping === "standard") ?? null;
  }
  /** The driving keys alone, also while a panel is open. */
  pressed() { return { steer: this.held("left") - this.held("right"), throttle: this.held("throttle"), brake: this.held("brake") }; }
  read(): Intent {
    const k: Intent = {
      ...this.pressed(), gear: this.gear,
    };
    const by = this.keyed; // an axis at rest changes nothing: a controller that only lies there leaves the keys alone
    if (this.held("left") || this.held("right")) by.s = true;
    if (k.throttle) by.t = true; else if (this.mouse.throttle) by.t = false;
    if (k.brake) by.b = true; else if (this.mouse.brake) by.b = false;
    if (this.settings.device === "mouse" && this.mouse.seen) {
      k.steer = clamp(-(this.mouse.x - 0.5) / (this.settings.mouseSpan / 2), -1, 1);
      by.s = false;
      k.throttle = Math.max(k.throttle, this.mouse.throttle);
      k.brake = Math.max(k.brake, this.mouse.brake);
    }
    const pad = this.pad();
    if (pad) {
      const p = this.settings.pads[pad.id] ?? STANDARD_PAD;
      const steer = padSteer(pad.axes[p.steer.index] ?? 0, p), t = pedal(p.throttle, pad), b = pedal(p.brake, pad);
      if (pad.id !== this.padId) { this.padId = pad.id; this.padIsNeutral = false; }
      if (!this.padIsNeutral) this.padIsNeutral = Math.abs(steer) < 0.3 && t < 0.2 && b < 0.2; // a new device first has to be at rest
      if (this.padIsNeutral) {
        if (steer || t || b) this.byKeys = false;
        if (!k.steer && steer) { k.steer = steer; by.s = false; }
        if (!k.throttle && t) by.t = false;
        if (!k.brake && b) by.b = false;
        k.throttle = Math.max(k.throttle, t);
        k.brake = Math.max(k.brake, b);
      }
      this.press(pad, p.reverse, () => { this.byKeys = false; this.gear = this.gear === "F" ? "R" : "F"; });
      this.press(pad, p.retry, () => this.onAction("retry"));
      this.press(pad, p.pause, () => this.onAction("pause"));
    }
    return { ...k, keys: `${by.s === false ? "" : "s"}${by.t === false ? "" : "t"}${by.b === false ? "" : "b"}` };
  }
  /** While a panel is open: retry, or press the button in focus. */
  panel(retry: () => void, ok: () => void) {
    const pad = this.pad();
    if (this.enabled || !pad) return;
    const p = this.settings.pads[pad.id] ?? STANDARD_PAD;
    this.press(pad, p.retry, retry);
    if (pad.mapping === "standard" && p.retry !== 0) this.press(pad, 0, ok); // A
  }
  private press(pad: Gamepad, i: number, f: () => void) {
    if (i < 0) return;
    const now = pad.buttons[i]?.pressed ?? false, key = `${pad.id}/${i}`;
    if (now && this.pads[key] === false) f(); // not if it was already down when we first looked
    this.pads[key] = now;
  }
}
