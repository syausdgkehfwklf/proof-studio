// Headless, offline test. Loads only the report from the local filesystem.
const assert=require("node:assert/strict");
const {join}=require("node:path");
const {pathToFileURL}=require("node:url");
const {chromium}=require("../frontend/node_modules/playwright-core");
const root=join(__dirname,"..");
const url=pathToFileURL(join(root,"docs","前测模型专项优化实测.html")).href;
(async()=>{
  const browser=await chromium.launch({channel:"msedge",headless:true});
  try{
    for (const width of [1360,390,320]){
      const page=await browser.newPage({offline:true,viewport:{width,height:960}});
      const errors=[];
      page.on("pageerror",err=>errors.push(err.message));
      await page.route(/^https?:/,r=>{errors.push("unexpected network");return r.abort()});
      await page.goto(url);
      assert.deepEqual(await page.locator("#scores b").allTextContents(),["56","54","44","67","65","76","70","72"]);
      assert.equal(await page.locator("#select").inputValue(),"5");
      assert.ok((await page.locator("#casebody").textContent()).includes("不在候选范围"));
      await page.screenshot({path:join(root,".runtime","pretest-2205a-"+width+".png")});
      await page.locator("#prev").click();
      assert.equal(await page.locator("#select").inputValue(),"4");
      await page.locator("#next").click();
      await page.selectOption("#select","15");
      assert.ok((await page.locator("#casebody").textContent()).includes("6.75"));
      const count=await page.evaluate(()=>{
        let n=0;
        for (const r of document.querySelectorAll("#rounds button")){
          r.click();
          for (const b of document.querySelectorAll("#picker button")){
            b.click();
            for(const d of document.querySelectorAll("details"))d.open=true;
            if(document.querySelectorAll("#casebody pre").length!==2 ||
               document.documentElement.scrollWidth>innerWidth ||
               Number(document.getElementById("select").value)!==Number(b.textContent)) throw Error("layout or state "+r.textContent+" "+b.textContent);
            ++n;
          }
        }
        return n;
      });
      assert.equal(count,72);
      await page.goto(url+"#original-06");
      await page.waitForSelector('#picker button:nth-child(6)[aria-pressed=true]',{timeout:2500});
      assert.ok((await page.locator("#casebody").textContent()).includes("不能预设"));
      assert.deepEqual(errors,[]);
      console.log(width,count,"OK");
      await page.close();
    }
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
