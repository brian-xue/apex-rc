import assert from "node:assert/strict";
import { test } from "node:test";
import { DEFAULTS, load } from "./settings.ts";

const saved = (s: object | null) => { (globalThis as { localStorage?: unknown }).localStorage = { getItem: () => (s ? JSON.stringify(s) : null), setItem: () => {} }; return load(); };

test("settings from before the assistance keep their choices and start without it", () => {
  const s = saved({ track: "Monza", handling: "simulation" });
  assert.equal(s.track, "Monza");
  assert.equal(s.help.mode, "off");
  assert.deepEqual(s.help.guides, DEFAULTS.help.guides);
});
test("what is not saved takes its standard value, and the standard is never changed", () => {
  const s = saved({ help: { mode: "coach", guides: { line: false } } });
  assert.deepEqual([s.help.mode, s.help.pace, s.help.guides.line, s.help.guides.cues], ["coach", 0.6, false, true]);
  const t = saved(null);
  t.help.guides.cues = false;
  t.help.pace = 1;
  assert.equal(saved(null).help.guides.cues, true);
  assert.equal(DEFAULTS.help.pace, 0.6);
});
