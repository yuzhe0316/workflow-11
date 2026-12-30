// Headless regression for service management. All services, probes and pages are local fixtures.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright');

async function run(browser){
  const page=await browser.newPage({viewport:{width:1050,height:840}});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.setDefaultTimeout(5000);
  await page.route('**/*',route=>{
    const name=new URL(route.request().url()).pathname.slice(1);
    if(!name)return route.fulfill({contentType:'text/html',body:'<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/workspace.css"><link rel="stylesheet" href="/desk.css"><main></main>'});
    if(!['provider-presets.js','workspace.js','style.css','workspace.css','desk.css'].includes(name))return route.abort();
    return route.fulfill({path:path.join(__dirname,'../frontend',name)});
  });
  await page.goto('http://fixture.invalid/');
  await page.evaluate(async()=>{
    const {mountWorkspace}=await import('/workspace.js');
    const driver='native-codex-aaaaaaaaaaaaaaaa',old='native-codex-bbbbbbbbbbbbbbbb';
    const common={name:'Codex',model:'gpt-6-astra',enabled:true,transport:'cli'};
    const repair={driver,keep:'saved',ids:['saved','new']};
    const data={offline:false,default:'saved',base:{mode:'demo'},drivers:[{id:driver,name:'Codex'}],
      services:[{...common,id:'saved',driver:old,repair},{...common,id:'new',driver,repair},
        {...common,id:'other',driver,model:'other-model'},{...common,id:'stale',name:'Old',model:'old-model',driver:'missing'},
        {id:'slow',name:'Antigravity',model:'default',transport:'http',url:'http://localhost',enabled:true},
        {id:'temp',name:'Temp',model:'temp',enabled:true,transport:'http',url:'http://localhost'},
        {id:'off',name:'Disabled',model:'temp',enabled:false,transport:'http',url:'http://localhost'}],
      roles:Array.from({length:24},(_,i)=>({id:String(i),service:i?'':'new'}))};
    window.sent=[];
    window.upgradeDriver=()=>{
      const current=data.services.find(s=>s.id==='other');
      current.driver=old;
      current.repair={driver,keep:'other',ids:['other']};
    };
    const api=async(url,init)=>{
      if(url.endsWith('discovery'))return {items:[{...common,driver,kind:'cli',available:true,registered:true,source:'fixture'}]};
      if(!init)return structuredClone(data);
      const payload=JSON.parse(init.body);
      sent.push(payload);
      if(payload.action==='probe')return new Promise((resolve,reject)=>{
        window.finishProbe=()=>reject(Error('测试超时'));
      });
      if(payload.action==='repair'){
        if(!window.confirmRepair)throw Error('适配器已变化，请重新检测');
        const {keep,ids}=payload.repair;
        data.services=data.services.filter(s=>s.id===keep||!ids.includes(s.id));
        const current=data.services.find(s=>s.id===keep);
        current.driver=driver;
        delete current.repair;
        for(const role of data.roles)if(ids.includes(role.service))role.service=keep;
      }else if(payload.action==='delete'){
        data.services=data.services.filter(s=>s.id!==payload.id);
        if(payload.id===data.default)data.default=payload.replacement;
        for(const role of data.roles)if(role.service===payload.id)role.service=payload.replacement;
      }else throw Error('Unexpected operation');
      return structuredClone(data);
    };
    await mountWorkspace(document.querySelector('main'),{view:'services',settings:true,api,escape:x=>String(x??''),icon:()=>'↻',toast:()=>{},updateInfo:async()=>{}});
  });
  const row=(name,id)=>page.locator('.cw-registered [data-do="'+name+'"][data-id="'+id+'"]');
  const send=page.locator('dialog [type=submit]');
  const last=()=>page.evaluate(()=>sent.at(-1));
  const shot=name=>process.env.HELIU_UI_SHOTS&&page.screenshot({animations:'disabled',path:path.join(process.env.HELIU_UI_SHOTS,name+'.png')});
  await shot('service-list');
  assert.equal(await page.locator('.cw-registered .cw-row').count(),6);
  assert.equal(await page.locator('.cw-stats .cw-tag.wait').innerText(),'默认服务需修复');
  assert.equal(await page.locator('.cw-registered .cw-row').filter({hasText:'gpt-6-astra'}).count(),1);
  assert.match(await page.locator('.cw-registered').innerText(),/24 个角色/);
  assert.ok(await row('probe','stale').isDisabled());
  await row('service','stale').click();
  assert.equal(await page.locator('select[name=driver]').inputValue(),'');
  await page.keyboard.press('Escape');
  await row('repair','saved').click();
  await shot('service-merge');
  await send.click();
  await page.getByText('适配器已变化，请重新检测').waitFor();
  assert.deepEqual(await last(),{action:'repair',id:'saved',repair:{driver:'native-codex-aaaaaaaaaaaaaaaa',keep:'saved',ids:['saved','new']}});
  await page.evaluate(()=>window.confirmRepair=true);
  await send.click();
  await row('probe','saved').waitFor();
  await row('probe','slow').click();
  assert.ok(await row('probe','slow').isDisabled());
  await row('delete','temp').click();
  await send.click();
  assert.deepEqual(await last(),{action:'delete',id:'temp'});
  assert.ok(await row('probe','slow').isDisabled());
  await page.evaluate(()=>window.finishProbe());
  await page.locator('.cw-probe[data-status=error]').waitFor();
  assert.ok(await row('probe','slow').isEnabled());
  await row('delete','saved').click();
  await shot('service-transfer');
  const choice=page.locator('select[name=replacement]');
  assert.match(await page.locator('dialog').innerText(),/23 个角色跟随默认/);
  assert.equal(await choice.evaluate(el=>el.checkValidity()),false);
  assert.deepEqual(await choice.locator('option').evaluateAll(items=>items.map(x=>x.value)),['','@clear','other','slow']);
  await choice.selectOption('other');
  await send.click();
  assert.deepEqual(await last(),{action:'delete',id:'saved',replacement:'other'});
  await page.evaluate(()=>window.upgradeDriver());
  await page.locator('[data-do=rescan]').click();
  assert.equal(await row('repair','other').innerText(),'更新适配器');
  await row('repair','other').click();
  await send.click();
  assert.deepEqual((await last()).repair.ids,['other']);
  await row('delete','other').click();
  await choice.selectOption('@clear');
  await send.click();
  assert.deepEqual(await last(),{action:'delete',id:'other',replacement:''});
  assert.deepEqual(errors,[]);
  console.log('Service repair, stale driver, independent probes and replacement choices passed.');
}

(async()=>{
  const edge='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||(fs.existsSync(edge)?edge:undefined)});
  try{await run(browser);}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
