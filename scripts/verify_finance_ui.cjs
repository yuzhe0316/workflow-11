// node scripts/verify_finance_ui.cjs http://127.0.0.1:<port> [recording-directory]
// Run against an isolated copy only. The test creates and approves a real sample claim.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const {spawn} = require('node:child_process');
const {isDeepStrictEqual} = require('node:util');

function ensure(ok, message) {
  if (!ok) throw new Error(message);
}

const viewport = {width:1440, height:900};
const money = cents => (cents / 100).toLocaleString('zh-CN', {
  minimumFractionDigits:2, maximumFractionDigits:2
});
const sum = rows => rows.reduce((n, c) => n + c.amount, 0);
const approved = rows => rows.filter(c => c.status === 'approved');

// Optional manual demo only. Stream a single tab, never the Windows desktop.
async function record(context, page, dir) {
  const cdp = await context.newCDPSession(page);
  let frame, blocked = false, failed = false;
  cdp.on('Page.screencastFrame', ({data, sessionId}) => {
    frame = Buffer.from(data, 'base64');
    cdp.send('Page.screencastFrameAck', {sessionId}).catch(() => {});
  });
  await cdp.send('Page.startScreencast', {format:'jpeg', quality:95, everyNthFrame:1});
  const file = path.join(dir, 'finance.mp4');
  const ffmpeg = spawn('ffmpeg', ['-n', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', '20',
    '-vcodec', 'mjpeg', '-i', 'pipe:0', '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17',
    '-pix_fmt', 'yuv420p', '-movflags', '+faststart', file], {windowsHide:true, stdio:['pipe','ignore','ignore']});
  const done = new Promise(resolve => {
    ffmpeg.on('error', () => { failed = true; resolve(false); });
    ffmpeg.on('close', code => resolve(code === 0));
  });
  ffmpeg.stdin.on('error', () => { failed = true; });
  ffmpeg.stdin.on('drain', () => { blocked = false; });
  const timer = setInterval(() => {
    if (frame && !failed && !blocked) blocked = !ffmpeg.stdin.write(frame);
  }, 50);
  return async () => {
    clearInterval(timer);
    ffmpeg.stdin.end();
    await cdp.detach().catch(() => {});
    return await done ? file : null;
  };
}

async function verify(raw, output) {
  const parsed = /^http:\/\/127\.0\.0\.1:([1-9]\d{3,4})\/?$/.exec(raw);
  ensure(parsed && +parsed[1] >= 1024 && +parsed[1] <= 65535 && process.argv.length <= 4,
    '仅允许 http://127.0.0.1:本机临时端口');
  const origin = new URL(raw).origin;
  const dir = output && path.resolve(output);
  if (dir) {
    fs.mkdirSync(dir, {recursive:true});
    for (const file of ['before.png', 'after.png', 'finance.mp4'])
      ensure(!fs.existsSync(path.join(dir, file)), '录制目录已有同名文件，请使用空目录');
  }
  const {chromium} = require('playwright-core');
  const browser = await chromium.launch({
    channel:'msedge', headless:true, chromiumSandbox:true,
    args:['--disable-background-networking','--dns-prefetch-disable',
      '--force-webrtc-ip-handling-policy=disable_non_proxied_udp']
  });
  const checks = [];
  const report = {passed:true, checks, browser:browser.version()};
  let stop, failure;
  try {
    const context = await browser.newContext({
      viewport, deviceScaleFactor:1, locale:'zh-CN', acceptDownloads:false, serviceWorkers:'block'
    });
    context.setDefaultTimeout(6000);
    const fail = reason => { failure ||= reason; };
    const check = (ok, name) => {
      ensure(!failure, failure);
      ensure(ok, name + '未通过');
      checks.push(name);
    };
    const assets = ['/', '/index.html', '/style.css', '/app.js', '/api/dashboard'];
    const login = (await context.request.get(origin+'/',{maxRedirects:0})).text();
    const hasLogin = (await login).includes('id="loginSubmit"');
    const auditContext = hasLogin ? await browser.newContext({serviceWorkers:'block'}) : context;
    let expectingDenial = false;
    if (hasLogin) {
      assets.push('/api/session');
      const signed = await auditContext.request.post(origin+'/api/login',
        {data:{username:'finance',password:'audit-01'},maxRedirects:0});
      ensure(signed.ok(),'财务对账身份未就绪');
    }
    let claimId;
    await context.routeWebSocket(/.*/, socket => { fail('已阻止 WebSocket'); return socket.close(); });
    await context.route(/.*/, async route => {
      const request = route.request();
      const {origin:site, pathname} = new URL(request.url());
      const allowed = site === origin && (
        request.method() === 'GET' && assets.includes(pathname) ||
        request.method() === 'POST' && (hasLogin && ['/api/login','/api/logout'].includes(pathname) || pathname === '/api/claims' ||
          claimId && pathname === '/api/claims/' + claimId + '/decision'));
      if (allowed) {
        // Playwright route handlers do not intercept every hop of a redirect.
        const response = await route.fetch({maxRedirects:0}).catch(() => null);
        if (response?.ok() || expectingDenial && pathname==='/api/login' && response?.status()===401) return route.fulfill({response});
      }
      fail(allowed ? '本机财务服务未返回成功响应' : '财务页面发起未授权请求，已阻止');
      return route.abort();
    });
    const page = await context.newPage();
    const sibling = hasLogin ? await context.newPage() : null;
    context.on('page', popup => { fail('已阻止额外窗口'); popup.close().catch(() => {}); });
    page.on('pageerror', () => fail('财务页面脚本异常'));
    page.on('console', message => {
      if (message.type() === 'error' && !(message.location().url===origin+'/api/login' && message.text().includes('401')))
        fail('财务页面控制台报错');
    });
    page.on('crash', () => fail('财务页面崩溃'));
    page.on('download', () => fail('已阻止下载'));
    const el = selector => page.locator(selector);
    const click = async selector => {
      if (dir) { await el(selector).hover(); await page.waitForTimeout(350); }
      await el(selector).click();
    };
    const pause = async (ms = 1200) => { if (dir) await page.waitForTimeout(ms); };
    const dashboard = async () => {
      const res = await auditContext.request.get(origin + '/api/dashboard', {maxRedirects:0,headers:hasLogin?{}:{'X-Finance-Role':'finance'}});
      ensure(res.status() === 200, '未取得财务明细');
      return res.json();
    };
    const text = selector => el(selector).innerText();
    const metric = n => text('#metrics .metric:nth-child(' + n + ') strong');
    const snapshot = async name => {
      if (dir) await page.screenshot({path:path.join(dir, name + '.png')});
    };
    const request = {title:'智能制造课程实践材料采购', applicant:'沈予安',
      department:'engineering', category:'教学材料', amount:128650};
    const dept = c => c.department === request.department;
    const before = await dashboard();
    const budget = before.departments.reduce((n, d) => n + d.budget, 0);
    const college = before.departments.find(d => d.id === request.department);
    const paid = sum(approved(before.claims));
    const left = college.budget - sum(approved(before.claims.filter(dept)));
    await page.goto(origin);
    const signIn = async user => {
      await click('.sampleAccount[data-account="'+user+'"]');
      await click('#loginSubmit');
      await el('#overview').waitFor();
      ensure(await el('#role').inputValue()===user,'登录身份不符');
    };
    const refresh = await page.locator('html[data-finance-edition="workspace-2"]').count();
    const capture = async name => {
      const png = await page.screenshot({fullPage:true, animations:'disabled', timeout:10000});
      (report.screenshots ||= {})[name] = png.toString('base64');
    };
    if (hasLogin) {
      await el('#login').waitFor();
      if (refresh) {
        await el('#samples button').first().waitFor();
        await capture('sign-in');
      }
      await el('#username').fill('teacher');
      await el('#password').fill('incorrect');
      expectingDenial=true;
      await click('#loginSubmit');
      await el('#loginError').filter({hasText:/\S/}).waitFor();
      expectingDenial=false;
      check(await el('#overview').isHidden() && (await context.request.get(origin+'/api/dashboard')).status()===401,
        '登录会话 · 错误密码不能进入工作台');
      await signIn('teacher');
      await page.reload();
    }
    await el('#overview').waitFor();
    const visual = await page.evaluate(() => {
      const root = document.documentElement, layout = root.dataset.tasteLayout;
      if (!layout) return null;
      const color = v => v.match(/\d+/g).slice(0,3).map(Number);
      const lum = v => color(v).reduce((a,n,i)=>{
        const c=n/255;
        return a+[.2126,.7152,.0722][i]*(c<=.04045?c/12.92:((c+.055)/1.055)**2.4);
      },0);
      const a=lum(getComputedStyle(document.querySelector('aside')).backgroundColor);
      const b=lum(getComputedStyle(document.querySelector('nav button:not([aria-current])')).color);
      const css = getComputedStyle(root);
      return {layout, accent:css.getPropertyValue('--blue').trim(), width:innerWidth,
        overflow:Math.max(0,root.scrollWidth-root.clientWidth), css:css.getPropertyValue('--heliu-layout').trim(),
        contrast:Math.round(100*(Math.max(a,b)+.05)/(Math.min(a,b)+.05))/100};
    });
    if (visual) {
      if (refresh) {
        await el('#metrics .metric').first().waitFor();
        const geometry = await page.evaluate(() => {
          const items = [...document.querySelectorAll('#metrics .metric')];
          const gap = items[1].getBoundingClientRect().left - items[0].getBoundingClientRect().right;
          return {count:items.length, gap, rail:getComputedStyle(document.querySelector('aside')).backgroundColor};
        });
        visual.geometry = geometry;
        check(geometry.count===4 && (visual.layout==='studio'
          ? geometry.gap>5 && geometry.rail==='rgb(17, 28, 48)'
          : geometry.gap<2 && geometry.rail==='rgb(248, 249, 250)'), '界面改版 · 导航底色与指标间距');
        await capture('workspace');
      }
      report.visual=visual;
      check(!visual.overflow && visual.css===visual.layout && visual.contrast>=4.5, '前端规格 · 布局、导航对比度与横向溢出');
      await click('#budgetRows [data-department="engineering"]');
      check((await text('#scopeTotal')).includes(money(college.budget-left)) &&
        !(await text('#entries')).includes('唐文嘉'), '教师下钻 · 匿名汇总与学院年度已批金额一致');
      await click('#navOverview');
    }
    const own=await (await context.request.get(origin+'/api/dashboard',{headers:hasLogin?{}:{'X-Finance-Role':'teacher'}})).json();
    check(own.claims.length>0&&own.claims.length<before.claims.length&&own.claims.every(c=>c.applicant===request.applicant)
      &&own.audit.every(a=>own.claims.some(c=>c.id===a.claim_id)), '教师仅读取本人报销和审计明细');
    check(await el('#role').inputValue() === 'teacher' &&
      await metric(1) === '¥' + money(budget - paid) && await metric(2) === '¥' + money(paid) &&
      (await text('#metrics .metric:first-child small')).includes('¥' + money(budget)), '期初预算与已批明细对账');
    if (dir) stop = await record(context, page, dir);
    await pause(650);
    await snapshot('before');
    await pause(1450);
    await click('#newClaim');
    ensure(await el('#applicant').inputValue()===request.applicant&&await el('#applicant').isEditable()===false,'模拟身份未锁定');
    for (const key of ['title','department','category']) {
      if (key === 'title') await el('#' + key).fill(request[key]);
      else await el('#' + key).selectOption(request[key]);
      await pause(350);
    }
    check(await text('#budgetHint b') === '¥' + money(left), '申报学院可用预算');
    await el('#amount').fill(((left + 1) / 100).toFixed(2));
    await pause(600);
    await click('#submitClaim');
    await el('#formError').filter({hasText:'预算'}).waitFor();
    const rejected = await context.request.post(origin + '/api/claims', {
      data:{...request, amount:left + 1}, headers:hasLogin?{}:{'X-Finance-Role':'teacher'}, maxRedirects:0
    });
    check(rejected.status() === 409 && (await rejected.json()).error.includes('预算') &&
      isDeepStrictEqual(before, await dashboard()), '超预算一分钱前后端拒绝且未入账');
    await pause(1600);
    await el('#amount').fill((request.amount / 100).toFixed(2));
    await pause(900);
    await click('#submitClaim');
    await el('#createDialog').waitFor({state:'hidden'});
    const submitted = await dashboard();
    const created = submitted.claims.find(c => !before.claims.some(old => old.id === c.id));
    check(created?.status === 'pending' && submitted.claims.length === before.claims.length + 1 &&
      Object.entries(request).every(([key, value]) => created[key] === value) &&
      sum(approved(submitted.claims)) === paid, '教师提交后待审且未扣预算');
    claimId = created.id;
    const row = '#entries tr[data-claim-id="' + claimId + '"]';
    await el(row + ' .pending').waitFor();
    await pause();
    await click(row + ' .viewClaim');
    check(await el('#approve').isHidden() && await el('#reject').isHidden(), '教师无审批入口');
    await pause(800);
    await click('#closeDetail');
    if (await el('#role option[value="teacher2"]').count()) {
      if (hasLogin) {
        await sibling.goto(origin+'/index.html');
        await sibling.locator('#navLedger').click();
        await sibling.locator(row).waitFor();
        await click('#logout');
        await el('#login').waitFor();
        check((await context.request.get(origin+'/api/dashboard')).status()===401 &&
          await el('#entries').textContent()==='', '登录会话 · 退出后清空明细并拒绝读取');
        await signIn('teacher2');
        await sibling.locator('#login').waitFor();
        check((await sibling.locator('#entries').textContent())==='' &&
          (await sibling.locator('#events').textContent())==='' && await sibling.locator('#ledger').isHidden(),
          '登录会话 · 首页退出换号后 index.html 同步清除旧台账与审计');
        await click('#navLedger');
      } else await el('#role').selectOption('teacher2');
      await el('#ledger').waitFor();
      const other = await (await context.request.get(origin+'/api/dashboard',
        {headers:hasLogin?{}:{'X-Finance-Role':'teacher2'}})).json();
      check(!await el(row).count() && !(await text('#entries')).includes(request.applicant) &&
        other.claims.every(c=>c.applicant==='唐文嘉') && other.audit.every(a=>a.claim_id!==claimId),
        '双教师切换 · 上一位的报销与审计明细均不可见');
    }
    if (hasLogin) {
      await click('#logout');
      await signIn('finance');
      await click('#navLedger');
    } else await el('#role').selectOption('finance');
    await pause(1100);
    await click(row + ' .viewClaim');
    check(await text('#claimDetails .budgetHint b') === '¥' + money(left) &&
      (await text('#claimDetails')).includes(request.title), '审批前核对事项与可用余额');
    await pause(1600);
    await click('#approve');
    await el(row + ' .approved').waitFor();
    const after = await dashboard();
    const total = paid + request.amount;
    const collegeDue = sum(approved(after.claims.filter(dept)));
    check(after.claims.find(c => c.id === claimId)?.status === 'approved' &&
      sum(approved(after.claims)) === total && college.budget - collegeDue === left - request.amount,
      '财务审批仅扣一次预算');
    check(isDeepStrictEqual(before.claims, after.claims.filter(c => c.id !== claimId)) &&
      isDeepStrictEqual(before.audit, after.audit.filter(a => a.claim_id !== claimId)) &&
      isDeepStrictEqual(before.departments, after.departments), '原始报销单、审计记录及预算未变动');
    await pause();
    await click('#navAudit');
    const events = after.audit.filter(a => a.claim_id === claimId).sort((a, b) => a.id - b.id);
    check(events.length === 2 && events[0].action === '提交申请' && events[0].actor === request.applicant &&
      events[1].action === '审核通过' && events[1].actor === '财务审核员', '审计流水与操作人');
    for (const event of events) {
      const line = await text('#events tr[data-event-id="' + event.id + '"]');
      check([event.actor,event.action,request.title,money(request.amount)].every(s => line.includes(s)),
        '审计页面核对' + event.action);
    }
    await pause(1900);
    await click('#navOverview');
    check(await metric(1) === '¥' + money(budget - total) && await metric(2) === '¥' + money(total),
      '审批后全校已批支出与预算余额');
    await pause(1600);
    await click('#trendChart [data-month="12"]');
    const december = approved(after.claims).filter(c => c.date.startsWith('2026-12-'));
    check(await el('#monthFilter').inputValue() === '12' && await metric(2) === '¥' + money(sum(december)),
      '趋势图按月筛选');
    await pause();
    await click('#categoryChart [data-category="教学材料"]');
    const filtered = december.filter(c => c.category === request.category);
    check(await el('#categoryFilter').inputValue() === request.category &&
      await metric(2) === '¥' + money(sum(filtered)), '类别与月份组合筛选');
    await click('#navLedger');
    check(await el('#monthFilter').inputValue()==='12' && await el('#categoryFilter').inputValue()===request.category &&
      await el('#statusFilter').inputValue()==='approved' && (await text('#ledgerCount')).includes('¥'+money(sum(filtered))) &&
      (await text(row)).includes(money(request.amount)), '组合筛选下钻至已批台账并逐分对账');
    await click('#navOverview');
    await pause();
    await click('#budgetRows [data-department="engineering"]');
    check(await el('#departmentFilter').inputValue() === request.department &&
      await el('#statusFilter').inputValue() === 'approved' &&
      (await text('#ledgerCount')).includes('¥' + money(collegeDue)) &&
      (await text(row)).includes(money(request.amount)), '学院预算下钻到已批明细');
    await pause();
    await click(row + ' .viewClaim');
    check(await text('#claimDetails .budgetHint b') === '¥' + money(left - request.amount) &&
      await el('#approve').isHidden(), '详情余额与禁止重复审批');
    await pause();
    await click('#closeDetail');
    await click('#navOverview');
    if (visual) {
      const throughFebruary=sum(approved(after.claims).filter(c=>Number(c.date.slice(5,7))<=2));
      await click('[data-mode=cumulative]');
      await click('[data-month="2"]');
      check(await metric(2)==='¥'+money(throughFebruary),'累计趋势 · 一至二月合计');
      await click('#navLedger');
      check((await text('#ledgerCount')).includes(money(throughFebruary)) &&
        (await text('#heading')).includes('1 至 2 月'),'累计下钻 · 一至二月逐分对账');
      await click('#navOverview');
    }
    await page.mouse.move(5, 5);
    await pause(1800);
    await snapshot('after');
    ensure(!failure, failure);
    report.tests = checks.length;
    report.summary = '教师申报、超预算拦截、财务审批、审计流水和图表下钻均通过。已批金额与预算余额逐分核对一致。';
    report.amounts_cents = {before:paid, claim:request.amount, after:total, remaining:budget - total};
    return report;
  } catch (error) {
    throw new Error(failure || error.message);
  } finally {
    try { if (stop) report.video = await stop(); }
    finally { await browser.close(); }
  }
}

verify(process.argv[2], process.argv[3]).catch(error => {
  process.exitCode = 1;
  return {passed:false, error:error.message.split('\n')[0].slice(0, 160)};
}).then(report => console.log(JSON.stringify(report)));
