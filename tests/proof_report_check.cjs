// Local rendering only. No HTTP server or network access needed.
const assert = require("node:assert/strict");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("../.runtime/web-check/node_modules/playwright-core");
const retest = process.argv.includes("--retest");
const title = retest ? "数学证明智能体复测" : "数学证明智能体实测";

(async () => {
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  try {
    for (const width of [1360, 390]) {
      const page = await browser.newPage({ viewport: { width, height: 960 } });
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.route(/^https?:/, (route) => {
        errors.push("external resource");
        return route.abort();
      });
      await page.goto(pathToFileURL(join(__dirname, "../docs/"+title+".html")).href);
      await page.screenshot({path:join(__dirname, "../.runtime/proof-"+(retest?"retest":"report")+"-"+width+".png")});
      assert.equal(await page.locator("tbody tr").count(),retest?4:5);
      assert.equal(await page.locator(retest?"#W4:visible article":"#W2:visible article").count(),2);
      assert.equal(await page.locator("pre").count(),retest?7:4);
      assert.equal(await page.locator("#W4 pre").count(),retest?1:0);
      if (retest) {
        assert.equal(await page.locator("#W4 .twoway strong").count(),2);
        assert.equal(await page.locator("td.bad").textContent(),"数学检查拦截");
      }
      for (const key of ["W1","W2","W3","W4"]) {
        await page.locator('.tab[data-open="'+key+'"]').click();
        assert.equal(await page.locator(".case:visible").getAttribute("id"),key);
        for (const summary of await page.locator(".case:visible summary").all()) {
          await summary.click();
          assert(await summary.evaluate(el => el.parentElement.open));
        }
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      }
      await page.locator(".goto").first().click();
      assert.equal(await page.locator(".case:visible").getAttribute("id"),"W1");
      assert.deepEqual(errors,[]);
      console.log(width,"OK");
      await page.close();
    }
  } finally {
    await browser.close();
  }
})().catch(e=>{console.error(e.message); process.exitCode=1;});
