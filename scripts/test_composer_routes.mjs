// Run with node scripts/test_composer_routes.mjs. No server, browser profile or model access.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

function moduleUri(file) {
  const source=readFileSync(new URL('../frontend/'+file,import.meta.url),'utf8')
    .replace(/from '\.\/([\w-]+\.js)'/g,(_,name)=>"from '"+moduleUri(name)+"'");
  return 'data:text/javascript;base64,'+Buffer.from(source).toString('base64');
}
const {createComposer}=await import(moduleUri('composer.js'));

// Give the real composer a minimal set of controls. Emulate the browser selecting the
// first enabled option if no explicit selection is made, including when a route disappears.
const nodes=new Map();
function querySelector(selector) {
  if(selector==='#chat-model'&&!root.html.includes('id="chat-model"'))return null;
  if(!nodes.has(selector))nodes.set(selector,{
    querySelector,value:'',style:{},scrollHeight:24,classList:{toggle(){}},focus(){},append(){}
  });
  return nodes.get(selector);
}
const root={
  querySelector,
  set innerHTML(html){
    this.html=html;
    nodes.clear();
    const picker=querySelector('#chat-model');
    if(!picker)return;
    const options=html.split('id="chat-model"')[1].split('</select>')[0];
    picker.value=options.match(/<option value="(\d+)" selected>/)?.[1]
      ??options.match(/<option value="(\d*)"\s*>/)?.[1]??'';
  }
};
globalThis.document={querySelector,getElementById:querySelector,createElement:()=>({})};
globalThis.innerHeight=900;
const model='gpt-6.3-astra',driver='native-codex-1234567890abcdef';
const web={id:'web',name:'工作接口',enabled:true,transport:'http',model:'team-model',url:'https://example.invalid'};
const cli={id:'cli',name:'Codex',enabled:true,transport:'cli',model,driver};
const catalog={available:true,models:[model],efforts:{[model]:['high']}};
const config={services:[web,cli],drivers:[{id:driver}],codex:catalog,roles:[],base:{mode:'demo'},default:'web'};
let models=config,saved={},sent;
const ui=createComposer({state:{view:'home'},root,pref:{},icon:()=>'',e:String,getModels:()=>models,
  api:async()=>saved,switchView:()=>ui.render(),renderMarkdown:String,renderSide(){},
  launch:async payload=>{sent=payload;return {thread:{id:'fake'},answer:'ok'};}
});
const caption=()=>querySelector('[data-model-caption]').textContent;
async function send(){
  sent=null;
  querySelector('textarea').value='hello';
  querySelector('#home-compose').onsubmit({preventDefault(){}});
  await new Promise(resolve=>setImmediate(resolve));
  return sent;
}

ui.render();
assert.equal(caption(),'工作接口 · team-model');
assert.equal((await send()).service_id,'web');
models={...config,default:'cli'};
await ui.begin();
assert.equal(caption(),'Codex · '+model);
assert.equal((root.html.match(/optgroup label="Codex"/g)||[]).length,1);
assert.equal((root.html.match(/>gpt-6\.3-astra<\/option>/g)||[]).length,1);
assert.equal(querySelector('[data-access]').hidden,false);
assert.equal(querySelector('#run-access').value,'service:cli');
assert.equal(querySelector('[data-effort]').hidden,true);
assert.equal((await send()).service_id,'cli');
assert.ok(!('permission' in sent)&&!('reasoning' in sent));
assert.equal(cli.name,'Codex');
const access=querySelector('#run-access');
access.value='structured';
access.onchange();
assert.equal(querySelector('[data-effort]').hidden,false);
assert.equal((await send()).service_id,'@codex');
assert.equal(sent.permission,'structured');

models={...config,services:[web,{...cli,native:'codex',aliases:['merged']}]};
saved={choice:{service_id:'merged',model}};
await ui.begin(null,'existing');
assert.equal(querySelector('#run-access').value,'service:cli');
assert.equal((await send()).service_id,'cli');
assert.ok(!('permission' in sent)&&!('reasoning' in sent));
saved={};
await ui.begin({id:'project',service_id:'merged',model});
assert.equal((await send()).service_id,'cli');
await ui.begin({id:'project',service_id:'merged',model:'old-model'});
assert.equal(await send(),null);

models={...config,default:'custom',services:[{...cli,id:'custom',name:'外部驱动',native:''}]};
await ui.begin();
assert.equal(caption(),'外部驱动 · '+model);
assert.equal((await send()).service_id,'custom');
assert.equal(querySelector('[data-access]').hidden,true);

models={...config,default:'',services:[web]};
await ui.begin();
assert.equal(caption(),'Codex · '+model);
assert.equal(querySelector('#chat-model').value,'0');
assert.equal(querySelector('[data-access]').hidden,false);
assert.equal((await send()).service_id,'@codex');
assert.equal(sent.permission,'project');
assert.equal(sent.reasoning,'high');
const select=querySelector('#chat-model');
select.value='1';
select.onchange();
models={...config,default:'cli'};
ui.render();
assert.equal((await send()).service_id,'web');

saved={choice:{service_id:'web',model:'saved-model'}};
await ui.begin(null,'existing');
assert.equal((await send()).model,'saved-model');
saved={};
await ui.begin({id:'project',service_id:'web',model:'private-deployment'});
assert.equal((await send()).model,'private-deployment');
models={...config,services:[cli]};
ui.render();
assert.match(querySelector('#home-hint').textContent,/模型不可用/);
assert.equal(await send(),null);

for(const missing of [{...config,services:[{...web,enabled:false}]},
  {...config,default:'cli',drivers:[],custom_ready:true}]){
  models=missing;
  await ui.begin();
  assert.equal(querySelector('#chat-model').value,'');
  assert.match(querySelector('#home-hint').textContent,/默认服务不可用/);
  assert.equal(await send(),null);
}
const noDefault={...config,default:'',codex:{available:false}};
models=noDefault;
await ui.begin();
assert.equal(await send(),null);
models={...noDefault,custom_ready:true};
await ui.begin();
assert.equal(caption(),'按角色分配');
assert.ok(!('service_id' in await send()));
models={...noDefault,base:{mode:'deepseek',model:'deepseek-flash'}};
await ui.begin();
assert.equal((await send()).service_id,'@base');
models={...noDefault,services:[web]};
await ui.begin();
assert.equal((await send()).service_id,'web');
models={...models,offline:true};
await ui.begin();
assert.equal(querySelector('#chat-model'),null);
assert.equal(ui.connected(),false);
console.log('PASS composer defaults, native Codex permissions, saved selections and unavailable services');
