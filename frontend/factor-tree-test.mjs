// Offline regression for the self-contained factor-tree demo. Uses only synthetic answers.
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';

const url=new URL('../docs/visual-tools/因子分解树.html',import.meta.url);
const out=new URL('../.runtime/',import.meta.url);
mkdirSync(out,{recursive:true});
const browser=await chromium.launch({channel:'msedge',headless:true});
const errors=[], network=[], messages=[], checkedStates=[];
const sel=name=>'[data-action="'+name+'"]';
const node=id=>'[data-id="'+id+'"]';
async function page(width,height,mobile=false){
  const p=await browser.newPage({viewport:{width,height},hasTouch:mobile,isMobile:mobile,offline:true});
  p.setDefaultTimeout(4000);
  p.on('pageerror',e=>errors.push(e.message));
  p.on('request',r=>{if(!r.url().startsWith('file:'))network.push(r.url())});
  await p.goto(url.href);
  return p;
}
async function fits(p){
  assert.deepEqual(await p.evaluate(()=>[...document.querySelectorAll('body,.board,.cards,.tools,.foot,.factors,dialog[open]')]
    .filter(x=>x.scrollWidth>x.clientWidth+1).map(x=>[x.className,x.scrollWidth,x.clientWidth])),[]);
}
async function shot(p,name){
  await fits(p);
  await p.screenshot({fullPage:true,animations:'disabled',path:fileURLToPath(new URL('factor-'+name+'.png',out))});
}
function checkBoard(state,scene){
  const {nodes,active,isolated}=state;
  const map=new Map(nodes.map(n=>[n.node,n]));
  assert.equal(map.size,nodes.length);
  assert.ok(nodes.length<=25 && active.length<=13);
  assert.equal(new Set(active).size,active.length);
  assert.ok(isolated===null||active.includes(isolated));
  const visited=new Set(), below=new Set();
  function walk(id,inGroup=false){
    const n=map.get(id);
    assert.ok(n&&!visited.has(id),'missing, repeated or cyclic node');
    visited.add(id);
    if(inGroup)assert.ok(!active.includes(id),'ancestor and descendant cannot both be active');
    const included=inGroup||active.includes(id);
    if(!n.members.length){
      assert.ok(included,'missing leaf');
      below.add(id);
      return n.value;
    }
    const children=n.members.map(k=>walk(k,included));
    assert.ok(children.length>=2);
    if(children.includes('covered'))assert.equal(n.value,'covered');
    else assert.equal(children.reduce((a,b)=>a*b,1),n.value);
    return n.value;
  }
  if(scene.mode==='covered'){
    active.forEach(id=>walk(id));
    assert.equal(below.size,scene.covers+1);
    assert.equal(map.get('front').value,scene.known);
    for(let i=1;i<=scene.covers;i++)assert.equal(map.get('back'+i).value,'covered');
    assert.ok(isolated===null||isolated==='front');
  }else{
    assert.equal(walk(nodes[0].node),scene.n);
    assert.equal(active.reduce((v,id)=>v*map.get(id).value,1),scene.n);
  }
  assert.equal(visited.size,map.size);
  checkedStates.push(state);
}
async function validate(p){
  const {log,now}=await p.evaluate(()=>({log:records,now:board}));
  checkBoard(now,log.at(-1).scene);
  for(const {scene,events} of log){
    const reversible=[];
    let attempt=1;
    assert.equal(scene.revision,events.length);
    for(const [i,{act,evidence:e,prior}] of events.entries()){
      checkBoard(prior,scene);
      assert.equal(e.scene_id,scene.id);
      assert.equal(act.scene_id,scene.id);
      assert.equal(act.expected_revision,i);
      assert.equal(e.event_id,act.event_id);
      assert.equal(e.attempt_id,scene.id+'-try'+attempt);
      assert.equal(e.before,i); assert.equal(e.after,i+1);
      if(['split','regroup','isolate'].includes(act.op.type))reversible.push(act.event_id);
      if(act.op.type==='undo')assert.equal(act.op.target_event,reversible.pop());
      if(act.op.type==='reset')attempt++;
      if(['explain','reset'].includes(act.op.type))reversible.length=0;
      if(scene.mode==='covered')assert.notEqual(e.check.type,'product');
      messages.push(act,e);
    }
  }
}
try{
  const p=await page(1366,850);
  const click=name=>p.locator(sel(name)).first().click();
  const pick=id=>p.locator(node(id)).click();
  const last=()=>p.evaluate(()=>records.at(-1).events.at(-1));
  const board=()=>p.evaluate(()=>board);
  const phase=()=>p.evaluate(()=>phase());
  const text=where=>p.locator(where).innerText();
  const split=async(a,b)=>{
    await p.fill('#left',String(a));await p.fill('#right',String(b));await click('split');
  };
  async function number(n,goal='prime'){
    await click('settings');await click('config-number');
    await p.fill('#n',String(n));await p.selectOption('#goal',goal);await click('start');
    await click('unsure');
  }
  async function explain(why){
    await p.fill('#why',why);await click('explain');
    assert.equal(await phase(),'review');
    assert.equal((await last()).evidence.check.status,'pending');
    assert.ok(await p.isDisabled(sel('undo')));
  }
  assert.equal(await phase(),'predict');
  assert.equal(await p.locator(sel('select')).count(),0);
  assert.equal(await p.locator('.back').count(),3);
  assert.match(await text('#foot'),/盖着的三个数/);
  await shot(p,'cards');
  await click('predict');assert.equal((await p.evaluate(()=>scene.revision)),0);
  await p.fill('#guess','我想先把盖牌放在一起。');await p.press('#guess','Enter');
  await pick('back1');await click('isolate');
  assert.equal((await last()).evidence.feedback,'retry');assert.equal((await board()).isolated,null);
  await click('undo');await click('clear');
  await pick('back1');await pick('back2');await pick('back3');await click('regroup');
  assert.deepEqual((await board()).active,['front','n1']);
  assert.equal((await board()).nodes[0].value,'covered');
  await pick('front');await click('isolate');
  assert.equal(await phase(),'explain');
  assert.match(await text('.result'),/11 × \(x₁ × x₂ × x₃\)/);
  assert.ok(await p.evaluate(()=>document.querySelector('#why').clientWidth>document.querySelector('#foot').clientWidth*.9));
  await shot(p,'group');
  await click('explain');assert.equal(await phase(),'explain');
  await p.fill('#why','甲'.repeat(2401));await click('explain');assert.equal(await phase(),'explain');
  await p.fill('#why','保留草稿');await click('hint');await click('hide');
  assert.equal(await p.inputValue('#why'),'保留草稿');
  await explain('<em>其余三数是正整数，乘积也是整数。</em>');
  assert.equal(await p.locator('.own em').count(),0);
  assert.equal((await last()).evidence.assistance.condition,'helped');
  await click('reset');await click('confirm-reset');await click('unsure');
  assert.equal((await last()).evidence.assistance.condition,'helped');
  await click('records');assert.match(await text('dialog'),/其余三数/);
  assert.equal(await p.locator('dialog em').count(),0);await click('close');
  await pick('front');await pick('back2');await click('regroup');
  assert.equal((await board()).nodes[0].value,'covered');
  await click('undo');await click('clear');await pick('front');await click('isolate');
  assert.equal(await phase(),'explain');
  console.log('PASS hidden cards / unknowns / reset and help / pending explanation');

  await click('number');
  await p.fill('#n','10000');await click('start');assert.match(await text('#invalid'),/9999/);
  await p.fill('#n','210');await click('start');await click('unsure');
  const original=await board();
  await split('1.5','140');assert.equal(await p.evaluate(()=>scene.revision),1);
  await split(10,20);
  assert.deepEqual(await board(),original);
  assert.equal((await last()).evidence.check.chosen_product,200);
  assert.equal((await last()).evidence.check.status,'mismatch');
  assert.equal(await p.inputValue('#right'),'20');
  await split(1,210);assert.deepEqual(await board(),original);assert.match(await text('#foot'),/没有拆小/);
  await split(7,30);
  await pick('n2');await click('isolate');
  assert.equal((await last()).evidence.feedback,'retry');
  assert.equal((await board()).isolated,null);
  await click('clear');await pick('n1');await click('isolate');
  assert.match(await text('.result'),/210 = 7 × 30/);
  await click('undo');await click('clear');
  await pick('n2');await split(5,6);await pick('n4');await split(2,3);
  assert.deepEqual((await board()).active,['n1','n3','n5','n6']);
  assert.equal(await p.locator('button.prime').count(),4);
  await pick('n1');await shot(p,'tree');
  await click('clear');
  await pick('n3');await pick('n5');await pick('n6');
  assert.match(await text('#foot'),/选中乘积为 30/);
  await click('regroup');assert.equal((await board()).active.length,2);
  await pick('n1');await click('isolate');assert.match(await text('.result'),/210 = 7 × 30/);
  await click('undo');await click('clear');await pick('n7');await split(10,3);
  checkBoard(await board(),{mode:'number',n:210});
  await click('undo');await click('undo');
  assert.equal((await board()).active.length,4);
  await click('clear');await pick('n1');await pick('n6');await click('regroup');
  checkBoard(await board(),{mode:'number',n:210});
  assert.ok((await board()).nodes.some(n=>n.value===21));
  await click('undo');await click('clear');
  await pick('n1');await click('isolate');await explain('余下三个素因子的乘积是正整数，所以 7 整除 210。');
  console.log('PASS 210 / retry / partial factorization / cross-branch regroup / undo');

  await number(210);
  await split(14,15);
  await pick('n1');await split(2,7);
  await pick('n2');await split(3,5);
  await pick('n3');await pick('n5');await pick('n6');
  assert.match(await text('#foot'),/30 × 7 = 210/);
  await p.mouse.move(0,0);
  await shot(p,'selection');
  await click('regroup');await pick('n4');await click('isolate');
  assert.match(await text('.result'),/210 = 7 × 30/);
  await shot(p,'regrouped');

  await number(72,'full');await split(2,36);await pick('n1');await click('isolate');
  assert.match(await text('#foot'),/先完成分解/);
  await click('clear');await pick('n2');await split(2,18);await pick('n4');await split(2,9);await pick('n6');await split(3,3);
  assert.equal(await p.locator('button[aria-label^="选择 2（第"]').count(),3);
  await pick('n3');await click('isolate');
  assert.match(await text('.result'),/72 = 2 × 36/);
  assert.match(await text('.result'),/第 2 个/);
  await click('undo');await click('clear');
  await p.evaluate(()=>{
    const version=scene.revision;
    regroup(['n1','n1']);regroup(['n1','root']);isolate('root');split('root','2','36');
    if(scene.revision!==version)throw Error('invalid operation mutated the tree');
  });
  await number(13);assert.equal(await p.locator('#left').count(),0);
  await pick('root');await click('isolate');assert.match(await text('.result'),/13 = 13 × 1/);
  await number(1);assert.equal(await phase(),'explain');assert.equal(await p.locator(sel('split')).count(),0);
  await explain('1 没有素因子。');
  await number(36,'any');await split(6,6);await pick('n2');await click('isolate');
  assert.match(await text('.result'),/36 = 6 × 6/);
  console.log('PASS repeated instances / invalid node references / prime / unit / any factor');

  await number(8192);
  const result=await p.evaluate(()=>{
    let m=8192;
    while(m>2){
      const id=active().at(-1);
      split(id,'2',String(m/2));
      m/=2;
    }
    render();
    return {nodes:board.nodes.length,leaves:active().length};
  });
  assert.deepEqual(result,{nodes:25,leaves:13});
  await fits(p);
  await p.evaluate(()=>{choose([...active()]);render()});
  assert.match(await text('#foot'),/正好是原数/);
  await click('regroup');
  assert.equal((await last()).evidence.check.chosen_product,8192);
  assert.equal((await board()).active.length,1);
  await click('undo');
  assert.equal((await board()).nodes.length,25);
  const count=await p.evaluate(()=>{
    // Compare the arithmetic node classification to an independently built sieve.
    const composite=new Uint8Array(10000);composite[1]=1;
    for(let k=2;k<=99;k++)for(let v=k*k;v<=9999;v+=k)composite[v]=1;
    for(let v=1;v<=9999;v++)if(prime(v)===Boolean(composite[v]))throw Error('bad prime flag '+v);
    return 9999;
  });
  console.log('PASS '+count+' node classifications / 13 leaves / full regroup and undo');

  const phone=await page(390,844,true);
  const tap=name=>phone.locator(sel(name)).first().tap();
  await shot(phone,'mobile-cards');
  await tap('unsure');
  for(const id of ['back1','back2','back3'])await phone.tap(node(id));
  await tap('regroup');await phone.tap(node('front'));await tap('isolate');
  await fits(phone);
  await tap('settings');
  for(const [k,v] of [['known',1],['covers',9]]){
    await phone.fill('#'+k,String(v));await tap('start');assert.ok((await phone.innerText('#invalid')).length>0);
    await phone.fill('#'+k,k==='known'?'9999':'8');
  }
  await tap('start');await tap('unsure');
  assert.equal(await phone.locator('.back').count(),8);
  await phone.setViewportSize({width:320,height:700});await fits(phone);
  await tap('number');await fits(phone);await tap('start');await tap('unsure');
  async function phoneSplit(x,y){
    await phone.fill('#left',String(x));await phone.fill('#right',String(y));await tap('split');
  }
  await phoneSplit(7,30);await phone.tap(node('n2'));await phoneSplit(5,6);
  await phone.tap(node('n4'));await phoneSplit(2,3);
  await fits(phone);await phone.setViewportSize({width:390,height:844});
  await phone.tap(node('n1'));await shot(phone,'mobile-tree');await tap('isolate');
  assert.match(await phone.innerText('.result'),/210 = 7 × 30/);
  await shot(phone,'mobile-explain');
  await phone.fill('#why','7 以外的因子的积为 30。');await tap('explain');
  await phone.setViewportSize({width:768,height:1024});await fits(phone);
  console.log('PASS mobile touch / custom 8 covers / 320, 390 and 768 pixel layouts');

  await validate(p);await validate(phone);
  writeFileSync(new URL('factor-messages.json',out),JSON.stringify(messages));
  writeFileSync(new URL('factor-states.json',out),JSON.stringify(checkedStates));
  assert.deepEqual(errors,[]);assert.deepEqual(network,[]);
  console.log('PASS '+messages.length+' messages, '+checkedStates.length+' states, no page errors or network requests');
} finally {
  await browser.close();
}
