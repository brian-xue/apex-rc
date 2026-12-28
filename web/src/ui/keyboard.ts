// The keyboard part of the settings: presets, sliders, and a car that shows at once what the keys do.
import { keyName, type Action, type Input } from "../input.ts";
import { DT, LIMITS, Response, STANDARD, STEER_MAX, change, choose, type Preset, type Raw, type Values } from "../keyboard.ts";
import { CAR, PLAYER, carTexture, wheelTexture } from "../render2d/textures.ts";
import type { Settings } from "../settings.ts";
import { choice, h, prepareCanvas } from "./dom.ts";

const SPEEDS = ["2", "5", "8", "12"], SHOWN = 2.5; // [m/s], [s] of the picture
const degrees = (rad: number) => `${Math.abs(rad * 180 / Math.PI).toFixed(1)}°`;
const percent = (v: number) => `${Math.round(v * 100)} %`;

export class KeyboardSection {
  readonly el = h("section.keyboard");
  private s: Settings; private saved: () => void;
  private preview: Preview;
  constructor(s: Settings, input: Input, saved: () => void) {
    this.s = s; this.saved = saved;
    this.preview = new Preview(s, input);
  }
  open() { this.preview.open(); }
  close() { this.preview.close(); }
  frame() { this.preview.frame(); }

  draw() {
    const i = this.s.input, k = i.keyboard, simulation = this.s.handling === "simulation";
    const pick = choice<Preset>("Preset", [
      { value: "beginner", text: "Beginner", note: "gentle and calm" }, { value: "smooth", text: "Smooth", note: "small corrections" }, { value: "standard", text: "Standard", note: "as it always was" },
      { value: "aggressive", text: "Aggressive", note: "quick corners" }, { value: "custom", text: "Custom", note: "your own" }], k.preset, (p) => { i.keyboard = choose(i.keyboard, p); this.saved(); this.draw(); });
    const set = (v: Partial<Values>) => { // the control that is being moved stays: only the preset changes
      i.keyboard = change(i.keyboard, v);
      (pick.querySelector("input[value=custom]") as HTMLInputElement).checked = true;
      this.saved();
    };
    pick.querySelectorAll("input").forEach((e, n) => { e.value = ["beginner", "smooth", "standard", "aggressive", "custom"][n]; });
    const slider = (label: string, about: string, name: "steering" | "release" | "throttle") => {
      const out = h("output", percent(k[name])), [min, max] = LIMITS[name];
      const rest = (e: Event) => (e.target as HTMLElement).blur(); // after the mouse: otherwise the arrow keys that try the steering would move the slider
      return h("div.setting", h("label.slider", h("span", label), h("input", { type: "range", min: String(min * 100), max: String(max * 100), step: "5", value: String(Math.round(k[name] * 100)), onpointerup: rest,
        oninput: (e: Event) => { const v = +(e.target as HTMLInputElement).value / 100; out.textContent = percent(v); set({ [name]: v }); } }), out), h("p", about));
    };
    this.el.replaceChildren(h("h2", "Keyboard handling"), h("div.columns", h("div.values", pick,
      slider("Steering sensitivity", "How fast the steering builds up while you hold a key. Lower is finer. Full steering is always reached.", "steering"),
      slider("Steering return", "How fast the wheels go back to the middle when you let go.", "release"),
      slider("Throttle sensitivity", "How fast the throttle builds up. Full power is always reached.", "throttle"),
      h("div.setting", h("label.toggle", h("input", { type: "checkbox", checked: k.progressive, onchange: (e: Event) => set({ progressive: (e.target as HTMLInputElement).checked }) }), h("span", "Progressive steering")),
        h("p", "Starts gently and gets faster while you hold the key: a tap is a small correction, a long press is a corner.")),
      h("div.setting", choice("Brake", [{ value: "immediate", text: "Immediate", note: "all at once" }, { value: "progressive", text: "Progressive", note: "half at once, all after 0.15 s" }], k.brake, (v) => { set({ brake: v }); this.draw(); })),
      simulation ? h("p", "You have chosen Simulation in the menu. There, 100 % or more passes the keys straight to the car, unless progressive steering is on.") : null,
      h("div.actions", h("button", { onclick: () => { i.keyboard = structuredClone(STANDARD); this.saved(); this.draw(); } }, "Reset to standard"))), this.preview.el));
    this.preview.draw();
  }
}

/** Tries the keys without a race: the same response as in the simulation, at its 100 ticks per second. */
class Preview {
  readonly el = h("div.try");
  private s: Settings; private input: Input;
  private canvas = h("canvas", { role: "img", "aria-label": "The car from above, with its front wheels as the keys turn them" }); private plot = h("canvas", { role: "img", "aria-label": "Key, steering and front wheels over the last seconds" });
  private bars: Record<string, { bar: HTMLElement; text: HTMLElement }> = {};
  private kbd: Partial<Record<Action, HTMLElement>> = {};
  private car: HTMLCanvasElement | null = null; private tire: HTMLCanvasElement | null = null;
  private speed = "8";
  private r: Response;
  private past: number[][] = [];
  private at = 0; private raw: Raw = { steer: 0, throttle: 0, brake: 0 }; private tapped: Raw | null = null; // tapped: gone again before a tick has seen it

  constructor(s: Settings, input: Input) { this.s = s; this.input = input; this.r = new Response(s.input.keyboard, s.handling, 8); }
  open() {
    this.r = new Response(this.s.input.keyboard, this.s.handling, +this.speed);
    this.past = [];
    this.raw = { steer: 0, throttle: 0, brake: 0 };
    this.at = performance.now();
    this.input.clear();
    addEventListener("keydown", this.key);
    addEventListener("keyup", this.key);
  }
  close() { removeEventListener("keydown", this.key); removeEventListener("keyup", this.key); }
  private key = (e: KeyboardEvent) => { // the time of the key counts, not of the next picture
    const free = !(e.target as HTMLElement).closest?.("input, select");
    if (free && !e.metaKey && !e.ctrlKey && !e.altKey && (["left", "right", "throttle", "brake"] as Action[]).some((a) => this.s.input.keys[a].includes(e.code))) e.preventDefault(); // arrows do not scroll
    this.advance();
  };
  private advance() {
    const now = performance.now(), k = this.s.input.keyboard;
    if (now - this.at > 300) this.at = now - 300;
    Object.assign(this.r, { k, handling: this.s.handling, speed: +this.speed });
    for (; now - this.at >= DT * 1000; this.at += DT * 1000) {
      const raw = this.tapped ?? this.raw;
      this.tapped = null;
      this.r.tick(raw);
      this.past.push([raw.steer, this.r.steer, this.r.wheel / STEER_MAX]);
    }
    if (this.past.length > SHOWN / DT) this.past.splice(0, this.past.length - SHOWN / DT);
    const next = this.input.pressed(), old = this.tapped ?? this.raw;
    if (next.steer !== old.steer || next.throttle !== old.throttle || next.brake !== old.brake) this.tapped = { steer: Math.abs(next.steer) >= Math.abs(old.steer) ? next.steer : old.steer, throttle: Math.max(next.throttle, old.throttle), brake: Math.max(next.brake, old.brake) };
    this.raw = next;
  }

  draw() {
    const row = (id: string, name: string, kind = "") => {
      const bar = h("i"), text = h("output");
      if (kind) bar.className = kind;
      this.bars[id] = { bar, text };
      return h("div.row", { "data-bar": id }, h("span", name), h("div", bar), text);
    };
    const key = (a: Action) => (this.kbd[a] = h("kbd", keyName(this.s.input.keys[a][0])));
    this.el.replaceChildren(h("h3", "Try it: press your driving keys"), h("div.stage", this.canvas, h("div.pressed", key("left"), key("throttle"), key("brake"), key("right"))),
      h("div.rows", row("key", "Key"), row("steer", "Steering"), row("wheel", "Front wheels"), row("throttle", "Throttle", "gas"), row("brake", "Brake", "stop")),
      this.plot, h("div.lines", h("span.key", "Key"), h("span.steer", "Steering"), h("span.wheel", "Front wheels")),
      choice("At a speed of", SPEEDS.map((v) => ({ value: v, text: `${v} m/s` })), this.speed, (v) => { this.speed = v; (document.activeElement as HTMLElement | null)?.blur(); }),
      h("p", this.s.handling === "simcade" ? "Simcade gives less steering at speed, and less throttle and brake while the wheels are turned. Its help in a slide is not shown here." : "Simulation gives full steering at every speed."));
  }
  frame() {
    this.advance();
    const r = this.r, raw = this.raw, b = this.bars;
    if (!b.key) return;
    const both = (id: string, v: number, text: string) => { b[id].bar.style.left = `${50 - Math.max(0, v) * 50}%`; b[id].bar.style.width = `${Math.abs(v) * 50}%`; b[id].text.textContent = text; };
    both("key", raw.steer, raw.steer > 0 ? "left" : raw.steer < 0 ? "right" : "");
    both("steer", r.steer, degrees(r.steer * STEER_MAX));
    both("wheel", r.wheel / STEER_MAX, degrees(r.wheel));
    for (const [id, v] of [["throttle", r.throttle], ["brake", r.brake]] as const) { b[id].bar.style.width = percent(v).replace(" ", ""); b[id].text.textContent = percent(v); }
    const down: Partial<Record<Action, boolean>> = { left: raw.steer > 0, right: raw.steer < 0, throttle: raw.throttle > 0, brake: raw.brake > 0 };
    for (const a in this.kbd) this.kbd[a as Action]!.classList.toggle("press", !!down[a as Action]);
    this.picture();
    this.lines();
  }
  private picture() {
    this.car ??= carTexture(PLAYER).source.resource as HTMLCanvasElement;
    this.tire ??= wheelTexture(false).source.resource as HTMLCanvasElement;
    const W = 220, H = 190, g = prepareCanvas(this.canvas, W, H);
    g.translate(W / 2, H / 2 + 6);
    g.rotate(-Math.PI / 2); // nose up
    g.scale(275, 275);
    g.drawImage(this.car, -this.car.width / CAR.pxPerM / 2, -this.car.height / CAR.pxPerM / 2, this.car.width / CAR.pxPerM, this.car.height / CAR.pxPerM);
    for (const [x, y] of [[CAR.wheelX, CAR.wheelY], [CAR.wheelX, -CAR.wheelY], [CAR.rearX, CAR.wheelY], [CAR.rearX, -CAR.wheelY]]) {
      g.save();
      g.translate(x, y);
      if (x > 0) g.rotate(-this.r.wheel);
      g.drawImage(this.tire, -0.055, -0.03, 0.11, 0.06);
      g.restore();
    }
  }
  private lines() {
    const W = Math.max(200, Math.round(this.el.clientWidth) || 400), H = 110, g = prepareCanvas(this.plot, W, H), n = SHOWN / DT, mid = H / 2, top = mid - 6;
    const css = getComputedStyle(this.plot), x = (i: number) => W - (this.past.length - i) * W / n;
    g.strokeStyle = css.getPropertyValue("--line");
    g.beginPath(); g.moveTo(0, mid); g.lineTo(W, mid); g.stroke();
    g.setLineDash([4, 5]);
    for (const s of [-1, 1]) { g.beginPath(); g.moveTo(0, mid - s * this.r.lock * top); g.lineTo(W, mid - s * this.r.lock * top); g.stroke(); } // full steering at this speed
    g.setLineDash([]);
    [["--soft", 1.5], ["--amber", 2], ["--cyan", 2.5]].forEach(([color, width], c) => {
      g.strokeStyle = css.getPropertyValue(color as string);
      g.lineWidth = width as number;
      g.beginPath();
      this.past.forEach((p, i) => { const y = mid - p[c] * top; if (i) g.lineTo(x(i), y); else g.moveTo(x(i), y); });
      g.stroke();
    });
  }
}
