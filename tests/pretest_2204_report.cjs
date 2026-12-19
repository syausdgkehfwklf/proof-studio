// Offline presentation check only. Never start the model runner here.
const assert = require("node:assert/strict");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("../frontend/node_modules/playwright-core");
const root = join(__dirname, "..");
const url = pathToFileURL(join(root, "docs", "前测诊断模型实测.html")).href;

(async () => {
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  try {
    for (const width of [1360, 390, 320]) {
      const page = await browser.newPage({viewport:{width, height:920},offline:true});
      const errors = [];
      page.on("pageerror", e=>errors.push(e.message));
      await page.route(/^https?:/,route=>{errors.push("unexpected external request");return route.abort()});
      await page.goto(url);
      assert.equal(await page.locator("#picker button").count(),18);
      assert.deepEqual(await page.locator(".score").allTextContents(),["56 / 80","54 / 80"]);
      await page.screenshot({path:join(root,".runtime","pretest-2204-"+width+".png")});
      for(let n=1;n<=18;n++){
        await page.locator("#picker button").nth(n-1).click({timeout:2000});
        assert.equal(await page.locator("#select").inputValue(),String(n));
        assert.equal(await page.locator("#casebody pre").count(),2);
        await page.locator("#casebody details").evaluateAll(l=>l.forEach(d=>{d.open=true}));
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
        if(n===15)assert.ok((await page.locator("#casebody").textContent()).includes("8.5"));
      }
      await page.selectOption("#select","6");
      await page.click("a[href='#n15']");
      await page.waitForSelector('#picker button[value="15"][data-live="yes"]',{timeout:1500});
      assert.deepEqual(errors,[]);
      console.log(width, "OK");
      await page.close();
    }
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});
