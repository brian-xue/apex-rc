// Measured while driving, for the budgets of the design. In the console: carGame.perf.report()
export class Perf {
  frames: number[] = []; // [ms] from one drawn frame to the next
  draw: number[] = []; // [ms] of script per frame
  latency: number[] = []; // [ms] from a steering key to the first drawn frame in which the front wheels have moved
  private last = 0;
  private waiting: { at: number; seq: number; delta: number } | null = null;
  reset() { this.frames = []; this.draw = []; this.latency = []; this.last = 0; this.waiting = null; }
  frame(start: number, end: number, live: boolean) {
    if (live && this.last) this.frames.push(start - this.last);
    if (live) this.draw.push(end - start);
    this.last = live ? start : 0;
    for (const a of [this.frames, this.draw, this.latency]) if (a.length > 40000) a.splice(0, 20000);
  }
  steering(at: number, seq: number, delta: number) { if (!this.waiting && seq) this.waiting = { at, seq, delta }; }
  shown(ack: number, delta: number, end: number) {
    const w = this.waiting;
    if (!w || ack < w.seq) return;
    if (Math.abs(delta - w.delta) > 1e-4) { this.latency.push(end - w.at); this.waiting = null; } else if (end - w.at > 500) this.waiting = null;
  }
  report() {
    const q = (a: number[], p: number) => { const s = [...a].sort((x, y) => x - y); return s.length ? +s[Math.min(s.length - 1, Math.floor(p * s.length))].toFixed(2) : null; };
    const of = (a: number[]) => ({ n: a.length, p50: q(a, 0.5), p95: q(a, 0.95), p99: q(a, 0.99), max: q(a, 1) });
    return { frames: of(this.frames), late: this.frames.filter((f) => f > 20).length, draw: of(this.draw), latency: of(this.latency) };
  }
}
