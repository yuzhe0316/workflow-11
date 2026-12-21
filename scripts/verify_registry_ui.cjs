'use strict';
// Only a fresh local instance is accepted. Never edit or delete a seed row.
const {chromium} = require('playwright-core');
const {isDeepStrictEqual: equal} = require('node:util');
const origin = process.argv[2] || '';
const checks = [];
let step = '启动';
function ensure(ok, reason) { if (!ok) throw Error(reason); }

async function main() {
  ensure(/^http:\/\/127\.0\.0\.1:[1-9]\d{3,4}$/.test(origin) &&
    new URL(origin).origin === origin && Number(new URL(origin).port) >= 1024, '仅支持本机临时端口');
  const browser = await chromium.launch({
    channel:process.env.HELIU_BROWSER === 'chromium' ? undefined : 'msedge',
    headless:true, chromiumSandbox:true, args:['--disable-background-networking','--dns-prefetch-disable']
  });
  try {
    const context = await browser.newContext({viewport:{width:1360,height:850}, locale:'zh-CN',
      acceptDownloads:false, serviceWorkers:'block'});
    context.setDefaultTimeout(6000);
    const call = async (role, path='/api/dashboard', body, expected=200) => {
      const response = await context.request.fetch(origin + path, {
        headers:{'X-User':role}, method:body ? 'POST' : 'GET', data:body, maxRedirects:0
      });
      ensure(response.status() === expected, path + ' 预期 ' + expected + '，实际 ' + response.status());
      if (expected === 200) return response.json();
    };
    const initial = await call('admin');
    const {config, records:seed} = initial;
    ensure(initial.audit_count === 0 && seed.length >= 2 && seed.every((r,i) =>
      Number.isSafeInteger(r.id) && r.id > (seed[i-1]?.id || 0) && r.version === 1 &&
      config.categories.includes(r.category) && config.statuses.includes(r.status) &&
      Number.isSafeInteger(r.value)), '请使用未操作过的临时台账');
    let failure, allowedWrite;
    const fail = reason => { failure ||= reason; };
    await context.routeWebSocket(/.*/, socket => { fail('禁止额外连接'); return socket.close(); });
    await context.route(/.*/, async route => {
      const req = route.request(), url = new URL(req.url());
      let expected = 0;
      if (url.origin === origin && !url.search) {
        if (req.method() === 'GET' && ['/','/style.css','/app.js','/api/dashboard'].includes(url.pathname)) {
          expected = 200;
        } else if (req.method() === 'POST' && allowedWrite?.path === url.pathname &&
                   req.headers()['x-user'] === 'admin' && equal(req.postDataJSON(), allowedWrite.body)) {
          expected = allowedWrite.status;
          allowedWrite = null;
        }
      }
      if (expected) {
        const response = await route.fetch({maxRedirects:0}).catch(() => null);
        if (response?.status() === expected) return route.fulfill({response});
      }
      fail('访问了未授权地址、提交内容不符或请求失败');
      return route.abort();
    });
    const page = await context.newPage();
    context.on('page', pop => { fail('禁止额外窗口'); pop.close().catch(() => {}); });
    page.on('pageerror', () => fail('脚本异常'));
    page.on('console', msg => { if (msg.type() === 'error') fail('控制台报错'); });
    page.on('crash', () => fail('页面崩溃'));
    page.on('download', () => fail('禁止下载'));
    const el = selector => page.locator(selector);
    const loaded = () => el('#dashboard[aria-busy="false"]:visible').waitFor();
    const check = async (name, verify) => {
      step = name;
      await verify();
      ensure(!failure, failure);
      checks.push(name);
    };
    const rows = async records => {
      const actual = await el('#rows tr[data-id]:visible').evaluateAll(list => list.map(r => [
        r.dataset.id, r.querySelector('[data-name]').textContent, r.cells[1].textContent,
        r.cells[2].textContent, r.querySelector('[data-value]').textContent
      ]));
      ensure(equal(actual, records.map(r => [String(r.id),r.name,r.category,r.status,String(r.value)])),
        '页面记录与预期明细不一致');
      ensure(await el('#empty').isVisible() === !records.length, '空结果提示不符');
    };
    const reconcile = async (records, changes) => {
      const summary = config.categories.map(category => {
        const subset = records.filter(r => r.category === category);
        return {category, count:subset.length, total:subset.reduce((sum,r) => sum + r.value,0)};
      });
      for (const user of ['admin','viewer']) {
        const result = await call(user);
        ensure(equal(result.records,records) && equal(result.config,config), '服务记录或字段与预期不一致');
        ensure(equal(result.summary,summary), '接口分类统计与逐行计算结果不一致');
        ensure(result.audit_count === changes, '成功操作次数与审计数不一致');
      }
      const groups = await el('button[data-category]:visible').evaluateAll(list => list.map(button => [
        button.dataset.category,button.querySelector('[data-count]').textContent,
        button.querySelector('[data-total]').textContent,button.querySelector('progress').value
      ]));
      ensure(equal(groups,summary.map(r => [r.category,String(r.count),String(r.total),r.total])),
        '图表或分类汇总与明细不符');
      const total = records.reduce((n,r) => n + r.value,0);
      ensure(await el('#sum').textContent() === total.toLocaleString('zh-CN'), '合计与明细不符');
      ensure((await el('#notice').textContent()).includes('已记录 ' + changes + ' 次变更'), '页面审计计数不符');
    };
    const write = async (button,path,body,status) => {
      allowedWrite = {path,body,status};
      const [response] = await Promise.all([
        page.waitForResponse(reply => reply.url() === origin + path && reply.request().method() === 'POST'),
        el(button).click()
      ]);
      ensure(!allowedWrite && response.status() === status, '写入请求或响应不符');
      await el('#editor').waitFor({state:'hidden'});
      await loaded();
      return response.json();
    };
    let name = '界面验收记录';
    while (seed.some(r => r.name.includes(name))) name += '甲';
    const sample = {name,category:config.categories[0],status:config.statuses[0],value:1234};
    const change = {...sample,category:config.categories[1],status:config.statuses[1],value:37};
    let created, edited;
    const row = () => el('#rows tr[data-id="' + created.id + '"]');
    await check('清单 · 标题、字段和明细', async () => {
      await page.goto(origin);
      await loaded();
      ensure(await el('#title').textContent() === config.title && await el('#brand').textContent() === config.brand &&
        await el('#name-heading').textContent() === config.name_label &&
        (await el('#value-heading').textContent()).includes(config.value_label) &&
        await el('#unit').textContent() === config.value_unit, '标题、列名或计量单位不符');
      await rows(seed);
    });
    await check('清单 · 桌面无水平溢出', async () => {
      for (const width of [1280,1360]) {
        await page.setViewportSize({width,height:850});
        ensure(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
          document.querySelector('table').getBoundingClientRect().right <= innerWidth), '表格超出窗口');
      }
    });
    await check('分类对账 · 初始分类和合计', () => reconcile(seed,0));
    await check('检索 · 名称、空结果与重置', async () => {
      const query = seed[0].name.slice(0,32);
      await el('#search').fill(query);
      await rows(seed.filter(r => r.name.toLowerCase().includes(query.toLowerCase())));
      await el('#search').fill(name);
      await rows([]);
      await el('#search').clear();
      await rows(seed);
    });
    await check('状态筛选 · 包括无记录的状态', async () => {
      for (const status of config.statuses) {
        await el('#filter-status').selectOption({value:status});
        await rows(seed.filter(r => r.status === status));
      }
      await el('#filter-status').selectOption({value:''});
      await rows(seed);
    });
    await check('下钻 · 每个分类均可查看和返回', async () => {
      for (const [i,category] of config.categories.entries()) {
        const button = el('button[data-category]').nth(i);
        await button.click();
        ensure(await button.getAttribute('aria-pressed') === 'true', '分类未选中');
        await rows(seed.filter(r => r.category === category));
        await button.click();
        ensure(await button.getAttribute('aria-pressed') === 'false', '分类未取消');
        await rows(seed);
      }
    });
    await check('只读 · 无新增、编辑或删除入口', async () => {
      await el('#role').selectOption('viewer');
      await loaded();
      await rows(seed);
      ensure(!await el('#add:visible,[data-edit]:visible,[data-delete]:visible').count(), '只读身份可见写入入口');
    });
    await check('只读 · 服务端拒绝写入', async () => {
      await call('viewer','/api/records',sample,403);
      await reconcile(seed,0);
      await el('#role').selectOption('admin');
      await loaded();
    });
    await check('非法值 · 负数被拦截且保留输入', async () => {
      await el('#add').click();
      await el('#name').fill(name);
      await el('#category').selectOption({value:sample.category});
      await el('#status').selectOption({value:sample.status});
      await el('#value').fill('-1');
      await el('#save').click();
      await el('#error').waitFor();
      ensure((await el('#error').textContent()).trim() && await el('#name').inputValue() === name, '缺少反馈或输入丢失');
      await call('admin','/api/records',{...sample,value:-1},400);
      ensure(equal(await call('admin'),initial), '非法操作改变了台账');
    });
    await check('新增 · 纠正输入后只写入一次', async () => {
      await el('#value').fill(String(sample.value));
      created = await write('#save','/api/records',sample,201);
      ensure(Number.isSafeInteger(created.id) && created.id > seed.at(-1).id &&
        equal(created,{...sample,id:created.id,version:1}), '新增回执不符');
      await rows([...seed,created]);
    });
    await check('分类对账 · 新增后明细、图表与审计', () => reconcile([...seed,created],1));
    await check('修改 · 切换分类、状态和数量', async () => {
      await row().locator('[data-edit]').click();
      ensure(await el('#name').inputValue() === name && await el('#value').inputValue() === String(sample.value),
        '编辑未带入原记录');
      await el('#category').selectOption({value:change.category});
      await el('#status').selectOption({value:change.status});
      await el('#value').fill(String(change.value));
      edited = await write('#save','/api/records/' + created.id + '/update',{...change,version:1},200);
      ensure(equal(edited,{...change,id:created.id,version:2}), '变更回执不符');
      await rows([...seed,edited]);
    });
    await check('修改 · 拒绝旧版覆盖', async () => {
      await call('admin','/api/records/' + created.id + '/update',{...sample,version:1},409);
      await reconcile([...seed,edited],2);
    });
    await check('刷新 · 变更后保持分类与明细', async () => {
      await page.reload();
      await loaded();
      await rows([...seed,edited]);
      await reconcile([...seed,edited],2);
    });
    await check('删除 · 取消确认不改变数据', async () => {
      await row().locator('[data-delete]').click();
      await el('#cancel').click();
      await reconcile([...seed,edited],2);
    });
    await check('删除 · 确认后仅移除本次新增记录', async () => {
      await row().locator('[data-delete]').click();
      const result = await write('#confirm-delete','/api/records/' + created.id + '/delete',{version:2},200);
      ensure(equal(result,{id:created.id,deleted:true}), '删除回执不符');
      await rows(seed);
    });
    await check('审计 · 三笔有效写入，失败与取消不计入', () => reconcile(seed,3));
    await check('刷新 · 删除结果与图表持久一致', async () => {
      await page.reload();
      await loaded();
      await rows(seed);
      await reconcile(seed,3);
    });
    return {passed:true,tests:checks.length,checks,browser:browser.version(),domain:'registry',audit_entries:3,
      summary:'已从管理和只读页面复核筛选、增改删、输入恢复、版本冲突、分类下钻与审计计数。'};
  } finally {
    await browser.close();
  }
}
main().then(report => console.log(JSON.stringify(report))).catch(err => {
  console.log(JSON.stringify({passed:false,tests:checks.length,checks,step,error:step + ' · ' + err.message.slice(0,130)}));
  process.exitCode=1;
});
