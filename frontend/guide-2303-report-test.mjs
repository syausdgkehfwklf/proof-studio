// No service calls. Validate the locally generated comparison on desktop and phone layouts.
import {chromium} from 'playwright-core';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';

const browser=await chromium.launch({channel:'msedge',headless:true});
const errors=[];
try {
  const p=await browser.newPage({offline:true,viewport:{width:1360,height:960}});
  p.on('pageerror',e=>errors.push(e.message));
  p.on('request',r=>{if(!r.url().startsWith('file:')) errors.push(r.url())});
  p.setDefaultTimeout(3800);
  await p.goto(new URL('../docs/参与式导学模型多轮实测.html',import.meta.url).href);
  const count=async n=>assert.equal(await p.locator('button.pair').count(),n);
  await count(30);
  assert.equal(await p.locator('article.model').count(),2);
  assert.match(await p.innerText('h2'),/G02.3/);
  assert.match(await p.innerText('#stats'),/222/);
  await p.screenshot({path:fileURLToPath(new URL('../.runtime/guide-compare.png',import.meta.url))});
  for(const [idx,total] of [30,3,1,17,9,6].entries()){
    await p.locator('nav button').nth(idx).click();await count(total);
  }
  await p.locator('nav button').first().click();
  await p.fill('#search','G05.2');await count(2);
  await p.fill('#search','ZZZNOCASE');await count(0);
  await p.fill('#search','');await count(30);
  await p.click('#next');assert.match(await p.innerText('h2'),/G01.2/);
  await p.click('#prev');assert.match(await p.innerText('h2'),/G01.1/);
  for(const width of [1360,390]){
    await p.setViewportSize({width,height:850});
    const passed=await p.evaluate(()=>{
      let total=0;
      for(const b of document.querySelectorAll('#list button')){
        b.click();
        for(const d of document.querySelectorAll('details'))d.open=true;
        if(document.documentElement.scrollWidth>innerWidth)throw Error('overflow '+b.dataset.id+' '+innerWidth+' '+document.documentElement.scrollWidth);
        const rows=sets[Number(b.dataset.id)-1];
        document.querySelectorAll('.model pre').forEach((pre,i)=>{
          if(pre.textContent!==rows[i].raw)throw Error('transcript differs');
          total++;
        });
      }
      return total;
    });
    assert.equal(passed,60);
  }
  assert.deepEqual(errors,[]);
  console.log('PASS filters, search, next/previous, 60 transcripts at two widths, offline.');
}finally{await browser.close()}
