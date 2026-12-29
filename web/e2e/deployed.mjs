// A deployed game from the outside: nothing without signing in, HTTPS only, and a race over the secure connection.
//   SESSION=session.txt node e2e/deployed.mjs https://game.example.com
// With PASSWORD naming a file with the password, it also signs in through the form. Only for a try on this computer
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium } from "playwright-core";
import { pageOf } from "./session.mjs";

const url = process.argv[2], { PASSWORD, SESSION, SHOTS } = process.env;
assert.ok(url?.startsWith("https://"), "which game? https://…");
const b = await chromium.launch({ channel: "chrome", args: ["--enable-gpu", "--use-angle=metal"] });
const status = (p, path, init) => p.evaluate(async ([path, init]) => (await fetch(path, init)).status, [path, init]);
const live = (p) => p.evaluate(() => new Promise((f) => { const w = new WebSocket(`${location.origin.replace("http", "ws")}/v1/live`); w.onopen = () => { w.close(); f("open"); }; w.onerror = () => f("refused"); }));
try {
  delete process.env.SESSION;
  const p = await pageOf(b, url);
  await p.goto(url);
  assert.equal(new URL(p.url()).pathname, "/login");
  if (SHOTS) await p.screenshot({ path: `${SHOTS}/login.png` });
  for (const path of ["/v1/catalog", "/v1/results", "/index.html"]) assert.equal(await status(p, path), 401, path);
  assert.equal(await status(p, "/v1/attempts", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }), 401);
  assert.equal(await live(p), "refused");
  await p.getByLabel("Password").fill("certainly not the password");
  await p.getByRole("button", { name: "Sign in" }).click();
  await p.getByText("That is not the password.").waitFor();
  console.log("without a session: refused");
  if (PASSWORD) {
    await p.getByLabel("Password").fill(readFileSync(PASSWORD, "utf8").trim());
    await p.getByRole("button", { name: "Sign in" }).click();
    await p.getByRole("button", { name: "Start race" }).waitFor();
    const [cookie] = await p.context().cookies();
    assert.ok(cookie.secure && cookie.httpOnly && cookie.sameSite === "Lax" && cookie.name.startsWith("__Host-"));
    console.log("signed in through the form");
  }
  if (SESSION) {
    process.env.SESSION = SESSION;
    const q = await pageOf(b, url), problems = [];
    q.on("console", (m) => m.type() === "error" && problems.push(m.text()));
    await q.goto(url);
    await q.getByRole("button", { name: "Start race" }).waitFor();
    assert.equal((await q.evaluate(async () => (await (await fetch("/v1/catalog")).json()).tracks.filter((t) => t.installed).length)), 22);
    assert.equal(await live(q), "open");
    const v = await q.evaluate(async () => (await (await fetch("/v1/catalog")).json()).versions);
    console.log("22 tracks, WebSocket open;", JSON.stringify(v));
    assert.equal(v.mpc, "fast");
    assert.equal(v.policy, "numpy");
    assert.deepEqual(problems, []);
  }
  console.log("deployed: fine");
} finally {
  await b.close();
}
