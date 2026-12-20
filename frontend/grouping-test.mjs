// Run from teaching-agents with node frontend/grouping-test.mjs.
// Local file and synthetic responses only. Requires the project's Playwright and Edge.
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';

const url = new URL('../docs/visual-tools/整除分组与取差.html', import.meta.url);
const runtime = new URL('../.runtime/', import.meta.url);
mkdirSync(runtime, {recursive:true});
const browser = await chromium.launch({channel:'msedge',headless:true});
const errors = [], requests = [];
const action = name => '[data-action="'+name+'"]';
const row = name => '[data-row="'+name+'"] ';
async function fresh(width,height,touch=false){
  const p = await browser.newPage({viewport:{width,height},isMobile:touch,hasTouch:touch,offline:true});
  p.on('pageerror',e=>errors.push(e.message));
  p.on('request',r=>{if(!r.url().startsWith('file:'))requests.push(r.url())});
  p.setDefaultTimeout(3500);
  await p.goto(url.href);
  return p;
}
async function snap(page,name){
  await page.screenshot({path:fileURLToPath(new URL('grouping-'+name+'.png',runtime)),animations:'disabled',fullPage:true});
}
async function fits(page){
  const defects=await page.evaluate(()=>[...document.querySelectorAll('body, .board, .sheet, .tray, .pile, .foot, .tools, dialog[open]')]
    .filter(el=>el.scrollWidth>el.clientWidth+1).map(el=>[el.className,el.scrollWidth,el.clientWidth]));
  assert.deepEqual(defects,[]);
}

try{
  const p=await fresh(1366,850);
  const click=(name,r='')=>p.locator((r?row(r):'')+action(name)).first().click();
  const text=selector=>p.locator(selector).innerText();
  const phase=()=>p.evaluate(()=>phase());
  const last=()=>p.evaluate(()=>records.at(-1).events.at(-1));
  const events=()=>p.evaluate(()=>records.at(-1).events.length);
  const set=async(a,b,d)=>{
    await click('settings');
    await click(b===null?'divide':'difference');
    await p.fill('#a',String(a));
    if(b!==null)await p.fill('#b',String(b));
    await p.fill('#d',String(d));
    await click('start');
  };
  async function typed(r,q,loose){
    if(await p.locator(row(r)+action('toggle')).count() && !await p.locator(row(r)+'input').count())await click('toggle',r);
    await p.fill(row(r)+'[data-field=groups]',String(q));
    await p.fill(row(r)+'[data-field=loose]',String(loose));
    await click('check',r);
  }
  async function fillGroups(r,count){
    for(let i=0;i<count;i++) await click('batch',r);
    await click('check',r);
  }
  assert.equal(await phase(),'predict');
  assert.equal(await p.locator('[data-piece],input,.correct').count(),0);
  await fits(p);
  await snap(p,'prediction');
  await click('maybe');
  const aPiece=p.locator(row('a')+action('single')).first();
  await aPiece.dragTo(p.locator('.b .tray'));
  assert.equal(await p.evaluate(()=>state.a.moved),0,'reject a drop in the wrong row');
  await aPiece.dragTo(p.locator('.a .tray'));
  assert.equal(await p.evaluate(()=>state.a.moved),1,'one piece by dragging');
  await click('single','a');
  assert.equal(await p.evaluate(()=>state.a.moved),2);
  await click('undo');
  assert.equal(await p.evaluate(()=>state.a.moved),1);
  assert.equal(await events(),1,'draft is not an answer');
  await click('batch','a');
  assert.equal(await p.evaluate(()=>state.a.moved),6);
  await click('check','a');
  assert.equal((await last()).evidence.check.status,'mismatch');
  await click('undo');
  assert.equal((await last()).act.op.target_event,'local-1-e2');
  await fillGroups('a',4);
  assert.equal(await phase(),'arrange');
  await fillGroups('b',2);
  assert.equal(await phase(),'subtract');
  await snap(p,'ready');
  await p.locator('.a .batch[data-piece]').last().dragTo(p.locator('.b .tray'));
  assert.equal(await p.evaluate(()=>state.taken),1);
  assert.equal(await p.locator('.a .batch').last().evaluate(el=>el.classList.contains('gone')),true);
  assert.equal(await p.locator(action('subtract')+',textarea').count(),0);
  await snap(p,'take');
  await click('undo');
  assert.equal(await p.evaluate(()=>state.taken),0);
  await click('take-all');
  assert.equal((await last()).evidence.check.value,18);
  await click('undo');
  await click('take');
  await click('take');
  assert.equal(await phase(),'explain');
  await click('submit');
  assert.equal(await phase(),'explain');
  await p.fill('#explain','甲'.repeat(2401));
  await click('submit');
  assert.equal(await phase(),'explain');
  const reason='5 组拿走 2 组后只剩整组，每组仍有 6 枚。';
  await p.fill('#explain',reason);
  await click('hint');
  assert.equal(await p.inputValue('#explain'),reason);
  await click('submit');
  assert.equal(await phase(),'review');
  assert.match(await text('.reflection'),/6 × \(5 − 2\)/);
  assert.equal((await last()).evidence.check.status,'pending');
  assert.equal((await last()).evidence.assistance.condition,'helped');
  assert.equal(await p.isDisabled(action('undo')),true);
  await click('reset'); await click('confirm-reset');
  assert.equal(await phase(),'predict');
  await click('yes');
  assert.match((await last()).evidence.attempt_id,/try2$/);
  assert.equal((await last()).evidence.assistance.condition,'helped');
  await click('records');
  assert.ok((await text('dialog')).includes(reason));
  await click('close');
  console.log('PASS drag / invalid drop / partial removal / undo / explanation / reset');

  const prev=await events();
  await set(26,null,0);
  assert.match(await text('#invalid'),/每组/);
  await p.fill('#d','4'); await p.fill('#a','2.6'); await click('start');
  assert.match(await text('#invalid'),/整数/);
  assert.equal(await events(),prev);
  await p.fill('#a','26'); await click('start');
  await click('no');
  await typed('a',5,6);
  const failure=await last();
  assert.equal(failure.act.op.loose,6);
  assert.equal(failure.evidence.check.quotient,6);
  assert.equal(failure.evidence.check.remainder,2);
  assert.equal(failure.evidence.check.status,'mismatch');
  assert.match(await text('.sheet .error'),/再凑/);
  assert.equal(await p.inputValue('[data-field=loose]'),'6');
  await click('records');
  assert.ok(!(await text('dialog')).includes('6 组，散余 2'));
  await click('close');
  await typed('a',6,1);
  assert.match(await text('.sheet .error'),/还原/);
  const attempts=await events();
  await typed('a',6,-1);
  assert.equal(await events(),attempts);
  await typed('a',6,2);
  assert.match(await text('#foot'),/余 2/);
  await p.fill('#explain','<em>还剩 2 枚</em>');
  await click('submit');
  assert.equal(await p.locator('.own em').count(),0);
  await click('records');
  assert.ok((await text('dialog')).includes('5 组，散余 6'));
  assert.equal(await p.locator('dialog em').count(),0);
  await click('close');
  console.log('PASS 26 / 4, wrong sum, unreduced remainder, invalid parameters, retained original work');

  for(const [a,b,d,ra,rb,result] of [
    [12,30,6,[2,0],[5,0],[-3,0]], [12,12,6,[2,0],[2,0],[0,0]],
    [14,8,3,[4,2],[2,2],[2,0]], [14,9,3,[4,2],[3,0],[1,2]],
    [-7,0,4,[-2,1],[0,0],[-2,1]], [0,0,1,[0,0],[0,0],[0,0]],
    [999,-999,1,[999,0],[-999,0],[1998,0]], [-999,999,99,[-11,90],[10,9],[-21,81]]
  ]){
    await set(a,b,d);
    await click('maybe');
    await typed('b',...rb); await typed('a',...ra);
    assert.equal(await phase(),'subtract');
    await click('subtract');
    assert.equal(await p.locator(action('take')).count(),0);
    await typed('difference',...result);
    assert.equal(await phase(),'explain');
    assert.equal((await last()).evidence.check.value,a-b);
    assert.equal((await last()).evidence.check.status,'matched');
    await fits(p);
  }
  await set(-7,null,4); await click('no');
  await typed('a',-2,1);
  assert.equal(await phase(),'explain');
  await set(12,12,6);await click('yes');await fillGroups('a',2);await fillGroups('b',2);await click('take-all');
  assert.equal((await last()).evidence.check.value,0);
  assert.equal(await phase(),'explain');
  const n=await p.evaluate(()=>{
    let count=0;
    for(let d=1;d<=99;d++)for(let x=-1998;x<=1998;x++){
      const {quotient:q,remainder:r}=division(x,d);
      if(x!==q*d+r||!Number.isInteger(q)||r<0||r>=d)throw Error('bad division '+x+'/'+d);
      count++;
    }
    return count;
  });
  console.log('PASS signed differences, equal numbers, nonmultiples, negative division, '+n+' integer pairs');

  const phone=await fresh(390,844,true);
  const tap=(name,r='')=>phone.locator((r?row(r):'')+action(name)).first().tap();
  await fits(phone);
  await snap(phone,'mobile');
  await tap('yes');
  await fits(phone);
  const cdp=await phone.context().newCDPSession(phone);
  const src=await phone.locator('.a [data-piece]').first().boundingBox();
  const dest=await phone.locator('.a .tray').boundingBox();
  const touch=async(type,rect)=>cdp.send('Input.dispatchTouchEvent',{type,touchPoints:rect?[{x:rect.x+rect.width/2,y:rect.y+rect.height/2}]:[]});
  await touch('touchStart',src);await touch('touchMove',dest);await touch('touchEnd');
  assert.equal(await phone.evaluate(()=>state.a.moved),1);
  for(const r of ['a','b']){
    for(let i=0;i<(r==='a'?5:2);i++)await tap('batch',r);
    await tap('check',r);
  }
  await tap('take');
  await fits(phone);
  await snap(phone,'mobile-take');
  await tap('take');
  await phone.fill('#explain','还不确定');
  await tap('submit');
  await tap('settings');
  await fits(phone);
  await tap('example');
  await tap('start');
  await tap('no');
  await tap('toggle','a');
  await fits(phone);
  await snap(phone,'mobile-form');
  await phone.setViewportSize({width:320,height:700});
  await fits(phone);
  await tap('settings');await fits(phone);await tap('close');
  await phone.setViewportSize({width:768,height:1024});
  await fits(phone);
  console.log('PASS touch drag / tap / mobile width / presets');

  await set(12,9,3);
  await p.locator(action('yes')).press('Enter');
  for(const [r,count] of [['a',4],['b',3]]){
    await p.locator(row(r)+action('batch')).focus();
    for(let i=0;i<count;i++)await p.keyboard.press('Enter');
    await p.locator(row(r)+action('check')).press('Enter');
  }
  await p.locator('.foot '+action('take-all')).press('Enter');
  assert.equal((await last()).evidence.check.value,3);
  assert.equal(await phase(),'explain');
  console.log('PASS keyboard-only grouping and removal');

  const messages=[];
  for(const page of [p,phone]){
    for(const {scene,events} of await page.evaluate(()=>records)){
      assert.equal(scene.revision,events.length);
      const reversible=[];
      for(const [index,{act,evidence}] of events.entries()){
        assert.equal(act.event_id,evidence.event_id);
        assert.equal(act.scene_id,scene.id);
        assert.equal(act.expected_revision,index);
        assert.equal(evidence.before,index);assert.equal(evidence.after,index+1);
        if(['arrange','remove','subtract'].includes(act.op.type))reversible.push(act.event_id);
        if(act.op.type==='undo')assert.equal(act.op.target_event,reversible.pop());
        if(['reset','explain'].includes(act.op.type))reversible.length=0;
        messages.push(act,evidence);
      }
    }
  }
  writeFileSync(new URL('grouping-messages.json',runtime),JSON.stringify(messages));
  assert.deepEqual(errors,[]); assert.deepEqual(requests,[]);
  console.log('PASS '+messages.length+' messages, no page errors or external requests');
} finally {
  await browser.close();
}
