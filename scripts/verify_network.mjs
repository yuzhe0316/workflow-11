// Run with Node without changing the Python workbench's module configuration.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const source=readFileSync(new URL('../frontend/insights.js',import.meta.url));
const {schedule,project,layout,teamPage}=await import('data:text/javascript;base64,'+source.toString('base64'));

const fork=[
  {id:'start',hours:2},{id:'left',hours:4,deps:['start']},
  {id:'right',hours:1,deps:['start']},{id:'join',hours:2,deps:['right','left']}
];
const plan=schedule([...fork].reverse());
assert.equal(plan.duration,8);
assert.equal(plan.total,9);
assert.deepEqual(plan.path,['start','left','join']);
assert.equal(plan.map.get('right').slack,3);
assert.equal(plan.edges.filter(e=>e.cp).length,2);
assert.equal(schedule([{id:'a'}]).timed,false);
assert.throws(()=>schedule([{id:'a',deps:['b']}]),/找不到/);
assert.throws(()=>schedule([{id:'a',deps:['b']},{id:'b',deps:['a']}]),/成环/);
assert.throws(()=>schedule([{id:'a'},{id:'a'}]),/重复/);
assert.equal(schedule([{id:'a',hours:0}]).path.length,0);

const phases=['intake','meeting','spec','planning','design_review','coding','api_test','e2e_test','review','release']
  .map((id,i)=>({id,code:'WB'+String(i+1).padStart(2,'0'),status:'completed',label:id}));
const run={flow:'whitebox',id:'demo',variant:'custom',status:'completed',phases,
  agent_runs:['pm','scheduler','estimator'].map((role,i)=>({role,node:'planning',id:'AG'+i,actor_id:role,
    summary:'<script>',status:'completed'})),
  work_plan:['markup','style','logic'].map((id,i)=>({id,title:id,depends_on:i?['markup']:[],estimate_hours:i+1}))};
const original=JSON.stringify(run);
const preview=project(run,true,false,[{id:'logic',deps:['style'],hours:4}]);
assert.equal(preview.duration,7);
assert.equal(project(run,false).duration,4);
assert.equal(project(run,false).ordered.length,3);
assert.equal(preview.ordered.length,8);
assert.deepEqual(preview.map.get('CHECK-DOM').deps,['logic']);
assert.equal(preview.ordered.at(-1).id,'DONE-RELEASE');
assert.equal(project(run,true,true).ordered.length,10);
assert.equal(project({...run,work_plan:[]},true).flow,true);
for (const mode of ['smart','vertical','horizontal']){
  const bands=layout(preview,mode,new Set([0]),new Map());
  assert(bands[0].collapsed && bands[0].list.every(t=>t.hidden));
  assert(preview.ordered.every(t=>Number.isFinite(t.x+t.y)));
}
const html=teamPage(run);
assert.match(html,/3 个 Agent/);
assert.match(html,/crew-split/);
assert.match(html,/data-tool-view="journal" data-question-node="planning"/);
assert(!teamPage({...run,replay:true}).includes('data-question-node'));
assert(!html.includes('<script>'));
assert(!teamPage({...run,agent_runs:[]}).includes('crew-split'));
assert(!teamPage({...run,agent_runs:run.agent_runs.map(a=>({...a,actor_id:'one'}))}).includes('crew-split'));
assert.equal(JSON.stringify(run),original);
console.log('OK: CPM, cycle detection, draft isolation, stage layout, gates and multi-agent evidence');
