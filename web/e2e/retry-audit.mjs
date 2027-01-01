// Delay or drop selected receipts before they reach the real client. The service and its clock run normally.
import assert from "node:assert/strict";
import { open } from "./page.mjs";

const { b, p, click, driving, pause, url, problems } = await open();
await p.addInitScript(() => {
  const audit = globalThis.audit = { sent: [], received: [], held: [], drop: "", hold: "" };
  const Socket = globalThis.WebSocket;
  globalThis.WebSocket = class extends Socket {
    constructor(...args) {
      super(...args);
      audit.socket = this;
      this.addEventListener("message", e => {
        if (e.data.includes('"held"')) audit.paused = JSON.parse(e.data).attempt;
        if (!e.data.includes("restarted")) return;
        const { type, attempt, key } = JSON.parse(e.data);
        if (type !== "restarted") return;
        audit.received.push([key, attempt]);
        if (key === audit.drop || key === audit.hold) {
          e.stopImmediatePropagation();
          if (key === audit.hold) audit.held.push(this.onmessage.bind(this, e));
          audit.drop = "";
        }
      });
    }
    send(body) {
      if (body.includes('"restart"')) audit.sent.push(JSON.parse(body).key);
      super.send(body);
    }
  };
});

const press = () => p.keyboard.press("KeyR");
const current = () => p.evaluate(() => carGame.game.newest?.attempt);
const expectAttempt = id => p.waitForFunction(id => carGame.game.newest?.attempt === id, id, { timeout: 7000 });
const receipts = () => p.evaluate(() => ({ sent: audit.sent, received: audit.received }));
try {
  await p.goto(url);
  await click("Start race");
  await driving();
  const base = await current();
  const keys = ["r1", "r2", "r3", "r4"];
  for (const _ of keys) { await press(); await p.waitForTimeout(85); }
  await p.waitForTimeout(1000);
  const rapid = await receipts();
  console.log(JSON.stringify({ presses: keys.length, distinct: new Set(rapid.received.map(r => r[1])).size, ...rapid }));
  assert.deepEqual(rapid.sent, keys);
  assert.deepEqual(rapid.received, keys.map((key, i) => [key, base + "." + (i + 1)]));
  assert.equal(await current(), base + ".4");

  // A newer restart wins. Even two deliveries of the old receipt must leave the live snapshot intact.
  await p.evaluate(() => { audit.hold = "r5"; });
  await press(); await press();
  await expectAttempt(base + ".6");
  assert.equal(await p.evaluate(() => {
    const snapshot = carGame.game.newest;
    audit.held[0](); audit.held[0]();
    return carGame.game.newest === snapshot;
  }), true);
  await p.waitForTimeout(500);
  assert.deepEqual((await receipts()).sent.slice(4), ["r5", "r6"]);

  // With no newer receipt, the timeout must actually recover a lost reply.
  await p.evaluate(() => { audit.hold = ""; audit.drop = "r7"; });
  await press();
  await expectAttempt(base + ".7");
  await p.waitForTimeout(900);
  assert.deepEqual((await receipts()).received.slice(6), [["r7", base + ".7"], ["r7", base + ".7"]]);
  await p.evaluate(() => audit.socket.send(JSON.stringify({ v: 1, type: "restart", key: "r1" })));
  await p.waitForFunction(() => audit.received.length === 9);
  assert.deepEqual((await receipts()).received.at(-1), ["r1", base + ".1"]);
  assert.equal(await current(), base + ".7");

  // Leave with an unacknowledged key, reuse the same page and replay the queued callback.
  await driving();
  await pause();
  await p.evaluate(() => { audit.hold = "r8"; });
  await press();
  await p.waitForFunction(() => audit.held.length === 2);
  await click("Menu", { exact: true });
  await click("Practice"); await click("Start practice");
  await driving();
  const next = await current();
  assert.notEqual(next.split(".")[0], base);
  await p.evaluate(() => audit.held[1]());
  await p.waitForTimeout(900);
  assert.equal(await current(), next);
  assert.deepEqual((await receipts()).sent.slice(8), ["r1", "r8"]);
  await press();
  await expectAttempt(next + ".1");
  // Hold the receipt until after the server has paused the new countdown.
  await p.evaluate(() => { audit.hold = "r2"; audit.held = []; audit.paused = ""; });
  await press();
  await p.waitForFunction(() => audit.held.length > 0);
  await p.keyboard.press("Escape");
  await p.waitForFunction(id => audit.paused === id, next + ".2", { timeout: 7000 });
  await p.evaluate(() => { audit.hold = ""; audit.held[0](); });
  await click("Drive on");
  await driving();
  assert.equal(await current(), next + ".2");
  console.log("faults and transition", JSON.stringify(await receipts()));
  assert.deepEqual(problems, []);
} finally {
  await b.close();
}
