import { DEFAULT_INPUT, STANDARD_PAD, keyName, padSteer, pedal, type Action, type Axis, type Input } from "../input.ts";
import { STEPS, moved, profile, reading, wrong, type Found, type Reading } from "../learn.ts";
import type { Settings } from "../settings.ts";
import { choice, h } from "./dom.ts";
import { KeyboardSection } from "./keyboard.ts";

const ACTIONS: [Action, string][] = [["left", "Steer left"], ["right", "Steer right"], ["throttle", "Throttle"], ["brake", "Brake"], ["reverse", "Reverse"], ["retry", "Retry"], ["pause", "Pause"], ["camera", "Turn camera"]];
const padName = (id: string) => id.replace(/\s*\((STANDARD GAMEPAD )?.*(Vendor|vendor).*\)/, "").replace(/^[0-9a-f]{4}-[0-9a-f]{4}-/, "").trim() || "Controller";

export interface SettingsActions { back(): void; changed(): void }

export class SettingsScreen {
  readonly el = h("main.settings");
  private s: Settings; private act: SettingsActions;
  private raf = 0;
  private listening: { action: Action; stop: () => void } | null = null;
  private live: (() => void) | null = null;
  private seen = "";

  private keyboard: KeyboardSection;

  constructor(s: Settings, input: Input, act: SettingsActions) { this.s = s; this.act = act; this.keyboard = new KeyboardSection(s, input, () => this.save()); }
  open() {
    this.keyboard.open();
    this.draw();
    const loop = () => {
      this.raf = requestAnimationFrame(loop);
      const now = this.pads().map((p) => p.id).join("|");
      if (now !== this.seen && !this.calibrating) this.draw();
      this.live?.();
      this.keyboard.frame();
    };
    loop();
  }
  close() { this.keyboard.close(); cancelAnimationFrame(this.raf); this.listening?.stop(); this.calibrating = false; }
  private pads() { return navigator.getGamepads?.().filter((p): p is Gamepad => !!p?.connected) ?? []; }
  private save(redraw = false) { this.act.changed(); if (redraw) this.draw(); }

  private slider(label: string, value: number, set: (v: number) => void, o = { min: 0, max: 1, step: 0.05 }, show = (v: number) => `${Math.round(v * 100)} %`) {
    const out = h("output", show(value));
    return h("label.slider", h("span", label), h("input", { type: "range", ...o, value: String(value), oninput: (e: Event) => { const v = +(e.target as HTMLInputElement).value; out.textContent = show(v); set(v); this.save(); } }), out);
  }
  private toggle(label: string, value: boolean, set: (v: boolean) => void) {
    return h("label.toggle", h("input", { type: "checkbox", checked: value, onchange: (e: Event) => { set((e.target as HTMLInputElement).checked); this.save(); } }), h("span", label));
  }

  draw() {
    this.listening?.stop();
    this.live = null;
    this.calibrating = false;
    const s = this.s, i = s.input;
    this.seen = this.pads().map((p) => p.id).join("|");
    this.keyboard.draw();
    this.el.replaceChildren(
      h("header", h("h1", "Settings"), h("nav", h("button.primary", { onclick: () => this.act.back(), autofocus: true }, "Done"))),
      h("section", h("h2", "Steering"), choice("Drive with", [
        { value: "auto", text: "Keys or controller" }, { value: "mouse", text: "Mouse", note: "buttons: throttle, brake" }, { value: "keyboard", text: "Keys only" }], i.device, (v) => { i.device = v; this.save(true); }),
        i.device === "mouse" ? this.slider("Mouse travel for full lock", i.mouseSpan, (v) => { i.mouseSpan = v; }, { min: 0.15, max: 1, step: 0.05 }, (v) => `${Math.round(v * 100)} % of the window`) : null,
        i.device === "auto" ? this.controllers() : null,
        this.slider("Motor and brake strength", s.power, (v) => { s.power = v; }, { min: 0.3, max: 0.9, step: 0.05 }, (v) => `${Math.round(v * 100)} % of the grip`),
        h("p", "Above about 50 %, braking and steering at the same time can spin the car.")),
      h("section", h("h2", "Keys"), h("div.keymap", ...ACTIONS.map(([a, name]) => h("button", { onclick: (e: Event) => this.listen(a, e.currentTarget as HTMLElement) }, h("span", name), h("b", i.keys[a].map(keyName).join("  "))))),
        h("p.hint2", { role: "status" }, "Choose an action, then press the new key."),
        h("button", { onclick: () => { i.keys = structuredClone(DEFAULT_INPUT.keys); this.save(true); } }, "Standard keys")),
      this.keyboard.el,
      h("section", h("h2", "Sound"), this.toggle("Sound on", s.sound.on, (v) => { s.sound.on = v; }),
        this.slider("Motor", s.sound.engine, (v) => { s.sound.engine = v; }), this.slider("Tires", s.sound.tires, (v) => { s.sound.tires = v; }), this.slider("Signals", s.sound.effects, (v) => { s.sound.effects = v; })),
      h("section", h("h2", "View"), this.toggle("The camera turns with the car", s.view.rotate, (v) => { s.view.rotate = v; }), this.toggle("Less motion", s.view.reducedMotion, (v) => { s.view.reducedMotion = v; }),
        this.slider("Zoom", s.view.zoom, (v) => { s.view.zoom = v; }, { min: 0.6, max: 1.8, step: 0.05 })));
  }

  // ---------------------------------------------------------------- keys
  private listen(a: Action, el: HTMLElement) {
    this.listening?.stop();
    const b = el.querySelector("b")!, before = b.textContent, say = this.el.querySelector(".hint2")!;
    b.textContent = "Press a key";
    const on = (e: KeyboardEvent) => {
      e.preventDefault();
      e.stopImmediatePropagation();
      const keys = this.s.input.keys, other = ACTIONS.find(([z]) => z !== a && keys[z].includes(e.code));
      if (other) { say.textContent = `${keyName(e.code)} already means ${other[1].toLowerCase()}.`; return; }
      keys[a] = [e.code];
      stop();
      this.save(true);
    };
    const stop = () => { removeEventListener("keydown", on, true); b.textContent = before; this.listening = null; };
    addEventListener("keydown", on, true);
    this.listening = { action: a, stop };
  }

  // ---------------------------------------------------------------- controllers
  private calibrating = false;
  private controllers(): HTMLElement {
    const pads = this.pads(), i = this.s.input;
    if (!pads.length) return h("p", "No controller found. Connect it and press one of its buttons. RC transmitters work if the computer sees them as a game controller, for example through a USB simulator cable.");
    const boxes = pads.map((pad) => {
      const own = i.pads[pad.id], usable = own ?? (pad.mapping === "standard" ? STANDARD_PAD : null);
      const steer = h("i.steer"), gas = h("i.gas"), stop = h("i.stop");
      const bars = usable ? h("div.bars", h("label", h("span", "Steering"), h("div", steer)), h("label", h("span", "Throttle"), h("div", gas)), h("label", h("span", "Brake"), h("div", stop))) : null;
      const show = () => {
        const p = navigator.getGamepads()[pad.index], u = i.pads[pad.id] ?? usable;
        if (!p || !u) return;
        const v = padSteer(p.axes[u.steer.index] ?? 0, u);
        steer.style.left = `${50 - Math.max(0, v) * 50}%`;
        steer.style.width = `${Math.abs(v) * 50}%`;
        gas.style.width = `${pedal(u.throttle, p) * 100}%`;
        stop.style.width = `${pedal(u.brake, p) * 100}%`;
      };
      const edit = (k: "deadZone" | "curve", v: number) => { i.pads[pad.id] = { ...(i.pads[pad.id] ?? structuredClone(STANDARD_PAD)), [k]: v }; };
      return { show, el: h("div.pad", h("h3", padName(pad.id)), usable ? bars : h("p", "This device needs a short setup before you can drive with it."),
        usable ? this.slider("Dead zone", usable.deadZone, (v) => edit("deadZone", v), { min: 0, max: 0.3, step: 0.01 }) : null,
        usable ? this.slider("Fine steering around the middle", usable.curve, (v) => edit("curve", v), { min: 1, max: 2.5, step: 0.1 }, (v) => v.toFixed(1)) : null,
        h("div.actions", h("button", { className: usable ? "" : "primary", onclick: () => this.calibrate(pad.index, pad.id) }, usable ? "Calibrate" : "Set up"),
          own ? h("button", { onclick: () => { delete i.pads[pad.id]; this.save(true); } }, "Forget calibration") : null)) };
    });
    this.live = () => boxes.forEach((b) => b.show());
    return h("div", ...boxes.map((b) => b.el));
  }

  private calibrate(index: number, id: string) {
    this.calibrating = true;
    const say = h("p.step", { role: "status" }, "Move every stick and trigger once, then let go of everything."), note = h("p.hint", ""), bar = h("i"), found: Found = {};
    const skip = h("button", { hidden: true, onclick: () => next() }, "Skip"), box = this.el.querySelector(".pad")!.parentElement!;
    let k = -1, rest: Reading | null = null, last: Reading | null = null, since = 0, released = true;
    box.replaceChildren(h("div.pad", h("h3", padName(id)), say, h("div.progress", bar), note,
      h("div.actions", h("button.primary", { hidden: false, onclick: (e: Event) => { const p = navigator.getGamepads()[index]; if (!p) return; rest = reading(p); (e.currentTarget as HTMLElement).hidden = true; next(); } }, "Everything is at rest"), skip, h("button", { onclick: () => this.draw() }, "Cancel"))));
    const next = () => {
      k++;
      since = 0;
      released = false;
      note.textContent = "";
      if (k >= STEPS.length) { this.s.input.pads[id] = profile(found); this.save(true); return; }
      say.textContent = STEPS[k].say;
      skip.hidden = !STEPS[k].optional;
    };
    this.live = () => {
      const p = navigator.getGamepads()[index], now = performance.now();
      if (!p) { say.textContent = "The controller is gone. Connect it again."; return; }
      if (!rest || k < 0) return;
      const r = reading(p), step = STEPS[k].step, steer = found.left as Axis | undefined;
      const got = moved(rest, r, step === "left" || step === "right" ? "axes" : STEPS[k].optional ? "buttons" : "any", step === "throttle" || step === "brake" ? [steer!.index] : []);
      if (!released) { released = !moved(rest, r); since = now; bar.style.width = "0"; return; } // first let go of the last one
      const still = last && r.axes.every((v, i) => Math.abs(v - last!.axes[i]) < 0.02);
      last = r;
      if (!got || !still) { since = now; bar.style.width = "0"; return; }
      const why = wrong(step, got, found);
      note.textContent = why ?? "";
      if (why) { since = now; return; }
      const need = STEPS[k].optional ? 60 : 700;
      bar.style.width = `${Math.min(100, (now - since) / need * 100)}%`;
      if (now - since > need) { found[step] = got; next(); }
    };
  }
}
