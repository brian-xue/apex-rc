// Driving help on screen: who has the wheel and who the pedals, what to do with them, the speed to aim for, and the next corner.
import { BrakeBeep, CueBoard, Handover, KeyHint, SpeedHint, cue } from "../help.ts";
import { keyName, type Intent, type Keys, type Names } from "../input.ts";
import type { AssistView, CarState, Guide, Hands, HelpMode } from "../types.ts";
import { h } from "./dom.ts";

const LOCK = 0.4189, NEAR = 0.05; // [rad] full lock, and how close to the hint is right
/** Place on the steering bar, 0 left to 100 right. Small angles get more room: at speed, there are no others. */
const across = (a: number) => 50 - 49 * Math.sign(a) * Math.pow(Math.min(1, Math.abs(a) / LOCK), 0.7);
export const WHO: Record<Hands, string> = { you: "You", ai: "AI" };

export interface HelpData {
  view: AssistView; car: CarState; intent: Intent; mode: HelpMode; guides: Guide[]; keys: Keys; names: Names;
  digital: { steering: boolean; throttle: boolean; brake: boolean }; // keys, not sticks
  live: boolean; // driving, not counting down
}

class Row {
  readonly who = h("b.who");
  readonly bar = h("div.rail");
  private a = h("kbd"); private b = h("kbd");
  readonly el: HTMLElement;
  private owner = ""; private shown = "";
  constructor(name: string) { this.el = h("div.hand", this.who, h("span.what", name), this.a, this.bar, this.b); }
  /** Whose control it is, and the keys at both ends. ``lit``: 1 press the left one, -1 the right one, 2 or -2: keep it as it is. */
  set(owner: Hands, names: [string, string], lit: number) {
    if (owner !== this.owner) {
      this.owner = owner;
      this.who.textContent = WHO[owner];
      this.el.classList.remove("you", "ai", "new");
      void this.el.offsetWidth; // starts the animation again: somebody else has it now
      this.el.classList.add(owner, "new");
    }
    const s = `${names} ${lit}`;
    if (s === this.shown) return;
    this.shown = s;
    [this.a, this.b].forEach((k, i) => {
      k.textContent = names[i];
      k.className = `${names[i] ? "" : "none"} ${lit === (i ? -1 : 1) ? "press" : lit === (i ? -2 : 2) ? "keep" : ""}`;
    });
  }
}

export class HelpPanel {
  private wheel = new Row("Steering"); private feet = new Row("Pedals");
  private band = h("i.band"); private needle = h("i.needle");
  private stop = h("i.stop"); private gas = h("i.gas"); private want = h("i.want");
  readonly el = h("div.assist", { hidden: true }, this.wheel.el, this.feet.el);
  private arrow = h("i.arrow"); private title = h("strong"); private detail = h("span"); private way = h("i.way");
  readonly cue = h("div.cue", { hidden: true, "aria-live": "polite" }, this.arrow, h("div", this.title, this.detail), this.way);
  readonly aim = h("div.aim", { hidden: true });
  /** The driver should brake now. */
  onBrake: () => void = () => {};
  private key = new KeyHint(); private speed = new SpeedHint(); private beep = new BrakeBeep(); private board = new CueBoard(); private hands = new Handover();
  private text: Record<string, string> = {};

  constructor() {
    this.wheel.bar.append(h("i.mid"), this.band, this.needle);
    this.feet.bar.append(h("i.mid"), this.stop, this.gas, this.want);
  }
  clear() {
    this.key = new KeyHint(); this.speed = new SpeedHint(); this.beep = new BrakeBeep(); this.board = new CueBoard(); this.hands = new Handover();
    this.el.hidden = this.cue.hidden = this.aim.hidden = true;
  }
  private put(k: string, el: HTMLElement, v: string) { if (this.text[k] !== v) { this.text[k] = v; el.textContent = v; } }
  private look(k: string, el: HTMLElement, v: string) { if (this.text[k] !== v) { this.text[k] = v; el.className = v; } }

  update(now: number, d: HelpData | null) {
    this.el.hidden = !d;
    if (!d) { this.cue.hidden = this.aim.hidden = true; return; }
    const { view: a, car, intent, guides, keys, digital } = d, on = (g: Guide) => guides.includes(g), v = car.v_mps, drivable = a.state === "driving" || a.state === "off";
    const name = (k: "left" | "right" | "throttle" | "brake") => ((k === "left" || k === "right" ? digital.steering : digital[k]) ? keyName(keys[k][0]) : "");
    // the wheel
    const mine = a.steering === "you", hint = mine && on("steering") && a.steer !== undefined && v > 0.3;
    const key = this.key.next(now, hint ? a.steer! : car.delta, car.delta, v);
    this.wheel.set(a.steering, mine ? [name("left"), name("right")] : ["", ""], digital.steering && hint && d.live ? key : 0);
    this.band.hidden = !hint;
    if (hint) {
      const l = across(a.steer! + NEAR), r = across(a.steer! - NEAR);
      this.band.style.left = `${l}%`;
      this.band.style.width = `${r - l}%`;
      this.look("band", this.band, `band ${Math.abs(a.steer! - car.delta) < NEAR ? "right" : ""}`);
    }
    this.needle.style.left = `${across(car.delta)}%`;
    // the pedals: brake to the left, throttle to the right
    const own = a.pedals === "you", p = own ? (intent.brake > 0 ? -intent.brake : intent.throttle) : intent.brake > 0 ? Math.min(-intent.brake, a.ai_pedal ?? 0) : a.ai_pedal ?? 0;
    const tells = own && on("speed") && a.action !== undefined && drivable;
    const act = !own && intent.brake > 0 ? 1 : !tells || !d.live ? 0 : a.action === "brake" ? 1 : a.action === "go" ? -1 : a.action === "hold" ? -2 : 0;
    this.feet.set(a.pedals, own ? [name("brake"), name("throttle")] : [name("brake"), ""], (act > 0 ? digital.brake : digital.throttle) ? act : 0);
    this.stop.style.width = `${Math.max(0, -p) * 50}%`;
    this.gas.style.width = `${Math.max(0, p) * 50}%`;
    this.want.hidden = !tells;
    if (tells) this.want.style.left = `${50 + 50 * a.pedal!}%`;
    // the speed to aim for
    this.aim.hidden = !(own && on("speed") && a.speed !== undefined && a.state === "driving");
    if (!this.aim.hidden) {
      const s = this.speed.next(now, v, a.speed!);
      this.put("aim", this.aim, `${{ slower: "▼", right: "✓", faster: "▲" }[s.verdict]} ${s.kmh}`);
      this.look("aimed", this.aim, `aim ${s.verdict}`);
    }
    // the next corner, or what is wrong
    const taken = this.hands.next(now, d.mode, a.pedals), said = d.live ? cue(a, v, { mode: d.mode, gear: intent.gear, names: d.names }) : null;
    const c = this.board.next(now, said?.kind === "warn" ? said : (d.live && taken) || said), show = c && (c.kind === "warn" || c.kind === "note" || on("cues"));
    this.cue.hidden = !show;
    if (show) {
      this.put("title", this.title, c.text);
      this.put("detail", this.detail, c.detail);
      this.look("cue", this.cue, `cue ${c.kind}`);
      this.look("arrow", this.arrow, `arrow ${c.side ?? ""}`);
      this.way.style.width = `${(1 - c.way) * 100}%`;
    }
    if (d.live && own && on("sound") && this.beep.next(a, v)) this.onBrake();
  }
}
