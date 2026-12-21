'use strict';
// Run only against a fresh loopback instance. Never buy or modify a seed listing.
const {chromium} = require('playwright-core');
const {isDeepStrictEqual: equal} = require('node:util');
const origin = process.argv[2] || '';
const checks = [];
const users = ['alice', 'bob', 'chen'];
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
    const call = async (user, path='/api/dashboard', body, expected=200) => {
      const response = await context.request.fetch(origin + path, {
        headers:{'X-User':user}, method:body ? 'POST' : 'GET', data:body, maxRedirects:0
      });
      ensure(response.status() === expected, path + ' 预期 ' + expected + '，实际 ' + response.status());
      if (expected === 200) return response.json();
    };
    const initial = await call('alice');
    const {config, listings:seed} = initial;
    ensure(initial.audit_count === 0 && initial.orders.length === 0 && seed.length >= 2 && seed.length <= 12 &&
      seed.every((r,i) => Number.isSafeInteger(r.id) && r.id > (seed[i-1]?.id || 0) && r.seller === 'alice' &&
        r.status === 'available' && config.categories.includes(r.category) &&
        Number.isSafeInteger(r.price_cents) && r.price_cents > 0), '请使用未操作过的临时市集');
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
                   req.headers()['x-user'] === allowedWrite.user) {
          try {
            if (equal(req.postDataJSON(), allowedWrite.body)) {
              expected = allowedWrite.status;
              allowedWrite = null;
            }
          } catch { fail('提交格式不符'); }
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
    const loaded = () => el('body[aria-busy="false"]:visible').waitFor();
    const check = async (name, verify) => {
      step = name;
      await verify();
      ensure(!failure, failure);
      checks.push(name);
    };
    const write = async (button,user,path,body,status) => {
      allowedWrite = {path,user,body,status};
      const [response] = await Promise.all([
        page.waitForResponse(reply => reply.url() === origin + path && reply.request().method() === 'POST'),
        el(button).click()
      ]);
      ensure(!allowedWrite && response.status() === status, '写入请求或响应不符');
      await el(button).waitFor({state:'hidden'});
      await loaded();
      return response.json();
    };
    const listings = [...seed], orders = [];
    const personal = user => orders.filter(r => r.seller === user || r.buyer === user);
    const reconcile = async count => {
      for (const user of users) {
        const current = await call(user);
        ensure(equal(current.config,config) && equal(current.listings,listings), '商品配置、价格或库存状态不符');
        ensure(equal(current.orders,personal(user)), '订单明细或身份隔离不符');
        ensure(current.audit_count === count, '成功操作次数与审计数不一致');
      }
      ensure(await el('#audit').textContent() === '已记录 ' + count + ' 次操作', '页面审计计数不符');
    };
    const cards = async (expected=listings) => {
      const visible = await el('[data-listing]:visible').evaluateAll(nodes => nodes.map(node => [
        node.dataset.listing, node.dataset.status, node.querySelector('[data-name]').textContent.trim(),
        Number(node.querySelector('[data-price]').textContent.replace(/[¥￥,\s元]/g,''))
      ]));
      visible.sort((a,b) => Number(a[0])-Number(b[0]));
      ensure(equal(visible,expected.map(r => [String(r.id),r.status,r.title,r.price_cents / 100])),
        '商品卡片的标题、状态或价格与预期不一致');
      ensure(await el('#empty').isVisible() === !expected.length, '商品空结果提示不符');
    };
    const market = async () => {
      await el('#market-tab').click();
      await loaded();
      await cards();
    };
    const switchTo = async user => {
      await el('#user').selectOption({value:user});
      await loaded();
      ensure(await el('#user').inputValue() === user && !await el('#search').inputValue() &&
        !await el('#category-filter').inputValue(), '身份切换或筛选重置失败');
      await cards();
    };
    const orderList = async user => {
      await el('#orders-tab').click();
      await loaded();
      const visible = await el('[data-order]:visible').evaluateAll(nodes => nodes.map(node =>
        [node.dataset.order,node.dataset.status]));
      visible.sort((a,b) => Number(a[0])-Number(b[0]));
      ensure(equal(visible,personal(user).map(r => [String(r.id),r.status])), '订单列表泄露、缺失或状态错误');
      ensure(await el('#empty').isVisible() === !visible.length, '订单空结果提示不符');
      for (const row of personal(user)) {
        const card = el('[data-order="' + row.id + '"]');
        for (const [action,available] of Object.entries({
          cancel:user === row.buyer && row.status === 'pending',
          handover:user === row.seller && row.status === 'pending',
          confirm:user === row.buyer && row.status === 'handed_over'
        })) {
          ensure(await card.locator('[data-' + action + ']:visible:enabled').count() === Number(available),
            '订单操作与当前身份或状态不匹配 · ' + action);
        }
      }
    };
    let name = '验收用折叠灯';
    while (seed.some(r => r.title.includes(name))) name += '甲';
    const sample = {title:name,category:config.categories.at(-1),description:'可调亮度，含充电线。',price_cents:12345};
    let item;
    const buyPath = () => '/api/listings/' + item.id + '/buy';
    const buyButton = () => el('[data-listing="' + item.id + '"] [data-buy]:visible:enabled');
    const buy = async () => {
      await buyButton().click();
      const receipt = await write('#confirm-buy','bob',buyPath(),{},201);
      const order = {id:receipt.id,listing_id:item.id,buyer:'bob',seller:'alice',price_cents:sample.price_cents,status:'pending'};
      ensure(Number.isSafeInteger(order.id) && order.id > (orders.at(-1)?.id || 0) && equal(receipt,order),
        '购买回执、买卖方或价格有误');
      orders.push(order);
      item.status = 'reserved';
      await orderList('bob');
    };
    const act = async (user,action,state,stock) => {
      const order = orders.at(-1);
      await el('[data-order="' + order.id + '"] [data-' + action + ']').click();
      const receipt = await write('#confirm-action',user,'/api/orders/' + order.id + '/' + action,{},200);
      order.status = state;
      item.status = stock;
      ensure(equal(receipt,order), '订单操作回执不符');
      await orderList(user);
      await market();
    };
    await check('清单 · 标题、初始身份和商品价格', async () => {
      await page.goto(origin);
      await loaded();
      ensure(await el('#title').textContent() === config.title && await el('#brand').textContent() === config.brand &&
        await el('#user').inputValue() === 'alice',
        '市集标题或初始身份不符');
      await cards();
      await reconcile(0);
    });
    await check('清单 · 桌面宽度无水平溢出', async () => {
      for (const width of [1280,1360]) {
        await page.setViewportSize({width,height:850});
        ensure(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), '页面超出窗口');
      }
    });
    await check('检索 · 标题子串、空结果与重置', async () => {
      const query = [...seed[0].title].slice(0,3).join('').trim();
      await el('#search').fill(query);
      await cards(seed.filter(r => r.title.toLowerCase().includes(query.toLowerCase())));
      await el('#search').fill(name);
      await cards([]);
      await el('#search').clear();
      await cards();
    });
    await check('分类 · 各类商品与全部商品', async () => {
      for (const category of config.categories) {
        await el('#category-filter').selectOption({value:category});
        await cards(seed.filter(r => r.category === category));
      }
      await el('#category-filter').selectOption({value:''});
      await cards();
    });
    await check('价格 · 拦截零价且保留输入', async () => {
      await el('#publish').click();
      await el('#name').fill(name);
      await el('#category').selectOption({value:sample.category});
      await el('#description').fill(sample.description);
      await el('#price').fill('0');
      await el('#submit-publish').click();
      await el('#error').waitFor();
      ensure((await el('#error').textContent()).trim() && await el('#name').inputValue() === name, '错误提示或内容保留失败');
      await call('alice','/api/listings',{...sample,price_cents:0},400);
      await reconcile(0);
    });
    await check('发布 · 更正为 123.45 元后仅新增一次', async () => {
      await el('#price').fill('123.45');
      const receipt = await write('#submit-publish','alice','/api/listings',sample,201);
      item = {...sample,id:receipt.id,seller:'alice',status:'available'};
      ensure(Number.isSafeInteger(item.id) && item.id > seed.at(-1).id && equal(receipt,item), '发布回执不符');
      listings.push(item);
      await cards();
      await reconcile(1);
    });
    await check('下单 · 禁止卖家自购', async () => {
      ensure(!await buyButton().count(), '卖家可购买自己的商品');
      await call('alice',buyPath(),{},403);
      await reconcile(1);
    });
    await check('价格 · 升降序按金额排列', async () => {
      for (const [value,direction] of [['asc',1],['desc',-1]]) {
        await el('#sort').selectOption({value});
        const actual = await el('[data-listing]:visible').evaluateAll(nodes => nodes.map(n => Number(n.dataset.listing)));
        const expected = [...listings].sort((a,b) => direction * (a.price_cents - b.price_cents));
        ensure(equal(actual,expected.map(r => r.id)), '价格排序不符');
      }
      await el('#sort').selectOption({value:''});
    });
    await check('下单 · 切换买家并预订商品', async () => {
      await el('#search').fill(name);
      await el('#category-filter').selectOption({value:sample.category});
      await cards([item]);
      await switchTo('bob');
      await buy();
      await reconcile(2);
    });
    await check('抢购 · 已预订商品拒绝另一买家下单', async () => {
      await switchTo('chen');
      ensure(!await buyButton().count(), '已预订商品仍可购买');
      await call('chen',buyPath(),{},409);
      await reconcile(2);
    });
    await check('隔离 · 第三人不可查看或取消订单', async () => {
      await orderList('chen');
      await call('chen','/api/orders/' + orders[0].id + '/cancel',{},403);
      await reconcile(2);
    });
    await check('取消 · 买家取消后恢复可售', async () => {
      await switchTo('bob');
      await orderList('bob');
      await act('bob','cancel','cancelled','available');
      await reconcile(3);
    });
    await check('下单 · 重新购买保留旧订单', async () => {
      await buy();
      await call('bob','/api/orders/' + orders[0].id + '/cancel',{},409);
      await reconcile(4);
    });
    await check('交付 · 买家不能代替卖家交付或提前收货', async () => {
      const prefix = '/api/orders/' + orders[1].id + '/';
      await call('bob',prefix + 'handover',{},403);
      await call('bob',prefix + 'confirm',{},409);
      await reconcile(4);
    });
    await check('交付 · 卖家交付后保持预订', async () => {
      await switchTo('alice');
      await orderList('alice');
      await act('alice','handover','handed_over','reserved');
      await call('alice','/api/orders/' + orders[1].id + '/confirm',{},403);
      await reconcile(5);
    });
    await check('收货 · 买家确认后标记售出', async () => {
      await switchTo('bob');
      await orderList('bob');
      await act('bob','confirm','completed','sold');
      await reconcile(6);
    });
    await check('分类 · 按交易状态筛选区分已售和在售', async () => {
      for (const value of ['available','reserved','sold']) {
        await el('#status-filter').selectOption({value});
        await cards(listings.filter(r => r.status === value));
      }
      await el('#status-filter').selectOption({value:''});
    });
    await check('抢购 · 已售商品不可重复购买', async () => {
      await switchTo('chen');
      ensure(!await buyButton().count(), '已售商品仍可购买');
      await call('chen',buyPath(),{},409);
      await orderList('chen');
    });
    await check('刷新 · 商品和历史订单持久一致', async () => {
      await switchTo('alice');
      await page.reload();
      await loaded();
      await market();
      await orderList('alice');
    });
    await check('审计 · 仅六笔有效写入，拒绝和冲突不计入', () => reconcile(6));
    return {passed:true,tests:checks.length,checks,browser:browser.version(),domain:'exchange',audit_entries:6,
      summary:'已核对商品检索、分类、定价、抢购冲突、取消重购、交付收货、订单隔离和刷新后的交易结果。'};
  } finally {
    await browser.close();
  }
}
main().then(report => console.log(JSON.stringify(report))).catch(err => {
  console.log(JSON.stringify({passed:false,tests:checks.length,checks,step,error:step + ' · ' + err.message.slice(0,130)}));
  process.exitCode=1;
});
