// Top-down view with PixiJS.
import { Application, Container, Graphics, Sprite, Texture } from "pixi.js";
import type { Pose } from "../timeline.ts";
import { turn } from "../timeline.ts";
import type { Renderer, Scene } from "../scene.ts";
import type { CarState, Course, Guideline } from "../types.ts";
import { GuideLine } from "./guide.ts";
import { CAR, GHOST, PLAYER, type Paint, carShadow, carTexture, softDot, wheelTexture } from "./textures.ts";
import { drawTrack } from "./track.ts";

const MARKS = 2600, PUFFS = 90;
const WHEELS = [[CAR.wheelX, CAR.wheelY], [CAR.wheelX, -CAR.wheelY], [CAR.rearX, CAR.wheelY], [CAR.rearX, -CAR.wheelY]] as const;

class Car extends Container {
  private front: Sprite[] = [];
  private lights: Sprite[] = [];
  constructor(paint: Paint, ghost: boolean) {
    super();
    const wheel = wheelTexture(ghost), px = 1 / CAR.pxPerM;
    WHEELS.forEach(([x, y], i) => {
      const s = new Sprite(wheel);
      s.anchor.set(0.5);
      s.width = 0.112;
      s.height = 0.05;
      s.position.set(x, y);
      if (i < 2) this.front.push(s);
      this.addChild(s);
    });
    const body = new Sprite(carTexture(paint));
    body.anchor.set(0.5);
    body.scale.set(px);
    this.addChildAt(body, 0); // wheels on top of the body: their angle is always visible
    for (const y of [-0.09, 0.09]) {
      const l = new Sprite(Texture.WHITE);
      l.anchor.set(0.5);
      l.width = 0.022;
      l.height = 0.045;
      l.position.set(-0.272, y);
      l.tint = 0xff2010;
      this.lights.push(l);
      this.addChild(l);
    }
  }
  pose(p: Pose, braking: boolean) {
    this.position.set(p.x, p.y);
    this.rotation = p.yaw;
    for (const f of this.front) f.rotation = p.delta;
    for (const l of this.lights) l.alpha = braking ? 1 : 0.15;
  }
}

interface Puff { s: Sprite; vx: number; vy: number; life: number; full: number; grow: number; alpha: number }

export class TopDown implements Renderer {
  private world = new Container();
  private track = new Container();
  private tops = new Container();
  private marks: Sprite[] = [];
  private nextMark = 0;
  private puffs: Puff[] = [];
  private nextPuff = 0;
  private player = new Car(PLAYER, false);
  private rival = new Car(GHOST, false); // an AI that is being watched, not raced
  private lines = new Container();
  private advice = new GuideLine();
  private ghost = new Car(GHOST, true);
  private shadow = new Sprite(carShadow());
  private last: { wheels: number[][] } | null = null;
  private cam = { x: 0, y: 0, angle: Math.PI / 2, scale: 60, fresh: true, shake: 0 };
  private then = 0;

  readonly app: Application;

  private constructor(app: Application) {
    this.app = app;
    const under = new Container(), dust = new Container();
    for (let i = 0; i < MARKS; i++) {
      const s = new Sprite(Texture.WHITE);
      s.anchor.set(0, 0.5);
      s.visible = false;
      this.marks.push(s);
      under.addChild(s);
    }
    const dot = softDot();
    for (let i = 0; i < PUFFS; i++) {
      const s = new Sprite(dot);
      s.anchor.set(0.5);
      s.visible = false;
      this.puffs.push({ s, vx: 0, vy: 0, life: 0, full: 1, grow: 0, alpha: 0 });
      dust.addChild(s);
    }
    this.shadow.anchor.set(0.5);
    this.shadow.width = 0.8;
    this.shadow.height = 0.5;
    this.shadow.alpha = 0.55;
    this.world.addChild(this.track, under, this.lines, this.advice, this.shadow, this.ghost, this.rival, this.player, dust, this.tops);
    this.app.stage.addChild(this.world);
  }
  static async create(parent: HTMLElement): Promise<TopDown> {
    const app = new Application();
    await app.init({
      preference: "webgl", background: 0x6f9a4e, antialias: true, resizeTo: parent, autoDensity: true, autoStart: false,
      resolution: Math.min(devicePixelRatio || 1, 2), powerPreference: "high-performance",
    });
    app.ticker.stop();
    parent.appendChild(app.canvas);
    new ResizeObserver(() => app.resize()).observe(parent);
    return new TopDown(app);
  }

  load(course: Course) {
    for (const c of [this.track, this.tops]) for (const old of c.removeChildren()) old.destroy({ children: true });
    const { below, above } = drawTrack(course);
    this.track.addChild(below);
    this.tops.addChild(above);
    this.paths([]);
    this.guide(null);
    this.reset();
  }
  guide(line: Guideline | null) { this.advice.set(line); }
  paths(lines: { points: number[]; color: number }[]) {
    for (const old of this.lines.removeChildren()) old.destroy();
    for (const l of lines) {
      const g = new Graphics();
      g.moveTo(l.points[0], l.points[1]);
      for (let i = 2; i < l.points.length; i += 2) g.lineTo(l.points[i], l.points[i + 1]);
      this.lines.addChild(g.stroke({ width: 0.05, color: l.color, alpha: 0.85, join: "round" }));
    }
  }
  reset() {
    for (const m of this.marks) m.visible = false;
    for (const p of this.puffs) { p.life = 0; p.s.visible = false; }
    this.advice.clear();
    this.last = null;
    this.cam.fresh = true;
    this.cam.shake = 0;
  }
  impact() {
    this.cam.shake = 1;
  }

  draw(s: Scene) {
    const dt = Math.min(0.05, Math.max(0.001, (s.now - this.then) / 1000));
    this.then = s.now;
    const c = s.car;
    const lead = s.driver === "ai" ? this.rival : this.player;
    this.shadow.visible = !!c;
    this.player.visible = !!c && lead === this.player;
    this.rival.visible = !!c && lead === this.rival;
    if (c) {
      lead.pose(c, c.accel < -1.5);
      this.shadow.position.set(c.x + 0.05, c.y - 0.06);
      this.shadow.rotation = c.yaw;
      if (s.moving) this.trail(c);
    }
    this.ghost.visible = !!s.ghost && s.ghostOpacity > 0;
    if (s.ghost) {
      this.ghost.pose(s.ghost, false);
      const d = c ? Math.hypot(s.ghost.x - c.x, s.ghost.y - c.y) : 9;
      this.ghost.alpha = s.ghostOpacity * Math.min(1, Math.max(0.12, (d - 0.15) / 0.8)); // never hides the player's own car
    }
    this.advice.draw(s.guide ?? null, dt);
    const follow = c ?? s.ghost;
    if (follow) this.camera(s, follow, c, dt);
    this.blow(dt);
    this.app.renderer.render(this.app.stage);
  }

  // ---------------------------------------------------------------- camera
  private camera(s: Scene, p: Pose, c: CarState | null, dt: number) {
    const cam = this.cam, { width, height } = this.app.screen, v = c?.v_mps ?? 7, slip = c?.slip ?? 0, reduced = s.view.reducedMotion;
    const speed = reduced ? 7 : v;
    const tall = (9 + Math.min(7, speed * 0.7)) / s.view.zoom; // metres from top to bottom
    const scale = Math.max(height / tall, width / 36 / s.view.zoom);
    const course = p.yaw + (Math.abs(slip) < 0.8 ? slip : 0);
    const settled = v > 1.5 && Math.abs(slip) < 0.7; // in a spin the picture does not turn
    const ahead = Math.min(v * 0.62, tall * 0.36);
    const angle = s.view.rotate ? course : Math.PI / 2;
    const tx = p.x + ahead * Math.cos(course), ty = p.y + ahead * Math.sin(course);
    if (cam.fresh) Object.assign(cam, { x: tx, y: ty, angle, scale, fresh: false });
    const k = (rate: number) => 1 - Math.exp(-rate * dt);
    const lead = cam.x - p.x, leadY = cam.y - p.y, wantX = tx - p.x, wantY = ty - p.y; // smooth the look-ahead, never the car
    cam.x = p.x + lead + (wantX - lead) * k(2.6);
    cam.y = p.y + leadY + (wantY - leadY) * k(2.6);
    const slack = Math.min(width, height) / scale * 0.42, off = Math.hypot(cam.x - p.x, cam.y - p.y);
    if (off > slack) { cam.x = p.x + (cam.x - p.x) * slack / off; cam.y = p.y + (cam.y - p.y) * slack / off; }
    if (!s.view.rotate) cam.angle = Math.PI / 2;
    else if (settled) cam.angle += turn(cam.angle, angle) * k(reduced ? 1.6 : 3.4);
    cam.scale += (scale - cam.scale) * k(1.8);
    cam.shake *= Math.exp(-7 * dt);
    const shake = reduced ? 0 : cam.shake * 0.12;
    this.world.pivot.set(cam.x + shake * Math.sin(s.now / 17), cam.y + shake * Math.cos(s.now / 23));
    this.world.scale.set(cam.scale, -cam.scale);
    this.world.rotation = cam.angle - Math.PI / 2;
    this.world.position.set(width / 2, height / 2);
    const small = Math.max(1, Math.min(1.25, 40 / (CAR.length * cam.scale))); // keeps the front wheels readable on small screens
    this.player.scale.set(small);
    this.ghost.scale.set(small);
    this.rival.scale.set(small);
  }

  // ---------------------------------------------------------------- marks and dust
  private trail(c: CarState & Pose) {
    const cos = Math.cos(c.yaw), sin = Math.sin(c.yaw);
    const wheels = WHEELS.map(([x, y]) => [c.x + x * cos - y * sin, c.y + x * sin + y * cos]);
    const before = this.last?.wheels;
    if (before && Math.hypot(wheels[0][0] - before[0][0], wheels[0][1] - before[0][1]) < 0.045) return;
    this.last = { wheels };
    if (!before || c.v_mps < 0.4) return;
    const brake = c.accel < -6.5 ? 0.3 : 0;
    wheels.forEach(([x, y], i) => {
      const m = c.under[i], slip = Math.abs(i < 2 ? c.slip_front : c.slip_rear), loose = m >= 2;
      const strength = loose ? 0.4 : Math.max(brake, Math.min(1, (slip - 0.13) / 0.25));
      if (strength > 0.05) this.mark(before[i], [x, y], loose ? (m === 3 ? 0x8a774f : 0x4c3f27) : 0x141518, (loose ? 0.35 : 0.42) * strength);
      if (loose && Math.random() < 0.3) this.puff(x, y, c, m === 3 ? 0xd9c79c : 0xa58f63, 0.45, 0.5);
      else if (!loose && slip > 0.35 && c.v_mps > 2.5 && Math.random() < 0.35) this.puff(x, y, c, 0xe9ecee, 0.3, 0.6);
    });
  }
  private mark([x0, y0]: number[], [x1, y1]: number[], color: number, alpha: number) {
    const d = Math.hypot(x1 - x0, y1 - y0);
    if (d > 0.8) return; // a new attempt
    const s = this.marks[this.nextMark];
    this.nextMark = (this.nextMark + 1) % MARKS;
    s.visible = true;
    s.position.set(x0, y0);
    s.rotation = Math.atan2(y1 - y0, x1 - x0);
    s.width = d + 0.008;
    s.height = 0.045;
    s.tint = color;
    s.alpha = alpha;
  }
  private puff(x: number, y: number, c: CarState & Pose, color: number, alpha: number, life: number) {
    const p = this.puffs[this.nextPuff], a = c.yaw + c.slip;
    this.nextPuff = (this.nextPuff + 1) % PUFFS;
    Object.assign(p, { vx: c.v_mps * 0.25 * Math.cos(a) + Math.random() - 0.5, vy: c.v_mps * 0.25 * Math.sin(a) + Math.random() - 0.5, life, full: life, grow: 0.9, alpha });
    p.s.visible = true;
    p.s.tint = color;
    p.s.position.set(x, y);
    p.s.width = p.s.height = 0.14;
  }
  private blow(dt: number) {
    for (const p of this.puffs) {
      if (p.life <= 0) continue;
      p.life -= dt;
      p.s.visible = p.life > 0;
      p.s.x += p.vx * dt;
      p.s.y += p.vy * dt;
      p.s.width += p.grow * dt;
      p.s.height = p.s.width;
      p.s.alpha = p.alpha * Math.max(0, p.life / p.full);
    }
  }
}
