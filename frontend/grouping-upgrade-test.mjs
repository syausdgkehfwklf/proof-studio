// The v1 fixture comes from the original grouping page and contains synthetic exercises only.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {chromium} from 'playwright-core';

const tools = new URL('../docs/visual-tools/', import.meta.url);
const read = url => JSON.parse(readFileSync(url, 'utf8'));
const legacy = read(new URL('../tests/fixtures/grouping-v1.json', import.meta.url));
const {presets} = read(new URL('catalog.json', tools));
assert.equal(legacy.edition, 1);
const expected = structuredClone(legacy);
expected.edition = 2;
for (const {frame, events} of expected.items) {
  const round = frame.preset === 'local-grouping' ? 'practice' : presets[frame.preset].round;
  for (const record of [frame, ...events.map(e => e.evidence)]) {
    assert.equal(record.round, 'practice');
    record.round = round;
  }
}
const browser = await chromium.launch({channel:'msedge', headless:true});
try {
  const page = await browser.newPage({offline:true, viewport:{width:1366, height:920}});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => { if (!r.url().startsWith('file:')) errors.push(r.url()); });
  page.setDefaultTimeout(4500);
  const storage = () => page.evaluate(() => localStorage.getItem(progress.key));
  const saved = async () => {
    await page.waitForFunction(() => !progress.busy);
    assert.ok(await page.evaluate(() => !progress.locked && !progress.offline &&
      localStorage.getItem(progress.key) === progress.base));
    return JSON.parse(JSON.parse(await storage()).data);
  };
  async function loadPacket(data) {
    const raw = JSON.stringify({version:77, data:JSON.stringify(data)});
    await page.evaluate(value => localStorage.setItem(progress.key, value), raw);
    await page.reload();
    return raw;
  }
  const visit = async index => {
    await page.click('#sessions');
    await page.click('[data-visit="' + index + '"]');
    return (await saved()).items[index];
  };
  const hit = action => page.click('[data-action="' + action + '"]');
  await page.goto(new URL('整除分组与取差.html', tools).href);
  await saved();
  await loadPacket(legacy);
  assert.deepEqual(await saved(), expected, 'only edition and round fields may change');
  const migrated = await storage();
  assert.equal(JSON.parse(migrated).version, 78);
  await page.reload();
  assert.deepEqual(await saved(), expected);
  assert.equal(await storage(), migrated, 'reopening the migrated save must not write again');
  assert.equal(await page.inputValue('#explain'), legacy.items[1].ui.draft);
  await hit('submit');
  const submitted = (await saved()).items[1].events.at(-1);
  assert.equal(submitted.act.op.text, legacy.items[1].ui.draft);
  assert.equal(submitted.evidence.round, 'transfer');
  assert.equal(submitted.evidence.attempt_id, 'local-2-try2');
  assert.deepEqual(submitted.evidence.assistance, {condition:'helped', help_refs:legacy.items[1].help});
  assert.deepEqual(await visit(2), expected.items[2]);
  await hit('reset');
  await hit('confirm-reset');
  await hit('no');
  const retry = (await saved()).items[2].events.at(-1).evidence;
  assert.equal(retry.round, 'support');
  assert.equal(retry.attempt_id, 'local-3-try2');
  assert.deepEqual(retry.assistance, {condition:'helped', help_refs:legacy.items[2].help});
  assert.deepEqual(await visit(4), expected.items[4]);
  await hit('yes');
  const continued = await saved();
  const first = continued.items[4].events[0].evidence;
  assert.equal(first.round, 'transfer');
  assert.deepEqual(first.assistance, {condition:'unknown', help_refs:[]});
  await page.reload();
  assert.deepEqual(await saved(), continued);
  console.log('PASS v1 → v2: five scenes, one write, drafts, hints, attempts, resume and reload');

  // Replaying a corrupt packet must never replace it, even when the first scenes are valid.
  for (const [source, change] of [
    [legacy, d => { d.items[2].events[0].evidence.round = 'transfer'; }],
    [legacy, d => { d.items[2].frame.round = 'support'; }],
    [legacy, d => { d.items[2].events.at(-1).evidence.assistance.help_refs = []; }],
    [legacy, d => { d.items[4].frame.preset = 'local-grouping'; }],
    [expected, d => { d.items[4].frame.round = 'practice'; }],
    [expected, d => { d.items[1].events[0].evidence.round = 'practice'; }],
    [expected, d => { d.edition = 3; }],
  ]) {
    const changed = structuredClone(source);
    change(changed);
    const raw = await loadPacket(changed);
    assert.ok(await page.evaluate(() => progress.locked && !progress.busy));
    assert.match(await page.innerText('#dialog'), /保留原记录/);
    assert.equal(await storage(), raw);
  }
  assert.deepEqual(errors, []);
  console.log('PASS rejected seven invalid or unsupported saves without overwriting them');
} finally {
  await browser.close();
}
