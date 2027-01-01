// One instance per live race. The WebSocket orders requests, but receipts can be replayed.
export class Restarts {
  private readonly base: string;
  private readonly send: (key: string) => void;
  private readonly pending = new Map<string, ReturnType<typeof setTimeout>>();
  private issued = 0;
  private current = 0;
  private closed = false;

  constructor(base: string, send: (key: string) => void) {
    this.base = base;
    this.send = send;
  }
  get restarted() { return this.current > 0; }

  press() {
    if (this.closed) return;
    const key = `r${++this.issued}`;
    const transmit = (delay: number) => {
      const timer = setTimeout(() => {
        if (this.pending.get(key) === timer) transmit(Math.min(delay * 2, 4000));
      }, delay);
      this.pending.set(key, timer);
      this.send(key);
    };
    transmit(400);
  }

  /** True only when the game should replace its timeline. */
  acknowledge(key: string, attempt: string): boolean {
    if (!this.pending.has(key) || !attempt.startsWith(this.base + ".")) return false;
    const serial = Number(attempt.slice(this.base.length + 1));
    if (!Number.isSafeInteger(serial) || serial <= 0 || serial > this.issued) return false;
    this.retire(key);
    if (serial <= this.current) return false;
    this.current = serial;
    // A receipt for all presses proves that earlier requests arrived even if their replies were lost.
    if (serial === this.issued) this.cancelPending();
    return true;
  }

  private retire(key: string) {
    clearTimeout(this.pending.get(key));
    this.pending.delete(key);
  }
  private cancelPending() {
    for (const key of this.pending.keys()) this.retire(key);
  }
  close() {
    this.closed = true;
    this.cancelPending();
  }
}
