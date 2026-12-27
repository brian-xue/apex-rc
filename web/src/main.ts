import "@fontsource/barlow-condensed/400.css";
import "@fontsource/barlow-condensed/600.css";
import "@fontsource/barlow-condensed/700.css";
import "@fontsource/barlow-condensed/700-italic.css";
import "./style.css";
import { autopilot } from "./autopilot.ts";
import { Game } from "./game.ts";
import { Input } from "./input.ts";
import * as net from "./net.ts";
import { TopDown } from "./render2d/index.ts";
import * as settings from "./settings.ts";
import type { Order } from "./types.ts";
import { h } from "./ui/dom.ts";
import { Hud } from "./ui/hud.ts";
import { Menu } from "./ui/menu.ts";
import { paused, results } from "./ui/results.ts";

const ui = document.getElementById("ui")!, overlay = h("div.overlay");
const s = settings.load(), hud = new Hud(), input = new Input(s.input);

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
    onEvent: () => {},
    onSound: () => {},
    onRunning: () => { over = false; hud.el.hidden = false; show(null); },
    onEnd: (e) => { over = true; setTimeout(() => { if (over) show(results(e, actions)); }, e.event.outcome === "finished" ? 250 : 700); },
    onSaved: (e) => { if (over && overlay.querySelector(".result")) show(results(e, actions)); },
    onSuspended: (why) => { input.enabled = false; show(paused(why, true, order?.mode === "practice", { resume: () => game.resume(), ...actions })); },
    onFailure: (text) => fail(text),
  });
  const actions = { retry: () => { over = false; game.retry(); }, menu: () => { over = false; game.close(); home(); } };
  const menu = new Menu(cat, s, { start, records: () => {}, settings: () => {}, changed: () => settings.save(s) });

  function home() { hud.el.hidden = true; document.body.classList.remove("racing"); show(menu.el, true); void menu.refresh(); }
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
    game.open(o, (t) => { text.textContent = t; }, () => alive).catch((e: Error) => { if (alive) fail(e.message); });
  }
  input.onAction = (a) => {
    if (a === "retry") actions.retry();
    else if (a === "pause") game.suspend("asked");
    else { s.view.rotate = !s.view.rotate; settings.save(s); }
  };
  addEventListener("keydown", (e) => { // while a panel is open, the driving keys rest
    if (input.enabled || !game.running || e.metaKey || e.ctrlKey) return;
    if (s.input.keys.retry.includes(e.code)) { e.preventDefault(); actions.retry(); }
  });
  addEventListener("wheel", (e) => { if (game.running) { s.view.zoom = Math.max(0.6, Math.min(1.8, s.view.zoom * Math.exp(-e.deltaY / 900))); settings.save(s); } }, { passive: true });
  Object.assign(globalThis, { carGame: { game, perf: game.perf, settings: s, input, start,
    autopilot: (o?: { v: number; lateral: number }) => { input.read = autopilot(() => game.course, () => game.newest, o); } } });
  home();
}
begin().catch((e: Error) => show(h("section.panel", { role: "alert" }, h("h2", "The game cannot start"), h("p", e.message))));
