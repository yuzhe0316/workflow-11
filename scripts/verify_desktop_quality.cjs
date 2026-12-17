const {_electron}=require('playwright'),path=require('node:path'),os=require('node:os'),fs=require('node:fs'),assert=require('node:assert/strict');
// Only a loopback fixture receives the scripted conversation and workflow requests.
function answer(input) {
 const {node,seat}=input;
 if(input.kind==='conversation'){
   if(input.message.includes('先聊'))return {intent:'reply',answer:'可以用一个大按钮记录次数，实时显示累计值。'};
   if(input.project)return {intent:'revise',answer:'我来修改按钮颜色。',revision:'把按钮改为蓝色',title:'计数器 · 蓝色版'};
   return {intent:'build',answer:'开始制作计数器。',brief:'做一个可以点击递增的计数器。',title:'点击计数器'};
 }
 let result={summary:'计数器'};
 if(node==='meeting')Object.assign(result,{must_have:['增加'],concerns:['重复提交']});
 if(node==='spec')Object.assign(result,{title:'计数器',requirements:[{title:'点击',acceptance:'数字加一',element:'add'}]});
 if(node==='planning')Object.assign(result,{markup:'按钮',style:'背景',logic:'递增',hours:{markup:1,style:2,logic:3}});
 if(node==='coding')result.code={markup:'<button id="add">0</button>',style:'button{color:blue}',logic:'let n=0;'}[seat];
 if(node==='e2e_test'){
   result.cases=['R1 点击后显示 1'];
   result.probes=[{requirement_id:'R1',steps:[{op:'click',id:'add'}],expect:{id:'add',kind:'text',contains:'1'}}];
 }
 if(node==='review'){
   if(seat==='logic')result.code='let n=0;const b=document.getElementById("add");b.onclick=()=>b.textContent=++n;';
   else Object.assign(result,{findings:seat==='technology'&&!input.sources.logic.includes('onclick')?[{file:'logic',requirement_id:'R1',issue:'无点击事件'}]:[],
     rechecks:input.previous.map(d=>({id:d.id,passed:true,reason:'点击递增并回写数字',evidence:'b.onclick=()=>b.textContent=++n'}))});
 }
 return result;
}
const requests=[];
const mock=require('node:http').createServer(async(req,res)=>{
 try{
   if(req.headers.authorization!=='Bearer local-fixture')throw Error('unexpected credential');
   res.setHeader('Content-Type','application/json');
   if(req.method==='GET'&&req.url==='/v1/models'){
     res.end(JSON.stringify({data:[{id:'deepseek-flash'},{id:'deepseek-v4-pro'}]}));return;
   }
   assert.equal(req.url,'/v1/chat/completions');
   let raw='';req.setEncoding('utf8');for await(const chunk of req)raw+=chunk;
   const {model,messages,max_tokens}=JSON.parse(raw);
   const input=JSON.parse(messages.at(-1).content);requests.push({model,input,max_tokens});
   if(input.node==='design_review'&&input.seat==='test_lead'&&
       requests.filter(r=>r.input.node==='design_review'&&r.input.seat==='test_lead').length===1){
     res.end(JSON.stringify({model,choices:[{message:{content:'{"summary":"partial'},finish_reason:'length'}],
       usage:{prompt_tokens:100,completion_tokens:max_tokens}}));return;
   }
   res.end(JSON.stringify({model,choices:[{message:{content:JSON.stringify(answer(input))},finish_reason:'stop'}],
     usage:{prompt_tokens:1,completion_tokens:1}}));
 }catch(error){console.error(error.message);res.statusCode=400;res.end('{}');}
});
(async()=>{
await new Promise(resolve=>mock.listen(0,'127.0.0.1',resolve));
mock.unref();
const root=fs.mkdtempSync(path.join(os.tmpdir(),'heliu-settings-'));
const exe=path.resolve(process.argv[2]||'dist/Heliu-win32-x64','Heliu.exe');
const env={...process.env,LOCALAPPDATA:root,USERPROFILE:root,HOME:root,CODEX_HOME:path.join(root,'.codex')};
for(const k of ['ELECTRON_RUN_AS_NODE','OPENAI_API_KEY','DEEPSEEK_API_KEY','OPENAI_BASE_URL','HELIU_CLAUDE_API_KEY','HELIU_GEMINI_API_KEY'])delete env[k];
const app=await _electron.launch({executablePath:exe,env,args:[],cwd:path.dirname(exe),timeout:60000});
let p;
try{
 assert.equal((await app.evaluate(({app})=>app.getPath('userData'))).toLowerCase(),path.join(root,'Heliu','Profile').toLowerCase());
 fs.mkdirSync('.taste-skill',{recursive:true});
 p=await app.firstWindow({timeout:60000});
 const errors=[];
 p.on('response',r=>{if(!r.ok())console.log('HTTP',new URL(r.url()).pathname,r.status())});
 p.on('pageerror',err=>{console.log('Error',err.message);errors.push(err.message)});
 p.setDefaultTimeout(10000);
 const all=s=>p.locator(s), q=s=>all(s).first(),click=s=>q(s).click(),wait=s=>q(s).waitFor();
 const shot=async name=>{await p.waitForTimeout(460);await p.screenshot({path:'.taste-skill/'+name+'.png'});console.log(name,await p.evaluate(()=>[innerWidth,document.documentElement.scrollWidth]))};
 const settings=k=>click('#rail-preferences [data-view='+k+']');
 const select=async(k,v)=>{const r=p.waitForResponse(r=>r.url().endsWith('/api/settings/preferences')&&r.request().method()==='POST');await q('[data-pref='+k+']').selectOption(v);assert((await r).ok());await p.waitForTimeout(160)};
 await p.waitForURL(/#home/);await wait('.home-center');
 await wait('#home-idea');
 assert.equal(await all('#home-mode,#new-run').count(),0);
 await shot('chat-start');
 const menuView=label=>app.evaluate(({Menu},label)=>{
   const entry=Menu.getApplicationMenu().items[0].submenu.items.find(item=>item.label===label);
   entry.click();
 },label);
 await menuView('编排内核验证');await p.waitForURL(/\/kernel$/);await wait('#kernel-main');
 await menuView('项目首页');await p.waitForURL(/#home/);await wait('#home-idea');
 await click('#toggle-nav');
 await p.waitForFunction(()=>document.body.classList.contains('desk-hidden'));
 await click('#toggle-nav');
 await click('#open-settings');await settings('agents');
 await wait('[data-ax=star]');
 await click('[data-ax=star]');
 await wait('[data-ax=star][aria-pressed=true]');
 const prefs=await p.evaluate(async()=>await (await fetch('/api/settings/preferences')).json());
 assert.equal(prefs.agentFavorites.length,1);assert.equal(prefs.sidebarHidden,false);
 await click('#pref-back');await wait('#home-idea');
 const idea=q('#home-idea');
 await idea.fill('先聊聊计数器的设计思路');await click('.compose-next');
 await wait('.cw-registered');await settings('general');await wait('[data-pref=participation]');
 assert.equal(await all('[data-pref=start]').count(),0);
 await select('participation','guided');
 await settings('services');await wait('.cw-registered');
 await click('[data-do=service][data-id=""]');await wait('.cw-provider-search');
 const form=q('dialog form[data-form=save]');
 const preset=id=>form.locator('[data-do=preset][data-id="'+id+'"]').click(),input=k=>form.locator('[name='+k+']');
 const presets=await p.evaluate(async()=> (await import('/provider-presets.js')).PROVIDERS);
 assert.equal(presets.length,22);
 for(const item of presets){
    await preset(item.id);
    assert.equal(await input('url').inputValue(),item.url);
    assert.equal(await input('model').inputValue(),item.model);
 }
 await preset('deepseek');
 assert.match(await input('project_tokens').getAttribute('placeholder'),/32,768.*65,536/);
 const picker=form.locator('[data-model-select]');
 assert.match(await picker.innerText(),/V4.1 Flash/);
 await shot('models-deepseek');
 await input('project_tokens').fill('65536');
 await input('key').fill('discard-on-route-change');
 await picker.selectOption('deepseek-v4-pro');assert.equal(await input('model').inputValue(),'deepseek-v4-pro');
 assert.equal(await input('key').inputValue(),'discard-on-route-change');
 await preset('anthropic');assert.equal(await input('key').inputValue(),'');
 assert.equal(await input('project_tokens').inputValue(),'');
 await picker.selectOption('claude-sonnet-5-5');await preset('gemini');await picker.selectOption('gemini-4-carbon');
 await preset('openai');await picker.selectOption('gpt-6.3-astra');
 await picker.selectOption('');await input('model').fill('private-deployment');
 await preset('custom');await input('name').fill('本地测试');
 await input('url').fill('http://127.0.0.1:'+mock.address().port+'/v1');
 await input('key').fill('local-fixture');
 await input('project_tokens').fill('48000');
 await form.locator('[data-model-fetch]').click();await wait('.cw-model-note:has-text("已读取")');
 await picker.selectOption('deepseek-flash');
 await form.locator('button[type="submit"]').click();await wait('.cw-registered .cw-row');
 await click('.cw-registered .cw-row [data-do=service]');
 assert.equal(await input('project_tokens').inputValue(),'48000');
 assert.equal(await input('key').inputValue(),'');
 await form.locator('[data-model-fetch]').click();await wait('.cw-model-note:has-text("已读取")');
 await picker.selectOption('deepseek-v4-pro');
 await form.locator('button[type="submit"]').click();await wait('.cw-registered .cw-row:has-text("deepseek-v4-pro")');
 await click('#pref-back');await wait('#chat-model');
 assert.equal(await idea.inputValue(),'先聊聊计数器的设计思路');
 assert.equal(requests.length,0);
 const selectModel=async name=>{
    const opt=await all('#chat-model option').evaluateAll((els,n)=>els.find(el=>el.innerText.includes(n))?.value,name);
    assert.ok(opt);await q('#chat-model').selectOption(opt);
 };
 await selectModel('V4.1 Flash');
 await idea.press('Enter');await wait('.chat-reply');
 await wait('[data-open-chat]');
 await p.reload(); await wait('[data-open-chat]'); await click('[data-open-chat]');await wait('.chat-reply');
 await shot('chat-reply');
 assert.equal(await all('[data-recent]').count(),0);
 assert.equal(requests[0].model,'deepseek-flash');
 await idea.fill('就这样做，开始开发');await click('.compose-next');
 p.setDefaultTimeout(60000);
 await wait('#studio-run:has-text("重试节点"):enabled');
 await wait('.crew-recovery');
 assert.match(await q('.crew-recovery').innerText(),/截断/);
 await shot('review-incomplete');
 await click('#studio-run');
 await wait('.crew-history');
 assert.equal(await all('.crew-grid .crew-job').count(),3);
 assert.equal(await all('.crew-grid .nt-state:has-text("已复用")').count(),2);
 assert.equal(await all('.crew-history .crew-job').count(),1);
 assert.equal(requests.filter(r=>r.input.node==='design_review').length,4);
 await shot('review-resumed');
 await wait('.qa-gate [data-action=auto_continue]:enabled'); await shot('quality-gate');
 await click('[data-view=quality]'); await wait('.qa-gate');
 assert.equal(await all('.qa-node .completed').count(),5);
 await click('.qa-gate [data-action=auto_continue]');
 await wait('.qa-node[data-assess=release] .completed');
 await wait('.qa-proof .qa-stamp');
 assert.equal(await all('.qa-node .completed').count(),10);
 assert.match(await q('.qa-title').innerText(),/已切换全自动/);
 assert.equal(await all('.qa-defect .completed').count(),1);
 assert.equal(await all('[data-open-chat]').count(),0);
 assert.ok(requests.length>15);
 assert.equal(requests[1].input.history.length,2);
 assert(requests.every(r=>r.model==='deepseek-flash'));
 assert(requests.filter(r=>r.input.kind==='web_project').every(r=>r.max_tokens===48000));
 const config=await p.evaluate(async()=>await (await fetch('/api/settings/models')).json());
 assert.equal(config.services[0].model,'deepseek-v4-pro');assert.equal(config.default,'');
 await shot('chat-verified');
 await click('.qa-defect summary');await q('.qa-defect[open] dl').scrollIntoViewIfNeeded();
 await shot('quality-defects');
 await click('[data-assess=release]');
 await click('.qa-files');await p.waitForURL(/#workflow/);
 await click('[data-view=delivery]');
 await click('.wb-case-list summary');
 assert.match(await q('.wb-case-list').innerText(),/R1 点击后显示 1/);
 assert.match(await q('.wb-trace-list').innerText(),/静态通过/);
 await shot('delivery-cases');
 await click('#open-settings'); await settings('appearance');await select('theme','dark');
 await click('#pref-back');await click('[data-view=quality]');
 await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].setSize(1048,720));
 await wait('.qa-stamp');await shot('quality-dark');
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await click('#open-settings');await settings('general');await select('participation','auto');await click('#pref-back');
 await click('[data-view=team]');await click('.crew-actions [data-fork]');await wait('.chat-reply');
 await selectModel('V4 Pro');await idea.fill('把按钮改成蓝色');await click('.compose-next');
 await wait('.crew-stage');
 await wait('#studio-run:has-text("查看交付")');
 await click('[data-view=quality]');
 assert.equal(await all('.qa-node .completed').count(),10);
 assert.match(await q('.qa-title').innerText(),/跳过人工确认/);
 assert.equal(requests.at(-1).model,'deepseek-v4-pro');
 assert.ok(requests.some(r=>r.input.kind==='conversation'&&r.input.project));
 assert.equal(await all('[data-recent]').count(),2);
 await p.keyboard.press('Control+n');await wait('#home-idea');
 assert.equal(await idea.inputValue(),'');assert.equal(await all('.chat-reply').count(),0);
 assert.deepEqual(errors,[]);console.log('PASS chat, model list, 22 presets, per-run routing, 10 stages, one-click automatic takeover and revision');
}catch(e){if(p)await p.screenshot({path:'.taste-skill/failure.png'}).catch(()=>{});throw e}finally{await app.close()}
})().catch(e=>{console.error(e.stack.slice(0,750));process.exitCode=1});
