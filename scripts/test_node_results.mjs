import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const source=readFileSync(new URL('../frontend/showcase.js',import.meta.url));
const {nodeResult,canExportHandoffs,handoffMarkdown}=await import('data:text/javascript;base64,'+source.toString('base64'));
const phases=['intake','meeting','spec','planning','design_review','coding','api_test','e2e_test','review','release']
  .map((id,i,all)=>({id,code:'WB'+String(i+1).padStart(2,'0'),label:id,status:'completed',depends_on:i?[all[i-1]]:[],summary:'回执 '+id}));
const check={passed:true,tests:2,checks:['test_catalog','test_owner']};
const run={title:'场馆预约',id:'wb-1234567890',phases,status:'completed',variant:'resource',
  delivery_status:'verified',package:{verified:true,sha256:'a'.repeat(64),cold_start:check,cold_probe:check},
  test_summary:{api:check,e2e:check},preview_app:{domain:'reservation',title:'场馆预约'},
  work_plan:[{id:'A',title:'<创建>',depends_on:[]},{id:'B',title:'并行一',depends_on:['A']},
             {id:'C',title:'并行二',depends_on:['A']},{id:'D',title:'集成',depends_on:['B','C']}],
  artifacts:[{node:'coding',kind:'code',path:'solution/backend/server.py',sha256:'1234'}]};
const e=value=>String(value).replaceAll('<','&lt;').replaceAll('>','&gt;');
const render=(step,changes={})=>nodeResult({...run,...changes},phases[step-1],run.artifacts,e);
assert(canExportHandoffs(run));
for(let step=1;step<=10;step++)assert.match(render(step),/data-result="WB/);
assert.equal((handoffMarkdown(run).match(/^## WB/gm)||[]).length,10);
assert.doesNotMatch(handoffMarkdown(run),/Codex/);
assert.match(render(4),/&lt;创建&gt;/);
assert.equal((render(4).match(/class="plan-layer"/g)||[]).length,3);
const routed=waves=>render(4,{orchestration:{router:{waves}}});
assert.equal((routed([['A'],['B'],['C'],['D']]).match(/class="plan-layer"/g)||[]).length,4);
assert.match(routed([['A'],['B','C'],['D']]),/可并行/);
assert.match(routed([['B','C'],['A'],['D']]),/依赖关系不完整/);
assert.match(routed([['A'],['B','B'],['D']]),/依赖关系不完整/);
assert.match(render(4,{spec:{component_plan:{roles:[],changes:['再验收']}}}),/跳过编码调用/);
assert.match(render(3,{spec:{mapping:[{expectation:'并发下单',contracts:['R2']}]}}),/预期 → R2/);
assert.match(render(4,{work_plan:[{id:'A',title:'cycle',depends_on:['A']}]}),/存在循环/);
assert.match(render(6,{component_update:{status:'assembled',base:'abc',retained:['backend/server.py'],digests:{'backend/server.py':'1234'}},
  spec:{component_plan:{base:'abc'}}}),/沿用 · 1234/);
assert.match(render(8),/浏览器检查/);
assert.match(render(8,{variant:'rest'}),/独立 API/);
assert.doesNotMatch(render(8,{variant:'rest'}),/浏览器/);
assert.doesNotMatch(render(8,{variant:'custom',cases:[['边界条件']]}),/全部通过/);
assert.doesNotMatch(render(7,{test_summary:{api:{...check,checks:['A','A']}}}),/全部通过/);
assert.doesNotMatch(render(7,{test_summary:{api:{...check,passed:false}}}),/全部通过|✓/);
assert.match(render(10),/打开「场馆预约」/);
assert.doesNotMatch(render(10),/闲置市集|exchange-preview/);
assert.doesNotMatch(render(10,{preview_app:null,variant:'rest'}),/data-open-market/);
assert.doesNotMatch(render(10,{node_handoffs:{archive:'old',nodes:{WB10:{outcome:'不应显示'}}}}),/不应显示/);
for(const change of [{replay:true},{delivery_status:'invalid'},{status:'running'},{package:{verified:false}}]){
  assert.equal(handoffMarkdown({...run,...change}),'');
  assert.doesNotMatch(render(10,change),/data-open-market|下载原包/);
}
console.log('PASS 10 phases, graph dependencies, version reuse, exports, API, browser and invalid evidence');
