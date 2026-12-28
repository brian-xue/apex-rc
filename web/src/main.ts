import "@fontsource/barlow-condensed/400.css";
import "@fontsource/barlow-condensed/600.css";
import "@fontsource/barlow-condensed/700.css";
import "@fontsource/barlow-condensed/700-italic.css";
import "./style.css";
import { Audio } from "./audio.ts";
import { autopilot } from "./autopilot.ts";
import { Game, type Ending } from "./game.ts";
import { Input, keyName } from "./input.ts";
import * as net from "./net.ts";
import { TopDown } from "./render2d/index.ts";
import * as settings from "./settings.ts";
import type { Order } from "./types.ts";
import { Trace } from "./timeline.ts";
import type { Result } from "./types.ts";
import { h } from "./ui/dom.ts";
import { Viewer, type Show } from "./viewer.ts";
import { Hud } from "./ui/hud.ts";
import { Menu } from "./ui/menu.ts";
import { paused, results } from "./ui/results.ts";
import { Records } from "./ui/records.ts";
import { SettingsScreen } from "./ui/settings.ts";

const ui = document.getElementById("ui")!, overlay = h("div.overlay");
const s = settings.load(), hud = new Hud(), input = new Input(s.input), audio = new Audio(s.sound);

/** One panel or screen over the picture, or none. */
function show(el: HTMLElement | null, screen = false) {
  overlay.replaceChildren(...(el ? [el] : []));
  overlay.className = `overlay ${screen ? "screen" : ""}`;
  overlay.hidden = !el;
  (el?.querySelector("[autofocus], button.primary") as HTMLElement | null)?.focus();
}

async function begin() {
  ui.append(hud.el, overlay);
  show(h("section.panel.loading", h("h2", "Starting the simulation"), h("div.bar")));
  const [cat, renderer] = await Promise.all([net.catalog(), TopDown.create(document.getElementById("view")!), document.fonts.load("700 20px 'Barlow Condensed'")]);
  let order: Order | null = null, over = false;

  const game = new Game(renderer, hud, input, s, {
    onEvent: (name, e) => {
      if (name === "end") audio.play(e?.outcome === "finished" ? "finish" : "wall", e?.valid);
      else audio.play(name, name !== "split" || e?.time == null || (e.ghost_splits?.[(e.sector ?? 1) - 1] ?? Infinity) >= e.time);
    },
    onSound: (car, live, intent) => audio.car(car, live, intent),
    onRunning: () => { over = false; hud.el.hidden = false; show(null); },
    onEnd: (e) => { over = true; setTimeout(() => { if (over) show(results(e, actions)); }, e.event.outcome === "finished" ? 250 : 700); },
    onSaved: (e) => { if (over && overlay.querySelector(".result")) show(results(e, actions)); },
    onSuspended: (why) => { input.enabled = false; show(paused(why, true, order?.mode === "practice", { resume: () => game.resume(), ...actions })); },
    onFailure: (text) => fail(text),
  });
  const viewer = new Viewer(renderer, hud, s, (car, live) => audio.car(car, live, { steer: 0, throttle: Math.max(0, (car?.accel ?? 0) / 5), brake: 0, gear: "F" }));
  /** Leaves the current screen for a recorded lap, and comes back with ``back``. */
  function watch(x: Show, back: () => void) {
    game.hidden = true;
    hud.el.hidden = false;
    show(null);
    ui.append(viewer.el);
    viewer.open(x, () => { viewer.close(); viewer.el.remove(); game.hidden = false; back(); });
  }
  async function replay(r: Result) {
    const rec = await net.replay(r.replay!), meta = rec.meta, theirs = meta.ghost && meta.mode !== "practice" ? await (meta.mode === "personal" ? net.replay : net.ghost)(meta.ghost).catch(() => null) : null;
    watch({ course: await net.course(meta.course!), main: new Trace(rec), driver: "you", other: theirs && new Trace(theirs), names: ["You", theirs?.meta.kind === "ai" ? meta.ghost_meta?.label ?? theirs.meta.label : "Your best then"], compare: false, from: meta.offset ?? 0, lap: meta.lap }, () => show(records.el, true));
  }
  const records = new Records({ back: () => home(), watch: (r) => { replay(r).catch((e: Error) => fail(e.message)); } });
  const compare = async (e: Ending) => {
    const mine = new Trace(await net.replay(e.saved!.replay!));
    watch({ course: game.course!, main: mine, driver: "you", other: e.trace, names: ["You", e.prepared.mode === "personal" ? "Your best before" : e.prepared.ghost_meta?.label ?? ""], compare: true }, () => show(results(e, actions)));
  };
  const actions = { compare: (e: Ending) => { compare(e).catch((x: Error) => fail(x.message)); }, retryKey: () => keyName(s.input.keys.retry[0]), retry: () => { over = false; game.retry(); }, menu: () => { over = false; game.close(); home(); } };
  const menu = new Menu(cat, s, { start, records: () => { show(records.el, true); void records.open(); }, settings: () => { options.open(); show(options.el, true); }, changed: () => settings.save(s) });
  const options = new SettingsScreen(s, input, { back: () => { options.close(); home(); }, changed: () => { settings.save(s); audio.levels(); } });
  setInterval(() => input.panel(() => { if (game.running && !viewer.running) actions.retry(); }, () => (document.activeElement as HTMLElement | null)?.click()), 40);
  addEventListener("click", (e) => { if ((e.target as Element).closest?.("button, .choice")) audio.play("click"); });

  function home() { hud.el.hidden = true; document.body.classList.remove("racing"); show(menu.el, true); menu.refresh(); }
  function fail(text: string) {
    hud.el.hidden = true;
    show(h("section.panel", { role: "alert" }, h("h2", "That did not work"), h("p", text), h("div.actions", h("button.primary", { onclick: home, autofocus: true }, "Back to the menu"))));
  }
  function start(o: Order) {
    let alive = true;
    order = o;
    const text = h("p", "Loading");
    document.body.classList.add("racing");
    show(h("section.panel.loading", h("h2", "Getting ready"), text, h("div.bar"), h("div.actions", h("button", { onclick: () => { alive = false; home(); } }, "Cancel"))));
    if (o.mode === "watch") {
      net.prepare(o, (t) => { text.textContent = t; }, () => alive).then(async (p) => {
        const [c, rec] = await Promise.all([net.course(p.course), net.ghost(p.ghost!)]);
        if (alive) watch({ course: c, main: new Trace(rec), driver: "ai", other: null, names: [p.ghost_meta?.label ?? rec.meta.label, ""], compare: false }, home);
      }).catch((e: Error) => { if (alive) fail(e.message); });
      return;
    }
    game.open({ ...o, device: input.source }, (t) => { text.textContent = t; }, () => alive).catch((e: Error) => { if (alive) fail(e.message); });
  }
  input.onAction = (a) => {
    if (a === "retry") actions.retry();
    else if (a === "pause") game.suspend("asked");
    else { s.view.rotate = !s.view.rotate; settings.save(s); }
  };
  addEventListener("keydown", (e) => { // while a panel is open, the driving keys rest
    if (input.enabled || !game.running || viewer.running || e.metaKey || e.ctrlKey) return;
    if (s.input.keys.retry.includes(e.code)) { e.preventDefault(); actions.retry(); }
  });
  addEventListener("wheel", (e) => { if (game.running || viewer.running) { s.view.zoom = Math.max(0.6, Math.min(1.8, s.view.zoom * Math.exp(-e.deltaY / 900))); settings.save(s); } }, { passive: true });
  Object.assign(globalThis, { carGame: { game, viewer, perf: game.perf, settings: s, input, audio, start,
    autopilot: (o?: { v: number; lateral: number }) => { input.read = autopilot(() => game.course, () => game.newest, o); } } });
  home();
}
begin().catch((e: Error) => show(h("section.panel", { role: "alert" }, h("h2", "The game cannot start"), h("p", e.message))));
