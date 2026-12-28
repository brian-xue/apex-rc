// What the player chose, kept in this browser.
import { restored } from "./keyboard.ts";
import { DEFAULT_INPUT, type InputSettings } from "./input.ts";
import type { DriverSpec, Guide, Handling, HelpMode, Mode } from "./types.ts";

export interface Settings {
  mode: Mode; track: string; direction: string; grip: number; handling: Handling; power: number; opponent: string; // a level, "best" or "custom"
  custom: DriverSpec | null;
  help: { mode: HelpMode; pace: number; guides: Record<Guide, boolean> };
  view: { rotate: boolean; zoom: number; reducedMotion: boolean };
  sound: { on: boolean; engine: number; tires: number; effects: number };
  input: InputSettings;
}
const reduced = globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
export const DEFAULTS: Settings = {
  mode: "race", track: "Austin", direction: "forward", grip: 1, handling: "simcade", power: 0.5, opponent: "normal", custom: null,
  help: { mode: "off", pace: 0.6, guides: { line: true, speed: true, steering: true, cues: true, sound: true } },
  view: { rotate: false, zoom: 1, reducedMotion: reduced }, sound: { on: true, engine: 0.6, tires: 0.7, effects: 0.8 }, input: DEFAULT_INPUT,
};
const KEY = "car-game.settings.1";

export function load(): Settings {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) ?? "{}");
    return { ...DEFAULTS, ...s, help: { ...DEFAULTS.help, ...s.help, guides: { ...DEFAULTS.help.guides, ...s.help?.guides } }, view: { ...DEFAULTS.view, ...s.view }, sound: { ...DEFAULTS.sound, ...s.sound }, input: { ...DEFAULT_INPUT, ...s.input, keys: { ...DEFAULT_INPUT.keys, ...s.input?.keys }, keyboard: restored(s.input?.keyboard) } };
  } catch {
    return structuredClone(DEFAULTS);
  }
}
export function save(s: Settings) {
  try { localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* private window: they last until it closes */ }
}
