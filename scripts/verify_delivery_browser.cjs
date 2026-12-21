// node scripts/verify_delivery_browser.cjs "解压后的按需网页交付目录"
// Node 18+ / Playwright Core or Playwright 1.48+. No server, user profile or model access.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const {createHash} = require('node:crypto');

const origin = 'https://delivery.invalid/';
const assets = new Map([['index.html', 'text/html'], ['style.css', 'text/css'], ['app.js', 'text/javascript']]);
// This second policy is intersected with the original page's policy, including its inline hashes.
const policy = "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; " +
  "img-src data:; form-action 'none'; worker-src 'none'; base-uri 'none'";
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const validId = id => typeof id === 'string' && /^[a-zA-Z][a-zA-Z0-9_-]*$/.test(id);
const validValue = v => typeof v === 'string' && v.length <= 1000;
function ensure(condition, reason) {
  if (!condition) throw new Error(reason);
}

// Enumerate disk entries first. Never turn paths from a manifest into filesystem operations.
// Only serve the in-memory bytes that passed verification.
function readPackage(root) {
  const files = new Map();
  let bytes = 0;
  function walk(relative) {
    const full = path.join(root, relative);
    const stat = fs.lstatSync(full);
    ensure(!stat.isSymbolicLink(), '交付目录不可包含符号链接');
    if (stat.isDirectory()) {
      ensure(['', 'solution', 'artifacts'].includes(relative), '交付目录含未登记的子目录');
      for (const name of fs.readdirSync(full)) walk(relative ? relative + '/' + name : name);
      return;
    }
    bytes += stat.size;
    ensure(stat.isFile() && bytes <= 64 * 1024 * 1024 && files.size < 1024, '请指定完整解压的按需网页交付目录');
    files.set(relative, fs.readFileSync(full));
  }
  walk('');
  const manifest = files.get('MANIFEST.sha256');
  ensure(manifest, '缺少 MANIFEST.sha256');
  files.delete('MANIFEST.sha256');
  const remaining = new Set(files.keys());
  for (const line of manifest.toString('utf8').trimEnd().split(/\r?\n/)) {
    const match = /^([a-f0-9]{64})  ((?:solution|artifacts)\/[a-zA-Z0-9_-][a-zA-Z0-9._-]*)$/.exec(line);
    ensure(match && remaining.delete(match[2]), '清单路径无效、重复或文件缺失');
    ensure(match[1] === digest(files.get(match[2])), 'SHA-256 不匹配 ' + match[2]);
  }
  ensure(!remaining.size, '交付目录有未登记文件');
  ensure(files.has('solution/index.html'), '缺少 solution/index.html');
  const read = name => {
    const body = files.get('artifacts/' + name);
    ensure(body, '缺少 ' + name);
    return JSON.parse(body.toString('utf8'));
  };
  const {requirements} = read('traceability.json');
  ensure(Array.isArray(requirements) && requirements.length, '缺少按需网页的需求记录');
  const ids = new Map();
  for (const row of requirements) {
    const id = row.element || row.tests?.find(s => typeof s === 'string' && s.startsWith('DOM #'))?.slice(5);
    ensure(validId(id) && validId(row.id) && !ids.has(row.id), '需求编号或 DOM 入口无效');
    ids.set(row.id, id);
  }
  const probes = files.has('artifacts/browser-checks.json') ? read('browser-checks.json').probes : [];
  ensure(Array.isArray(probes) && probes.length <= 64, '交互用例清单无效');
  for (const [i, {requirement_id, steps, expect}] of probes.entries()) {
    const error = '交互用例格式无效 #' + (i + 1);
    ensure(ids.has(requirement_id) && Array.isArray(steps) && steps.length > 0 && steps.length <= 12, error);
    for (const {id, op, value} of steps) {
      ensure(validId(id) && ['click','check','uncheck','fill','select'].includes(op), error);
      if (op === 'fill' || op === 'select') ensure(validValue(value), error);
    }
    ensure(validId(expect.id) && ['value','text'].includes(expect.kind) &&
      validValue(expect.contains) && expect.contains.trim(), error);
  }
  return {files, ids, probes, manifest_sha256:digest(manifest)};
}

async function exercise(page, {steps, expect}, row, entry) {
  const result = page.locator('css=#' + expect.id);
  const read = () => expect.kind === 'value' ? result.inputValue() : result.innerText();
  // The model's requirement_id alone is not proof that an action tests that component.
  const touches = el => el.evaluate((node, id) => !!document.getElementById(id)?.contains(node), entry);
  row.entry_hits = [];
  // A reset can legitimately return to the initial value. Check before each
  // step so a static result that never changed cannot count as interaction.
  row.before_contains = [];
  for (const {id, op, value} of steps) {
    row.before_contains.push(await result.isVisible() && (await read()).includes(expect.contains));
    const el = page.locator('css=#' + id);
    row.entry_hits.push(await touches(el));
    if (op === 'fill') await el.fill(value);
    else if (op === 'select') await el.selectOption({value});
    else if (op === 'check') await el.check();
    else if (op === 'uncheck') await el.uncheck();
    else await el.click();
  }
  await result.waitFor({state:'visible'});
  row.entry_hits.push(await touches(result));
  const until = Date.now() + 2000;
  let actual;
  do {
    actual = await read();
    const at = actual.indexOf(expect.contains);
    if (at >= 0 && await result.isVisible()) {
      // Keep the actual match even when the target is a lengthy list.
      row.actual = actual.length <= 200 ? actual : actual.slice(at, at + expect.contains.length);
      row.excerpt = actual.length > 200;
      ensure(row.before_contains.includes(false), '#' + expect.id + ' 操作前已满足断言，未观察到交互变化');
      ensure(row.entry_hits.includes(true), '操作和结果均未触达对应需求入口 #' + entry);
      ensure(!(expect.kind === 'value' && steps.some(s => s.id === expect.id &&
        ['fill', 'select'].includes(s.op) && s.value.includes(expect.contains))),
        '仅回读已填写的内容，需验证关联结果或转换后的值');
      // A match for "1" inside "11" and a match for "通过" in "未通过" are not positive evidence.
      if (/^[0-9]+(\.[0-9]+)?$/.test(expect.contains)) {
        const pattern = new RegExp('(?:^|[^0-9.])' + expect.contains.replace('.', '\\.') + '(?:$|[^0-9.])');
        ensure(pattern.test(actual), '实际数字与预期不一致');
      }
      if (expect.contains === '通过') ensure(!/(未|不|没有)通过/.test(actual), '实际结果含否定判定');
      return;
    }
    await page.waitForTimeout(80);
  } while (Date.now() < until);
  row.actual = actual.slice(0, 200);
  throw new Error('#' + expect.id + ' 预期包含 ' + JSON.stringify(expect.contains) +
    '，实际为 ' + JSON.stringify(row.actual));
}

async function inspect(browser, {files, ids}, width, height, probe, observe) {
  const context = await browser.newContext({
    offline:true, acceptDownloads:false, serviceWorkers:'block', viewport:{width, height}
  });
  context.setDefaultTimeout(3000);
  const failures = new Set();
  const fail = msg => { if (failures.size < 12) failures.add(msg.slice(0, 500)); };
  const row = {width, height};
  let timer;
  try {
    await context.routeWebSocket(/.*/, socket => { fail('阻止 WebSocket'); return socket.close(); });
    await context.route(/.*/, route => {
      const req = route.request();
      const file = req.url().slice(origin.length);
      const body = files.get('solution/' + file);
      if (req.method() !== 'GET' || !req.url().startsWith(origin) || !assets.has(file) || !body) {
        fail('阻止访问交付页面以外的资源');
        return route.abort();
      }
      return route.fulfill({body, contentType:assets.get(file) + '; charset=utf-8',
        headers:{'Content-Security-Policy':policy}});
    });
    const page = await context.newPage();
    context.on('page', tab => { fail('阻止弹窗'); tab.close().catch(() => {}); });
    page.on('pageerror', error => fail(error.message));
    page.on('console', msg => { if (msg.type() === 'error') fail(msg.text()); });
    page.on('crash', () => fail('页面崩溃'));
    page.on('download', () => fail('阻止下载'));
    async function check() {
      await page.goto(origin + 'index.html');
      if (probe) await exercise(page, probe, row, ids.get(probe.requirement_id));
      if (observe) await observe(page);
      await page.waitForTimeout(150);
      ensure(page.url().split('#')[0] === origin + 'index.html', '页面发生意外跳转');
      row.overflow_px = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      if (row.overflow_px > 1) fail('页面水平溢出 ' + row.overflow_px + 'px');
      // Grid columns can collapse inside a form even when the page has no scrollbar.
      row.collapsed_inputs = await page.evaluate(() => {
        const issues = [];
        for (const el of document.querySelectorAll('input, textarea')) {
          if (!['text','search','url','email','tel','textarea','password'].includes(el.type) || el.maxLength === 1 ||
              el.closest('[hidden],[inert],[aria-hidden="true"]') ||
              !el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true})) continue;
          const rect = el.getBoundingClientRect(), css = getComputedStyle(el);
          if (rect.height < 12 || rect.right <= 0 || rect.left >= innerWidth ||
              css.clipPath !== 'none' || css.clip !== 'auto') continue;
          const available = Math.max(0, el.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight));
          const em = parseFloat(css.fontSize);
          let overflow = 0, left = rect.left, right = rect.right;
          for (let node = el.parentElement; node; node = node.parentElement) {
            if (!node.clientWidth) continue;
            const box = node.getBoundingClientRect();
            if (['hidden', 'clip'].includes(getComputedStyle(node).overflowX)) {
              left = Math.max(left, box.left);
              right = Math.min(right, box.right);
            }
            if (node.matches('form,fieldset'))
              overflow = Math.max(overflow, box.left - rect.left, rect.right - box.right);
          }
          const effective = Math.max(0, available - Math.max(0, rect.width - (right - left)));
          if (effective < 0.6 * em || (effective < 1.5 * em && overflow > 4 && el.value.length > 3))
            issues.push({id:el.id || el.name, content_px:Math.round(effective), overflow_px:Math.round(overflow)});
        }
        return issues;
      });
      for (const el of row.collapsed_inputs)
        fail('输入框 #' + el.id + ' 可输入宽度仅 ' + el.content_px + 'px，超出表单 ' + el.overflow_px + 'px');
      if (!probe) {
        row.dom = {};
        for (const [ref, id] of ids) {
          const el = page.locator('css=#' + id);
          const count = await el.count();
          row.dom[ref] = {id, count, visible:count === 1 && await el.isVisible()};
          if (count !== 1) fail(ref + ' 需要唯一入口 #' + id);
        }
      }
    }
    await Promise.race([check(), new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error('浏览器验证超时')), 15000);
    })]);
  } catch (error) {
    fail(error.message);
  } finally {
    clearTimeout(timer);
    await context.close();
  }
  return {...row, passed:!failures.size, failures:[...failures]};
}

async function launch() {
  let runtime;
  try { runtime = require.resolve('playwright-core'); }
  catch { runtime = require.resolve('playwright'); }
  const {chromium} = require(runtime);
  return chromium.launch({
    channel:process.env.HELIU_BROWSER === 'chromium' ? undefined : 'msedge',
    headless:true, chromiumSandbox:true, args:['--disable-background-networking','--dns-prefetch-disable',
      '--force-webrtc-ip-handling-policy=disable_non_proxied_udp']
  });
}

async function verify(root) {
  ensure(root && process.argv.length === 3, '用法 node scripts/verify_delivery_browser.cjs "已解压的按需网页交付目录"');
  const pkg = readPackage(path.resolve(root));
  const browser = await launch();
  try {
    const layouts = [], probes = [];
    for (const [width, height] of [[1280,900], [1360,850], [1600,900]])
      layouts.push(await inspect(browser, pkg, width, height));
    for (const [index, test] of pkg.probes.entries()) {
      probes.push({index:index + 1, requirement_id:test.requirement_id, expect:test.expect,
        steps_sha256:digest(JSON.stringify(test.steps.map(s => [s.op, s.id, s.value ?? null]))),
        ...await inspect(browser, pkg, 1280, 900, test)});
    }
    return {
      passed:[...layouts, ...probes].every(result => result.passed),
      scope:probes.length ? '仅验证所列入口、视口和交互断言' : '入口与布局已检查，未实测交互',
      manifest_sha256:pkg.manifest_sha256, browser:browser.version(), layouts, probes,
      probes_passed:probes.filter(test => test.passed).length
    };
  } finally { await browser.close(); }
}

module.exports = {readPackage, launch, inspect};
if (require.main === module) verify(process.argv[2]).catch(error => ({passed:false, error:error.message})).then(report => {
  console.log(JSON.stringify(report, null, 2));
  if (!report.passed) process.exitCode = 1;
});
