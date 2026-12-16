// Read-only check of the links and panel data rendered by the running workbench.
// Usage: node scripts/verify_workspace_ui.mjs [port]
import assert from 'node:assert/strict';
import {get} from 'node:http';
import {readFileSync} from 'node:fs';

const port = Number(process.argv[2] || 8767);
function request(path) {
  return new Promise((resolve, reject) => {
    const req = get({hostname:'127.0.0.1', port, path}, res => {
      const chunks = [];
      res.on('data', b => chunks.push(b));
      res.on('end', () => {
        if (res.statusCode !== 200) return reject(new Error(`${path}: HTTP ${res.statusCode}`));
        resolve(Buffer.concat(chunks));
      });
    });
    req.on('error', reject);
    req.setTimeout(10000, () => req.destroy(new Error('Request timed out')));
  });
}
const api = async path => JSON.parse(await request(path));
const moduleUri=source=>'data:text/javascript;base64,'+Buffer.from(source).toString('base64');
const presets=moduleUri(await request('/provider-presets.js'));
const source=readFileSync(new URL('../frontend/workspace.js',import.meta.url),'utf8');
const {mountWorkspace}=await import(moduleUri(source.replace('./provider-presets.js',presets)));
const {runs} = await api('/api/runs');
const run = runs.find(r => r.flow === 'whitebox' && r.status === 'completed') || runs[0];
const errors = {textContent:''};
const body = {};
const dialog = {addEventListener(){}};
const kind = {};
let focused = false;
const textarea = {focus(){focused=true;}};
const host = {
  isConnected:true, addEventListener(){},
  querySelector(sel) {
    return {'.cw-error':errors,'.cw-content':body,dialog,'.cw-compose select[name=kind]':kind,'.cw-compose textarea':textarea}[sel];
  }
};
for (const view of ['roles','services','mcp','journal']) {
  body.innerHTML = '';
  await mountWorkspace(host,{view,run,api,icon:()=>'',escape:x=>String(x??'')});
  assert(!errors.textContent, view+': '+errors.textContent);
  assert(body.innerHTML.length>0);
  if(view==='roles') assert(body.innerHTML.includes('任务编排'));
  if(view==='journal' && run) {
    assert(body.innerHTML.includes('自动巡检'));
    const href = host.innerHTML.match(/href="([^"]+)" download/)?.[1];
    assert(href);
    const zip = await request(href);
    assert.equal(zip.readUInt32LE(0),0x04034b50);
    assert(zip.includes('journal.md'));
    console.log('Dossier link: valid ZIP with journal.md');
    if(run.flow==='whitebox') {
      await mountWorkspace(host,{view,run,api,icon:()=>'',escape:x=>String(x??''),questionNode:'planning'});
      assert(!errors.textContent, errors.textContent);
      assert.equal(kind.value,'question');
      assert(focused);
      assert.match(body.innerHTML,/name="node"[^>]*>[^]*?value="planning" selected/);
      console.log('Planning question: correct stage, input focused');
    }
  }
  console.log(view+' OK');
}
