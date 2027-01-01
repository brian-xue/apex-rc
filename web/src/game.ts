// One race on screen: loads it, sends input, draws every frame. The simulation decides everything; this only shows it.
import { REASONS, lapTime } from "./format.ts";
import { helpLabel } from "./help.ts";
import type { Input, Intent } from "./input.ts";
import * as net from "./net.ts";
import { Perf } from "./perf.ts";
import { Restarts } from "./restarts.ts";
import type { Renderer } from "./scene.ts";
import type { Settings } from "./settings.ts";
import { AHEAD, FrameClock, Timeline, Trace } from "./timeline.ts";
import type { CarState, Course, EventMessage, Message, Order, Prepared, SavedMessage } from "./types.ts";
import type { Hud } from "./ui/hud.ts";

export interface Ending { event: EventMessage; saved: SavedMessage | null; prepared: Prepared; trace: Trace | null }
export interface Listener {
  /** Something the player has to see or hear. */
  onEvent(name: string, e?: EventMessage): void;
  onSound(car: CarState | null, live: boolean, intent: Intent): void;
  onEnd(e: Ending): void;
  onSaved(e: Ending): void;
  onSuspended(why: string): void;
  onRunning(): void;
  onFailure(text: string): void;
}

export class Game {
  readonly perf = new Perf();
  prepared: Prepared | null = null;
  course: Course | null = null;
  ghost: Trace | null = null;
  private timeline = new Timeline();
  private clock = new FrameClock();
  private drawn = -Infinity; // the tick of the last picture
  private live: net.Live | null = null;
  private attempt = "";
  private invalid: string | null = null;
  private standing = false; // paused: the last state still says that the car drives
  private ending: Ending | null = null;
  private lastSent = 0;
  private intent: Intent = { steer: 0, throttle: 0, brake: 0, gear: "F" };
  private count = "";
  private raf = 0;
  private timer = 0;
  private restarts: Restarts | null = null;
  private pendingPause: EventMessage | null = null;
  running = false;
  hidden = false; // somebody else draws
  get newest() { return this.timeline.newest; }

  private renderer: Renderer; private hud: Hud; private input: Input; private settings: Settings; private on: Listener;
  constructor(renderer: Renderer, hud: Hud, input: Input, settings: Settings, on: Listener) {
    this.renderer = renderer; this.hud = hud; this.input = input; this.settings = settings; this.on = on;
  }

  async open(order: Order, say: (t: string) => void, alive: () => boolean) {
    if (this.live) this.close();
    const p = await net.prepare(order, say, alive);
    say("Laying out the track");
    const own = p.mode === "personal";
    const [course, rec] = await Promise.all([net.course(p.course), p.ghost ? (own ? net.replay(p.ghost) : net.ghost(p.ghost)) : null]);
    if (!alive()) return;
    this.prepared = p;
    this.course = course;
    this.ghost = rec ? new Trace(rec) : null;
    this.renderer.load(course);
    this.hud.course(course);
    this.hud.help.onBrake = () => this.on.onEvent("brake");
    this.attempt = p.attempt;
    this.input.clear(); // keys that were used in the menu do not drive
    this.fresh();
    const live = new net.Live(p.attempt,
      (m) => { if (this.live === live) this.hear(m); },
      (why) => { if (this.live === live) { this.close(); this.on.onFailure(why); } },
      () => live.tell("start"));
    this.live = live;
    this.restarts = new Restarts(p.attempt, key => live.tell("restart", { key }));
    this.running = true;
    this.input.start();
    this.input.onEdge = () => this.send(true);
    this.input.onLost = (what) => this.suspend(what);
    this.timer = window.setInterval(() => this.send(false), 8);
    const loop = (t: number) => { this.raf = requestAnimationFrame(loop); this.frame(this.clock.next(t)); };
    loop(performance.now());
    this.on.onRunning();
  }
  close() {
    cancelAnimationFrame(this.raf);
    clearInterval(this.timer);
    this.restarts?.close();
    this.restarts = null;
    this.pendingPause = null;
    this.live?.close();
    this.live = null;
    this.timeline.reset();
    this.running = this.input.enabled = false;
    this.hud.clear();
  }
  retry() { this.restarts?.press(); }
  suspend(why: string) { this.live?.tell("suspend", { reason: why }); }
  resume() { this.standing = false; this.input.enabled = true; this.live?.tell("resume"); this.on.onRunning(); }

  private fresh() {
    this.timeline.reset();
    this.drawn = -Infinity;
    this.renderer.reset();
    this.renderer.guide(this.prepared?.guide ?? null); // a replay in between has taken it away
    this.hud.clear();
    this.invalid = null;
    this.ending = null;
    this.standing = false;
    this.count = "";
    this.input.start();
  }

  private hear(m: Message) {
    if (m.type === "state") {
      if (m.attempt === this.attempt) this.timeline.add(m, performance.now());
    } else if (m.type === "restarted") {
      if (!this.restarts?.acknowledge(m.key, m.attempt)) return;
      this.attempt = m.attempt;
      this.fresh();
      this.on.onRunning();
      const pause = this.pendingPause;
      if (pause && !this.restarts.awaiting(pause.attempt)) {
        this.pendingPause = null;
        if (pause.attempt === this.attempt) this.event(pause);
      }
    } else if (m.type === "saved") {
      if (this.ending && m.attempt === this.attempt) { this.ending.saved = m; this.on.onSaved(this.ending); }
      if (m.record && this.prepared && m.attempt.split(".")[0] === this.prepared.attempt) this.prepared.best = m.record; // also when the next attempt has begun
    } else if (m.type === "event") {
      if (m.attempt === this.attempt || m.event === "died") this.event(m);
      // A held countdown sends no more states. Show its pause after the lost receipt is replayed.
      else if ((m.event === "held" || m.event === "suspended") && this.restarts?.awaiting(m.attempt)) this.pendingPause = m;
    }
  }
  private event(e: EventMessage) {
    const best = this.prepared?.best;
    if (e.event === "invalid") {
      this.invalid = REASONS[e.reason ?? ""] ?? "a rule was broken";
    } else if (e.event === "split" || e.event === "lap") {
      const i = (e.sector ?? 1) - 1, theirs = this.ghost ? e.ghost_splits?.[i] : best?.splits[i];
      if (e.event === "split") this.hud.show(`Sector ${i + 1}`, lapTime(e.time), theirs != null && e.time != null ? e.time - theirs : null);
      else { this.hud.show(`Lap ${e.lap}`, lapTime(e.time), best && e.time != null ? e.time - best.lap_time : null); this.invalid = null; }
    } else if (e.event === "end") {
      this.ending = { event: e, saved: null, prepared: this.prepared!, trace: this.ghost };
      this.input.enabled = false;
      if (e.outcome === "wall") this.renderer.impact();
      this.on.onEnd(this.ending);
    } else if (e.event === "resumed") {
      this.standing = false;
    } else if (e.event === "suspended" || e.event === "held") {
      this.standing = true;
      if (this.prepared?.mode !== "practice" && e.event === "suspended") this.invalid = REASONS.suspended;
      this.on.onSuspended(e.reason ?? "");
    } else if (e.event === "died") {
      this.close();
      this.on.onFailure(e.reason ?? "The simulation has stopped.");
      return;
    }
    this.on.onEvent(e.event, e);
  }

  private send(edge: boolean) {
    if (!this.live || !this.input.enabled) return;
    const now = performance.now(), i = this.input.read(), turned = i.steer !== this.intent.steer;
    const same = !turned && i.throttle === this.intent.throttle && i.brake === this.intent.brake && i.gear === this.intent.gear;
    if (!edge && same && now - this.lastSent < 18) return;
    const seq = this.live.input(this.attempt, i);
    const angle = this.timeline.newest?.delta ?? 0;
    if (turned && i.steer && Math.abs(angle) < 0.004) this.perf.steering(now, seq, angle); // from the middle only
    this.intent = i;
    this.lastSent = now;
  }

  /** ``now``: the time to draw for. */
  private frame(now: number) {
    if (this.hidden) return;
    const began = performance.now(), newest = this.timeline.newest, tl = this.timeline;
    this.send(false);
    const going = newest?.phase === "driving" || newest?.phase === "countdown", more = going && !this.standing && !this.ending; // more states are to come: when one is late, the car goes on as it did
    if (newest) this.drawn = Math.max(this.drawn, tl.tick(now, more ? AHEAD : 0)); // after a pause, the timeline may ask for a time a few ms before the last picture: the car would step back
    const tick = newest ? this.drawn : 0, car = tl.at(more ? tick : Math.min(tick, newest?.tick ?? 0)), t = tick / 100, driving = newest?.phase === "driving" && !this.standing && !this.ending;
    const mode = this.prepared!.mode, ghost = this.ghost && tick >= 0 && mode !== "practice" ? this.ghost.pose(t) : null;
    const over = this.ghost ? t - this.ghost.duration : 0;
    const help = this.prepared!.assist, view = help ? newest?.assist : undefined, counting = newest?.phase === "countdown" && !this.standing;
    this.renderer.draw({
      now, car, driver: "you", ghost, ghostOpacity: over > 0 ? Math.max(0, 0.6 - over * 0.3) : 0.6, moving: driving || counting, view: this.settings.view,
      guide: view?.zones && help!.guides.includes("line") && !this.ending ? { s: view.s!, zones: view.zones, plain: view.state !== "driving" && view.state !== "off" } : null,
    });
    const end = this.ending?.event;
    const best = this.prepared!.best, target = this.ghost?.rec.meta;
    this.hud.update({
      time: end ? (end.time ?? t) : tick < 0 ? 0 : t - (newest?.lap_start ?? 0), gap: end?.time != null && end.ghost_time != null ? end.time - end.ghost_time : newest?.gap ?? null,
      best: best?.lap_time ?? null, bestLabel: "Your best",
      sector: Math.min(newest?.sector ?? 1, this.course!.splits.length), sectors: this.course!.splits.length, valid: !this.invalid, reason: this.invalid ?? "",
      car, ghost: over > 1 ? null : ghost, reverse: newest?.gear === "R", // the gear that is in, not the one asked for
      lap: mode === "practice" ? newest?.lap ?? 1 : null,
      note: target ? `${mode === "personal" ? "Your best" : target.label} ${target.valid ? lapTime(target.lap_time) : "did not finish"}` : "",
      with: helpLabel(help),
      help: view && car && !this.ending ? { view, car, intent: this.intent, mode: help!.mode, guides: help!.guides, keys: this.settings.input.keys, names: this.input.names(), digital: this.input.digital(), live: driving } : null,
    });
    this.countdown(tick, newest?.wrong_way ?? false, driving);
    this.on.onSound(car, driving, view?.pedals === "ai" ? { ...this.intent, throttle: Math.max(0, view.ai_pedal ?? 0) } : this.intent);
    const done = performance.now();
    this.perf.frame(began, done, driving);
    if (newest && car) this.perf.shown(newest.ack, car.delta, done);
  }
  private countdown(tick: number, wrongWay: boolean, driving: boolean) {
    const s = tick < 0 ? String(Math.min(3, Math.ceil(-tick / (this.restarts?.restarted ? 50 : 100)))) : tick < 70 && driving ? "GO" : "";
    if (s !== this.count) { this.count = s; if (s) this.on.onEvent(s === "GO" ? "go" : "count"); }
    if (s && this.timeline.newest) this.hud.say(s, s === "GO" ? "go" : "count");
    else this.hud.say(wrongWay && driving ? "Wrong way" : "", "warn");
  }
}
