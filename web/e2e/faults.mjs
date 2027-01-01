// Deliberate, labelled diagnostics only. Never include these in endurance acceptance.
import assert from "node:assert/strict";
import { probe } from "./endurance-probe.mjs";
import { open } from "./page.mjs";

const { b, p, url, click, driving, problems } = await open();
try {
  await p.addInitScript(probe);
  p.on("console", m => { if (m.text().startsWith("APEX_PROBE ")) console.log(m.text()); });
  await p.goto(url);
  await click("Practice");
  await p.evaluate(() => {
    setInterval(() => apexProbe.observe(carGame.game.newest,
      [...document.querySelectorAll("button")].find(b => b.textContent.trim() === "Drive on")), 7);
  });
  await click("Start practice");
  await driving();
  for (const cause of ["blocked-input", "blur-event", "pause-key"]) {
    await p.waitForTimeout(700);
    console.log("inject", cause, Date.now());
    if (cause === "blocked-input") {
      await p.evaluate(() => {
        const until = performance.now() + 300;
        while (performance.now() < until) { /* deliberate missed browser callbacks */ }
      });
    } else if (cause === "blur-event") {
      await p.evaluate(() => dispatchEvent(new Event("blur")));
    } else {
      await p.keyboard.press("Escape");
    }
    const button = p.getByRole("button", { name: "Drive on" });
    await button.waitFor({ timeout: 4000 });
    await p.waitForTimeout(100);
    const stopped = await p.evaluate(() => carGame.game.newest.tick);
    const start = Date.now();
    await button.click();
    await p.waitForFunction(k => carGame.game.newest.tick > k + 3, stopped, { timeout: 5000 });
    console.log(cause, "resume to fourth tick", Date.now() - start);
  }
  await p.evaluate(() => apexProbe.finish());
  assert.deepEqual(problems, []);
} finally {
  await b.close();
}
