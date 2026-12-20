// Offline browser regression. All inputs are synthetic. Run from teaching-agents.
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';
const url=new URL('../docs/visual-tools/证明条件卡与推理连线.html',import.meta.url);
const out=new URL('../.runtime/',import.meta.url);
mkdirSync(out,{recursive:true});
const browser=await chromium.launch({channel:'msedge',headless:true});
const errors=[],requests=[],messages=[],snapshots=[];
const action=k=>'[data-action="'+k+'"]';
const card=id=>'[data-node="'+id+'"] ';
const source=id=>card(id)+action('source');
const target=id=>card(id)+action('target');
const remove=id=>action('unlink')+'[data-edge="'+id+'"]';
async function open(width,height,phone=false){
  const p=await browser.newPage({viewport:{width,height},isMobile:phone,hasTouch:phone,offline:true});
  p.setDefaultTimeout(4000);
  p.on('pageerror',e=>errors.push(e.message));
  p.on('request',r=>{if(!r.url().startsWith('file:'))requests.push(r.url())});
  await p.goto(url.href);
  return p;
}
async function fits(p){
  // Ports intentionally straddle the tile outline. Check the label and whole map.
  const defects=await p.evaluate(()=>[...document.querySelectorAll('body,.board,.map,.tileBtn>span:nth-child(2),.ledger,.bar,.foot,dialog[open]')]
    .filter(x=>x.scrollWidth>x.clientWidth+2).map(x=>[x.className,x.scrollWidth,x.clientWidth]));
  assert.deepEqual(defects,[]);
  assert.ok(await p.evaluate(()=>[...document.querySelectorAll('path.flow')].every(path=>path.getTotalLength()>0)));
}
async function snap(p,title){
  await p.mouse.move(0,0);
  await fits(p);
  await p.screenshot({fullPage:true,path:fileURLToPath(new URL('cards-'+title+'.png',out)),animations:'disabled'});
}
function verify(graph){
  const {visible,edges,pending}=graph;
  assert.ok(visible.length<=32 && edges.length<=48);
  assert.ok(pending.every(id=>visible.includes(id)));
  assert.equal(new Set(edges.map(e=>e.edge_id)).size,edges.length);
  assert.equal(new Set(edges.map(e=>[e.to,...e.from.slice().sort()].join('-'))).size,edges.length);
  function walk(id,path){
    assert.ok(visible.includes(id)&&!path.includes(id));
    for(const e of edges.filter(e=>e.to===id))for(const k of e.from)walk(k,[...path,id]);
  }
  for(const e of edges){
    assert.equal(new Set(e.from).size,e.from.length);
    walk(e.to,[]);
  }
  snapshots.push(graph);
}
async function validate(p){
  const {log,now}=await p.evaluate(()=>({log:records,now:board}));
  verify(now);
  for(const {scene,events} of log){
    const stack=[];
    let attempt=1;
    assert.equal(scene.revision,events.length);
    for(const [i,{act,evidence:e,prior}] of events.entries()){
      verify(prior);
      assert.equal(act.scene_id,scene.id);assert.equal(e.scene_id,scene.id);
      assert.equal(act.expected_revision,i);assert.equal(act.event_id,e.event_id);
      assert.equal(e.before,i);assert.equal(e.after,i+1);
      assert.equal(e.attempt_id,scene.id+'-try'+attempt);
      if(['link','unlink'].includes(act.op.type))stack.push(act.event_id);
      if(act.op.type==='undo')assert.equal(act.op.target_event,stack.pop());
      if(act.op.type==='reset'){stack.length=0;attempt++}
      if(['alternative','explain'].includes(act.op.type))assert.equal(e.check.status,'pending');
      messages.push(act,e);
    }
  }
}
try{
  const p=await open(1366,900);
  const click=id=>p.locator(action(id)).first().click();
  const phase=()=>p.evaluate(()=>phase());
  const last=()=>p.evaluate(()=>records.at(-1).events.at(-1));
  const rev=()=>p.evaluate(()=>scene.revision);
  const status=id=>p.evaluate(id=>checks.get(id).status,id);
  const graph=()=>p.evaluate(()=>board);
  async function connect(ids,to){
    for(const id of ids)await p.click(source(id));
    await p.click(target(to));
  }
  assert.equal(await phase(),'predict');
  assert.equal(await p.locator('.flow,.tileBtn:enabled').count(),0);
  await snap(p,'start');
  await click('predict');assert.equal(await rev(),0);
  await p.fill('#guess','我先选公告栏。');await p.press('#guess','Enter');
  await p.click(source('everyone'));
  await p.locator(source('won')+' .port').dragTo(p.locator(target('listed')));
  assert.deepEqual((await last()).act.op,{type:'link',from:['everyone','won'],to:'listed'});
  assert.equal(await status('line1'),'matched');
  await connect(['won','everyone'],'listed');
  assert.match(await p.innerText('#foot'),/已经/);assert.equal(await rev(),2);
  await click('clear');await connect(['some','won'],'absent');
  assert.equal(await status('line2'),'mismatch');
  await p.click(remove('line2'));await click('undo');
  assert.equal(await status('line2'),'mismatch');
  await p.click(remove('line2'));
  await connect(['won','some'],'uncertain');
  assert.equal(await phase(),'explain');
  await snap(p,'lists');
  await p.fill('#why','  ');await click('explain');assert.equal(await phase(),'explain');
  await p.fill('#why','小林获奖，公告栏列出全部人。校报可能选他，也可能没有。');
  await click('explain');assert.equal(await phase(),'review');
  assert.ok(await p.isDisabled(action('undo')));assert.equal(await p.locator(action('unlink')).count(),0);
  console.log('PASS lists, drag with multiple sources, duplicate rejection, unlink, undo, review');

  await click('primes');assert.equal(await phase(),'predict');
  assert.deepEqual((await graph()).pending,['divN','divP']);
  assert.equal(await p.locator('path.flow').count(),0);
  await click('unsure');
  await connect(['pick'],'divN');
  await connect(['divN'],'divP');
  assert.equal(await status('line2'),'mismatch');
  assert.match(await p.innerText('.ledger'),/3、6 和 5/);
  await p.click(remove('line2'));await click('hint');
  assert.equal((await last()).evidence.assistance.condition,'helped');
  assert.deepEqual((await graph()).pending,['divP']);
  await click('hide');
  await connect(['qPrime','all'],'qInList');
  await connect(['qInList','product'],'divP');
  assert.equal(await phase(),'explain');await snap(p,'primes');
  await p.click(remove('line3'));
  assert.equal(await status('line4'),'pending');
  assert.deepEqual((await graph()).pending,['divP']);
  assert.equal(await p.locator('path.pending').count(),2);
  await snap(p,'pending');
  await click('undo');assert.equal(await status('line4'),'matched');
  await p.click(remove('line3'));
  await connect(['all','qPrime'],'qInList');
  assert.equal(await status('line4'),'matched');
  const before=await rev();
  await connect(['divP'],'qInList');assert.match(await p.innerText('#foot'),/循环/);
  await click('clear');await connect(['divP'],'divP');assert.match(await p.innerText('#foot'),/自己/);
  await click('clear');
  await p.evaluate(()=>{link(['won'],'divP');link(['all','all'],'divP');link(['pick'],'won');unlink('fake')});
  assert.equal(await rev(),before);
  await click('reset');await click('confirm-reset');await click('unsure');
  assert.equal((await last()).evidence.assistance.condition,'helped');
  await connect(['product','all','qPrime'],'divP');
  assert.deepEqual((await graph()).pending,['divN']);
  await p.press(source('pick'),'Enter');await p.press(target('divN'),'Enter');
  assert.equal(await phase(),'explain');
  await p.fill('#why','q 是 N 的素因子，且属于列尽素数的清单，因而也整除 P。');
  await click('explain');assert.equal(await phase(),'review');
  console.log('PASS proof paths, wrong jump, hint, invalid references, stale dependencies and revalidation');
  await click('reset');await click('confirm-reset');await click('unsure');
  await connect(['pick'],'divN');await click('alt');await click('submit-alt');
  assert.match(await p.innerText('#altError'),/2400/);
  await p.fill('#alternative','甲'.repeat(2401));await click('submit-alt');
  assert.equal(await phase(),'operate');
  const alt='我想用余数另证。<em>能否换条路线？</em>';
  await p.fill('#alternative',alt);await click('submit-alt');
  assert.equal((await last()).act.op.text,alt);assert.equal((await last()).evidence.feedback,'await-review');
  assert.equal((await last()).prior.edges.length,1);assert.deepEqual((await graph()).pending,['divP']);
  assert.equal(await p.locator('.own em').count(),0);
  await click('records');assert.equal(await p.locator('dialog em').count(),0);
  assert.ok((await p.innerText('dialog')).includes(alt));await click('close');
  console.log('PASS alternative retained with graph, no automatic grade');

  const mobile=await open(390,844,true);
  const tap=k=>mobile.locator(action(k)).first().tap();
  await tap('unsure');await tap('primes');await tap('switch');await tap('unsure');
  const cdp=await mobile.context().newCDPSession(mobile);
  const a=await mobile.locator(source('pick')+' .port').boundingBox();
  const b=await mobile.locator(target('divN')).boundingBox();
  const touch=(type,r)=>cdp.send('Input.dispatchTouchEvent',{type,touchPoints:r?[{x:r.x+r.width/2,y:r.y+r.height/2}]:[]});
  await touch('touchStart',a);await touch('touchMove',b);await touch('touchEnd');
  assert.equal(await mobile.evaluate(()=>board.edges.length),1);
  await mobile.tap(source('qPrime'));await mobile.tap(source('all'));await mobile.tap(target('qInList'));
  assert.equal(await mobile.evaluate(()=>checks.get('line2').status),'matched');
  await mobile.tap(source('divN'));await mobile.tap(target('divP'));
  assert.equal(await mobile.evaluate(()=>checks.get('line3').status),'mismatch');
  await snap(mobile,'mobile');
  await mobile.tap(remove('line3'));
  await mobile.tap(source('product'));await mobile.tap(source('qInList'));await mobile.tap(target('divP'));
  assert.equal(await mobile.evaluate(()=>phase()),'explain');
  for(const width of [320,768,1024]){await mobile.setViewportSize({width,height:844});await fits(mobile)}
  await validate(p);await validate(mobile);
  writeFileSync(new URL('cards-messages.json',out),JSON.stringify(messages));
  writeFileSync(new URL('cards-states.json',out),JSON.stringify(snapshots));
  assert.deepEqual(errors,[]);assert.deepEqual(requests,[]);
  console.log('PASS mobile drag, tap, responsive layout, '+messages.length+' messages, '+snapshots.length+' states, offline');
} finally {await browser.close()}
