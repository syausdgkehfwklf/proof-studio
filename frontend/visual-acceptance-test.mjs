// 2.2A.06. Offline test adapter only. Run tests/test_visual_22a06.py first.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { chromium } from 'playwright-core';

const docs = new URL('../docs/visual-tools/', import.meta.url);
const out = new URL('../.runtime/visual-22a06/', import.meta.url);
const read = url => JSON.parse(readFileSync(url, 'utf8'));
const catalog = read(new URL('catalog.json', docs));
const cases = read(new URL('dispatch.json', out));
const pages = {
  grouping: ['整除分组与取差', grouping],
  'condition-cards': ['证明条件卡与推理连线', cards],
  'factor-tree': ['因子分解树', factors],
};
const messages = [], results = [], errors = [], external = [], discrepancies = [];
assert.equal(catalog.mode, 'simulation');
assert.deepEqual(cases.map(c => c.sample).sort(), ['A02', 'A03', 'A04', 'A08', 'A18']);
assert.ok(cases.every(c => c.score === 76 && c.stage === 'guide'));

function firstPreset({stage, activity_id, question_ref}) {
  if (stage !== 'guide' || catalog.no_auto_open.includes(activity_id)
      || !question_ref?.startsWith('first-') || Object.hasOwn(catalog.resume_only, question_ref)) return null;
  const hits = Object.entries(catalog.presets).filter(([, spec]) =>
    spec.tool === activity_id && spec.question_ref === question_ref);
  return hits.length === 1 ? hits[0][0] : null;
}
for (const c of cases) {
  for (const other of cases.filter(o => o.activity_id !== c.activity_id))
    assert.equal(firstPreset({...c, question_ref:other.question_ref}), null);
  for (const question_ref of [undefined, 'follow-list', 'follow-groups', ...Object.keys(catalog.local_questions)])
    assert.equal(firstPreset({...c, question_ref}), null);
  assert.equal(firstPreset({...c, stage:'pretest'}), null);
}

let page, current;
const hit = (name, scope = '') => page.locator(scope + ' [data-action="' + name + '"]').first().click();
const frame = () => page.evaluate(() => progress.snapshot());
const data = () => page.evaluate(() => JSON.parse(progress.pack()));
const last = () => page.evaluate(() => progress.current.events.at(-1));
async function saved() {
  await page.waitForFunction(() => !progress.busy);
  assert.ok(await page.evaluate(() => !progress.offline && !progress.locked &&
    progress.base !== null && localStorage.getItem(progress.key) === progress.base));
}
async function scene(preset, localParams) {
  await saved();
  const f = await frame();
  const spec = catalog.presets[preset];
  if (!spec) assert.equal(preset, 'local-grouping');
  const item = (await data()).items.at(-1);
  assert.equal(f.preset, preset);
  assert.equal(f.tool, current.activity_id);
  assert.equal(f.edition, catalog.edition);
  assert.equal(f.phase, 'predict');
  assert.equal(f.revision, 0);
  assert.deepEqual(item.events, []);
  assert.deepEqual(item.help, []);
  const params = spec?.params ?? localParams;
  if (f.tool === 'grouping') assert.deepEqual(item.params, [params.a, params.b ?? null, params.d]);
  if (f.tool === 'condition-cards') assert.equal(f.state.board_ref, params.board_ref);
  if (f.tool === 'factor-tree')
    for (const [key, value] of Object.entries(params)) assert.equal(item.params[key], value);

  const question = (await page.locator('#foot .ask').first().innerText()).trim();
  const expected = current.scenes.length ? catalog.local_questions[spec?.question_ref] : current.text;
  if (expected && question !== expected) {
    current.wording.push({preset, expected, question});
    // Keep a literal diff even when the objects and the mathematics agree.
    if (params.mode === 'difference')
      assert.equal(question, '从 ' + params.a + ' 枚棋子中整组拿走 ' + params.b + ' 枚，剩下的还能按 ' + params.d + ' 枚一组分完吗？');
    else if (preset === 'number-210') assert.match(question, /210 有哪些素因子/);
    else assert.fail('未识别的题面变化 ' + question);
  }
  if (!spec) assert.match(question, /12\s*−\s*30.*6/);
  current.scenes.push({preset, question, expectedRound:spec ? spec.round : 'practice', startRound:f.round});
}
async function guess(text) {
  await page.fill('#guess', text);
  await hit('predict');
  assert.equal((await last()).act.op.text, text);
}
async function explain(reason) {
  assert.equal((await frame()).phase, 'explain');
  const grouping = current.activity_id === 'grouping';
  await page.fill(grouping ? '#explain' : '#why', reason);
  await hit(grouping ? 'submit' : 'explain');
  assert.equal((await frame()).phase, 'review');
  const {act, evidence} = await last();
  assert.deepEqual(act.op, {type:'explain', text:reason});
  assert.deepEqual(evidence.check, {type:'reasoning', status:'pending'});
  assert.equal(evidence.feedback, 'await-review');
  current.scenes.at(-1).reason = reason;
}
async function grouping() {
  const row = id => '[data-row="' + id + '"]';
  async function groups(id, count, status = 'matched') {
    for (let i = 0; i < count; i++) await hit('batch', row(id));
    await hit('check', row(id));
    assert.equal((await last()).evidence.check.status, status);
  }
  async function change(a, b, d, preset) {
    await hit('settings');
    for (const [key, number] of Object.entries({a,b,d})) await page.fill('#' + key, String(number));
    await hit('start');
    await scene(preset, {a,b,d,mode:'difference'});
    await hit('yes');
    await groups('a', a/d);
    await groups('b', b/d);
  }
  assert.equal(await page.locator('[data-piece],.correct').count(), 0);
  await hit('maybe');
  await groups('a', 4, 'mismatch');
  assert.deepEqual((await last()).act.op, {type:'arrange', row:'a', groups:4, loose:6});
  await hit('hint');
  await groups('a', 1);
  await groups('b', 2);
  await hit('take-all');
  assert.equal((await frame()).state.difference, 18);
  assert.equal((await frame()).state.removed, 2);
  await explain('30 是 5 组，12 是 2 组。拿走 2 组还剩 3 组，共 18 枚。');
  await change(12, 9, 3, 'difference-3');
  await hit('take-all');
  assert.equal((await frame()).state.difference, 3);
  assert.equal((await frame()).state.removed, 3);
  await explain('12−9=3×(4−3)。一般地，若 a=du、b=dv 且 u、v 是整数，则 a−b=d(u−v)，u−v 仍是整数。');
  await change(12, 30, 6, 'local-grouping');
  await hit('subtract');
  await page.fill(row('difference') + ' [data-field=groups]', '-3');
  await page.fill(row('difference') + ' [data-field=loose]', '0');
  await hit('check', row('difference'));
  assert.deepEqual((await last()).evidence.check, {type:'division', row:'difference',
    value:-18, divisor:6, quotient:-3, remainder:0, status:'matched'});
  await explain('12−30=6×(2−5)=6×(−3)。商 −3 也是整数，所以 −18 是 6 的倍数。');
}

// A separate consistency check on the same page. No short-test handoff or diagnosis is inferred.
async function checkSupportPreset() {
  await hit('settings');
  await hit('divide');
  await page.fill('#a', '26');
  await page.fill('#d', '4');
  await hit('start');
  await scene('remainder-4');
  current.scenes.at(-1).control = true;
  assert.match(current.scenes.at(-1).question, /26.*4/);
  await hit('no');
  for (let i = 0; i < 6; i++) await hit('batch', '[data-row=a]');
  await hit('check', '[data-row=a]');
  assert.deepEqual((await last()).evidence.check, {type:'division', row:'a', value:26,
    divisor:4, quotient:6, remainder:2, status:'matched'});
  await explain('26=4×6+2，剩下 2 枚不够再装满一袋。');
}

async function cards() {
  const card = id => '[data-node="' + id + '"]';
  async function connect(from, to, status = 'matched') {
    for (const id of from) await hit('source', card(id));
    await hit('target', card(to));
    assert.deepEqual((await last()).evidence.check, {type:'justification', target:to, status});
  }
  assert.deepEqual((await frame()).state.edges, []);
  await guess('公告栏一定有小林，校报删了人，一定没有他。');
  await connect(['some','won'], 'absent', 'mismatch');
  await hit('hint');
  await page.click('[data-action=unlink][data-edge=line1]');
  await connect(['everyone','won'], 'listed');
  await connect(['won','some'], 'uncertain');
  assert.deepEqual((await frame()).state.pending, []);
  await explain('公告栏列全了获奖者，所以小林必在。校报只选一部分，无法断定小林是否入选。');
  await hit('primes');
  await scene('prime-step');
  assert.deepEqual((await frame()).state.edges, []);
  await guess('先用选取 q 的条件，再查清单是否包括 q。');
  await connect(['pick'], 'divN');
  await connect(['qPrime','all'], 'qInList');
  await connect(['qInList','product'], 'divP');
  assert.deepEqual((await frame()).state.pending, []);
  await explain('取 N=P+1 的一个素因子 q，故 q∣N。假设清单列全了素数，q 必在清单中，所以 q∣P。于是 q∣(N−P)=1，与 q>1 矛盾。');
}

async function factors() {
  const pick = id => page.click('[data-id="' + id + '"]');
  async function split(a, b) {
    await page.fill('#left', String(a));
    await page.fill('#right', String(b));
    await hit('split');
    assert.equal((await last()).evidence.check.status, 'matched');
  }
  assert.equal(await page.locator('.back').count(), 3);
  await guess('我还想知道盖着的数和 11 是不是互质。');
  await pick('back1');
  await hit('isolate');
  assert.equal((await last()).evidence.feedback, 'retry');
  assert.equal((await last()).evidence.check.status, 'recorded');
  assert.equal((await frame()).state.isolated, null);
  await hit('hint');
  await hit('clear');
  for (const id of ['back1','back2','back3']) await pick(id);
  await hit('regroup');
  await pick('front');
  await hit('isolate');
  assert.equal((await frame()).state.isolated, 'front');
  assert.match(await page.innerText('.result'), /11 × \(x₁ × x₂ × x₃\)/);
  await explain('令 M 为三个盖着的正整数之积，M 是整数。整个积是 11M，即使各数和 11 互质也成立。');
  await hit('number');
  await hit('start');
  await scene('number-210');
  await guess('先把 210 拆成 14 与 15，再试着单独留下 7。');
  await split(14,15);
  await pick('n1'); await split(2,7);
  await pick('n2'); await split(3,5);
  for (const id of ['n3','n5','n6']) await pick(id);
  await hit('regroup');
  await pick('n4');
  await hit('isolate');
  assert.equal((await frame()).state.isolated, 'n4');
  assert.match(await page.innerText('.result'), /210 = 7 × 30/);
  await explain('210=7×(2×3×5)=7×30。一般地，乘积中只要有因子 q，其余整数的积就是整数商，所以 q 整除该乘积。');
}

async function verifyHistory() {
  await saved();
  const prior = await data();
  await page.reload();
  await saved();
  assert.deepEqual(await data(), prior, '重新加载后应保留全部场景和证据');
  assert.equal(prior.items.length, current.scenes.length);
  const sceneIds = new Set(), attempts = new Set();
  for (const [i, item] of prior.items.entries()) {
    const {frame:f, events, help} = item;
    const entry = current.scenes[i];
    assert.equal(f.phase, 'review');
    assert.equal(f.preset, entry.preset);
    assert.equal(f.revision, events.length);
    assert.equal(events[0].act.op.type, 'predict');
    assert.equal(events.at(-1).act.op.text, entry.reason);
    assert.ok(!sceneIds.has(f.scene_id) && !attempts.has(f.attempt_id));
    sceneIds.add(f.scene_id);
    attempts.add(f.attempt_id);
    assert.equal(help.length, i === 0 ? 1 : 0);
    if (i === 0) {
      const retry = events.findIndex(x => x.evidence.feedback === 'retry');
      const hint = events.findIndex(x => x.act.op.type === 'ask-hint');
      assert.ok(retry > 0 && hint > retry && hint < events.length - 2);
    }
    let helped = false;
    const rounds = new Set([entry.startRound, f.round]);
    const ids = new Set();
    for (const [j, {act, evidence:e}] of events.entries()) {
      assert.ok(!ids.has(act.event_id));
      ids.add(act.event_id);
      assert.equal(act.event_id, e.event_id);
      assert.equal(e.attempt_id, f.attempt_id);
      for (const msg of [act, e]) {
        assert.equal(msg.scene_id, f.scene_id);
        assert.equal(msg.tool, current.activity_id);
      }
      assert.equal(act.expected_revision, j);
      assert.equal(e.before, j);
      assert.equal(e.after, j + 1);
      if (act.op.type === 'ask-hint') helped = true;
      assert.deepEqual(e.assistance, {condition:helped ? 'helped' : 'unknown', help_refs:helped ? help : []});
      if (i > 0) assert.ok(e.feedback !== 'retry' && e.check.status !== 'mismatch');
      rounds.add(e.round);
      messages.push(act, e);
    }
    assert.equal(f.event_ref, events.at(-1).act.event_id);
    messages.push(f);
    Object.assign(entry, {events:events.length, hints:help.length, assistance:events.at(-1).evidence.assistance.condition,
      rounds:[...rounds], retries:events.filter(x => x.evidence.feedback === 'retry').length});
    if (rounds.size !== 1 || !rounds.has(entry.expectedRound))
      discrepancies.push({preset:entry.preset, expected:entry.expectedRound, actual:[...rounds]});
  }
}
const browser = await chromium.launch({channel:'msedge', headless:true});
try {
  for (const c of cases) {
    const preset = firstPreset(c);
    current = {...c, preset, scenes:[], wording:[]};
    results.push(current);
    if (catalog.no_auto_open.includes(c.activity_id)) {
      assert.equal(preset, null);
      console.log(c.sample, c.activity_id, 'text only');
      continue;
    }
    assert.ok(preset);
    const [file, exercise] = pages[c.activity_id];
    const context = await browser.newContext({offline:true, viewport:{width:1366, height:920}});
    context.on('request', r => { if (!r.url().startsWith('file:')) external.push(r.url()); });
    try {
      page = await context.newPage();
      page.setDefaultTimeout(4500);
      page.on('pageerror', e => errors.push(e.message));
      await page.goto(new URL(file + '.html', docs).href);
      await scene(preset);
      await exercise();
      if (c.activity_id === 'grouping') await checkSupportPreset();
      await verifyHistory();
      console.log(c.sample, preset, current.scenes.map(s => s.preset + '=' + s.events).join(' '));
    } finally {
      await context.close();
    }
  }
} finally {
  await browser.close();
}
assert.deepEqual(errors, []);
assert.deepEqual(external, []);
assert.equal(results.filter(r => r.preset).length, 3);
const tested = results.flatMap(r => r.scenes.map(s => s.preset)).filter(id => id !== 'local-grouping');
assert.deepEqual(tested.sort(), Object.keys(catalog.presets).sort(), 'check every catalog preset once');
console.log('Catalog presets checked:', tested.length);
const controls = results.flatMap(r => r.scenes).filter(s => s.control);
for (const result of results) result.scenes = result.scenes.filter(s => !s.control);
assert.equal(results.flatMap(r => r.scenes).length, 7);
assert.equal(controls.length, 1);
writeFileSync(new URL('messages.json', out), JSON.stringify(messages, null, 2));
writeFileSync(new URL('report.json', out), JSON.stringify({results, controls, discrepancies, errors, external}, null, 2));
console.log('Scenes: 7 + 1 control. Messages:', messages.length, 'Page errors:', errors.length, 'External requests:', external.length);
console.log('Wording differences:', results.flatMap(r => r.wording).map(w => w.preset));
if (discrepancies.length) {
  console.error('Round discrepancies:', discrepancies);
  process.exitCode = 2; // Results written. The runner can still check the message schema.
}
