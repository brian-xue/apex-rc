// Extra scenario. Finish a ranked lap, then use that lap as the opponent.
import assert from "node:assert/strict";
import { open } from "./page.mjs";
const {b,p,url,click,driving,problems}=await open();
try {
  await p.goto(url);
  await p.getByRole("button",{name:"Start race"}).waitFor();
  await p.evaluate(()=>carGame.autopilot({v:4.5,lateral:2.2}));
  await click("Start race");
  await driving();
  await p.locator(".result").waitFor({timeout:190000});
  console.log("finished", (await p.locator(".result").innerText()).split("\n").slice(0,2));
  assert.equal(await p.locator(".result h2").innerText(),"Personal best");
  const best=await p.evaluate(async()=> (await (await fetch("/v1/results?bests=true")).json()).results[0]);
  assert.ok(best.replay);
  await click("Menu",{exact:true});
  await p.locator('[data-k="opponent"] label',{hasText:"Your best"}).click();
  await click("Start race");
  await driving();
  const [mode,id]=await p.evaluate(()=>[carGame.game.prepared.mode,carGame.game.prepared.ghost]);
  assert.equal(mode,"personal"); assert.equal(id,best.replay);
  assert.deepEqual(problems,[]);
  console.log("personal mode raced the saved best",id);
} finally {await b.close();}
