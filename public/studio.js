import {demo,topic,readSlides,outline} from './course.js'
import {art} from './art.js'
const $=s=>document.querySelector(s), root=$('#studio'),h=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const css=document.createElement('link');css.rel='stylesheet';css.href='/style.css';document.head.append(css)
const roles=['学生','老师','开发者'],routes=['student','teacher','developer'],labels=['知识前测','证明导学','知识后测'],num=i=>String(i+1).padStart(2,'0')
const id=localStorage.proofID||=crypto.randomUUID(), nickname=()=>localStorage.nickname||'同学 '+id.slice(0,4)
let role,version='demo',course,state,live,review,model,view,tab=0,T,draft,selected=0,settings,open=false,busy=false,saveQueue=Promise.resolve(),noteTimer,preview=false
const btn=(txt,act,cl='',disabled=false)=>'<button class="'+cl+'" data-a="'+h(act)+'" '+(disabled?'disabled':'')+'>'+txt+'</button>'
const field=(label,key,value,type='text',placeholder='')=>'<label>'+label+(type==='area'?'<textarea rows="3"':'<input type="'+type+'" value="'+h(value)+'"')+' data-field="'+key+'" placeholder="'+h(placeholder)+'">'+(type==='area'?h(value)+'</textarea>':'')+'</label>'
const check=(txt,key,v)=>'<label class="check"><input type="checkbox" data-field="'+key+'" '+(v?'checked':'')+'>'+txt+'</label>'
const tag=(txt,c='')=>'<span class="tag '+c+'">'+h(txt)+'</span>', val=k=>$('[data-field="'+k+'"]')?.value.trim()
function toast(msg){let el=$('#note')||document.createElement('div');($('#popup[open]')||document.body).appendChild(el);el.id='note';el.textContent=msg;el.hidden=false;clearTimeout(noteTimer);noteTimer=setTimeout(()=>el.hidden=true,3800)}
async function api(op,data,person=id,v=version){
 const res=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op,data,id:person,version:v,token:sessionStorage.admin})})
 if(res.status>=500)throw Error('服务器暂时不可用，请稍后重试')
 const r=await res.json();if(r.error)throw Error(r.error);return r
}
async function hash(s){return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode('proof-role-v1/'+s))),n=>n.toString(16).padStart(2,'0')).join('')}
function header(extra=''){
return '<header><div class="bar"><a href="#" class="brand"><img width="37" height="37" src="/favicon.svg" alt="">证理 <span>证明导学智能体</span></a><div class="row">'+extra+(role>=0?'<a class="back" href="#">⇄　切换身份</a>':'<span class="status"><i></i>课堂服务在线</span>')+'</div></div></header>'}
function home(online=true){
 root.innerHTML='<div class="home">'+header().replace('课堂服务在线',online?'课堂服务在线':'连接暂不可用')+'<div class="landing"><div class="intro"><div class="over">PROOF STUDIO</div><h1>选择你的身份</h1><p>进入对应的工作空间，开启证明课堂</p></div><div class="cards">'+roles.map((name,i)=>'<a class="role r'+i+'" href="#'+routes[i]+'"><div class="picture">'+art(i)+'</div><div class="desc"><h2>'+name+'</h2><p>'+['跟随导学步骤，练习数学证明','编排课程，跟踪学习进度与反馈','配置 AI 模型，管理服务接口'][i]+'</p><div class="go">进入'+['学习空间','教学空间','开发者控制台'][i]+'<b>→</b></div></div></a>').join('')+'</div><div class="foot">信息安全数学基础　 /　 证明导学课堂</div></div></div>'
}
function dialog(title,body){$('#popup')?.remove();const el=document.body.appendChild(document.createElement('dialog'));el.id='popup';el.innerHTML='<div class="spread"><h2>'+h(title)+'</h2>'+btn('×','close','text x')+'</div>'+body;el.showModal()}
function close(){$('#popup')?.remove()}
async function route(){
 close();open=false;preview=false;tab=0;selected=0;role=routes.indexOf(location.hash.slice(1));const r=role
 if(role<0)home()
 else root.innerHTML=header()+'<div class="empty">正在打开'+roles[role]+'端…</div>'
 try{
 await saveQueue
 const a=await api('init')
 if(role!==r)return
 version=a.active;course=a.lesson||demo;model=a.chat;live=a.live;review=a.review
 if(role<0)return
 if(role>0&&a.locked){root.innerHTML=header()+'<section class="box narrow"><h2>管理端已锁定</h2>'+field('管理口令','password','','password')+btn('解锁'+roles[role]+'端','unlock','primary')+'</section>';return}
 if(role===0){
 state=a.student||{name:nickname(),at:0,step:0,answers:{},skipped:[],goals:[],start:Date.now()}
 state.name=nickname();view=state.at;student()
 }else if(role===1){await teacherData();draft=T.draft||structuredClone(course);teacher()}
 else{settings=await api('settings');developer()}
 }catch(e){if(role<0)home(false);else root.innerHTML=header()+'<div class="empty">'+h(e.message)+' '+btn('重试','retry')+'</div>'}
}
const stage=(n,len)=>n===0?'导入与目标':n>3*len?'课堂总结':labels[(n-1)%3]
const index=n=>Math.floor((n-1)/3)
const finish=()=>course.topics.length*3+1
function save(){
 const snapshot=structuredClone(state),v=version
 localStorage.nickname=state.name
 saveQueue=saveQueue.catch(()=>{}).then(()=>api('progress',snapshot,id,v))
 return saveQueue
}
function blocked(n){
 if(live.pause)return '老师已暂停课堂，可继续向助教提问。'
 if(n>0&&n<finish()){
 if(live.hold===index(n))return '该知识点已暂停，请等老师恢复。'
 if(live.sync&&index(n)>(live.released||0))return '上一知识点已完成。全班同步中，请等待老师开放本轮。'
 }
 return ''
}
function cacheKey(n=view){return 'draft-'+version+'-'+n}
function keep(){
 if(role!==0||view!==state.at||!$('#deck')||state.done)return
 localStorage[cacheKey()]=JSON.stringify({choice:$('input[name=option]:checked')?.value,reason:val('reason'),reflection:val('reflection'),personal:val('personal'),goals:[...document.querySelectorAll('[data-goal]:checked')].map(e=>+e.dataset.goal)})
}
function student(){
 const len=course.topics.length, end=finish(),i=index(view),t=course.topics[i],part=(view-1)%3,past=view<state.at,disabled=!!blocked(view),showGoal=view===0,temp=JSON.parse(localStorage[cacheKey()]||'{}')
 let body='',actions='',title=t?.title||course.title
 const trail=['导入与目标',...labels,'课堂总结'].map((x,k)=>'<span class="'+(stage(view,len)===x?'here':'')+'">'+x+'</span>').join('<b>›</b>')
 if(showGoal){
 body='<div class="spread"><h2>本节学习目标</h2>'+tag(len+' 个知识点 · '+(Number(course.minutes)+(live.extra||0))+' 分钟')+'</div><p>'+(version==='demo'?'一张清单能列完所有素数吗？':'按顺序完成各知识点的前测、导学与后测。')+'勾选你想重点掌握的内容。</p>'+course.topics.map((x,k)=>'<label class="goal"><b>'+num(k)+'</b><span><strong>'+h(x.title)+'</strong><small>'+h(x.goal)+'</small></span><span class="ref">'+h(x.page)+(x.page==='自编'?'':' 页')+'</span><input aria-label="重点学习" type="checkbox" data-goal="'+k+'" '+((temp.goals||state.goals).includes(k)?'checked ':'')+(past?'disabled':'')+'></label>').join('')+field('我的学习目标','personal',temp.personal||state.personal||'','text','选填，例如能独立写出反证法的关键步骤')
 actions=btn('确认目标，开始前测　→','next','primary')
 }else if(view===end){
 body='<h2>'+(state.done?'本节学习已完成':'回顾本节学习')+'</h2><p>'+h(state.personal||'对照前后测，回顾每一个知识点的推理过程。')+'</p>'+course.topics.map((x,k)=>'<div class="goal"><b>'+num(k)+'</b><span><strong>'+h(x.title)+'</strong><small>前测 '+result(state.answers[3*k+1])+'　·　'+(state.skipped.includes(k)?'已跳过导学':'导学完成')+'　·　后测 '+result(state.answers[3*k+3])+'</small></span>'+btn('回看证明','jump:'+ (k*3+2))+'</div>').join('')+field('课堂反思','reflection',temp.reflection||state.reflection||'','area','哪一步最关键？还有什么问题需要老师帮助？')
 if(review.comment||review.score!=null)body+='<div class="callout">教师反馈　'+h(review.score??'待评')+'　'+h(review.comment)+'</div>'
 actions=state.done?tag('已提交总结','green'):btn('提交总结　✓','complete','primary')
 }else if(part===1){
 let n=past?t.steps.length:state.step+1
 body='<div class="spread"><h2>逐步推理</h2>'+tag('第 '+n+' / '+t.steps.length+' 步')+'</div><div class="source">'+h(t.source)+'</div>'+t.steps.slice(0,n).map((s,k)=>'<div class="proof"><b>'+num(k)+'</b><div>'+h(s)+'</div></div>').join('')+'<details><summary>查看思路提示</summary><p>'+h(t.hint)+'</p></details>'
 actions=(course.skip?btn('跳过导学','skip','text'):'')+btn(n<t.steps.length?'理解了，下一步　→':'完成导学，进入后测　→','next','primary')
 }else{
 const a=state.answers[view],q=part===0?t.pre:t.post
 body=tag(q.options?'单选题':'简答题')+'<h2 class="question">'+h(q.q)+'</h2>'+(q.options?q.options.map((o,k)=>'<label class="option"><input type="radio" name="option" value="'+k+'" '+((a?.value??Number(temp.choice))===k?'checked ':'')+(past?'disabled':'')+'><b>'+String.fromCharCode(65+k)+'</b>'+h(o)+'</label>').join(''):'')+field(q.options?'推理依据（选填）':'你的回答','reason',a?.reason??temp.reason??'','area','写下你的思考过程…')
 if(past)body+='<div class="callout">'+result(a)+'　'+h(q.why)+'</div>'
 actions=btn(part===0?'提交前测，进入导学　→':i===len-1?'提交后测，进入全课总结　→':'提交后测，进入下一知识点　→','next','primary')
 }
 if(past)actions=btn('下一阶段　→','forward','primary')+(view+1<state.at?btn('回到当前进度','current'):'')
 if(!past&&live.sync&&blocked(view)&&i>(live.released||0)){
 body='<h2>等待进入「'+h(t.title)+'」</h2><p>上一轮的回答已保存，可以回看前面的推理过程。</p>';actions=tag('等待老师放行')
 }
 const notice=[blocked(state.at),live.notice,review.message].filter(Boolean).map(h).join('　')
 root.innerHTML=header(btn(h(state.name),'name','text'))+'<div class="wrap student"><div class="spread top"><div class="crumb">'+h(t?course.title:'信息安全数学基础')+'</div>'+btn('学习目录　☷','outline')+'</div><div class="meter"><div style="width:'+100*(state.done?1:state.at/(end+1))+'%"></div></div><div class="spread"><h1>'+(t?'<em>'+num(i)+' / '+num(len-1)+'</em> ':'')+h(title)+'</h1><nav class="trail">'+trail+'</nav></div><div id="notice" class="'+(notice?'callout':'')+'">'+notice+'</div><div class="scene"><section id="deck" class="box">'+(t?'<div class="crumb">'+stage(view,len)+'　 /　 '+h(t.goal)+'</div>':'')+body+'<div class="actions">'+btn('←　上一阶段','previous','',!view)+'<div class="row">'+actions+'</div></div></section></div></div><aside id="helper"></aside>'
 if(past||state.done)document.querySelectorAll('#deck textarea,#deck input').forEach(x=>x.disabled=true)
 if(disabled&&!past)document.querySelectorAll('#deck .actions .row button').forEach(x=>x.disabled=true)
 helper()
}
function result(a){return !a?'未作答':a.ok===undefined?'待复核':a.ok?'正确':'需巩固'}
async function flip(n){
 if(view===state.at&&n<view)keep()
 const old=$('#deck'),d=n<view?1:-1,ms=matchMedia('(prefers-reduced-motion: reduce)').matches?0:235
 const frame=a=>({transform:'rotateY('+a+'deg)',opacity:a?.35:1})
 if(ms)await old.animate([frame(0),frame(d*88)],{duration:ms,easing:'ease-in',fill:'forwards'}).finished
 view=n;student();window.scrollTo(0,0)
 if(ms)await $('#deck').animate([frame(-d*88),frame(0)],{duration:ms,easing:'ease-out'}).finished
}
async function progress(action){
 if(view!==state.at||state.done||blocked(view))return
 const last=structuredClone(state),t=course.topics[index(view)],p=(view-1)%3
 let next=view+1,msg=''
 if(!view){state.personal=val('personal');state.goals=[...document.querySelectorAll('[data-goal]:checked')].map(e=>+e.dataset.goal)}
 else if(view===finish()){if(!val('reflection'))return toast('请先写下本节课的反思');state.reflection=val('reflection');state.done=true;next=view;msg='课堂总结已提交'}
 else if(p===1){
 if(action==='skip'&&course.skip)state.skipped.push(index(view))
 else if(state.step<t.steps.length-1){state.step++;next=view}
 if(next!==view)state.step=0
 }else{
 const q=p===0?t.pre:t.post,reason=val('reason'),value=$('input[name=option]:checked')?.value
 if(q.options?value==null:!reason)return toast('请完成当前题目后再提交')
 state.answers[view]=q.options?{reason,value:+value,ok:+value===q.answer}:{reason}
 msg=q.options?(+value===q.answer?'回答正确。':'还需巩固。')+q.why:'回答已保存，等待老师复核'
 }
 state.at=next
 try{await save()}catch(e){state=last;throw e}
 localStorage.removeItem(cacheKey(view));if(msg)toast(msg)
 if(next===view){student();if(!state.done)$('#deck .proof:last-of-type')?.scrollIntoView({block:'center'})}
 else await flip(next)
}
const conversations = new Map()
function conversation() {
  if (!conversations.has(version)) {
    const key = 'conversation:' + version
    const log = JSON.parse(localStorage.getItem(key) || '[]')
    conversations.set(version, { key, log, draft: '', pending: null, error: '' })
  }
  return conversations.get(version)
}

function bubble({ role, content }) {
  return '<p class="' + (role === 'user' ? 'user' : 'assistant') + '">' + h(content) + '</p>'
}

function helper() {
  const el = $('#helper')
  if (!el) return
  if (!open) {
    el.innerHTML = btn('✦　AI 助教', 'chat', 'bubble')
    return
  }
  const chat = conversation()
  const focused = document.activeElement === $('#ask')
  const legacy = JSON.parse(localStorage.getItem('chat' + version + '-' + view) || '[]')
  const archive = legacy.length
    ? '<details><summary>本阶段旧记录</summary>' + legacy.map(bubble).join('') + '</details>'
    : ''
  const pending = chat.pending
    ? bubble(chat.pending) + '<small>正在思考…</small>'
    : ''
  const message = model ? chat.error : '请在开发者端启用悬浮助教模型。'
  el.innerHTML = '<section class="chat" aria-label="AI 助教"><div class="spread"><strong>✦　AI 助教</strong>' +
    '<div class="row">' + btn('清空对话', 'clearChat', 'text', !!chat.pending || !chat.log.length) +
    btn('−', 'chat', 'text x') + '</div></div><small>' + h(model || '未连接模型') +
    '</small><div id="logs" role="log">' + archive + chat.log.map(bubble).join('') + pending +
    (message ? '<small role="status">' + h(message) + '</small>' : '') +
    '</div><textarea id="ask" aria-label="消息" rows="2" placeholder="输入消息，Shift + Enter 换行"></textarea>' +
    '<div class="spread">' + btn('＋ 附上本页', 'attachPage', 'text', !!chat.pending || !model) +
    btn('发送', 'send', 'primary', !!chat.pending || !model) + '</div></section>'
  $('#logs').scrollTop = $('#logs').scrollHeight
  $('#ask').value = chat.draft
  $('#ask').disabled = !!chat.pending || !model
  if (focused) $('#ask').focus({preventScroll:true})
}

function attachPage() {
  const field = $('#ask')
  const text = [...document.querySelectorAll(
    '#deck h2, #deck .crumb, #deck .goal strong, #deck .goal small, #deck .source, #deck .proof, #deck .option'
  )].map(el => el.innerText.trim()).filter(Boolean)
  const context = [course.title, stage(view, course.topics.length), course.topics[index(view)]?.title,
    ...text].filter(Boolean).join('\n')
  field.value = context + '\n\n' + field.value
  conversation().draft = field.value
  field.focus()
  field.setSelectionRange(field.value.length, field.value.length)
}

async function ask() {
  const chat = conversation()
  const content = $('#ask')?.value
  if (!model || chat.pending || !content?.trim()) return
  const user = { role: 'user', content }
  chat.pending = user
  chat.draft = ''
  chat.error = ''
  helper()
  try {
    const result = await api('chat', { log: [...chat.log, user] })
    chat.log.push(user, { role: 'assistant', content: result.reply })
    try {
      localStorage.setItem(chat.key, JSON.stringify(chat.log))
    } catch {
      chat.error = '浏览器存储空间不足，本次对话暂时只保存在当前页面。'
    }
  } catch (error) {
    chat.error = error.message
    chat.draft = content
  } finally {
    chat.pending = null
    if (role === 0 && conversations.get(version) === chat) helper()
  }
}
const teacherTabs=['课前编排','课中看板','评分复核','班级评价']
async function teacherData(){T=await api('teacher');course=T.lesson||demo;live=T.live}
function teacher(){
 const versions=T.versions.concat({name:'示例课 · 第一章',id:'demo'})
 root.innerHTML=header(tag('教师工作台'))+'<div class="wrap"><div class="spread"><nav class="tabs">'+teacherTabs.map((x,i)=>btn(x,'tab:'+i,tab===i?'primary':'text')).join('')+'</nav>'+(tab?'<div class="row"><select id="versions">'+versions.map(x=>'<option value="'+h(x.id)+'" '+(version===x.id?'selected':'')+'>'+h(x.name)+(x.id===T.active?' · 进行中':'')+(x.date?' · '+new Date(x.date).toLocaleString():'')+'</option>').join('')+'</select>'+btn('刷新','refresh')+'</div>':btn('发布到学生端　→','publish','primary'))+'</div><div id="panel">'+[editor,board,grading,report][tab]()+'</div></div>'
}
function quizEditor(k,q){return '<h3>'+ (k==='pre'?'知识前测':'知识后测')+'</h3>'+field('题目',k+'q',q.q)+field('选项（每行一条，留空为简答题）',k+'options',q.options?.join('\n'),'area')+field('正确选项序号（从 1 开始）',k+'answer',q.options?q.answer+1:'','number')+field('解析与参考答案',k+'why',q.why)}
function editor(){
 const t=draft.topics[selected]
 return '<section class="box"><div class="spread"><h2>课程编排</h2><div class="row"><label class="button">↑　导入 PPTX / PDF<input type="file" id="file" accept=".pdf,.pptx" hidden></label>'+btn('粘贴课件','paste')+btn('保存草稿','save')+'</div></div><div class="grid three">'+field('课节名称','title',draft.title)+field('预计时长（分钟）','minutes',draft.minutes,'number')+check('允许学生跳过证明导学','skip',draft.skip)+'</div></section><div class="split"><section class="box list"><div class="spread"><h3>知识点　'+draft.topics.length+'</h3>'+btn('＋ 新增','add','text')+'</div><p>按教学顺序排列。发布前请核对公式和非教学页。</p>'+draft.topics.map((x,i)=>btn('<b>'+num(i)+'</b> '+h(x.title||'未命名')+'<small>'+h(x.page)+(x.source?'':' · 缺文字')+'</small>','pick:'+i,selected===i?'selected':'')).join('')+'</section><section class="box"><div class="spread"><h2>编辑知识点 '+num(selected)+'</h2><div class="row">'+btn('预览','preview')+btn('↑','up','',!selected)+btn('↓','down','',selected===draft.topics.length-1)+btn('合并下项','merge','',selected===draft.topics.length-1)+btn('移除','remove','danger',draft.topics.length===1)+'</div></div><div class="grid two">'+field('知识点','topic',t.title)+field('来源页码','page',t.page)+'</div>'+field('课件原文','source',t.source,'area')+'<div class="row">'+btn('✦ 生成当前导学','generate', 'soft')+btn('生成整课','generateAll')+tag(T.plan?'流程模型已启用':'本地模板')+'</div>'+field('学习目标','goal',t.goal)+field('导学步骤（用空行分隔）','steps',t.steps.join('\n\n'),'area')+field('困难提示','hint',t.hint)+'<div class="grid two">'+quizEditorWrap('pre',t.pre)+quizEditorWrap('post',t.post)+'</div></section></div>'
}
const quizEditorWrap=(k,q)=>'<div>'+quizEditor(k,q)+'</div>'
function collect(){
 if(!$('#panel [data-field="topic"]'))return
 draft.title=val('title');draft.minutes=+val('minutes');draft.skip=$('[data-field=skip]').checked
 const t=draft.topics[selected]
 Object.assign(t,{title:val('topic'),page:val('page'),source:val('source'),goal:val('goal'),hint:val('hint'),steps:val('steps').split(/\n\s*\n/).filter(Boolean)})
 for(const k of ['pre','post']){
 const opts=val(k+'options').split('\n').filter(Boolean)
 t[k]={q:val(k+'q'),why:val(k+'why'),...(opts.length?{options:opts,answer:+val(k+'answer')-1}:{})}
 }
}
function invalid(t){
 return !t.title||!t.goal||!t.source||!t.steps.length||[t.pre,t.post].some(q=>!q.q||(q.options&&(!q.options[q.answer]||q.options.length<2)))
}
function newCourse(name,pages){
 const topics=outline(pages)
 if(!topics.length)throw Error('没有可读取的页面')
 draft={...draft,title:name,topics};selected=0;teacher()
 toast('已读取 '+pages.length+' 页，整理为 '+topics.length+' 项。请核对内容。')
}
async function generate(all){
 const ids=all?draft.topics.map((t,i)=>i):[selected]
 if(!confirm('将重新生成所选范围的目标、导学与测验。'+(T.plan?'课件文字将发送给配置的流程模型。':'本地模板会生成简答题，内置数学知识点使用示例题。')+'继续吗？'))return
 for(let start=0;start<ids.length;start+=4){
 const arr=ids.slice(start,start+4),batch=arr.map(i=>draft.topics[i])
 if(T.plan){
 toast('正在生成第 '+(start+1)+' 至 '+(start+batch.length)+' 项…')
 const r=await api('generate',{topics:batch.map(({title,source})=>({title,source:source.slice(0,8500)}))})
 const result=parseAI(r.reply).topics
 if(!Array.isArray(result)||result.length!==batch.length)throw Error('模型返回数量有误，请重试')
 const next=result.map((o,k)=>{
 if(!['goal','hint'].every(s=>typeof o[s]==='string')||!Array.isArray(o.steps)||!o.steps.every(x=>typeof x==='string')||![o.pre,o.post].every(q=>q&&typeof q.q==='string'&&typeof q.why==='string'&&Array.isArray(q.options)&&q.options.every(x=>typeof x==='string')&&Number.isInteger(q.answer)))throw Error('模型格式异常，请重新生成')
 const t={...batch[k],pre:o.pre,post:o.post,goal:o.goal,steps:o.steps,hint:o.hint}
 if(invalid(t))throw Error('内容不完整，请检查课件文字和模型输出')
 return t})
 arr.forEach((n,k)=>draft.topics[n]=next[k])
 }else arr.forEach(n=>{const t=draft.topics[n];draft.topics[n]=topic(t.title,t.source,t.page)})
 teacher()
 }
 toast('已生成，请审核后保存或发布')
}
const parseAI=s=>JSON.parse(s.slice(s.indexOf('{'),s.lastIndexOf('}')+1))
const score=p=>{const a=Object.entries(p.answers).filter(([k,x])=>k%3===0&&x.ok!==undefined);return a.length?Math.round(100*a.filter(([,x])=>x.ok).length/a.length):null}
const feedback=p=>T.reviews.find(x=>x.id===p.id)||{}
const table=(cols,rows)=>'<div class="scroll"><table><thead><tr>'+cols.map(c=>'<th>'+c+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
function stats(){
 const a=T.people,s=a.map(score).filter(x=>x!==null)
 return '<div class="grid three metrics">'+[['参与学生',a.length+' 人'],['已提交总结',a.filter(p=>p.done).length+' 人'],['客观后测平均正确率',s.length?Math.round(s.reduce((a,b)=>a+b)/s.length)+'%':'暂无']].map(([k,v])=>'<div class="box"><small>'+k+'</small><h2>'+v+'</h2></div>').join('')+'</div>'
}
function board(){
 return stats()+'<section class="box"><div class="spread"><h2>课堂控制</h2><div class="row">'+tag((course.minutes+(live.extra||0))+' 分钟')+btn('延长 5 分钟','extend')+btn(live.pause?'恢复课堂':'暂停课堂','pause','soft')+btn('匿名投屏','project')+'</div></div><div class="row">'+btn(live.sync?'改为自主推进':'开启全班同步','syncMode')+(live.sync?tag('已开放至第 '+((live.released||0)+1)+' 点')+btn('开放下一点','release','soft',(live.released||0)>=course.topics.length-1):'')+'<select aria-label="暂停指定知识点" id="hold"><option value="-1">所有知识点正常推进</option>'+course.topics.map((x,i)=>'<option value="'+i+'" '+(live.hold===i?'selected':'')+'>暂停第 '+(i+1)+' 点 · '+h(x.title)+'</option>').join('')+'</select>'+btn('应用','hold')+'</div><div class="row">'+field('全班通知','notice',live.notice,'text','向全班推送提示，留空清除')+btn('发布提示','broadcast','primary')+'</div></section><section class="box"><div class="spread"><h2>学习动态</h2><small>每 8 秒同步</small></div><div id="roster">'+roster()+'</div></section>'
}
function roster(anon=false){
 return !T.people.length?'<div class="empty">暂无学习记录。学生确认学习目标后，进度将显示在这里。</div>':table(['学生','知识点','当前阶段','跳过导学','上次提交',anon?'后测正确率':'操作'],T.people.map((p,i)=>[anon?'学生 '+num(i):h(p.name),h(course.topics[index(p.at)]?.title||'—'),tag(p.done?'已完成':stage(p.at,course.topics.length),p.done?'green':''),p.skipped.length+' 次',new Date(p.updated).toLocaleTimeString(),anon?(score(p)??'—'):btn('单独提醒','message:'+i)]))
}
function grading(){
 return '<section class="box"><h2>评分复核</h2><p>系统按已答客观后测计算正确率。简答题和推理过程由老师审阅，确认后学生可见。</p>'+(T.people.length?table(['学生','已提交测验','后测正确率','教师评分','操作'],T.people.map((p,i)=>[h(p.name),Object.keys(p.answers).length+' / '+course.topics.length*2,score(p)===null?'—':score(p)+'%',feedback(p).score??'待复核',btn('查看作答','grade:'+i,'soft')])):'<div class="empty">暂时没有待复核的作答。</div>')+'</section>'
}
function answers(p){
 return Object.entries(p.answers).map(([n,a])=>{
 const t=course.topics[index(n)],q=n%3===0?t.post:t.pre
 return {title:t.title,stage:stage(+n,course.topics.length),question:q.q,answer:q.options?.[a.value],reason:a.reason,result:result(a),reference:q.why}
 })
}
function grade(i){
 const p=T.people[i],f=feedback(p)
 dialog('复核 · '+p.name,answers(p).map(a=>'<div class="callout">'+h(a.title)+' · '+a.stage+'　'+a.result+'<br>'+h(a.question)+'<p>'+h([a.answer,a.reason].filter(Boolean).join('　'))+'</p>参考　'+h(a.reference)+'</div>').join('')+'<p>课堂反思　'+h(p.reflection||'未提交')+'</p>'+field('教师评分（0 至 100）','score',f.score??score(p),'number')+field('反馈与评分理由','comment',f.comment,'area')+'<div class="row">'+btn('✦ 生成评分建议','aiGrade:'+i,'',!T.plan)+btn('确认反馈','confirmGrade:'+i,'primary')+'</div>')
}
function report(){
 return stats()+'<section class="box"><div class="spread"><h2>知识点分析</h2>'+btn('导出成绩 CSV','csv','soft')+'</div><p>正确率只统计已提交的客观题，简答题请在评分复核中查看。</p>'+table(['知识点','前测正确率','后测正确率','跳过导学','后测提交'],course.topics.map((t,i)=>{
 const a=k=>T.people.map(p=>p.answers[3*i+k]).filter(Boolean),rate=k=>{const b=a(k).filter(x=>x.ok!==undefined);return b.length?Math.round(b.filter(x=>x.ok).length*100/b.length)+'%':'—'}
 return [h(t.title),rate(1),rate(3),T.people.filter(p=>p.skipped.includes(i)).length,a(3).length]
 }))+'</section>'
}
function csv(){
 const lines=[['学生','客观后测正确率(%)','老师评分','评语','课堂总结',...course.topics.flatMap(t=>[t.title+'前测',t.title+'后测'])],...T.people.map(p=>[p.name,score(p),feedback(p).score,feedback(p).comment,p.reflection,...course.topics.flatMap((_,i)=>[result(p.answers[3*i+1]),result(p.answers[3*i+3])])])]
 const data=lines.map(r=>r.map(v=>'"'+String(v??'').replace(/^\s*[=+\-@]/,"'$&").replaceAll('"','""')+'"').join(',')).join('\r\n')
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff'+data],{type:'text/csv'}));a.download=course.title+'-成绩.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}

function developer(){
 root.innerHTML=header(tag('开发者控制台'))+'<div class="wrap"><h1>AI 服务配置</h1><p>两个接口可独立启停，支持兼容 OpenAI Chat Completions 的 HTTPS 服务。启用后，对应的课件、作答或对话将发送到所选服务。密钥仅保存在服务端。</p><div class="grid two">'+['plan','chat'].map((s,i)=>{
 const c=settings.slots[s]
 return '<section class="box"><div class="spread"><h2>'+(i?'悬浮助教':'教学流程设计')+'</h2>'+tag(c.enabled?'已启用':i?'未启用':'本地模式',c.enabled?'green':'')+'</div><p>'+(i?'支持自由对话，学生可自行附上当前页面内容。':'生成目标、前测、证明步骤、后测和评分建议。')+'</p>'+field('接口基础地址',s+'url',c.url||'https://api.openai.com/v1')+field('模型 ID',s+'model',c.model,'text','填写服务商提供的模型名称')+field('API 密钥',s+'key','','password',c.hasKey?'已保存，原地址留空可沿用':'输入 API Key')+field('附加指令',s+'prompt',c.prompt,'area',i?'选填，留空时使用模型默认对话方式。':'按知识点分解证明，检查推理跳步。')+check('使用远程模型',s+'enabled',c.enabled)+(c.hasKey?check('清除已保存密钥',s+'clear',false):'')+'<div class="row">'+btn('测试连接','test:'+s)+btn('保存配置','config:'+s,'primary')+'</div></section>'
 }).join('')+'</div><section class="box"><div class="spread"><h2>教师与开发者入口</h2>'+tag(settings.locked?'已设置口令':'直接进入')+'</div><p>两个管理端共用口令。配置付费服务或邀请学生前，建议先设置口令。请妥善保管。</p>'+field('管理口令','pass','','password','至少 8 个字符')+'<div class="row">'+btn('设置口令','lock','primary')+(settings.locked?btn('取消口令','unlockAll')+btn('退出管理','logout'):'')+'</div></section></div>'
}
async function handle(a){
 const [act,k]=a.split(':'),i=Number(k)
 if(act==='retry')return route()
 if(act==='close')return close()
 if(act==='unlock'){
 sessionStorage.admin=await hash(val('password'));if((await api('init')).locked)throw Error('口令不正确')
 return route()
 }
 if(role===0){
 if(act==='name')return dialog('学生姓名',field('显示姓名','name',state.name)+btn('保存','rename','primary'))
 if(act==='rename'){if(!val('name'))return toast('请输入姓名');state.name=val('name').slice(0,28);await save();close();return student()}
 if(act==='outline')return dialog('学习目录',[0,...course.topics.flatMap((t,i)=>[3*i+1,3*i+2,3*i+3]),finish()].map(n=>btn(h(course.topics[index(n)]?.title||course.title)+' · '+stage(n,course.topics.length),'jump:'+n,'dir '+(view===n?'soft':''),n>state.at)).join(''))
 if(act==='jump'&&i<=state.at){close();return flip(i)}
 if(act==='previous'&&view>0)return flip(view-1)
 if(act==='forward'&&view<state.at)return flip(view+1)
 if(act==='current')return flip(state.at)
 if(act==='chat'){open=!open;return helper()}
 if (act === 'send') { void ask(); return }
 if (act === 'attachPage') return attachPage()
 if (act === 'clearChat') {
   const chat = conversation()
   if (!chat.pending && confirm('清空本节课的当前对话？')) {
     localStorage.removeItem(chat.key)
     chat.log = []
     chat.error = ''
     helper()
   }
   return
 }
 return progress(act)
 }
 if(role===2){
 if(act==='logout'){delete sessionStorage.admin;location.hash='';return}
 if(act==='lock'||act==='unlockAll'){
 const s=val('pass')
 if(act==='lock'&&s.length<8)throw Error('口令至少需要 8 个字符')
 const token=act==='lock'?await hash(s):''
 await api('lock',{hash:token});sessionStorage.admin=token;settings=await api('settings');developer();return toast('管理入口已更新')
 }
 const cfg={slot:k,url:val(k+'url'),model:val(k+'model'),prompt:val(k+'prompt'),key:val(k+'key'),clear:$('[data-field='+k+'clear]')?.checked,enabled:$('[data-field='+k+'enabled]').checked}
 if(act==='test'){toast('正在连接…');await api('test',cfg);return toast('连接成功，已收到模型回复')}
 await api('configure',cfg);settings=await api('settings')
 const other=k==='plan'?'chat':'plan'
 const old=$('[data-field='+other+'url]').closest('section')
 developer();$('[data-field='+other+'url]').closest('section').replaceWith(old);return toast('已保存配置')
 }
 if(role!==1)return
 if(tab===0)collect()
 if(act==='tab'){tab=i;await teacherData();return teacher()}
 if(act==='refresh'){await teacherData();return teacher()}
 if(act==='preview'){
 const t=draft.topics[selected]
 const show=q=>'<h3>'+h(q.q)+'</h3>'+h(q.options?.join('　 /　 ')||'简答题')+'<div class="callout">'+h(q.why)+'</div>'
 return dialog('预览 · '+t.title,'<p>'+h(t.goal)+'</p>'+tag('前测')+show(t.pre)+tag('导学')+'<div class="source">'+h(t.source)+'</div>'+t.steps.map((x,k)=>'<div class="proof"><b>'+num(k)+'</b>'+h(x)+'</div>').join('')+tag('后测')+show(t.post))
 }
 if(act==='save'){await api('draft',draft);return toast('草稿已保存')}
 if(act==='publish'){
 const bad=draft.topics.findIndex(invalid)
 if(bad>=0){selected=bad;teacher();throw Error('请检查第 '+(bad+1)+' 项的课件、目标、步骤或题目答案')}
 if(!draft.title||draft.minutes<=0)throw Error('请填写课节名称和时长')
 if(!confirm('发布 '+draft.topics.length+' 个知识点到学生端？当前课堂的成绩会保留。'))return
 await api('draft',draft);version=(await api('publish',draft)).active;tab=1;await teacherData();teacher();return toast('发布成功，学生端可进入新课')
 }
 if(act==='paste')return dialog('粘贴整节课件',field('课节名称','newtitle',draft.title)+field('每页以空行分隔，首行为知识点名称','raw','','area')+btn('生成知识点目录','pasted','primary'))
 if(act==='pasted'){if(!val('raw'))return toast('请粘贴内容');newCourse(val('newtitle'),val('raw').split(/\n\s*\n/));close();return}
 if(act==='generate'||act==='generateAll')return generate(act==='generateAll')
 if(tab===0){
 const list=draft.topics
 if(act==='pick')selected=i
 if(act==='add'){selected=list.push(topic('新知识点',''))-1}
 if(act==='up'||act==='down'){const n=selected+(act==='up'?-1:1);[list[n],list[selected]]=[list[selected],list[n]];selected=n}
 if(act==='merge'){
 const t=list[selected],b=list.splice(selected+1,1)[0]
 t.title+=' · '+b.title;t.source+='\n'+b.source;t.page+='、'+b.page;t.goal+=' '+b.goal;t.steps.push(...b.steps);t.post=b.post
 }
 if(act==='remove'&&list.length>1&&confirm('从草稿移除此项？')){list.splice(selected,1);selected=Math.min(selected,list.length-1)}
 return teacher()
 }
 if(act==='csv')return csv()
 if(act==='project')return dialog('匿名课堂进度','<div id="anon">'+roster(true)+'</div>')
 if(['pause','extend','broadcast','syncMode','release','hold'].includes(act)){
 if(act==='syncMode'){
 live.sync=!live.sync
 if(live.sync)live.released=Math.min(course.topics.length-1,Math.max(0,...T.people.map(p=>index(p.at))))
 }
 if(act==='release')live.released=(live.released||0)+1
 if(act==='hold')live.hold=+$('#hold').value
 if(act==='pause')live.pause=!live.pause
 if(act==='extend')live.extra=(live.extra||0)+5
 if(act==='broadcast')live.notice=val('notice')
 await api('live',live);teacher();return toast('课堂控制已更新')
 }
 const p=T.people[i]
 if(act==='message')return dialog('提醒 '+p.name,field('单独推送的提示','message',feedback(p).message,'area')+btn('发送提醒','push:'+p.id,'primary'))
 if(act==='push'){const target=T.people.find(x=>x.id===k);await api('review',{...feedback(target),message:val('message')},k);close();await teacherData();return toast('已发送')}
 if(act==='grade')return grade(i)
 if(act==='aiGrade'){
 toast('正在生成评分建议…')
 const r=parseAI((await api('grade',{answers:answers(p)})).reply)
 $('[data-field=score]').value=r.score;$('[data-field=comment]').value=r.reason;return toast('请审核评分建议')
 }
 if(act==='confirmGrade'){
 if(!val('score')||+val('score')<0||+val('score')>100)throw Error('请填写 0 至 100 分')
 await api('review',{...feedback(p),score:+val('score'),comment:val('comment')},p.id);close();await teacherData();teacher();toast('学生可在总结页查看反馈')
 }
}
document.addEventListener('click',async e=>{
 const b=e.target.closest('[data-a]');if(!b||busy||b.disabled)return
 busy=true;b.setAttribute('aria-busy','true')
 try{await handle(b.dataset.a)}catch(e){toast(e.message)}finally{busy=false;b.removeAttribute('aria-busy')}
})
document.addEventListener('keydown', event => {
  if (event.target.id === 'ask' && event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    void ask()
  }
})
document.addEventListener('input', event => {
  if (event.target.id === 'ask') conversation().draft = event.target.value
})
document.addEventListener('input',e=>{if(e.target.closest('#deck'))keep()})
document.addEventListener('change',async e=>{
 try{
 if(e.target.id==='file'&&e.target.files[0]){
 const f=e.target.files[0];collect();toast('正在提取全部页面…')
 const pages=await readSlides(f)
 if(role===1&&tab===0)newCourse(f.name.replace(/\.[^.]+$/,''),pages)
 }
 if(e.target.id==='versions'){version=e.target.value;await teacherData();teacher()}
 }catch(err){toast('读取失败。'+err.message)}
})
setInterval(async()=>{
 if(busy||document.hidden)return
 try{
 if(role===0&&$('#deck')){
 const a=await api('sync')
 if(role!==0||busy)return
 if(model!==a.chat){model=a.chat;helper()}
 if(a.active!==version){$('#notice').innerHTML=btn('已发布新课，点击进入','retry','primary');return}
 if(JSON.stringify([live,review])!==JSON.stringify([a.live,a.review])){
 const before=blocked(state.at);live=a.live;review=a.review
 if(before!==blocked(state.at)){keep();student();return}
 const notice=[blocked(state.at),live.notice,review.message,live.extra?'课堂延长 '+live.extra+' 分钟':''].filter(Boolean).join('　')
 $('#notice').className=notice?'callout':'';$('#notice').textContent=notice
 if(view===state.at)document.querySelectorAll('#deck .actions .row button').forEach(x=>x.disabled=!!blocked(view))
 if(state.done&&view===finish())student()
 }
 }else if(role===1&&tab===1&&$('#roster')){
 const r=await api('teacher');if(role!==1||tab!==1||busy)return
 T.people=r.people;T.reviews=r.reviews;$('#roster').innerHTML=roster();if($('#anon'))$('#anon').innerHTML=roster(true)
 $('.metrics').outerHTML=stats()
 }
 }catch{}
},8000)
window.addEventListener('hashchange',route)
route()
