// Offline fixtures. Optional argument: path to the extracted Mochi single-page release.
'use strict';
const {readPackage, launch, inspect} = require('./verify_delivery_browser.cjs');
const {createHash} = require('node:crypto');
const path = require('node:path');
const assert = require('node:assert/strict');
const views = [[1280,900], [1360,850], [1600,900]];

async function guard(browser) {
  const contents = '<main id="first"><button id="clicker">start</button></main>' +
    '<input id="second"><script>document.getElementById("clicker").onclick=e=>e.target.textContent="11"</script>';
  const fixture = {
    files:new Map([['solution/index.html', Buffer.from(contents)]]),
    ids:new Map([['R1','first'], ['R2','second']])
  };
  const click = {requirement_id:'R1', steps:[{op:'click',id:'clicker'}],
                 expect:{kind:'text', id:'clicker', contains:'11'}};
  const echo = {requirement_id:'R2', steps:[{op:'fill',id:'second',value:'echo'}],
                expect:{kind:'value',id:'second',contains:'echo'}};
  for (const [probe, reason] of [
    [click, null],
    [{...click,requirement_id:'R2'},'未触达'],
    [{...click,expect:{...click.expect,contains:'1'}},'数字与预期不一致'],
    [echo,'仅回读']
  ]) {
    const result = await inspect(browser, fixture, 1280, 900, probe);
    assert.equal(result.passed, !reason, JSON.stringify(result));
    if (reason) assert(result.failures.some(s=>s.includes(reason)),JSON.stringify(result));
  }
  console.log('通用交互通过，跨需求错标、数值子串、直接回读均已拦截');
}

function ratio(hex) {
  const [r,g,b] = hex.slice(1).match(/../g).map(value => {
    const c = parseInt(value,16)/255;
    return c <= 0.04045 ? c / 12.92 : Math.pow((c+0.055)/1.055,2.4);
  });
  return 1.05/(r*0.2126 + g*0.7152 + b*0.0722 + 0.05);
}

async function keyboardAndMath(page) {
  const text = id => page.locator('#'+id).innerText();
  const fg = page.locator('#fg-text'), bg = page.locator('#bg-text');
  const picker = page.locator('#fg-picker'), error = page.locator('#fg-error');
  assert.equal(await text('ratio'), '21.00:1');
  assert.equal(await text('verdict'), '通过');
  await fg.fill('#ffffff');
  assert.equal(await text('ratio'), '1.00:1');
  assert.equal(await text('verdict'), '未通过');
  const boundary = '#786fac';
  assert(ratio(boundary) < 4.5 && ratio(boundary).toFixed(2) === '4.50');
  await fg.fill(boundary);
  assert.equal(await text('ratio'), '4.50:1');
  assert.equal(await text('verdict'), '未通过');
  assert.equal(await picker.inputValue(),boundary);
  await fg.fill('#12');
  assert(!await error.isVisible());
  await fg.press('Tab');
  await error.waitFor({state:'visible'});
  assert((await error.innerText()).includes('RRGGBB'));
  assert.equal(await text('ratio'), '4.50:1');
  await fg.fill('bad');
  await fg.press('Tab');
  assert((await error.innerText()).includes('#'));
  await fg.fill('#123456');
  assert(!await error.isVisible());
  assert.equal(await text('ratio'), ratio('#123456').toFixed(2)+':1');
  await picker.fill('#477199');
  assert.equal(await fg.inputValue(),'#477199');
  await page.locator('#swap-button').press('Enter');
  assert.equal(await fg.inputValue(),'#ffffff');
  assert.equal(await bg.inputValue(),'#477199');
  await page.locator('#reset-button').press('Space');
  assert.equal(await fg.inputValue(),'#000000');
  assert.equal(await bg.inputValue(),'#ffffff');
  assert.equal(await text('ratio'), '21.00:1');
}

function mutate(original, tag, from, to) {
  // Mutate isolated in-memory copies only. A valid CSP for the changed block
  // ensures it is the assertion that catches the defect, not a CSP violation.
  const files = new Map(original.files);
  let page = files.get('solution/index.html').toString('utf8');
  const body = page.split('<'+tag+'>')[1].split('</'+tag+'>')[0];
  const changed = body.replace(from,to);
  assert.notEqual(body,changed);
  const hash = source => createHash('sha256').update(source.replace(/\r\n?/g,'\n')).digest('base64');
  assert(page.includes('sha256-'+hash(body)), '缺少原始 CSP 摘要');
  page = page.replace('sha256-'+hash(body),'sha256-'+hash(changed)).replace(body,()=>changed);
  files.set('solution/index.html', Buffer.from(page));
  return {...original,files};
}

async function mochi(browser, dir) {
  const original = readPackage(path.resolve(dir));
  for (const [w,h] of views) {
    const row = await inspect(browser,original,w,h,null,keyboardAndMath);
    // Show real layout findings even if the existing sample has a known issue.
    console.log(w+'×'+h, row.passed ? '通过' : '未通过', row.failures);
    assert(row.failures.every(s=>s.includes('输入框')), JSON.stringify(row));
    assert(row.dom && row.overflow_px === 0);
  }
  const math = mutate(original, 'script', 'ratio >= THRESHOLD', 'Number(ratio.toFixed(2)) >= THRESHOLD');
  const event = mutate(original, 'script', '    swapColors();', '    /* disabled */');
  const layout = mutate(original, 'style', '#color-inputs label{',
    '@media(min-width:1350px) and (max-width:1370px){#color-inputs #fg-text{width:6px!important}}#color-inputs label{');
  const fill = {requirement_id:'R2',steps:[{op:'fill',id:'fg-text',value:'#786fac'}],
                expect:{id:'verdict',kind:'text',contains:'未通过'}};
  const click = {requirement_id:'R7',steps:[{op:'click',id:'swap-button'}],
                 expect:{id:'fg-text',kind:'value',contains:'#ffffff'}};
  for (const [candidate,probe,label] of [[math,fill,'舍入后误判'],[event,click,'交换事件丢失']]) {
    const control = await inspect(browser,original,1280,900,probe);
    assert.equal(control.actual, probe.expect.contains, JSON.stringify(control));
    const row = await inspect(browser,candidate,1280,900,probe);
    assert(!row.passed && row.failures.some(s=>s.includes('预期包含')),JSON.stringify(row));
    console.log('已拦截',label,row.failures);
  }
  const row = await inspect(browser,layout,1360,850);
  assert(!row.passed && row.collapsed_inputs.some(s=>s.id==='fg-text' && !s.content_px),JSON.stringify(row));
  console.log('已拦截 1360px 输入框挤压',row.failures);
  assert.equal(readPackage(path.resolve(dir)).manifest_sha256, original.manifest_sha256);
}

async function run() {
  const browser = await launch();
  try {
    console.log('Edge',browser.version());
    await guard(browser);
    if (process.argv[2]) await mochi(browser,process.argv[2]);
  } finally { await browser.close(); }
}
run().catch(err=>{ console.error(err); process.exitCode=1; });
