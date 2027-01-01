// A second clock alongside drive.mjs's unmodified, pause-inclusive acceptance gate.
// Send the report off the render path once every ten seconds or on a transition.
export function probe() {
  const sample = (event, fields = {}) => console.log("APEX_PROBE", JSON.stringify({
    epoch: Date.now() / 1000, event, focus: document.hasFocus(), visibility: document.visibilityState, ...fields,
  }));
  let previous = performance.now(), frameAt = previous, timer = 0, frame = 0, long = 0;
  let segment = 0, id, low = Infinity, lastTick = -1, stop, history = [], worst = 0;
  for (const key of ["focus", "blur", "visibilitychange", "pagehide", "pageshow", "freeze", "resume"]) {
    (key === "visibilitychange" || key === "resume" || key === "freeze" ? document : window)
      .addEventListener(key, () => sample(key));
  }
  if (PerformanceObserver.supportedEntryTypes.includes("longtask")) {
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) long = Math.max(long, e.duration);
    }).observe({ type: "longtask" });
  }
  function raf(now) {
    frame = Math.max(frame, now - frameAt);
    frameAt = now;
    requestAnimationFrame(raf);
  }
  requestAnimationFrame(raf);
  const begin = () => { segment++; history = []; low = Infinity; };
  function finish() {
    if (Number.isFinite(low)) {
      history.push(low);
      if (history.length > 60) history.shift();
      worst = Math.max(worst, Math.max(...history) - Math.min(...history));
    }
    sample("window", { segment, worst, low, samples: history.length, timer, frame, long });
    timer = frame = long = 0;
    low = Infinity;
  }
  // Called by the existing sampler before it can click Drive on.
  globalThis.apexProbe = {
    finish,
    observe(s, button) {
      const now = performance.now();
      const gap = now - previous;
      previous = now;
      timer = Math.max(timer, gap);
      if (gap > 40) sample("timer-gap", { gap, frame, long, tick: s?.tick });
      if (button?.textContent.trim() === "Drive on" && !stop) {
        stop = { at: now, tick: lastTick };
        sample("suspended", { tick: lastTick, gap, frame, long, text: button.closest('[aria-label="Paused"]')?.innerText });
        begin();
      }
      if (s?.phase !== "driving") return;
      if (id !== s.attempt) { id = s.attempt; begin(); stop = null; }
      if (stop) {
        if (s.tick <= stop.tick) return;
        sample("recovered", { tick: s.tick, wall_ms: now - stop.at });
        stop = null;
      }
      lastTick = s.tick;
      low = Math.min(low, now - s.tick * 10);
    },
  };
}
