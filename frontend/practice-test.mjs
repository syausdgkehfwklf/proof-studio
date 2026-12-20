// Offline exercise recovery. All writes are confined to an isolated Edge context.
import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';
import { mkdirSync,writeFileSync,readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
const out=new URL('../.runtime/',import.meta.url);
mkdirSync(out,{recursive:true});
const urls=['整除分组与取差','因子分解树','证明条件卡与推理连线'].map(name=>new URL('../docs/visual-tools/'+name+'.html',import.meta.url).href);
const browser=await chromium.launch({channel:'msedge',headless:true});
const ctx=await browser.newContext({offline:true,viewport:{width:1366,height:920}});
const errors=[],requests=[],messages=[],frames=[];
ctx.on('request',r=>{if(!r.url().startsWith('file:'))requests.push(r.url())});
async function open(index,context=ctx){
  const page=await context.newPage();
  page.setDefaultTimeout(4000);
  page.on('pageerror',e=>errors.push(e.message));
  await page.goto(urls[index]);
  return page;
}
let p;
const act=id=>'[data-action="'+id+'"]';
const hit=(id,scope='')=>p.locator(scope+' '+act(id)).first().click();
const row=k=>'[data-row="'+k+'"]';
const ev=()=>p.evaluate(()=>progress.current.events.at(-1));
const data=()=>p.evaluate(()=>JSON.parse(progress.pack()));
const frame=()=>p.evaluate(()=>progress.snapshot());
const state=()=>p.evaluate(()=>progress.snapshot().state);
async function saved(page=p){
  await page.waitForFunction(()=>!progress.busy);
  assert.equal(await page.evaluate(()=>progress.locked||progress.offline),false,
    await page.locator('body').innerText().then(t=>t.slice(-160)));
  assert.ok(await page.evaluate(()=>localStorage.getItem(progress.key)===progress.base&&progress.base!==null));
}
async function restore(close=false){
  await saved();
  const prior=await data(),index=urls.indexOf(p.url());
  if(close){await p.close();p=await open(index)}else await p.reload();
  await saved();
  assert.deepEqual(await data(),prior);
  frames.push(await frame());
}
async function change(view){
  const before=await frame();
  await p.click('#'+view);
  const after=await frame();
  assert.deepEqual(after.state,before.state);
  assert.equal(after.revision,before.revision+1);
  assert.equal(after.attempt_id,before.attempt_id);
  assert.equal(after.phase,before.phase);
  assert.deepEqual((await ev()).act.op,{type:'set-view',layout:view});
  assert.equal((await ev()).evidence.check.status,'recorded');
  frames.push(after);
}
async function snap(name){
  await p.mouse.move(1,1);
  assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await p.screenshot({path:fileURLToPath(new URL('practice-'+name+'.png',out)),fullPage:true,animations:'disabled'});
}
async function collect(){
  await saved();
  const {items}=await data();
  for(const item of items){
    assert.equal(item.events.length,item.frame.revision);
    for(const {act,evidence} of item.events){
      assert.equal(act.scene_id,item.frame.scene_id);
      assert.equal(evidence.event_id,act.event_id);
      messages.push(act,evidence);
    }
    frames.push(item.frame);
  }
}
async function visit(index){
  await p.click('#sessions');
  await p.click('[data-visit="'+index+'"]');
  await saved();
}
try{
  p=await open(0);
  await hit('yes');await hit('single',row('a'));
  await change('text');
  await p.press(row('a')+' '+act('batch'),'Enter');
  await hit('check',row('a'));
  assert.equal((await ev()).evidence.check.status,'mismatch');
  await hit('hint');await restore(true);
  await hit('undo');await hit('undo');
  assert.equal(await p.evaluate(()=>state.a.moved),1);
  for(const [k,n] of [['a',5],['b',2]]){
    for(let j=0;j<n;j++)await hit('batch',row(k));
    await hit('check',row(k));
  }
  await hit('take');assert.equal((await state()).removed,1);
  await restore();
  assert.equal((await state()).difference,null);
  await snap('group');
  await change('graphic');await hit('take');
  await p.fill('#explain','还剩 3 组，草稿。');
  const first=await frame();
  await hit('settings');await hit('divide');await p.fill('#a','26');await p.fill('#d','4');await hit('start');
  await hit('no');await change('text');await hit('toggle',row('a'));
  await p.fill('[data-field=groups]','5');await p.fill('[data-field=loose]','6');
  await hit('check',row('a'));await restore();
  assert.equal(await p.inputValue('[data-field=loose]'),'6');
  await visit(0);assert.deepEqual(await frame(),first);assert.match(await p.inputValue('#explain'),/草稿/);
  await hit('submit');await restore();
  assert.equal((await frame()).phase,'review');
  await visit(1);await p.fill('[data-field=groups]','6');await p.fill('[data-field=loose]','2');
  await hit('check',row('a'));await restore(true);
  assert.equal((await state()).rows[0].loose,2);
  await visit(0);await hit('reset');await hit('confirm-reset');await hit('maybe');
  assert.equal((await ev()).evidence.assistance.condition,'helped');
  assert.match((await frame()).attempt_id,/try2/);
  await restore();await collect();
  console.log('PASS grouping drafts, mismatch, partial removal, undo, switch scene, reset and assistance');

  p=await open(1);await change('text');await p.fill('#guess','先尝试把三张牌合并');
  await restore();await hit('predict');
  for(const id of ['back1','back2','back3'])await p.press('[data-id='+id+']','Enter');
  await hit('regroup');await change('graphic');await restore();
  assert.equal((await state()).nodes[0].value,'covered');
  await hit('number');await p.fill('#n','72');await p.selectOption('#goal','full');await hit('start');
  await hit('unsure');await change('text');
  async function split(a,b){
    await p.fill('#left',String(a));await p.fill('#right',String(b));await hit('split');
  }
  await split(2,35);await restore();assert.match(await p.innerText('#foot'),/一样吗/);
  await split(2,36);await p.click('[data-id=n2]');await split(2,18);
  await p.click('[data-id=n4]');await p.fill('#left','2');await restore(true);
  assert.equal(await p.inputValue('#left'),'2');
  await split(2,9);await p.click('[data-id=n6]');await split(3,3);
  await p.click('[data-id=n3]');await restore();
  await snap('tree');
  await hit('isolate');assert.equal((await state()).isolated,'n3');
  await restore();await hit('undo');await change('graphic');await hit('isolate');
  assert.match(await p.innerText('.result'),/72 = 2 × 36/);
  await visit(0);await p.click('[data-id=front]');await hit('isolate');await restore();
  assert.equal((await state()).isolated,'front');await collect();
  console.log('PASS covered cards, repeated factors, split fields, undo, keyboard selection');

  p=await open(2);await hit('primes');await hit('unsure');
  const card=k=>'[data-node="'+k+'"]';
  async function connect(ids,k){
    for(const id of ids)await p.press(card(id)+' '+act('source'),'Enter');
    await hit('target',card(k));
  }
  await connect(['pick'],'divN');await connect(['divN'],'divP');
  await hit('unlink','[data-line=line2]');await hit('hint');
  assert.equal((await frame()).revision,5);
  await restore(true);
  assert.deepEqual((await state()).pending,['divP']);
  assert.equal((await state()).edges.length,1);
const fixture=path=>JSON.parse(readFileSync(new URL('../docs/'+path,import.meta.url),'utf8'));
  const visual=fixture('visual-tools/examples.json'),prior=fixture('pretest/examples.json');
  const cases=fixture('visual-tools/restore-mismatches.json');
  await p.evaluate(({visual,prior,cases})=>{
    const cp=prior.G_checkpoint,request=prior.Q_probe_request;
    const binding={active:true,scope_id:cp.scope_id,node_id:cp.node_id,handoff_id:request.handoff_id,
      edition:'chapter1-demo-v1',binding_ref:visual['open-prime-step'].binding_ref,preset:'prime-step'};
    function verifyReturn(paused,branch,mutation,stage='guide'){
      const approved=prior[branch+'_probe_result'];
      const input=structuredClone({restore:{...visual['c-return'],scene_id:paused.scene_id,
        result_ref:approved.message_id},result:approved,scene:paused});
      if(mutation)input[mutation.part][mutation.field]=mutation.value;
      const host={stage,scene:input.scene,review:prior[branch+'_review'],binding,approved,checkpoint:cp};
      const gate=new PracticeReturn({binding,checkpoint:cp,request,paused});
      const outcome=gate.accept(input,host);
      if(mutation||stage!=='guide'){
        if(outcome)throw Error('accepted stale return '+mutation?.id);
      }else{
        if(outcome?.next!==approved.next||outcome.question_ref!==approved.question_ref||
           !same(outcome.original,paused)||!!outcome.auxiliary!==(branch==='D')||gate.accept(input,host))
          throw Error('bad return '+branch);
      }
    }
    const original=progress.snapshot();
    for(const x of cases)verifyReturn(visual['c-pause'],'R',x);
    for(const branch of ['R','D','T'])verifyReturn(original,branch);
    for(const stage of ['paused','revoked','posttest','skipped'])verifyReturn(original,'R',null,stage);
    if(!same(original,progress.snapshot()))throw Error('return overwrote original');
  },{visual,prior,cases});
  console.log('PASS 3 offline return branches, duplicate, 12 mismatches and 4 inactive stages');
  await change('text');assert.equal((await frame()).revision,6);
  await connect(['qPrime','all'],'qInList');await connect(['product','qInList'],'divP');
  await hit('unlink','[data-line=line3]');await restore();
  assert.equal(await p.evaluate(()=>checks.get('line4').status),'pending');
  await snap('cards');
  await hit('undo');await change('graphic');
  await hit('alt');await p.fill('#alternative','我想换一个思路。');await restore();
  await hit('alt');assert.match(await p.inputValue('#alternative'),/换一个/);
  await hit('submit-alt');await restore(true);assert.equal((await frame()).phase,'review');
  await hit('lists');await change('text');
  await hit('unsure');await connect(['won','everyone'],'listed');
  await p.setViewportSize({width:390,height:844});await snap('mobile');
  await restore();await collect();
  console.log('PASS proof revision 5→6, pending edge, undo and alternative draft');

  const old=await open(2);await saved(old);
  await connect(['some','won'],'uncertain');await saved();
  await old.waitForFunction(()=>progress.locked);
  assert.match(await old.innerText('#dialog'),/停止写入/);
  await old.click('[data-recovery=reload]');await old.waitForLoadState();
  assert.deepEqual(await old.evaluate(()=>progress.snapshot()),await frame());
  await old.close();
  const clean=await p.evaluate(()=>progress.base);
  await p.evaluate(()=>{
    const packet=JSON.parse(progress.base);
    const data=JSON.parse(packet.data);
    data.items[0].frame.revision++;
    packet.data=JSON.stringify(data);
    localStorage.setItem(progress.key,JSON.stringify(packet));
  });
  await p.reload();assert.equal(await p.evaluate(()=>progress.locked),true);
  assert.match(await p.innerText('#dialog'),/不完整/);
  await p.evaluate(clean=>localStorage.setItem(progress.key,clean),clean);
  await p.reload();await saved();
  p.once('dialog',dialog=>dialog.accept());
  await p.click('#sessions');await p.click('#forget');
  await p.waitForFunction(()=>!progress.locked&&records.length===1&&scene.revision===0);
  await saved();
  const other=await open(1);await saved(other);
  assert.equal(await other.evaluate(()=>records.length),2);
  const fallback=await ctx.newPage();
  await fallback.addInitScript(()=>{Object.defineProperty(window,'localStorage',{get(){throw Error('disabled')}})});
  await fallback.goto(urls[0]);await fallback.click(act('yes'));
  assert.match(await fallback.innerText('#saveState'),/仅本页/);
  assert.deepEqual(errors,[]);assert.deepEqual(requests,[]);
  console.log('PASS competing tabs, corrupt frame, scoped clearing, disabled storage');
  writeFileSync(new URL('practice-frames.json',out),JSON.stringify(frames));
  writeFileSync(new URL('practice-messages.json',out),JSON.stringify(messages));
  console.log(frames.length+' scenes / '+messages.length+' messages');
}finally{await browser.close()}
