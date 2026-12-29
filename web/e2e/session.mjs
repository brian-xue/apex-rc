// A page of the game, local or deployed. For a deployed game, SESSION names a file with what `car-game session` printed on the server. A local game needs none.
import { readFileSync } from "node:fs";

export async function pageOf(browser, url, options = {}) {
  const at = new URL(url), here = at.protocol === "https:" && at.hostname === "localhost"; // a try of the deployment on this computer, with a certificate of its own
  const context = await browser.newContext({ ...options, ignoreHTTPSErrors: here });
  if (process.env.SESSION) await context.addCookies([{ name: "__Host-apex", value: readFileSync(process.env.SESSION, "utf8").trim(), domain: at.hostname, path: "/", secure: true, httpOnly: true, sameSite: "Lax" }]);
  return context.newPage();
}
