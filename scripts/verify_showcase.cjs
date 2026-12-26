// Isolated Electron profile. No provider requests are permitted during the walkthrough.
const {_electron}=require('playwright-core'),path=require('node:path'),os=require('node:os'),fs=require('node:fs'),assert=require('node:assert/strict');
(async()=>{
 const root=process.env.HELIU_TEST_MARKET_ROOT;
 if(!root||!path.basename(root).startsWith('heliu-preview-'))throw Error('Use scripts/verify_market_desktop.py');
 const exe=path.resolve(process.argv[2]||'dist/Heliu-win32-x64','Heliu.exe');
 const local=path.join(root,'AppData','Local'),roaming=path.join(root,'AppData','Roaming');
 for(const dir of [local,roaming])fs.mkdirSync(dir,{recursive:true});
 const env={...process.env,LOCALAPPDATA:local,APPDATA:roaming,USERPROFILE:root,HOME:root,CODEX_HOME:path.join(root,'.codex')};
 for(const k of ['ELECTRON_RUN_AS_NODE','OPENAI_API_KEY','DEEPSEEK_API_KEY','OPENAI_BASE_URL','HELIU_CLAUDE_API_KEY','HELIU_GEMINI_API_KEY'])delete env[k];
 const app=await _electron.launch({executablePath:exe,env,args:[],cwd:path.dirname(exe),timeout:60000});
 let p;
 try{
  fs.mkdirSync('.taste-skill',{recursive:true});
  p=await app.firstWindow({timeout:60000});
  await app.evaluate(({BrowserWindow})=>{
   const w=BrowserWindow.getAllWindows()[0];w.webContents.setBackgroundThrottling(false);w.setSkipTaskbar(true);w.hide();
  });
  p.setDefaultTimeout(7500);
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  const attachments=fs.existsSync(path.join(root,'requirements.docx'));
  p.on('request',r=>{
    const url=new URL(r.url()).pathname;
    if(r.method()==='POST'&&!url.startsWith('/api/showcase/')&&url!=='/api/settings/preferences'&&
       !(attachments&&['/api/chat/document','/api/chat'].includes(url)))errors.push(r.url());
  });
  p.on('response',r=>{if(!r.ok())console.log('HTTP',new URL(r.url()).pathname,r.status())});
  const shot=async name=>{await p.waitForTimeout(350);await p.screenshot({path:'.taste-skill/'+name+'.png',scale:'css'})};
  const q=s=>p.locator(s).first();
  await q('#home-idea').waitFor();
  assert.equal(await p.locator('[data-showcase],#run-limit').count(),0);
  if(attachments){
    await require('./verify_attachments.cjs')(p,shot,root);
    assert.deepEqual(errors,[]);
    return;
  }
  if(process.env.HELIU_TEST_RECOVERY){
    await q('[data-recent="'+process.env.HELIU_TEST_RECOVERY+'"]').click();
    await q('[data-result=WB10]').waitFor();
    assert.match(await q('[data-protected-run]').innerText(),/V2/);
    await q('[data-protected-run]').click();
    await q('.retry-scope').waitFor();
    assert.match(await q('.retry-scope').innerText(),/已复用.*任务拆解、工时估算.*重新派发.*依赖排期/s);
    assert.match(await q('.crew-recovery').innerText(),/已失败 3 次/);
    assert.equal(await p.locator('.crew-jobs .crew-job:visible').count(),3);
    assert.equal(await p.locator('.crew-jobs .nt-state:visible').filter({hasText:'已复用'}).count(),2);
    await shot('recovery-stopped');
    await q('[data-crew-mode=activity]').click();
    await q('[data-activity-filter=reused]').click();
    assert.equal(await p.locator('.activity-state.reuse').count(),2);
    assert.equal(await p.locator('.activity-state.live').count(),0);
    await q('[data-crew-mode=results]').click();
    await q('[data-protected-run]').click();
    await q('[data-result=WB10]').waitFor();
    assert.deepEqual(errors,[]);
    console.log('PASS desktop V1 → V2 failure and dispatch history → V1');
    return;
  }
  if(process.env.HELIU_TEST_ITERATION){
    await q('[data-recent="'+process.env.HELIU_TEST_ITERATION+'"]').click();
    await q('[data-result=WB10]').waitFor();
    await q('[data-team-phase=planning]').click();
    assert.match(await q('[data-result=WB04]').innerText(),/跳过编码调用/);
    assert.equal(await p.locator('.plan-task [data-action=change]').count(),0);
    await shot('iteration-retest');
    await q('[data-versions]').click();
    await q('.version-detail').waitFor();
    assert.match(await q('.version-detail').innerText(),/验收预期 · 取消后允许再次预订/);
    await shot('iteration-diff');
    await q('[data-target="'+process.env.HELIU_TEST_THEME+'"]').click();
    await q('.version-dialog [data-open]').click();
    await q('.version-bar b').filter({hasText:'V2'}).waitFor();
    await q('[data-team-phase=planning]').click();
    await q('.plan-task [data-action=change]').waitFor();
    assert.equal(await p.locator('.plan-task [data-action=change]').count(),1);
    assert.equal(await p.locator('.plan-task [data-action=retain]').count(),2);
    await shot('iteration-theme');
    assert.deepEqual(errors,[]);
    console.log('PASS desktop V4 retest, V3 vs V4 criteria and V2 theme-only routing');
    return;
  }
  if(process.env.HELIU_TEST_TASTE){
    const v=process.env.HELIU_TEST_LOGIN==='1'?2:1;
    const key='chengzhang-v'+v;
    await q('[data-recent="'+process.env.HELIU_TEST_TASTE+'"]').click();
    await q('[data-result=WB10]').waitFor();
    for(let k=1;k<=10;k++){
      await p.locator('.crew-steps button').nth(k-1).click();
      await q('[data-result=WB'+String(k).padStart(2,'0')+']').waitFor();
      if(k===3){
        await q('.ui-spec details[open]').waitFor();
        await q('.ui-spec').scrollIntoViewIfNeeded();
        assert.ok(await p.locator('.ui-sources li').count()>=2);
        await q('.ui-spec').screenshot({path:'.taste-skill/'+key+'-design.png'});
      }
      if(k===8)assert.match(await q('.ui-measures').innerText(),/符合规格/);
    }
    await q('[data-open-market]').click();
    const frame=p.frameLocator('.case-view iframe'), el=s=>frame.locator(s);
    if(v===2){
      await el('#loginSubmit').waitFor();
      await shot(key+'-login');
      await el('[data-account=teacher]').click();
      await el('#loginSubmit').click();
    }
    await el('#metrics .metric strong').first().waitFor();
    await shot(key+'-dashboard');
    await el('#newClaim').click();
    await el('#title').fill('合流教学联调');
    await el('#amount').fill('23.45');
    await el('#submitClaim').click();
    const row=el('#entries tr').filter({hasText:'合流教学联调'});
    await row.locator('.pending').waitFor();
    if(v===2){
      await el('#logout').click();
      await el('[data-account=finance]').click();
      await el('#loginSubmit').click();
      await el('#navLedger').click();
    } else await el('#role').selectOption('finance');
    await row.locator('.viewClaim').click();
    await el('#approve').click();
    await row.locator('.approved').waitFor();
    await q('[data-exit]').click();
    assert.deepEqual(errors,[]);
    console.log('PASS',key,'10 nodes, visible design, measured UI, approval');
    return;
  }
  if(process.env.HELIU_TEST_FINANCE){
    await q('[data-recent="'+process.env.HELIU_TEST_FINANCE+'"]').click();
    await q('[data-result=WB10]').waitFor();
    await q('[data-export-handoffs]').waitFor();
    for(let k=1;k<=10;k++){
      await p.locator('.crew-steps button').nth(k-1).click();
      await q('[data-result=WB'+String(k).padStart(2,'0')+']').waitFor();
      assert.equal(await p.locator('.handoff-title,.market-shot,.crew-placeholder').count(),0);
      if(k===7||k===8)assert.equal(await p.locator('.node-checks span').count(),k===7?9:18);
      if([4,8,10].includes(k))await shot('finance-WB'+k);
    }
    await q('[data-open-market]').click();
    const frame=p.frameLocator('.case-view iframe'), el=s=>frame.locator(s);
    await el('#metrics .metric strong').first().waitFor();
    await el('#newClaim').click();
    await el('#title').fill('验收课题耗材');
    assert.equal(await el('#applicant').inputValue(),'沈予安');
    await el('#department').selectOption('engineering');
    await el('#category').selectOption('教学材料');
    await el('#amount').fill('1286.50');
    await el('#submitClaim').click();
    const row=el('#entries tr').filter({hasText:'验收课题耗材'});
    await row.locator('.pending').waitFor();
    await el('#role').selectOption('finance');
    await row.locator('.viewClaim').click();
    await el('#approve').click();
    await row.locator('.approved').waitFor();
    await shot('finance-preview');
    await q('[data-exit]').click();
    await q('[data-open-market]').click();
    await el('#metrics .metric strong').first().waitFor();
    await el('#navLedger').click();
    await el('#entries tr[data-claim-id]').first().waitFor();
    assert.equal(await row.count(),0);
    assert.equal(await el('body').evaluate(async()=> {
      const key=location.pathname.split('/')[2];
      const data=await (await fetch('/api/showcase/'+key+'/dashboard',{headers:{'X-Finance-Role':'finance'}})).json();
      return data.claims.some(c=>c.title==='验收课题耗材');
    }),false);
    await q('[data-exit]').click();
    assert.deepEqual(errors,[]);
    console.log('PASS finance 10 nodes, verified export, isolated submit, approve and reopen');
    return;
  }
  await shot('new-home');
  await q('#open-settings').click();await q('[data-view=general]').click();
  assert.equal(await q('[data-pref=requestLimit]').inputValue(),'50');
  await shot('new-general');
  await q('#pref-back').click();await q('[data-recent="wb-71b92bec79"]').click();
  await q('[data-result=WB10]').waitFor();
  await checkDesk(p,shot);
  await q('[data-view=dag]').click();
  await q('.nt-pulse').waitFor();
  assert.equal(await p.locator('.nt-card').count(),9);
  assert.equal(await q('[data-signal=done] b').innerText(),'9');
  assert.equal(await q('[data-signal=retry] b').innerText(),'3');
  await shot('network-market');
  await q('[data-signal=retry]').click();
  await q('.nt-proof').waitFor();
  await shot('network-detail');
  await q('.nt-proof [data-show-activity]').click();
  await q('.activity-board').waitFor();
  await q('[data-crew-mode=results]').click();
  await q('[data-crew-mode=activity]').click();
  await q('.crew-steps [data-team-phase=planning]').click();
  assert.equal(await p.locator('.activity-row').count(),3);
  assert.equal(await p.locator('.activity-track i').count(),3);
  assert.match(await q('.activity-top').innerText(),/本版 19 次请求.*复核 1 次/s);
  await shot('activity-roles');
  await q('.activity-row summary').click();
  await q('.activity-row [data-peek-role]').click();
  await q('.desk-reader select').waitFor();
  await p.keyboard.press('Escape');
  await q('[data-activity-filter=all]').click();
  assert.equal(await p.locator('.activity-row').count(),19);
  await q('[data-activity-filter=issues]').click();
  assert.equal(await q('.crew-stage h2').innerText(),'异常记录');
  assert.equal(await p.locator('.activity-state.done').count(),2);
  await q('.activity-row summary').click();
  await shot('activity-history');
  await q('.activity-row [data-peek-role=AG-17]').click();
  await q('.desk-reader select').waitFor();
  assert.match(await q('.desk-reader select option:checked').innerText(),/AG-17/);
  await p.keyboard.press('Escape');
  await q('.crew-steps [data-team-phase=api_test]').click();
  assert.match(await q('.activity-system').innerText(),/13/);
  assert.equal(await p.locator('.activity-row').count(),0);
  await shot('activity-check');
  await q('.activity-handoff [data-show-result]').click();
  await q('[data-result=WB07]').waitFor();
  await q('.crew-steps [data-team-phase=release]').click();
  const report=await p.evaluate(async()=>{
    let content;
    const create=URL.createObjectURL;
    const click=HTMLAnchorElement.prototype.click;
    try{
      URL.createObjectURL=blob=>{content=blob;return create(blob)};
      HTMLAnchorElement.prototype.click=function(){};
      document.querySelector('[data-export-handoffs]').click();
      return await content.text();
    }finally{HTMLAnchorElement.prototype.click=click;URL.createObjectURL=create}
  });
  assert.equal((report.match(/^## WB/gm)||[]).length,10);
  for(let k=1;k<=10;k++){
    const code='WB'+String(k).padStart(2,'0');
    await p.locator('.crew-steps button').nth(k-1).click();
    await q('[data-result="'+code+'"] .handoff-title').waitFor();
    assert.equal(await p.locator('.crew-placeholder').count(),0);
    if([4,7,8,10].includes(k))await shot('real-'+code);
    if(k===7||k===8)assert.equal(await p.locator('.node-checks span').count(),k===7?13:20);
  }
  await q('[data-open-market]').click();
  const shop=p.frameLocator('.case-view iframe');
  const el=s=>shop.locator(s).first();
  await el('[data-listing]').waitFor();await shot('market-live');
  assert.equal(await shop.locator('[data-listing]').count(),8);
  async function user(name){await el('#user:enabled').selectOption(name);await el('#user:enabled').waitFor()}
  async function action(selector,confirm){
    await el(selector).click();await el(confirm).waitFor();
    await shot('market-'+selector.slice(6,-1));
    await el(confirm).click();await el('#confirmation').waitFor({state:'hidden'});
  }
  await user('bob');await shot('market-buyer');await action('[data-buy]','#confirm-buy');
  await el('#orders-tab').click();await el('[data-cancel]').waitFor();await shot('market-pending');
  await user('alice');await el('#orders-tab').click();await action('[data-handover]','#confirm-action');
  await user('bob');await el('#orders-tab').click();await action('[data-confirm]','#confirm-action');
  await el('[data-order][data-status="completed"]').waitFor();await shot('market-order');
  await user('chen');await el('#orders-tab').click();
  assert.equal(await shop.locator('[data-order]:visible').count(),0);
  await q('[data-reset]').click();await el('[data-listing][data-status="available"]').waitFor();
  assert.equal(await shop.locator('[data-listing][data-status="available"]').count(),8);
  await q('[data-exit]').click();await q('[data-result=WB10]').waitFor();
  await testMonitor(p,shot);
  assert.deepEqual(errors,[]);
  console.log('PASS desktop, clean composer, settings, ten CLI handoffs, 13 + 20 checks, 3 identities, purchase, delivery, receipt, reset and live counters');
 }catch(e){if(p)await p.screenshot({path:'.taste-skill/show-fail.png',scale:'css'}).catch(()=>{});throw e}
 finally{await app.close()}
})().catch(e=>{console.error(e);process.exitCode=1});

async function checkDesk(p,shot){
  const q=s=>p.locator(s).first(), dock=q('#project-context');
  const button=q('#context-toggle'), project=q('[data-recent="wb-71b92bec79"]');
  const size=async (width,height)=>{
    await p.setViewportSize({width,height});
    await p.waitForTimeout(180);
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'workspace overflow');
  };
  await button.click();
  await dock.waitFor();
  const grip=dock.getByRole('separator');
  const oldWidth=await grip.getAttribute('aria-valuenow');
  await grip.press('ArrowLeft');
  assert.equal(Number(await grip.getAttribute('aria-valuenow')),Number(oldWidth)+16);
  const edge=await grip.boundingBox();
  await p.mouse.move(edge.x+5,edge.y+80);
  await p.mouse.down();
  await p.mouse.move(edge.x+21,edge.y+80,{steps:3});
  await p.mouse.up();
  const dragged=Number(await grip.getAttribute('aria-valuenow'));
  assert.ok(Math.abs(dragged-Number(oldWidth))<=2);
  await p.reload();
  await project.click();
  await dock.waitFor();
  assert.equal(Number(await grip.getAttribute('aria-valuenow')),dragged);
  await q('[data-team-phase=api_test]').click();
  assert.match(await q('.context-current h3').innerText(),/WB07/);
  assert.ok(await q('.context-current [data-peek-file] span').evaluate(el=>el.clientWidth>120));
  await shot('desk-current');
  await q('[data-panel=files]').click();
  const input=q('.context-files input');
  await input.fill('no-such-file');
  await q('.context-list p').waitFor();
  await input.fill('spec.json');
  await q('.context-list [data-peek-file]:visible').click();
  await q('.desk-reader select').waitFor();
  assert.match(await q('.desk-reader select option:checked').innerText(),/spec\.json/);
  await p.keyboard.press('Escape');
  await input.fill('');
  await shot('desk-files');
  await size(1050,720);
  assert.ok(await q('[data-step-scroll="-1"]').isVisible());
  await q('[data-step-scroll="-1"]').click();
  await p.waitForFunction(()=>document.querySelector('.crew-steps').scrollLeft<10);
  await shot('desk-small');
  await p.keyboard.press('Control+Alt+i');
  await dock.waitFor({state:'hidden'});
  await size(1464,900);
  await project.click({button:'right'});
  await q('[data-rail-action=alias]').click();
  await q('#rail-alias').fill('市集 · 测试别名');
  await q('#rail-dialog [type=submit]').click();
  await p.locator('[data-recent]').filter({hasText:'市集 · 测试别名'}).waitFor();
  assert.equal(await q('.crew-head h1').innerText(),'闲置市集');
  await project.hover();
  await q('[data-project-more]').click();
  await q('[data-rail-action=archive]').click();
  await q('#rail-dialog').waitFor();
  await p.keyboard.press('Escape');
  await project.waitFor();
  await q('#open-settings').click();
  await q('[data-view=appearance]').click();
  await q('[data-pref=theme]').selectOption('dark');
  await q('html[data-theme=dark]').waitFor();
  await q('#pref-back').click();
  await button.click();
  await q('[data-team-phase=planning]').click();
  await shot('desk-dark');
  await q('[data-crew-mode=activity]').click();
  await q('.activity-row summary').click();
  assert.ok(await q('.activity-board').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  await shot('activity-dark');
  await q('[data-crew-mode=results]').click();
  await button.click();
  await q('#open-settings').click();
  await q('[data-view=appearance]').click();
  await q('[data-pref=theme]').selectOption('light');
  await q('html[data-theme=light]').waitFor();
  await q('#pref-back').click();
  await q('[data-team-phase=release]').click();
  await project.click({button:'right'});
  await q('[data-rail-action=alias]').click();
  await q('#rail-alias').fill('');
  await q('#rail-dialog [type=submit]').click();
  await p.locator('[data-recent]').filter({hasText:'闲置市集'}).waitFor();
  console.log('PASS desktop context, file search, node preview, sizing, alias, archive cancel and theme');
}

// Exercise an unchanged node version while only the request ledger changes.
async function testMonitor(p,shot){
 const phases=['intake','meeting','spec','planning','design_review','coding','api_test','e2e_test','review','release']
  .map((id,i)=>({id,code:'WB'+String(i+1).padStart(2,'0'),status:i<3?'completed':i===3?'running':'pending',label:id,attempt:1}));
 const budget={shared:true,used:1,limit:20,remaining:19,api:0,cli:1,succeeded:1,failed:0,acknowledged:0,pending:0,
    in_flight:0,active_requests:[],elapsed_seconds:3,known_tokens:null,tokens_unknown:1,cost_unknown:1};
 const run={id:'wb-1234567890',flow:'whitebox',model:'test-only',title:'协作台验证',idea:'离线演练',stage:'planning',node:'WB04',
   status:'running',variant:'custom',version:12,phases,nodes:phases,allowed_actions:[],budget,artifacts:[],events:[],
   agent_runs:['pm','scheduler','estimator'].map((role,i)=>({role,node:'planning',id:'AG-0'+(i+1),actor_id:role,label:['任务拆解','排期','估算'][i],status:'running'}))};
 await p.route('**/api/runs',r=>r.fulfill({json:{runs:[run]}}));
 await p.route('**/api/runs/'+run.id,r=>r.fulfill({json:{run}}));
 await p.reload();await p.locator('[data-recent="'+run.id+'"]').click();
 await p.locator('.run-meter summary').click();
 Object.assign(budget,{used:2,remaining:18,cli:2,in_flight:1,active_requests:[{agent_id:'AG-02',channel:'cli',started_at:new Date().toISOString()}]});
 await p.locator('.crew-job.on-model').waitFor();
 assert.equal(await p.locator('[data-request-start]').count(),1);
 assert.match(await p.locator('.run-meter').innerText(),/未报告/);
 await shot('team-live');
 await p.locator('[data-crew-mode=activity]').click();
 assert.equal(await p.locator('.activity-state.live').count(),1);
 assert.equal(await p.locator('.activity-state.sent').count(),2);
 await shot('activity-live');
 await p.locator('[data-crew-mode=results]').click();
 await p.locator('[data-team-phase="spec"]').first().click();
 await p.locator('.follow-node').click();await p.locator('.on-model').waitFor();
 Object.assign(budget,{active_requests:[],in_flight:0,failed:1});
 Object.assign(run,{status:'failed',version:13,error:'输出超过上限',allowed_actions:['retry']});
 Object.assign(phases[3],{status:'failed',attempt_start:0});
 run.agent_runs.forEach((a,i)=>Object.assign(a,{status:i===1?'failed':'completed',output:i===1?{_reason:'output_limit'}:{}}));
 await p.locator('.crew-recovery').waitFor();
 assert.match(await p.locator('.crew-recovery').innerText(),/截断/);
 assert.equal(await p.locator('.on-model').count(),0);
 await shot('team-cause');
 await p.locator('[data-crew-mode=activity]').click();
 await p.locator('[data-activity-filter=issues]').click();
 assert.equal(await p.locator('.activity-state.warn').count(),1);
 // Simulate a new revision of the monitored run, without a model connection.
 Object.assign(run,{status:'running',version:14,node:'WB06',stage:'coding',error:null,allowed_actions:[],
  work_plan:['markup','logic','style'].map((id,i)=>({id,role:id,title:['页面结构','订单交互','样式排版'][i],depends_on:i?['markup']:[],estimate_hours:i+1})),
  agent_runs:[{id:'AG-04',node:'coding',status:'completed',role:'markup'},
    {id:'AG-05',node:'coding',status:'running',role:'logic'}],
  agent_receipts:[{node_id:'coding',agent_id:'AG-05',state:'in_flight',channel:'cli'}]});
 phases.slice(3,5).forEach(n=>n.status='completed');
 Object.assign(phases[5],{status:'running',attempt_start:0});
 await p.reload();await p.locator('[data-recent="'+run.id+'"]').click();
 await p.locator('[data-view=dag]').click();
 await p.locator('.nt-card[data-execution=live]').waitFor();
 assert.equal(await p.locator('.nt-card[data-execution=live]').count(),1);
 assert.match(await p.locator('.nt-card[data-execution=live]').innerText(),/调用中/);
 assert.equal(await p.locator('.edge-live').count(),1);
 await shot('network-running');
 Object.assign(run,{status:'failed',version:15});
 phases[5].status=run.agent_runs[1].status=run.agent_receipts[0].state='failed';
 await p.locator('.nt-card[data-execution=failed]').waitFor();
 assert.ok(await p.locator('.edge-blocked').count()>0);
 await shot('network-blocked');
 await p.locator('.nt-card[data-execution=blocked]').last().click();
 assert.equal(await p.locator('.nt-proof [data-task]').count(),1);
 await p.locator('.nt-proof [data-task]').first().click();
 assert.match(await p.locator('.nt-drawer header').innerText(),/logic/);
}
