import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';

// The browser uses ESM even on hosts where Node defaults .js to CommonJS.
const source = readFileSync(new URL('../frontend/diagnosis.js', import.meta.url));
const {diagnosis} = await import('data:text/javascript;base64,' + source.toString('base64'));

const phase = {id:'review', status:'failed', attempt:2};
const failed = (_reason, node='review') => ({node, status:'failed', output:{_reason}});
const current = {
  status:'failed', stage:'review', nodes:[{...phase, attempt_start:1}],
  agent_runs:[failed('context_limit'), failed('output_limit'), failed('context_limit','coding')],
  orchestration:{router:{decisions:[{node:'review', attempt:1, category:'证据'}]}}
};
const inspect = (updates, active=phase) => diagnosis({...current,...updates}, active);
const paused = (reason, data={}) => inspect({pause:{reason}, ...data});

test('historic attempts, replay and inactive phases cannot issue advice', () => {
  for (const status of ['ready','running','waiting_human','cancelled','completed']) {
    assert.equal(inspect({status}), null);
  }
  assert.equal(inspect({replay:true}), null);
  assert.equal(inspect({}, {...phase,id:'meeting'}), null);
  assert.equal(inspect({}, {...phase,attempt:1}), null);
  assert.equal(inspect({nodes:[{...phase,status:'running'}]}), null);
  assert.match(inspect({}).title,/输出被截断/);
  assert.match(inspect({agent_runs:[failed('output_limit'),failed('context_limit')]}).title,/上下文/);
  assert.doesNotMatch(inspect({agent_runs:[]}).title,/证据|上下文|截断/);
});

test('receipts take priority, missing usage is not a zero balance', () => {
  assert.match(paused('budget_exhausted',{budget:{pending:1,remaining:0}}).title,/核对/);
  assert.match(paused('receipt_pending',{status:'ready'}).guidance,/计费/);
  assert.match(paused('budget_exhausted',{budget:{remaining:0}}).title,/已达上限/);
  assert.match(paused('budget_exhausted',{budget:{remaining:2,limits:{tokens:20},tokens_unknown:1}}).title,/Token/);
  assert.match(paused('budget_exhausted',{budget:{remaining:2,limits:{usd:1},tokens_unknown:1}}).title,/用量限制/);
  assert.doesNotMatch(inspect({budget:{pending:0},agent_runs:[{},failed('receipt_pending')]}).title,/核对/);
});

test('disputed reviews and stalled retries have different recovery paths', () => {
  assert.match(paused('stalled',{review_hold:{items:[{}]}}).guidance,/一次补证/);
  assert.match(paused('stalled').guidance,/新线索/);
  assert.match(paused('review_dispute').guidance,/停止复核/);
});

test('research gaps and current routing categories guide the user without reflecting raw content', () => {
  const active={...phase,id:'meeting'};
  const run={stage:'meeting',nodes:[active],research:{sufficient:false}};
  assert.match(inspect(run,active).title,/资料不足/);
  const decisions=[{node:'meeting',attempt:2,category:'证据',action:'unsafe'}];
  assert.match(inspect({...run,orchestration:{router:{decisions}}},active).title,/证据/);
  assert.doesNotMatch(JSON.stringify(inspect({error:'unsafe',agent_runs:[{},failed('unsafe')]})),/unsafe/);
});
