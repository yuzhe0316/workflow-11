// Regression fixtures for verify_delivery_browser.cjs, no model or application data.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const assert = require('node:assert/strict');
const {spawnSync} = require('node:child_process');
const {createHash} = require('node:crypto');
const root = fs.mkdtempSync(path.join(os.tmpdir(), '合流 delivery '));
const files = {
  'solution/index.html':'<button id="add">0</button><script src="app.js"></script>',
  'solution/app.js':'const b=document.querySelector("button"); b.onclick=()=>b.textContent=Number(b.textContent)+1',
  'artifacts/traceability.json':JSON.stringify({requirements:[{id:'R1', tests:['DOM #add']}]})
};
const manifest = path.join(root, 'MANIFEST.sha256');
function pack() {
  const lines = [];
  for (const [name, text] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(root,name)), {recursive:true});
    fs.writeFileSync(path.join(root,name), text);
    lines.push(createHash('sha256').update(text).digest('hex') + '  ' + name);
  }
  fs.writeFileSync(manifest, lines.join('\n') + '\n');
}
function run(expected) {
  const result = spawnSync(process.execPath, [path.join(__dirname,'verify_delivery_browser.cjs'), root],
    {encoding:'utf8', timeout:60000});
  if (result.error) throw result.error;
  assert.equal(result.status, expected ? 0 : 1, result.stdout + result.stderr);
  const report = JSON.parse(result.stdout);
  assert.equal(report.passed, expected);
  return report;
}
try {
  files['solution/index.html'] += '<form style="width:100px"><input hidden style="width:1px">' +
    '<input style="opacity:0;width:3px"><input maxlength="1" style="width:8px"><input type="color" style="width:6px"></form>';
  pack();
  assert.match(run(true).scope, /未实测交互/);
  const original = files['solution/index.html'];
  files['solution/index.html'] += '<form style="width:100px;display:grid;grid-template-columns:96px 1fr">' +
    '<label>背景色</label><input id="bg-text" value="#ffffff" style="width:24px;padding:8px;box-sizing:border-box"></form>';
  pack();
  assert.ok(run(false).layouts.every(row => row.overflow_px === 0 && row.collapsed_inputs.length === 1 &&
    row.collapsed_inputs[0].id === 'bg-text' && row.collapsed_inputs[0].overflow_px > 4));
  files['solution/index.html'] = original;
  fs.appendFileSync(manifest, '0'.repeat(64) + '  solution/../outside\n');
  assert.match(run(false).error, /清单路径/);
  pack();
  fs.appendFileSync(path.join(root, 'solution/app.js'), ' ');
  assert.match(run(false).error, /SHA-256/);
  const test = {requirement_id:'R1', steps:[{op:'click', id:'add'}], expect:{kind:'text', id:'add', contains:'1'}};
  files['artifacts/browser-checks.json'] = JSON.stringify({probes:[{...test, steps:[{op:'evaluate', id:'add'}]}]});
  pack();
  assert.match(run(false).error, /交互用例格式/);
  files['artifacts/browser-checks.json'] = JSON.stringify({probes:[test,test]});
  pack();
  fs.writeFileSync(path.join(root, 'extra.js'), '');
  assert.match(run(false).error, /未登记/);
  fs.unlinkSync(path.join(root, 'extra.js'));
  assert.equal(run(true).probes_passed, 2);
  files['solution/app.js'] = "document.body.style.width='2200px'; throw new Error('fixture failure')";
  pack();
  const report = run(false);
  assert.ok(report.layouts.every(result => result.overflow_px > 0 && result.failures.includes('fixture failure')));
  assert.ok(report.probes.every(result => !result.passed && result.failures.some(line => line.includes('预期包含'))));
  console.log('OK: manifest, isolated interactions, runtime exceptions, overflow and incorrect output');
} finally {
  fs.rmSync(root, {recursive:true, force:true});
}
