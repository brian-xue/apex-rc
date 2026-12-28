// Driving assistance, as far as the page is concerned: names, who has which control, and hints that stand still long enough to be read.
// What to do is decided by the simulation (backend/assist); this only says it.
import type { Names } from "./input.ts";
import type { AssistView, Guide, Hands, HelpMode } from "./types.ts";

export const HELP: Record<HelpMode, { name: string; note: string; about: string; steering: Hands; pedals: Hands; guides: Guide[] }> = {
  off: { name: "Off", note: "you do everything", about: "", steering: "you", pedals: "you", guides: [] },
  speed: { name: "Auto Speed", note: "you steer", about: "The AI accelerates, and brakes in time for every corner. Your brake key always counts.", steering: "you", pedals: "ai", guides: ["line", "steering", "cues"] },
  steering: { name: "Auto Steering", note: "you use the pedals", about: "The AI steers along the racing line. If you drive too fast, the car still slides, spins and crashes.", steering: "ai", pedals: "you", guides: ["line", "speed", "cues", "sound"] },
  coach: { name: "Driving Coach", note: "only tips", about: "You do everything. The coach shows how, and never touches the controls.", steering: "you", pedals: "you", guides: ["line", "speed", "steering", "cues", "sound"] },
};
export const GUIDES: Record<Guide, string> = { line: "Line on the road", speed: "Speed to aim for", steering: "Steering hint", cues: "Next corner", sound: "Beep when to brake" };
export const helpLabel = (a: { mode: HelpMode; pace: number } | null | undefined) => (a && a.mode !== "off" ? `${HELP[a.mode].name} ${Math.round(a.pace * 100)} %` : "");

/** Which steering key brings the wheels to the angle to hold: 1 left, -1 right, 0 none. It lights up for a clear difference and goes out when it is nearly gone. */
export class KeyHint {
  private key: -1 | 0 | 1 = 0;
  private since = -Infinity;
  next(now: number, hint: number, wheel: number, v: number): -1 | 0 | 1 {
    const need = hint - wheel, fine = Math.min(1, (4.5 / Math.max(v, 0.1)) ** 1.5); // the faster the car, the smaller the angles that matter
    const want = this.key && need * this.key > 0.02 * fine ? this.key : need > 0.07 * fine ? 1 : need < -0.07 * fine ? -1 : 0;
    if (want !== this.key && now - this.since >= 90) { this.key = want; this.since = now; }
    return this.key;
  }
}

/** The speed to aim for, for reading: at most five new numbers a second, and a verdict that does not tremble. */
export class SpeedHint {
  private at = -Infinity;
  private kmh = 0;
  private verdict: "slower" | "right" | "faster" = "right";
  next(now: number, v: number, aim: number) {
    const was = this.verdict;
    this.verdict = v > aim * (was === "slower" ? 1.03 : 1.07) + 0.1 ? "slower" : v < aim * (was === "faster" ? 0.95 : 0.88) - 0.1 ? "faster" : "right";
    if (now - this.at >= 200) { this.kmh = Math.round(aim * 3.6); this.at = now; }
    return { kmh: this.kmh, verdict: this.verdict };
  }
}

/** True once for every braking point, as long before it as people need. */
export class BrakeBeep {
  private armed = true;
  next(a: AssistView, v: number): boolean {
    if (a.state !== "driving" || a.brake_in === undefined) return false;
    if (a.brake_in === null || a.brake_in > 0.5 * v + 0.5) this.armed = true;
    else if (this.armed && v > 1 && a.brake_in <= REACT * v) { this.armed = false; return true; }
    return false;
  }
}
const REACT = 0.2; // [s]

export interface Cue { kind: "corner" | "brake" | "warn" | "note"; side?: "left" | "right"; text: string; detail: string; way: number } // way: 1 far, 0 here
const KIND: Record<string, string> = { hairpin: "Hairpin", tight: "Tight", medium: "Medium", fast: "Wide" };

/** What the player chose and has at hand. ``gear``: the one asked for; the car changes only when it hardly moves. */
export interface Driver { mode: HelpMode; gear: "F" | "R"; names: Names }
const warn = (text: string, detail: string): Cue => ({ kind: "warn", text, detail, way: 0 });

/** The way into reverse, back, and out of it again, one step at a time. The key only changes the gear: the throttle moves the car. */
function reversing(a: AssistView, v: number, { mode, gear, names: n }: Driver): Cue | null {
  const failed = a.state === "failed", on = failed ? `hold ${n.throttle}. No assistance until you restart` : mode === "speed" && a.state !== "lost" ? "the AI drives on" : `hold ${n.throttle}`;
  if (gear === "R" && a.gear !== "R") return warn("Still rolling forwards", `Hold ${n.brake} until the car stands, or press ${n.reverse} to go on forwards`);
  if (gear === "R" && v < STILL) return warn("Reverse gear", `Hold ${n.throttle} to back up${a.state === "blocked" ? "" : `, or press ${n.reverse} for forwards`}`);
  if (gear === "R") return warn("Backing up", `Enough room? Hold ${n.brake}, press ${n.reverse}, then ${on}`);
  if (a.gear === "R" || (a.state === "backwards" && a.pedals === "you")) return warn("Still rolling back", `Hold ${n.brake} until the car stands, then ${on}`);
  return a.state === "backwards" ? warn("Rolling back", "The AI brakes") : null;
}
const STILL = 0.4; // [m/s]

/** The one thing to say now. */
export function cue(a: AssistView, v: number, d: Driver): Cue | null {
  const mine = a.pedals === "you", steers = a.steering === "you", still = v < STILL, n = d.names;
  const back = mine && d.mode === "speed" ? "The pedals are yours. " : ""; // they were the AI's until now
  if (a.state === "spin") return warn("Spin", mine ? `Hold ${n.brake} until the car stands` : "The AI brakes");
  const r = reversing(a, v, d);
  if (r) return r;
  if (a.state === "failed") return warn("Assistance has stopped", `You have all the controls until you restart with ${n.retry}`);
  if (a.state === "blocked") return warn("Wall ahead", still ? (mine ? `${back}Press ${n.reverse}, then hold ${n.throttle} to back up` : "The AI stops") : steers ? "Steer away from it" : "Brake");
  if (a.state === "lost") return warn("Wrong way round", !mine ? "The AI stops" : steers ? `${back}Hold ${n.throttle} and steer to turn round` : "Drive slowly, the AI turns it");
  if (a.state === "off") return warn("Off the road", !mine ? "Steer back" : steers ? "Steer back slowly" : "Drive slowly, the AI steers back");
  const c = a.corner, name = c ? `${KIND[c.kind] ?? "Corner"} ${c.side}` : "", speed = c && mine ? `${Math.round(c.speed * 3.6)} km/h` : "";
  if (mine && a.brake_in != null && a.brake_in <= Math.max(REACT * v, 0.5) && v > 1) return { kind: "brake", side: c?.side, text: "Brake", detail: c ? `${name}, ${speed}` : "", way: 0 };
  const from = Math.max(8, 2.2 * v);
  if (!c || c.distance > from) return null;
  return { kind: "corner", side: c.side, text: name, detail: speed, way: c.distance / from };
}

/** Keeps a cue on screen for a moment, so that nothing flickers. Braking and warnings come at once. */
export class CueBoard {
  private shown: Cue | null = null;
  private since = -Infinity;
  next(now: number, c: Cue | null): Cue | null {
    const was = this.shown, same = c?.kind === was?.kind && c?.text === was?.text && c?.detail === was?.detail;
    if (same) this.shown = c;
    else if ((c && c.kind !== "corner") || now - this.since > 450) { this.shown = c; this.since = now; }
    return this.shown;
  }
}

/** Auto Speed gives the pedals back by itself. When the AI takes them again, that is said for a moment, too. */
export class Handover {
  private was: Hands | null = null;
  private until = -Infinity;
  next(now: number, mode: HelpMode, pedals: Hands): Cue | null {
    if (mode === "speed" && this.was === "you" && pedals === "ai") this.until = now + 2000;
    if (pedals === "you") this.until = -Infinity;
    this.was = pedals;
    return now < this.until ? { kind: "note", text: "The AI has the pedals", detail: "You steer, and can brake", way: 0 } : null;
  }
}
