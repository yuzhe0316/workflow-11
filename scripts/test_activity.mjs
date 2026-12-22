import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const source=readFileSync(new URL('../frontend/activity.js',import.meta.url));
const {activityRows,intervals,activityBoard}=await import('data:text/javascript;base64,'+source.toString('base64'));
const iso=n=>new Date(n*1000).toISOString();
const receipt=(id,start,end,state='succeeded')=>({
  node_id:'planning',channel:'cli',agent_id:id,state,started_at:iso(start),finished_at:end==null?null:iso(end)
});
const staged={id:'planning',status:'completed',code:'WB04',label:'任务编排'};
const run={
  phases:[staged],status:'running',nodes:[{id:'planning',reused_agent_ids:['B']}],
  agent_runs:[['A','failed','pm'],['B','completed','scheduler'],['C','completed','pm'],['D','running','other']]
    .map(([id,status,role])=>({id,status,role,node:'planning',summary:'<invalid>'})),
  agent_receipts:[receipt('C',8,10),receipt('A',0,1,'failed'),receipt('A',1,5),receipt('B',3,7),
    receipt('D',5,null,'pending'),{...receipt('X',12,14),node_id:'handoff'}]
};
const rows=activityRows(run);
assert.equal(rows.length,5);
assert.equal(rows[0].calls.length,2);
assert.equal(rows[0].followup.id,'C');
assert.ok(rows[1].reused);
assert.ok(rows[3].issue&&!rows[3].running);
assert.equal(rows[4].node,'handoff');
const chart=intervals(rows,16000);
assert.equal(chart.peak,2);
assert.equal(chart.last,14000);
assert.equal(intervals(rows.slice(0,1)).peak,1);
assert.equal(intervals([rows[3]]),null);
assert.equal(intervals([{calls:[receipt('E',10,null,'in_flight')]}],14000).last,14000);
assert.equal(activityRows({...run,phases:[{...staged,status:'failed'}]})[0].followup,null);
assert.deepEqual(activityRows({...run,replay:true}),[]);
const helpers={e:x=>String(x).replaceAll('<','&lt;'),icon:()=>'',actorName:a=>a.role,seatIcons:{},failedReply:a=>a.summary};
const board=filter=>activityBoard(run,staged,filter,null,helpers);
assert.doesNotMatch(board('all'),/<invalid>/);
assert.match(board('node'),/本版 6 次请求 · 含交付后复核 1 次/);
assert.match(board('node'),/峰值并行 2 路/);
assert.equal(board('issues').match(/class="activity-row"/g).length,2);
assert.match(board('issues'),/查看 C 后续结果/);
assert.match(board('live'),/没有进行中/);
assert.equal(activityBoard({...run,replay:true},staged,'node',null,helpers),'');
console.log('PASS operation grouping, overlapping intervals, recovery, pending calls, replay and escaping');
