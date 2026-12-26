'use strict';
// Launch against a new local database only. Every write is confined to the selected slot.
const {chromium} = require('playwright-core');
const origin = process.argv[2] || '';
const checks = [];
let step = '启动';
function ensure(ok, message) { if (!ok) throw Error(message); }

async function main() {
  ensure(/^http:\/\/127\.0\.0\.1:\d{1,5}$/.test(origin) && new URL(origin).port, '仅支持本机临时端口');
  const browser = await chromium.launch({
    channel:process.env.HELIU_BROWSER === 'chromium' ? undefined : 'msedge',
    headless:true, chromiumSandbox:true, args:['--disable-background-networking','--dns-prefetch-disable']
  });
  try {
    const context = await browser.newContext({viewport:{width:1360,height:850}, locale:'zh-CN',
      acceptDownloads:false, serviceWorkers:'block'});
    context.setDefaultTimeout(6000);
    const screenshots={}, observation={};
    const shot=async name=>{
      screenshots[name]=(await page.screenshot({fullPage:true,animations:'disabled',timeout:9000})).toString('base64');
    };
    const call = async (user, path = '/api/dashboard', body, status = 200) => {
      const response = await context.request.fetch(origin + path, {
        method:body ? 'POST' : 'GET', headers:{'X-User':user}, maxRedirects:0, data:body
      });
      ensure(response.status() === status, '请求状态不符 ' + response.status());
      return response.json();
    };
    const fresh = await call('alice');
    const first = fresh.resources[0], slot = first.slots[0];
    ensure(slot.available && !fresh.bookings.length && !(await call('bob')).bookings.length &&
      ['reservation','marketplace'].includes(fresh.domain), '请使用未操作过的临时实例');
    const body = {resource_id:first.id,slot:slot.id};
    let failure, key, race, observedConflict=false;
    const fail = message => { failure ||= message; };
    await context.routeWebSocket(/.*/, socket => { fail('阻止网络连接'); return socket.close(); });
    await context.route(/.*/, async route => {
      const req = route.request(), url = new URL(req.url());
      const allowed = url.origin === origin && (
        (req.method() === 'GET' && ['/','/app.js','/style.css','/api/dashboard'].includes(url.pathname)) ||
        (req.method() === 'POST' && ((url.pathname === '/api/bookings' && (req.postData() === JSON.stringify(body) ||
          (race && req.postData() === JSON.stringify(race))))
          || (key && url.pathname === '/api/bookings/' + key + '/cancel'))));
      if (allowed) {
        const response = await route.fetch({maxRedirects:0}).catch(() => null);
        if(race && req.method()==='POST' && url.pathname==='/api/bookings' &&
            req.postData()===JSON.stringify(race) && response?.status()===409){
          observedConflict=true;
          observation.conflict={request:race,status:409,response:await response.json()};
          return route.fulfill({response});
        }
        if (response?.ok()) return route.fulfill({response});
      }
      fail('访问了未授权地址或请求失败');
      return route.abort();
    });
    const page = await context.newPage();
    context.on('page', pop => { fail('禁止额外窗口'); pop.close().catch(() => {}); });
    page.on('pageerror', () => fail('脚本异常'));
    page.on('console', msg => {
      if(msg.type()!=='error')return;
      if(observedConflict && msg.location().url===origin+'/api/bookings' &&
        /^Failed to load resource:.*\b409\b/.test(msg.text()))return;
      fail('控制台报错');
    });
    page.on('crash', () => fail('页面崩溃'));
    page.on('download', () => fail('禁止下载'));
    const el = selector => page.locator(selector);
    const tile = el('[data-id="' + first.id + '"][data-slot="' + slot.id + '"]');
    const loaded = () => el('#board:not([inert])').waitFor();
    const check = async (name, fn) => {
      step = name;
      ensure(await fn(), name + '未通过');
      ensure(!failure, failure);
      checks.push(name);
    };
    const timed = fresh.domain === 'reservation';
    let visual;
    const count = timed ? fresh.resources.length * 8 : fresh.resources.length;
    const cancel = () => '/api/bookings/' + key + '/cancel';
    const visibleRecord = () => el('[data-booking="' + key + '"]').isVisible();
    const reconcile = async used => {
      const current=await call('bob');
      const rows=await el('#util-groups [data-group]').evaluateAll(elements=>elements.map(button=>({
        category:button.dataset.group,total:button.querySelector('progress').max,
        used:button.querySelector('progress').value,text:button.querySelector('span').textContent
      })));
      const categories=[...new Set(fresh.resources.map(r=>r.category))];
      if(rows.length!==categories.length||current.utilization?.length!==categories.length)return false;
      for(const [i,category] of categories.entries()){
        const details=current.resources.filter(r=>r.category===category).flatMap(r=>r.slots);
        const total=details.length, occupied=details.filter(slot=>!slot.available).length;
        const ui=rows[i], api=current.utilization[i];
        if(occupied!==(i===0?used:0)||!total||ui.category!==category||api.category!==category||
           ui.total!==total||api.total!==total||ui.used!==occupied||api.used!==occupied||
           ui.text!==occupied+' / '+total+' · '+(100*occupied/total).toFixed(1)+'%') return false;
      }
      return true;
    };
    await check('清单 · 数据与页面一致', async () => {
      await page.goto(origin);
      await loaded();
      return (await el('[data-slot]').count()) === count && await tile.isEnabled() &&
        (!fresh.title || await el('#title').innerText() === fresh.title) &&
        (await el('#brand').innerText()) === fresh.brand &&
        (await el('#list').innerText()).includes(first.name);
    });
    await check('清单 · 业务视图与库存策略相符', async () => {
      if (!timed) return await el('#calendar').isHidden() && await el('.item').count() === count && slot.id === 'only';
      await el('.day').nth(1).click();
      if (await tile.isVisible()) return false;
      await el('.day').first().click();
      return await el('.day').count() === 7 && await tile.isVisible();
    });
    await check('清单 · 桌面布局无横向溢出', async () => {
      for (const width of [1280, 1360]) {
        await page.setViewportSize({width, height:850});
        if (!await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
          document.querySelector('#list').getBoundingClientRect().right <= document.querySelector('aside').getBoundingClientRect().left)) return false;
      }
      return true;
    });
    await check('检索 · 分类与空结果', async () => {
      const filter=el('#categories button').nth(1);
      if(await filter.getAttribute('data-category')!==first.category)return false;
      await filter.click();
      const expected=fresh.resources.filter(r=>r.category===first.category).map(r=>String(r.id));
      const ids=await el('[data-slot]').evaluateAll(elements=>elements.map(e=>e.dataset.id));
      if(await filter.getAttribute('aria-pressed')!=='true'||ids.length!==expected.length*(timed?8:1)||
        JSON.stringify([...new Set(ids)])!==JSON.stringify(expected))return false;
      await el('#categories button').first().click();
      let absent='不存在的条目';
      while(fresh.resources.some(r=>[r.name,r.category,r.detail].join(' ').includes(absent)))absent+='甲';
      await el('#search').fill(absent);
      return el('#empty').isVisible();
    });
    await check('检索 · 按名称筛选再恢复', async () => {
      await el('#search').fill(first.name);
      if (await el('[data-slot]').count() !== (timed ? 8 : 1) || !await tile.isVisible()) return false;
      await el('#search').clear();
      return await el('[data-slot]').count() === count;
    });
    await check('确认 · 选择前禁止提交', () => el('#submit').isDisabled());
    const detailed=timed && !!(await el('#discard').count());
    if(detailed)await check('确认 · 分类位置与时段逐项核对',async()=>{
      await tile.click();
      const rows=await el('#selection dd').allTextContents();
      observation.confirmation={name:await el('#selection strong').textContent(),values:rows};
      await shot('confirmation');
      if(await el('#selection strong').textContent()!==first.name ||
        rows.length!==5 || rows[0]!==fresh.users.alice || rows[1]!==first.category ||
        rows[2]!==first.detail || rows[3]!==slot.id.slice(0,10) || !rows[4].startsWith(slot.id.slice(11)))return false;
      await el('#discard').click();
      return await el('#submit').isDisabled() && !(await call('alice')).bookings.length;
    });
    if (timed) {
      await check('检索 · 逐分类核对目录与七天时段', async () => {
        const dates=await el('.day').evaluateAll(rows=>rows.map(d=>d.dataset.date));
        const labels=[...new Set(fresh.resources.map(r=>r.category))];
        if(dates.length!==7 || await el('#categories button').count()!==labels.length+1)return false;
        for(const [i,category] of labels.entries()){
          await el('#categories button').nth(i+1).click();
          const rows=fresh.resources.filter(r=>r.category===category);
          const titles=await el('#list').innerText();
          if(!rows.every(r=>titles.includes(r.name)&&titles.includes(r.detail)))return false;
          for(const [day,date] of dates.entries()){
            await el('.day').nth(day).click();
            const actual=await el('[data-slot]').evaluateAll(buttons=>buttons.map(b=>[b.dataset.id,b.dataset.slot]));
            const expected=rows.flatMap(r=>r.slots.filter(s=>s.id.startsWith(date+'T')).map(s=>[String(r.id),s.id]));
            if(expected.length!==rows.length*8||JSON.stringify(actual)!==JSON.stringify(expected))return false;
          }
        }
        await el('#categories button').first().click();
        await el('.day').first().click();
        return await el('[data-slot]').count()===count;
      });
      await check('确认 · 切换日期放弃选择不写入',async()=>{
        await tile.click();
        await el('.day').nth(1).click();
        await el('.day').first().click();
        return await el('#submit').isDisabled() && !(await call('alice')).bookings.length;
      });
    }
    await check('确认 · 核对前不写入', async () => {
      await tile.click();
      if(await el('.winter-town').count()){
        // Activation transitions both foreground and background for 160 ms.
        // Observe the settled style without changing the page or the target color.
        const before=await el('#submit').evaluate(btn=>getComputedStyle(btn).backgroundColor);
        await page.waitForFunction(()=>{
          const btn=document.querySelector('#submit');
          return btn && !btn.disabled && !btn.getAnimations().some(a=>a.pending || a.playState==='running');
        },null,{timeout:3000});
        visual = await page.evaluate(()=>{
          const btn=getComputedStyle(document.querySelector('#submit'));
          const rgb=c=>c.match(/\d+/g).slice(0,3).map(Number);
          const lum=c=>rgb(c).reduce((s,n,i)=>{
            const v=n/255;
            return s+[.2126,.7152,.0722][i]*(v<=.04045?v/12.92:((v+.055)/1.055)**2.4);
          },0);
          const l=lum(btn.backgroundColor),h=lum(btn.color);
          const box=document.querySelector('.winter-town').getBoundingClientRect();
          const bg=s=>getComputedStyle(document.querySelector(s)).backgroundColor;
          return {width:innerWidth,overflow:Math.max(0,document.documentElement.scrollWidth-innerWidth),
            pine:bg('.intro')==='rgb(18, 63, 55)',warm:bg('body')==='rgb(247, 245, 238)',
            topIdentity:document.querySelector('header #user')?.getBoundingClientRect().bottom<=
              document.querySelector('#calendar').getBoundingClientRect().top,
            layout:document.documentElement.dataset.tasteLayout,illustration:box.width>150&&box.height>70,
            accent:'#'+rgb(btn.backgroundColor).map(c=>c.toString(16).padStart(2,'0')).join(''),
            contrast:Math.round((Math.max(l,h)+.05)/(Math.min(l,h)+.05)*100)/100};
        });
        visual.initialBackground=before;
        ensure(visual.illustration,'冬日插画未达到最小显示尺寸');
        ensure(visual.contrast>=4.5,'确认按钮文字对比度仅为 '+visual.contrast+'，要求至少 4.5');
        ensure(!visual.overflow,'界面横向溢出 '+visual.overflow+'px');
      }
      return (await el('#selection').innerText()).includes(first.name) && await el('#submit').isEnabled()
        && !(await call('alice')).bookings.length;
    });
    await check('确认 · 提交后个人记录与接口一致', async () => {
      await el('#submit').click();
      await loaded();
      const rows = (await call('alice')).bookings;
      key = rows[0]?.id;
      return rows.length === 1 && rows[0].slot === slot.id && rows[0].resource_id === first.id &&
        rows[0].status === 'active' && await visibleRecord() && (await el('#history').innerText()).includes(first.name);
    });
    await check('占用 · 同一选项不可再提交', async () => {
      await call('bob','/api/bookings',body,409);
      return await tile.isDisabled() && await el('#submit').isDisabled();
    });
    await check('占用 · 其余选项可独立使用', async () =>
      await el('[data-slot]:enabled').count() === count - 1 && (await call('bob')).resources[1].slots[0].available);
    if(fresh.utilization)await check('统计 · 分类占用与明细对账',async()=>{
      if(!await reconcile(1))return false;
      const button=el('#util-groups [data-group]').first();
      await button.click();
      const expected=fresh.resources.filter(r=>r.category===first.category).map(r=>String(r.id));
      const ids=await el('[data-slot]').evaluateAll(elements=>[...new Set(elements.map(e=>e.dataset.id))]);
      if(await button.getAttribute('aria-pressed')!=='true'||JSON.stringify(ids)!==JSON.stringify(expected))return false;
      await button.click();
      return await el('[data-slot]').count()===count && await button.getAttribute('aria-pressed')==='false';
    });
    if(timed){
      const locked=await el('#refresh').evaluate(button=>{
        button.click();
        return document.querySelector('#user').disabled && document.querySelector('#board').inert;
      });
      await loaded();
      if(locked)await check('权限 · 刷新期间锁定身份', async()=>
        await el('#user').isEnabled() && await el('#user').inputValue()==='alice' && await visibleRecord());
    }
    await check('权限 · 另一身份看不到私人记录', async () => {
      await el('#user').selectOption('bob');
      await loaded();
      return await tile.isDisabled() && !await visibleRecord() && !(await call('bob')).bookings.length;
    });
    if(detailed)await check('权限 · 两个独立浏览器会话刷新后保持各自身份及记录', async()=>{
      const separate=await browser.newContext({serviceWorkers:'block',acceptDownloads:false});
      try{
        separate.setDefaultTimeout(6000);
        await separate.routeWebSocket(/.*/,s=>s.close());
        await separate.route(/.*/,async route=>{
          const req=route.request(), target=new URL(req.url());
          if(req.method()!=='GET'||target.origin!==origin||!['/','/app.js','/style.css','/api/dashboard'].includes(target.pathname)){
            fail('独立会话请求越界');return route.abort();
          }
          return route.fulfill({response:await route.fetch({maxRedirects:0})});
        });
        const alice=await separate.newPage();
        alice.on('pageerror',()=>fail('独立会话脚本异常'));
        const reload=async(p,user,rows)=>{
          const requested=[];
          const trace=req=>{if(req.url()===origin+'/api/dashboard')requested.push(req.headers()['x-user']);};
          p.on('request',trace);
          try{
            await p.reload();
            await p.locator('#board:not([inert])').waitFor();
            const actual=await p.locator('#user').inputValue();
            const ids=await p.locator('[data-booking]').evaluateAll(items=>items.map(i=>Number(i.dataset.booking)));
            ensure(requested.length>0 && requested.every(v=>v===user) && actual===user &&
              JSON.stringify(ids)===JSON.stringify(rows) &&
              await p.locator('[data-id="'+first.id+'"][data-slot="'+slot.id+'"]').isDisabled(),'刷新身份或记录不一致');
            return {requested,actual,ids,occupied:true};
          }finally{p.off('request',trace);}
        };
        await alice.goto(origin);
        await alice.locator('#board:not([inert])').waitFor();
        observation.sessions=await Promise.all([reload(alice,'alice',[key]),reload(page,'bob',[])]);
        return await el('.cancel').count()===0;
      }finally{await separate.close();}
    });
    await check('权限 · 越权取消无效', async () => {
      await call('bob',cancel(),{},403);
      return (await call('alice')).bookings[0].status === 'active';
    });
    await check('刷新 · 切回本人仍能查看', async () => {
      await el('#user').selectOption('alice');
      await loaded();
      await page.reload();
      await loaded();
      return await visibleRecord() && await tile.isDisabled();
    });
    await check('取消 · 放弃操作不写入', async () => {
      page.once('dialog', dialog => dialog.dismiss());
      await el('.cancel').click();
      return (await call('alice')).bookings[0].status === 'active';
    });
    await check('取消 · 确认后释放占用', async () => {
      page.once('dialog', dialog => dialog.accept());
      await el('.cancel').click();
      await loaded();
      return await tile.isEnabled() && (await call('bob')).resources[0].slots[0].available &&
        (await el('#history').innerText()).includes('已取消');
    });
    await check('刷新 · 取消记录与可用状态持久一致', async () => {
      await page.reload();
      await loaded();
      return (await call('alice')).bookings[0].status === 'cancelled' && await tile.isEnabled() &&
        await visibleRecord() && await el('.cancel').count() === 0;
    });
    if(fresh.utilization)await check('统计 · 取消后占用归零',()=>reconcile(0));
    if(timed)await check('取消 · 另一身份在原时段重新预约', async()=>{
      await el('#user').selectOption('bob');
      await loaded();
      await tile.click();
      await el('#submit').click();
      await loaded();
      const rows=(await call('bob')).bookings;
      return rows.length===1 && rows[0].status==='active' && rows[0].slot===slot.id &&
        rows[0].resource_id===first.id && await tile.isDisabled() && (!fresh.utilization || await reconcile(1));
    });
    if(detailed)await check('占用 · 冲突后自动刷新',async()=>{
      const next=first.slots[1];
      const stale=el('[data-id="'+first.id+'"][data-slot="'+next.id+'"]');
      await stale.click();
      race={resource_id:first.id,slot:next.id};
      await shot('before-conflict');
      await call('alice','/api/bookings',race,201);
      await el('#submit').click();
      await loaded();
      const bob=await call('bob');
      await shot('after-conflict');
      return observedConflict && await el('#error').isVisible() && (await el('#error').innerText()).includes('已被预订')
        && await stale.isDisabled() && await el('#submit').isDisabled() && bob.bookings.length===1
        && bob.bookings[0].slot===slot.id && (!fresh.utilization || await reconcile(2));
    });
    if(detailed)await check('占用 · 双会话并发一次成功并核对统计差额',async()=>{
      const target={resource_id:first.id,slot:first.slots[2].id};
      const taken=async()=>{
        const data=await call('bob');
        const details=data.resources.filter(r=>r.category===first.category).flatMap(r=>r.slots);
        const group={used:details.filter(s=>!s.available).length,total:details.length};
        const recorded=data.utilization?.find(r=>r.category===first.category);
        if(data.utilization)ensure(recorded?.used===group.used&&recorded?.total===group.total,'分类占用与明细不符');
        return group;
      };
      const before=await taken();
      const responses=await Promise.all(['alice','bob'].map(async user=>{
        const result=await context.request.post(origin+'/api/bookings',{data:target,headers:{'X-User':user},maxRedirects:0});
        return {user,status:result.status(),data:await result.json()};
      }));
      const after=await taken();
      observation.parallel={target,before,responses,after};
      return responses.map(r=>r.status).sort().join(',')==='201,409'&&before.total===after.total&&after.used===before.used+1;
    });
    return {passed:true,tests:checks.length,checks,browser:browser.version(),domain:fresh.domain,visual,screenshots,observation,
      summary:'已核对双身份选择、确认、重复提交拦截、权限、取消和刷新后的状态。'};
  } finally {
    await browser.close();
  }
}
main().then(report => console.log(JSON.stringify(report))).catch(err => {
  console.log(JSON.stringify({passed:false,tests:checks.length,checks,step,error:step + ' · ' + err.message.slice(0,130)}));
  process.exitCode=1;
});

