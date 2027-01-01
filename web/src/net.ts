// The service on this computer.
import type { Conditions } from "./bests.ts";
import type { Best, Catalog, Course, Message, Order, Prepared, Recording, Result } from "./types.ts";

async function ask<T>(path: string, init?: RequestInit): Promise<T> {
  let r: Response;
  try {
    r = await fetch(path, init);
  } catch {
    throw new Error("The game service does not answer. Is car-game still running?");
  }
  if (r.status === 401) location.assign("/login"); // deployed only: the session has ended
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    throw new Error(typeof d.detail === "string" ? d.detail : `The service refused this (${r.status}).`);
  }
  return r.json() as Promise<T>;
}

export const catalog = () => ask<Catalog>("/v1/catalog");
export const preview = (track: string) => ask<{ points: number[]; length: number }>(`/v1/tracks/${encodeURIComponent(track)}/preview`);
export const results = async () => (await ask<{ results: Result[] }>("/v1/results")).results;
/** Every personal best, however old. */
export const bests = async () => (await ask<{ results: Result[] }>("/v1/results?bests=true")).results;
export const best = async (c: Conditions) => (await ask<{ best: Best | null }>(`/v1/best?${new URLSearchParams(Object.entries(c).map(([k, v]) => [k, String(v)]))}`)).best;
export const forget = (replay: string) => ask(`/v1/results/${replay}`, { method: "DELETE" });

const kept = new Map<string, Promise<unknown>>(); // assets never change; the last few stay in memory
function asset<T>(path: string): Promise<T> {
  let p = kept.get(path) as Promise<T> | undefined;
  if (!p) {
    p = ask<T>(path);
    p.catch(() => kept.delete(path));
    kept.set(path, p);
    if (kept.size > 12) kept.delete(kept.keys().next().value!);
  }
  return p;
}
export const course = (id: string) => asset<Course>(`/v1/assets/courses/${id}`);
export const ghost = (id: string) => asset<Recording>(`/v1/assets/ghosts/${id}`);
export const replay = (id: string) => asset<Recording>(`/v1/assets/replays/${id}`);

const PAGE = Array.from(crypto.getRandomValues(new Uint32Array(2)), (n) => n.toString(16)).join("-"); // this window: only the one that has ordered a race may replace it
export async function prepare(order: Order, say: (text: string) => void, alive: () => boolean): Promise<Prepared> {
  const headers = { "Content-Type": "application/json", "X-Window": PAGE };
  const { attempt } = await ask<{ attempt: string }>("/v1/attempts", { method: "POST", headers, body: JSON.stringify(order) });
  while (alive()) {
    const s = await ask<Prepared | { status: "preparing" | "failed"; text: string }>(`/v1/attempts/${attempt}`);
    if (s.status === "ready") return s;
    if (s.status === "failed") throw new Error(s.text);
    say(s.text);
    await new Promise((f) => setTimeout(f, 60));
  }
  throw new Error("cancelled");
}

export class Live {
  private ws: WebSocket;
  private seq = 0;
  constructor(attempt: string, onMessage: (m: Message) => void, onClose: (why: string) => void, onOpen: () => void) {
    this.ws = new WebSocket(`${location.origin.replace(/^http/, "ws")}/v1/live?attempt=${attempt}`);
    this.ws.onopen = onOpen;
    this.ws.onmessage = (e) => onMessage(JSON.parse(e.data));
    this.ws.onclose = (e) => onClose(e.reason || "The connection to the simulation was lost.");
  }
  /** Returns the sequence number, or 0 when the input was not sent. A full buffer means the service is not reading: newer inputs will do. */
  input(attempt: string, i: { steer: number; throttle: number; brake: number; gear: "F" | "R"; keys?: string }): number {
    if (this.ws.readyState !== WebSocket.OPEN || this.ws.bufferedAmount > 4096) return 0;
    this.ws.send(JSON.stringify({ v: 1, type: "input", attempt, seq: ++this.seq, ...i }));
    return this.seq;
  }
  tell(type: "start" | "resume" | "leave" | "restart" | "suspend", more: Record<string, string> = {}) {
    if (this.ws.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ v: 1, type, ...more }));
  }
  close() {
    this.ws.onopen = this.ws.onclose = this.ws.onmessage = null;
    this.tell("leave");
    this.ws.close();
  }
}
