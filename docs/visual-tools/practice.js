/* 本机练习。共享存储事务、场景校验、视图切换和断点选择，不连接课堂服务。 */
'use strict';
function demand(condition){
  if(!condition) throw new Error('练习状态不一致');
}
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
const between=(x,min,max)=>Number.isInteger(x)&&x>=min&&x<=max;
const strings=(...values)=>values.every(x=>typeof x==='string');
const safeText=s=>typeof s==='string'&&s.trim()&&Array.from(s).length<=2400;
class PracticeSession {
  constructor(adapter){
    this.a=adapter;
    this.storageEdition=adapter.storageEdition??1;
    this.key='proof-studio.local.v1:'+location.pathname+':'+adapter.tool;
    this.busy=false;
    this.layout='graphic';
    this.status='本机自动保存';
    this.current=null;
    this.restoring=false;
    this.version=0;
    this.locked=false;
    this.offline=false;
    this.base=null;
  }
  get text(){return this.layout==='text'}
  begin(){
    this.current=records.at(-1);
    this.current.initialView=this.layout;
    this.current.moves=[];
    this.current.params=this.a.params();
  }
  log(data){
    data.gestures=this.current.moves;
    this.current.moves=[];
    this.current.events.push(data);
  }
  switchView(layout){
    demand(['text','graphic'].includes(layout)&&layout!==this.layout);
    this.layout=layout;
    record({type:'set-view',layout},undefined,'recorded',this.text?'文字操作':'图形操作');
  }
  snapshot(){
    const localPhase=phase();
    const recent=this.current.events.at(-1);
    const step=['predict','review','explain'].includes(localPhase)?localPhase:'operate';
    return {v:'visual/1',kind:'scene',tool:this.a.tool,scene_id:scene.id,
      revision:scene.revision,phase:step,layout:this.layout,preset:this.a.preset(),
      edition:'chapter1-demo-v1',attempt_id:scene.id+'-try'+scene.attempt,
      round:recent?.evidence.round||this.a.round?.()||'practice',
      event_ref:recent?.act.event_id||null,state:this.a.state()};
  }
  pack(){
    const entry=this.current;
    entry.restore=this.a.capture();
    entry.saved={params:entry.params,initialView:entry.initialView,
      events:entry.events.map(({act,evidence,gestures,extra})=>({act,evidence,gestures,extra})),
      moves:entry.moves,frame:this.snapshot(),help:[...scene.helps],ui:this.a.ui()};
    return JSON.stringify({tool:this.a.tool,edition:this.storageEdition,index:records.indexOf(entry),items:records.map(r=>r.saved)});
  }
  replay(e){
    const {act,evidence,gestures,extra}=e,op=act.op;
    demand(act.scene_id===scene.id&&act.expected_revision===scene.revision);
    this.gestures(gestures);
    if('text' in op)demand(safeText(op.text));
    const before=scene.revision;
    if(op.type==='set-view')this.switchView(op.layout);
    else if(op.type==='reset'){
      record({type:'reset'}); scene.attempt++; this.a.reset();
    }else if(op.type==='undo')undo();
    else if(op.type==='ask-hint'){
      demand(phase()!=='review');
      this.a.hint();
    }else{
      demand(phase()!=='review'&&(op.type==='predict')===(phase()==='predict'));
      this.a.replay(op,extra);
    }
    const result=this.current.events.at(-1);
    demand(scene.revision===before+1&&same(result.act,act)&&same(result.evidence,evidence));
  }
  gestures(items){
    demand(Array.isArray(items));
    for(const item of items)this.a.gesture(item);
  }
  select(index){
    this.current=records[index];
    scene=this.current.scene;
    this.layout=this.current.saved.frame.layout;
    this.current.restore();
  }
  load(value){
    const data=JSON.parse(value);
    demand(data.tool===this.a.tool&&between(data.index,0,data.items.length-1));
    const upgrade=data.edition!==this.storageEdition;
    demand(!upgrade||typeof this.a.upgradeItem==='function');
    this.restoring=true;
    try{
      for(const item of data.items){
        demand(['text','graphic'].includes(item.initialView));
        this.layout=item.initialView;
        this.a.open(item.params);
        demand(same(item.params,this.current.params));
        // Update the parsed copy only. Every event and frame must still pass replay before saving.
        if(upgrade)this.a.upgradeItem(data.edition,item);
        for(const event of item.events)this.replay(event);
        this.gestures(item.moves);
        demand(same(this.snapshot(),item.frame)&&same(scene.helps,item.help));
        this.a.fill(item.ui);
        this.current.restore=this.a.capture();
        this.current.saved=item;
      }
      this.select(data.index);
    }finally{this.restoring=false}
  }
  init(){
    document.querySelector('.lead').insertAdjacentHTML('afterend',
      '<div class="practiceBar"><div class="viewToggle"><button id="graphic">图形操作</button><button id="text">文字操作</button></div>'+
      '<div class="saveBox"><span id="saveState" role="status"></span><button id="sessions">练习进度</button></div></div>');
    for(const layout of ['graphic','text'])$(layout).onclick=()=>{
      if(this.layout===layout||this.locked)return;
      this.switchView(layout);render();
      $(layout).focus({preventScroll:true});
    };
    $('sessions').onclick=()=>this.menu();
    try{
      if(!navigator.locks)throw new Error('no locks');
      this.base=localStorage.getItem(this.key);
    }catch{this.unavailable()}
    if(this.base!==null){
      try{
        const packet=JSON.parse(this.base);
        demand(between(packet.version,1,Number.MAX_SAFE_INTEGER)&&typeof packet.data==='string');
        this.version=packet.version;
        this.load(packet.data);
        this.last=packet.data;
        this.status='已恢复 · 本机保存';
        render();
      }catch{
        records.length=0;this.current=null;this.layout='graphic';
        this.locked=true;this.a.start();
        this.block('未能核对原进度','记录不完整或与本版不兼容。已停止写入，保留原记录。',true);
      }
    }else this.a.start();
    document.addEventListener('input',e=>{
      if(e.target.closest('main')||e.target.id==='alternative')this.persist();
    });
    window.addEventListener('storage',e=>{
      if(!this.offline && (e.key===this.key||e.key===null))this.checkFresh();
    });
    window.addEventListener('pageshow',()=>this.checkFresh());
    document.addEventListener('visibilitychange',()=>{
      if(!document.hidden)this.checkFresh();
    });
    for(const type of ['click','keydown','beforeinput','pointerdown','pointerup']){
      document.addEventListener(type,e=>{
        if(e.target.closest?.('#dialog [data-recovery]'))return;
        if(!this.checkFresh()){
          e.stopImmediatePropagation();
          if(e.cancelable)e.preventDefault();
        }
      },true);
    }
  }
  checkFresh(){
    if(this.locked)return false;
    if(this.offline)return true;
    try{
      if(localStorage.getItem(this.key)!==this.base){
        this.stale();return false;
      }
    }catch{this.unavailable()}
    return true;
  }
  unavailable(){
    this.offline=true;
    this.status='仅本页有效 · 无法保存到本机';
    this.paint();
  }
  stale(){
    if(this.locked)return;
    this.block('已有更新的练习进度','另一个页面已修改或清除了这项练习。当前页面已停止写入，请载入最新进度。');
  }
  block(title,text,corrupt=false){
    this.locked=true;
    this.status='已停止保存';
    this.paint();
    const dialog=$('dialog');
    if(dialog.open)dialog.close();
    modal(title,'<p>'+text+'</p><div class="end">'+
      (corrupt?'<button data-recovery="delete">清除此工具的损坏记录</button>':'')+
      '<button class="primary" data-recovery="reload">载入最新进度</button></div>');
    dialog.querySelector('[data-action="close"]').remove();
    dialog.oncancel=e=>e.preventDefault();
    dialog.querySelector('[data-recovery="reload"]').onclick=()=>location.reload();
    if(corrupt)dialog.querySelector('[data-recovery="delete"]').onclick=()=>this.clear();
  }
  paint(){
    $('saveState').textContent=this.status;
    for(const id of ['text','graphic'])$(id).setAttribute('aria-pressed',String(this.layout===id));
    document.body.classList.toggle('inText',this.text);
  }
  persist(){
    if(this.restoring||this.locked)return;
    this.paint();
    const data=this.pack();
    if(this.offline||data===this.last)return;
    this.last=data;
    this.status='正在保存…';this.paint();
    if(this.busy)return;
    this.busy=true;
    // The lock covers the compare and write. Draft-only edits advance the
    // storage version, without manufacturing classroom evidence revisions.
    navigator.locks.request(this.key,()=>{
      this.busy=false;
      if(!this.checkFresh()||this.offline)return;
      const next=JSON.stringify({version:this.version+1,data:this.last});
      localStorage.setItem(this.key,next);
      this.base=next;this.version++;
      this.status='已保存到本机';this.paint();
    }).catch(()=>this.unavailable());
  }
  menu(){
    const list=records.map((item,i)=>{
      const label=esc(this.a.title(item.scene));
      const stage={predict:'预测',operate:'操作',explain:'解释',review:'已提交'}[item.saved.frame.phase];
      const detail='第 '+item.scene.attempt+' 次 · '+stage+' · '+item.scene.revision+' 条记录';
      return '<div class="savedRow"><div><strong>第 '+(i+1)+' 题　'+label+'</strong><p class="caption">'+detail+'</p></div>'+
        (this.current===item?'<strong>当前题</strong>':'<button class="subtle" data-visit="'+i+'">返回此题</button>')+'</div>';
    }).reverse().join('');
    modal('练习进度','<p class="caption">'+(this.offline?'当前浏览器无法保存。刷新或关闭后练习会丢失。':
      '此工具的作答和草稿保存在当前浏览器。共用设备上请在练习后清除记录。')+'</p>'+list+
      '<div class="end"><button id="forget">清除此工具的记录</button><button class="primary" id="done">继续练习</button></div>');
    $('done').onclick=()=>$('dialog').close();
    $('forget').onclick=()=>this.clear();
    for(const button of $('dialog').querySelectorAll('[data-visit]')){
      button.onclick=()=>{
        $('dialog').close();this.select(Number(button.dataset.visit));render();
        $('tools').scrollIntoView({block:'nearest'});
      };
    }
  }
  clear(){
    if(!confirm('确定清除此工具在本浏览器的全部题目、草稿和操作记录吗？无法撤销。'))return;
    if(this.offline&&this.base===null){location.reload();return}
    this.locked=true;
    navigator.locks.request(this.key,()=>{
      if(localStorage.getItem(this.key)===this.base)localStorage.removeItem(this.key);
      location.reload();
    }).catch(()=>this.block('清除失败','本地存储不可用。请检查浏览器设置后重试。'));
  }
}

// Offline guide boundary. The surrounding host owns the approved request,
// checkpoint and latest decision. A return never supplies a replacement graph.
class PracticeReturn {
  constructor({binding,checkpoint,request,paused}){
    this.anchor=structuredClone({binding,checkpoint,request,paused});
    this.consumed=false;
  }
  accept({restore,result},{scene:live,stage,binding,review,approved,checkpoint:current}){
    const {checkpoint:cp,request:q,paused}=this.anchor;
    if(this.consumed||stage!=='guide'||!same(live,paused)||!same(cp,current)||
      !same(this.anchor.binding,binding)||!same(approved,result))return null;
    if(!binding.active||cp.stage!=='guide'||q.stage!=='guide'||cp.activity_id!==live.tool||
      cp.scope_id!==binding.scope_id||cp.node_id!==binding.node_id||live.edition!==binding.edition||
      binding.preset!==live.preset||q.handoff_id!==binding.handoff_id||
      q.guide_task_id!==cp.guide_task_id||live.phase!=='operate')return null;
    if(restore.v!=='visual/1'||restore.kind!=='restore'||restore.binding_ref!==binding.binding_ref||
      restore.scene_id!==live.scene_id||restore.scene_revision!==live.revision||
      restore.result_ref!==result.message_id||result.kind!=='probe_result'||result.v!=='pretest/1'||
      result.stage!=='guide'||result.request_id!==q.message_id||result.issue_id!==q.issue_id||
      review.action!=='accept'||review.review_id!==result.review_id||
      ![result,review,q].every(x=>x.scope_id===cp.scope_id)||
      ![restore,result,q].every(x=>x.checkpoint_id===cp.checkpoint_id&&
        x.checkpoint_revision===cp.checkpoint_revision))return null;
    const routes={resume:['condition-cards','follow-list'],support:['grouping','follow-groups'],
      uncertain:['neutral-explain','follow-own']};
    if(live.preset!=='prime-step'||!same(routes[result.next],[result.activity_id,result.question_ref]))return null;
    this.consumed=true;
    return {original:structuredClone(live),next:result.next,question_ref:result.question_ref,
      auxiliary:result.next==='support'?{tool:'grouping',preset:'remainder-4'}:null};
  }
}
