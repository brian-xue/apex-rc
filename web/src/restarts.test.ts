import assert from "node:assert/strict";
import { test, type TestContext } from "node:test";
import { Restarts } from "./restarts.ts";

function setup(t: TestContext) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const sent: string[] = [];
  const retries = new Restarts("race", k => sent.push(k));
  return { sent, retries, tick: (ms: number) => t.mock.timers.tick(ms) };
}

test("four rapid presses, all acknowledged, no expired timer resends", t => {
  const { sent, retries, tick } = setup(t);
  for (let i = 1; i <= 4; i++) {
    retries.press();
    assert.equal(retries.acknowledge("r" + i, "race." + i), true);
    tick(85);
  }
  tick(5000);
  assert.deepEqual(sent, ["r1", "r2", "r3", "r4"]);
});

test("a lost receipt retries the same key until acknowledged", t => {
  const { sent, retries, tick } = setup(t);
  retries.press();
  tick(399);
  assert.deepEqual(sent, ["r1"]);
  tick(1);
  tick(800);
  assert.deepEqual(sent, ["r1", "r1", "r1"]);
  assert.ok(retries.acknowledge("r1", "race.1"));
  assert.ok(!retries.acknowledge("r1", "race.1"));
  tick(6000);
  assert.equal(sent.length, 3);
});

test("late or duplicate receipts cannot rewind the timeline", t => {
  const { sent, retries, tick } = setup(t);
  retries.press(); retries.press(); retries.press();
  assert.ok(!retries.acknowledge("r1", "elsewhere.1"));
  assert.ok(!retries.acknowledge("unknown", "race.1"));
  assert.ok(!retries.acknowledge("r1", "race.10"));
  assert.ok(retries.acknowledge("r2", "race.2"));
  assert.ok(!retries.acknowledge("r1", "race.1"));
  assert.ok(!retries.acknowledge("r2", "race.2"));
  tick(400);
  assert.deepEqual(sent, ["r1", "r2", "r3", "r3"]);
  assert.ok(retries.acknowledge("r3", "race.3"));
  tick(5000);
  assert.equal(sent.length, 4);
});

test("the final receipt retires earlier lost replies", t => {
  const { sent, retries, tick } = setup(t);
  retries.press(); retries.press();
  assert.ok(retries.acknowledge("r2", "race.2"));
  tick(5000);
  assert.deepEqual(sent, ["r1", "r2"]);
  assert.ok(!retries.acknowledge("r1", "race.1"));
});

test("a new race owns new timers even when keys repeat", t => {
  const { sent, retries, tick } = setup(t);
  retries.press(); retries.close(); retries.press();
  const next = new Restarts("next", k => sent.push(k));
  next.press();
  assert.equal(next.restarted, false);
  assert.ok(!retries.acknowledge("r1", "race.1"));
  assert.ok(!next.acknowledge("r1", "race.1"));
  assert.ok(next.acknowledge("r1", "next.1"));
  tick(5000);
  assert.deepEqual(sent, ["r1", "r1"]);
});
