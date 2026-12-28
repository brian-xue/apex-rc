import { OUTCOMES, REASONS, lapTime, trackName } from "../format.ts";
import { helpLabel } from "../help.ts";
import * as net from "../net.ts";
import type { Result } from "../types.ts";
import { h } from "./dom.ts";

const MODES: Record<string, string> = { race: "Race", personal: "Against your best", practice: "Practice" };
const road = (g: number) => (g === 1 ? "Dry" : g === 0.8 ? "Damp" : g === 0.6 ? "Wet" : `Grip ${Math.round(g * 100)} %`);

export interface RecordActions { back(): void; watch(r: Result): void }

export class Records {
  readonly el = h("main.records");
  private all: Result[] = []; private best: Result[] = []; private track = ""; private bests = false; private act: RecordActions; private asked = "";
  constructor(act: RecordActions) { this.act = act; }
  async open() {
    this.asked = "";
    this.draw("Loading");
    try { [this.all, this.best] = await Promise.all([net.results(), net.bests()]); this.draw(); } catch (e) { this.draw((e as Error).message); }
  }
  private draw(text = "") {
    const tracks = [...new Set([...this.all, ...this.best].map((r) => r.track))].sort(), rows = (this.bests ? this.best : this.all).filter((r) => !this.track || r.track === this.track);
    this.el.replaceChildren(
      h("header", h("h1", "Records"), h("nav", h("button.primary", { onclick: () => this.act.back(), autofocus: true }, "Back"))),
      h("div.filters", h("label", h("span", "Track"), h("select", { onchange: (e: Event) => { this.track = (e.target as HTMLSelectElement).value; this.draw(); } }, h("option", { value: "" }, "All tracks"), ...tracks.map((t) => h("option", { value: t, selected: t === this.track }, trackName(t))))),
        h("label.toggle", h("input", { type: "checkbox", checked: this.bests, onchange: (e: Event) => { this.bests = (e.target as HTMLInputElement).checked; this.draw(); } }), h("span", "Personal bests only"))),
      text ? h("p", text) : !rows.length ? h("p", this.all.length ? "No laps match." : "No laps yet. Every lap you drive appears here.") : h("div.scroll", h("table",
        h("thead", h("tr", ...["When", "Track", "Road", "Handling", "Assistance", "Mode", "Lap", "Opponent", ""].map((t) => h("th", { scope: "col" }, t)))),
        h("tbody", ...rows.map((r) => this.row(r))))));
  }
  private row(r: Result) {
    const when = new Date(r.driven_at), why = r.outcome !== "finished" && !r.valid ? OUTCOMES[r.outcome] : !r.valid ? REASONS[r.reason ?? ""] ?? "Does not count" : "";
    return h("tr", { className: r.valid ? "" : "void" }, h("th", { scope: "row" }, when.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })), h("td", `${trackName(r.track)}${r.direction === "reverse" ? ", reverse" : ""}`), h("td", road(r.grip)),
      h("td", r.handling === "simcade" ? "Simcade" : "Simulation"), h("td", helpLabel(r.assist) || "–"), h("td", MODES[r.mode] ?? r.mode), h("td.lap", r.lap_time != null ? lapTime(r.lap_time) : "–", r.best ? h("b", " Best") : null, why ? h("small", why) : r.mode === "practice" ? h("small", r.laps === 1 ? "one lap" : `fastest of ${r.laps} laps`) : null),
      h("td", r.ghost_label ? `${r.ghost_label}${r.ghost_time ? ` ${lapTime(r.ghost_time)}` : ""}` : "–"),
      h("td", h("div.actions", ...(r.replay ? [h("button", { onclick: () => this.act.watch(r) }, "Replay"), h("a.button", { href: `/v1/results/${r.replay}/telemetry`, download: "" }, "Export"),
        this.asked === r.replay ? h("button.primary", { onclick: async () => { await net.forget(r.replay!).catch(() => {}); void this.open(); } }, "Really delete?") : h("button", { onclick: () => { this.asked = r.replay!; this.draw(); } }, "Delete")] : [h("small", "Recording not kept")]))));
  }
}
