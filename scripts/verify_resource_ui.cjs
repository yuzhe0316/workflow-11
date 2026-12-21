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
    let failure, key;
    const fail = message => { failure ||= message; };
    await context.routeWebSocket(/.*/, socket => { fail('阻止网络连接'); return socket.close(); });
    await context.route(/.*/, async route => {
      const req = route.request(), url = new URL(req.url());
      const allowed = url.origin === origin && (
        (req.method() === 'GET' && ['/','/app.js','/style.css','/api/dashboard'].includes(url.pathname)) ||
        (req.method() === 'POST' && ((url.pathname === '/api/bookings' && req.postData() === JSON.stringify(body))
          || (key && url.pathname === '/api/bookings/' + key + '/cancel'))));
      if (allowed) {
        const response = await route.fetch({maxRedirects:0}).catch(() => null);
        if (response?.ok()) return route.fulfill({response});
      }
      fail('访问了未授权地址或请求失败');
      return route.abort();
    });
    const page = await context.newPage();
    context.on('page', pop => { fail('禁止额外窗口'); pop.close().catch(() => {}); });
    page.on('pageerror', () => fail('脚本异常'));
    page.on('console', msg => { if (msg.type() === 'error') fail('控制台报错'); });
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
    await check('确认 · 核对前不写入', async () => {
      await tile.click();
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
    await check('权限 · 另一身份看不到私人记录', async () => {
      await el('#user').selectOption('bob');
      await loaded();
      return await tile.isDisabled() && !await visibleRecord() && !(await call('bob')).bookings.length;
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
    return {passed:true,tests:checks.length,checks,browser:browser.version(),domain:fresh.domain,
      summary:'已核对双身份选择、确认、重复提交拦截、权限、取消和刷新后的状态。'};
  } finally {
    await browser.close();
  }
}
main().then(report => console.log(JSON.stringify(report))).catch(err => {
  console.log(JSON.stringify({passed:false,tests:checks.length,checks,step,error:step + ' · ' + err.message.slice(0,130)}));
  process.exitCode=1;
});

