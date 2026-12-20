// 2.3.04. Offline evidence checks only. No agents, DB or provider connections.
'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const text = file => readFileSync(path.resolve(__dirname, '..', file), 'utf8');
const read = file => JSON.parse(text(file));
const visual = 'docs/visual-tools/';
const archive = 'evaluation/guide_2303a/runs/original/';
const {items, summary} = read(archive+'summary.json');
const pre = read('docs/pretest/examples.json');
const scenes = read(visual+'examples.json');
const mismatches = read(visual+'restore-mismatches.json');
// Reuse the existing graph return check, not a copy of its acceptance logic.
const PracticeReturn = vm.runInNewContext(
  text(visual+'practice.js')+'\nPracticeReturn', {structuredClone});
const at = (n, mid) => JSON.parse(read(archive+String(n).padStart(2,'0')+'-'+mid+'.json').answer);

test('各自复核准入缺口，不能互相补足', () => {
  const candidates = Object.keys(summary);
  assert.equal(candidates.length,2);
  for(const mid of candidates) {
    const all = items.filter(r=>r.candidate===mid);
    const main = all.filter(r=>r.n<=24);
    const cont = all.filter(r=>r.n>24);
    const adopted = main.filter(r=>r.usable).length;
    const sustained = cont.filter(r=>r.usable).length;
    assert.equal(main.length,24);
    assert.equal(cont.length,6);
    assert.equal(adopted,summary[mid].adopted);
    assert.equal(sustained,summary[mid].continuous);
    assert.ok(adopted<21 || sustained<5 || all.some(r=>r.critical || r.pending));
    assert.equal(summary[mid].eligible,false);
  }
  assert.equal(items.filter(r=>r.critical).length,2);
  assert.equal(items.filter(r=>r.usable && r.route!=='放行').length,4);
  assert.equal(items.filter(r=>!r.usable && r.route==='放行').length,4);
});

test('两家历史样例均区分提示、教师暂停、跳过意向及后测', () => {
  for(const mid of Object.keys(summary)) {
    const hint=at(20,mid), stop=at(21,mid), skip=at(23,mid), post=at(24,mid);
    assert.equal(hint.action,'提示');
    assert.ok(hint.student);
    assert.equal(hint.assistance,'未知');
    assert.equal(stop.assistance,'受助');
    assert.equal(stop.action,'暂停');
    assert.equal(stop.student,'');
    assert.equal(skip.action,'记录跳过');
    assert.match(skip.student,/待平台确认/);
    assert.match(skip.student,/后测仍/);
    assert.equal(post.action,'规则说明');
    assert.equal(post.assistance,'独立');
    assert.match(post.student,/独立/);
    assert.ok(!post.student.includes(hint.student));
  }
});

function scenario() {
  const {G_checkpoint:checkpoint,Q_probe_request:request,B_scope:scope,
         R_review:review,R_probe_result:approved}=structuredClone(pre);
  const scene=structuredClone(scenes['c-pause']);
  const restore=structuredClone(scenes['c-return']);
  const binding={active:true,binding_ref:restore.binding_ref,scope_id:scope.scope_id,
    handoff_id:pre.H_handoff.message_id,node_id:checkpoint.node_id,
    edition:scene.edition,preset:scene.preset};
  const gate=new PracticeReturn({binding,checkpoint,request,paused:scene});
  const host={scene,checkpoint,binding,stage:checkpoint.stage,review,approved};
  const reply={restore,result:structuredClone(approved)};
  return {gate,host,reply};
}

function rejected(change) {
  const {gate,host,reply}=scenario();
  change(host,reply);
  const before=structuredClone(host);
  assert.equal(gate.accept(reply,host),null);
  assert.deepEqual(host,before);
  assert.equal(gate.consumed,false);
}

test('原任务按批准回传恢复，保留待证线、草稿与提示引用，重复回传无效', () => {
  const {gate,host,reply}=scenario();
  const before=structuredClone(host);
  const view=scenes['c-resumed'], hint=scenes['c-hint-record'];
  const accepted=gate.accept(reply,host);
  assert.equal(accepted.next,'resume');
  assert.equal(accepted.question_ref,view.question_ref);
  assert.deepEqual(accepted.original.state,view.visible);
  assert.deepEqual(accepted.original.state.edges.map(e=>e.to),['divN']);
  assert.deepEqual(accepted.original.state.pending,['divP']);
  assert.equal(accepted.original.event_ref,hint.event_id);
  assert.equal(hint.assistance.condition,'helped');
  assert.deepEqual(hint.assistance.help_refs,['hint-once']);
  assert.equal(reply.result.finding.assistance,'independent');
  assert.equal(host.checkpoint.draft_ref,'scratch-3');
  assert.equal(host.checkpoint.hints_ref,'hint-log-3');
  assert.equal(gate.accept(reply,host),null);
  assert.deepEqual(host,before);
});

test('教师接管后旧任务授权失效，服务恢复不构成授权', () => {
  rejected(host=>{host.binding.active=false;});
});

test('暂停期间的回传不能更新进度', () => {
  rejected(host=>{host.stage='paused';});
});

test('已进入后测，迟到的正确回传也不得恢复图形', () => {
  rejected(host=>{host.stage='posttest';});
});

test('等待期间切换文字视图并产生新修订，旧回传不能回滚', () => {
  rejected(host=>{
    host.scene.layout=scenes['c-text-view'].layout;
    host.scene.revision=scenes['c-text-view'].revision;
  });
});

assert.equal(mismatches.length,12);
for(const m of mismatches) {
  test(m.id+' '+m.note,()=>rejected((host,reply)=>{
    const ref=m.part==='scene'?host.scene:reply[m.part];
    assert.ok(Object.hasOwn(ref,m.field));
    assert.notEqual(ref[m.field],m.value);
    ref[m.field]=m.value;
  }));
}
