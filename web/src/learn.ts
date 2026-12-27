// Finding out which stick, trigger or channel does what, from what moves while the player holds it.
import { STANDARD_PAD, type Axis, type PadProfile } from "./input.ts";

export interface Reading { axes: number[]; buttons: number[] }
export type Step = "left" | "right" | "throttle" | "brake" | "reverse" | "retry";
export const STEPS: { step: Step; say: string; optional?: boolean }[] = [
  { step: "left", say: "Hold the steering fully to the left" },
  { step: "right", say: "Hold the steering fully to the right" },
  { step: "throttle", say: "Hold full throttle" },
  { step: "brake", say: "Hold full brake" },
  { step: "reverse", say: "Press the button for reverse", optional: true },
  { step: "retry", say: "Press the button for retry", optional: true },
];

export const reading = (p: Pick<Gamepad, "axes" | "buttons">): Reading => ({ axes: [...p.axes], buttons: p.buttons.map((b) => b.value) });

/** The channel that moved most since ``rest``. Triggers that show up twice, as button and as axis, count as buttons. */
export function moved(rest: Reading, now: Reading, only: "axes" | "buttons" | "any" = "any", skip: number[] = []): { button: number } | Axis | null {
  if (only !== "axes") {
    const d = now.buttons.map((v, i) => v - (rest.buttons[i] ?? 0)), i = d.indexOf(Math.max(...d));
    if (d[i] > 0.5) return { button: i };
  }
  if (only === "buttons") return null;
  const d = now.axes.map((v, i) => (skip.includes(i) ? 0 : Math.abs(v - (rest.axes[i] ?? 0)))), i = d.indexOf(Math.max(...d));
  return d[i] > 0.3 ? { index: i, from: rest.axes[i], to: now.axes[i] } : null;
}

export type Found = Partial<Record<Step, { button: number } | Axis>>;

/** What to tell the player if ``got`` cannot be right for this step, or null. */
export function wrong(step: Step, got: { button: number } | Axis, found: Found): string | null {
  if (step === "brake" && found.throttle) { // one trigger for both is fine, pushed the other way
    const t = found.throttle, same = "button" in t ? "button" in got && got.button === t.button : "index" in got && got.index === t.index && Math.sign(got.to - got.from) === Math.sign(t.to - t.from);
    return same ? "That is the throttle" : null;
  }
  if (step !== "right" || "button" in got) return null;
  const left = found.left as Axis;
  if (got.index !== left.index) return "That is another stick than before";
  return Math.sign(got.to - got.from) === Math.sign(left.to - left.from) ? "That is still to the left" : null;
}

export function profile(found: Found): PadProfile {
  const l = found.left as Axis, r = found.right as Axis, button = (s: Step) => (found[s] as { button: number } | undefined)?.button;
  return {
    steer: { index: l.index, left: l.to, center: l.from, right: r.to }, throttle: found.throttle!, brake: found.brake!,
    deadZone: STANDARD_PAD.deadZone, curve: 1.3, reverse: button("reverse") ?? -1, retry: button("retry") ?? -1, pause: -1,
  };
}
