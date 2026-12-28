import { OUTCOMES, REASONS, gap, lapTime, side } from "../format.ts";
import type { Ending } from "../game.ts";
import { helpLabel } from "../help.ts";
import { h } from "./dom.ts";

export interface ResultActions { retryKey(): string; retry(): void; menu(): void; compare?(e: Ending): void }

export function results(e: Ending, act: ResultActions): HTMLElement {
  const { event, saved, prepared } = e, finished = event.outcome === "finished", counts = finished && event.valid;
  const theirs = event.ghost_time ?? null, delta = event.time != null && theirs != null ? event.time - theirs : null;
  const who = prepared.mode === "personal" ? "your best" : "the ghost";
  const title = !finished ? OUTCOMES[event.outcome ?? "fault"] : !counts ? "Lap does not count" : saved?.best ? "Personal best" : delta == null ? "Finished" : delta < 0 ? "You won" : "Beaten";
  const text = !finished ? (event.outcome === "fault" ? "The simulation broke off. This attempt is not your fault; try again." : "The attempt is over.")
    : !counts ? `${REASONS[event.reason ?? ""] ?? "A rule was broken"}.`
    : delta == null ? (prepared.ghost ? `${who[0].toUpperCase() + who.slice(1)} did not finish its lap, so there is nothing to beat.` : "") : `${gap(Math.abs(delta)).replace(/^[+−]/, "")} s ${side(delta)}${delta < 0 ? " of" : ""} ${who}.`;
  const mine = event.splits ?? [], ghosts = event.ghost_splits ?? [];
  const rows = Array.from({ length: Math.max(mine.length, ghosts.length) }, (_, i) => {
    const a = mine[i] != null ? mine[i] - (mine[i - 1] ?? 0) : null, b = ghosts[i] != null ? ghosts[i] - (ghosts[i - 1] ?? 0) : null, d = a != null && b != null ? a - b : null;
    return h("tr", h("th", { scope: "row" }, `Sector ${i + 1}`), h("td", lapTime(a)), h("td", lapTime(b)), h("td", { className: d == null ? "" : side(d) }, gap(d)));
  });
  return h("section.panel.result", { role: "dialog", "aria-label": title },
    h("h2", title), event.time != null ? h("p.final", lapTime(event.time)) : null, h("p", text), prepared.assist ? h("p", `Driven with ${helpLabel(prepared.assist)}.`) : null,
    rows.length ? h("table", h("thead", h("tr", h("th", ""), h("th", "You"), h("th", prepared.mode === "personal" ? "Best" : "Ghost"), h("th", "Gap"))), h("tbody", ...rows)) : null,
    saved && !saved.saved ? h("p.hint", `This lap could not be saved: ${saved.error}. Your previous best is unchanged.`) : null,
    h("div.actions", h("button.primary", { onclick: act.retry, autofocus: true }, "Retry ", h("kbd", act.retryKey())),
      act.compare && saved?.replay && prepared.mode !== "practice" ? h("button", { onclick: () => act.compare!(e) }, "Compare laps") : null,
      h("button", { onclick: act.menu }, "Menu")));
}

export function paused(why: string, started: boolean, practice: boolean, act: { retryKey(): string; resume(): void; retry(): void; menu(): void }): HTMLElement {
  const text: Record<string, string> = { late: "This computer fell behind the simulation.", device: "The controller was disconnected.", no_input: "The page stopped sending input.",
    assist: "The driving assistance has stopped because of a fault. You have all the controls now. A retry starts it again." };
  return h("section.panel", { role: "dialog", "aria-label": "Paused" }, h("h2", "Paused"), text[why] ? h("p", text[why]) : null,
    started && !practice ? h("p", "You can drive on, but this lap no longer counts.") : null,
    h("div.actions", h("button.primary", { onclick: act.resume, autofocus: true }, "Drive on"), h("button", { onclick: act.retry }, "Retry ", h("kbd", act.retryKey())), h("button", { onclick: act.menu }, "Menu")));
}
