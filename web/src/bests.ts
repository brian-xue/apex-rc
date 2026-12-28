// The personal best under the chosen conditions. The service knows it; this only remembers its answers while the menu is open.
import type { Best, Handling, HelpMode } from "./types.ts";

export interface Conditions { track: string; direction: string; grip: number; handling: Handling; assist: HelpMode; pace: number }

const name = (c: Conditions) => [c.track, c.direction, c.grip, c.handling, c.assist, c.assist === "speed" ? c.pace.toFixed(2) : ""].join("|"); // only Auto Speed has records per pace

export class Bests {
  private known = new Map<string, Best | null>();
  private asking = new Set<string>();
  private round = 0;
  private ask: (c: Conditions) => Promise<Best | null>; private changed: () => void;
  constructor(ask: (c: Conditions) => Promise<Best | null>, changed: () => void) { this.ask = ask; this.changed = changed; }
  /** After a race or a deleted lap, everything is asked again. */
  forget() { this.round++; this.known.clear(); this.asking.clear(); }
  /** ``undefined`` until the service has answered, ``null`` when there is none. */
  get(c: Conditions): Best | null | undefined {
    const k = name(c), round = this.round;
    if (!this.known.has(k) && !this.asking.has(k)) {
      this.asking.add(k);
      this.ask(c).catch(() => null).then((b) => {
        if (round !== this.round) return; // an answer from before the last race
        this.asking.delete(k);
        this.known.set(k, b);
        this.changed();
      });
    }
    return this.known.get(k);
  }
}
